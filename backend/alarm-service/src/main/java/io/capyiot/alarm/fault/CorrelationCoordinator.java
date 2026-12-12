package io.capyiot.alarm.fault;

import static io.capyiot.alarm.fault.NetworkCorrelation.*;

import java.time.Instant;
import java.util.*;
import org.slf4j.LoggerFactory;

/** Cross-service reads are deliberately outside the park lock. */
final class CorrelationCoordinator {
  enum Mode { LEGACY, SHADOW, ACTIVE }

  private final FaultStore store;
  private final DeviceQueryPort devices;
  private final NetworkCorrelation rules;
  private final CorrelationWriter writer;
  private final long window;

  CorrelationCoordinator(FaultStore store, DeviceQueryPort devices, long window, long delay,
                         CorrelationWriter writer) {
    this.store = store;
    this.devices = devices;
    this.rules = new NetworkCorrelation(window, delay);
    this.writer = writer;
    this.window = window;
  }

  // A negative human decision is scoped to this root anomaly, not the device. Recovery and
  // recurrence create a new anomaly ID. Keep this check active on the rollback path too.
  static final String ROOT_REJECTED = """
      EXISTS (SELECT 1 FROM incident_anomaly_link declined
              JOIN incident previous ON previous.incident_id=declined.incident_id
              WHERE declined.anomaly_id=a.anomaly_id AND previous.status='REJECTED'
                AND previous.candidate_root_device_id=a.device_id)
      """;

  private List<Fact> facts(String park) {
    // Include a recovered root only if its episode could still explain an unassigned event.
    // This lets operators see late clues without reopening closed incidents.
    return store.db.query("""
        SELECT a.anomaly_id, a.device_id, a.anomaly_type, a.first_observed_at, a.recovered_at,
               a.version, l.incident_id, i.candidate_root_device_id, i.created_by,
               (SELECT MIN(COALESCE(e.ingested_at,e.received_at)) FROM anomaly_evidence e
                WHERE e.anomaly_id=a.anomaly_id AND e.evidence_type='OBSERVATION') AS first_received,
        """ + ROOT_REJECTED + """
               AS vetoed
        FROM anomaly a
        LEFT JOIN incident_anomaly_link l ON l.anomaly_id=a.anomaly_id AND l.unlinked_at IS NULL
        LEFT JOIN incident i ON i.incident_id=l.incident_id
        WHERE a.park_id=? AND a.device_id IS NOT NULL AND a.resource_key='device'
          AND a.anomaly_type IN ('DEVICE_CONNECTION_LOST','SWITCH_DEVICE_ERROR','SWITCH_OVERHEAT')
          AND (a.status='ACTIVE' OR (a.status='RECOVERED' AND i.candidate_root_device_id=a.device_id
              AND a.first_observed_at >= TIMESTAMPADD(SECOND, ?, (
                  SELECT MIN(x.first_observed_at) FROM anomaly x
                  WHERE x.park_id=? AND x.status='ACTIVE' AND x.anomaly_type='DEVICE_CONNECTION_LOST'))))
        ORDER BY a.first_observed_at, a.anomaly_id
        """, (row, index) -> {
      String device = row.getString("device_id");
      Instant at = DbTime.instant(row.getObject("first_observed_at"));
      Instant received = DbTime.instant(row.getObject("first_received"));
      return new Fact(row.getString("anomaly_id"), device, row.getString("anomaly_type"),
          at, received == null ? at : received, DbTime.instant(row.getObject("recovered_at")),
          row.getLong("version"), row.getString("incident_id"),
          "fault-correlation".equals(row.getString("created_by"))
              && device.equals(row.getString("candidate_root_device_id")),
          row.getBoolean("vetoed"));
    }, park, -window, park);
  }

  private List<Plan> plan(String park, List<Fact> input) {
    if (input.stream().noneMatch(f -> f.available() && LOSS.equals(f.type()))) return List.of();
    Instant first = input.getFirst().started(), last = input.getLast().started();
    // The existing point lookup remains useful for simultaneous reports and old device servers.
    var rows = first.equals(last) ? devices.networkRelations(park, first)
        : devices.networkRelations(park, first, last);
    var history = new ArrayList<Edge>();
    for (var row : rows) {
      Instant from = DbTime.instant(row.get("validFrom"));
      if (from == null && !first.equals(last)) continue;
      history.add(new Edge((String) row.get("relationId"), (String) row.get("upstreamSwitchId"),
          (String) row.get("downstreamDeviceId"), (String) row.get("upstreamPortRef"),
          ((Number) row.getOrDefault("version", 0L)).longValue(),
          from == null ? first : from, DbTime.instant(row.get("validTo"))));
    }
    return rules.match(input, history);
  }

  // A dry run must not suppress the original rule or write any incident, link or clue.
  void shadow(String park) {
    var log = LoggerFactory.getLogger(CorrelationCoordinator.class);
    try {
      var plans = plan(park, facts(park));
      log.debug("Network correlation preview: new={}, extendOrReview={}, ambiguous={}",
          plans.stream().filter(p -> p.root().owner() == null).count(),
          plans.stream().filter(p -> p.root().owner() != null).count(),
          plans.stream().mapToInt(p -> p.clues().size()).sum());
    } catch (RuntimeException unavailable) {
      log.warn("Network correlation preview skipped ({})", unavailable.getClass().getSimpleName());
    }
  }

  void apply(String park) {
    for (int attempt = 0; attempt < 3; attempt++) {
      var snapshot = facts(park);
      var plans = plan(park, snapshot);
      if (plans.isEmpty()) return;
      boolean applied = Boolean.TRUE.equals(store.tx.execute(status -> {
        store.db.update("""
            INSERT INTO command_lock(scope_id) VALUES(?)
            ON DUPLICATE KEY UPDATE scope_id=VALUES(scope_id)
            """, park);
        store.db.queryForObject("SELECT scope_id FROM command_lock WHERE scope_id=? FOR UPDATE",
            String.class, park);
        // Intake, manual decisions and other workers share this lock. If evidence or ownership
        // changed in transit, reload topology outside the transaction before making any writes.
        if (!snapshot.equals(facts(park))) return false;
        for (var plan : plans) writer.apply(park, plan);
        return true;
      }));
      if (applied) return;
    }
    // The existing generation-based job queue will retry. Never commit a stale snapshot.
    throw ApiProblem.conflict("故障关联证据已变化，等待重新核查");
  }
}
