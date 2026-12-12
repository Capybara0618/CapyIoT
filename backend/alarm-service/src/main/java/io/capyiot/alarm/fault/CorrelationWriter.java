package io.capyiot.alarm.fault;

import static io.capyiot.alarm.fault.NetworkCorrelation.*;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ArrayNode;
import java.time.Instant;
import java.util.*;
import org.springframework.jdbc.core.JdbcTemplate;

/** Writes one plan inside the same transaction as the park and incident locks. */
final class CorrelationWriter {
  @FunctionalInterface
  interface Create {
    String incident(String park, Fact root, List<Map<String,Object>> anomalies);
  }

  private final JdbcTemplate db;
  private final ObjectMapper json;
  private final LocalEvents events;
  private final long window;
  private final Create create;

  CorrelationWriter(JdbcTemplate db, ObjectMapper json, LocalEvents events, long window, Create create) {
    this.db = db;
    this.json = json;
    this.events = events;
    this.window = window;
    this.create = create;
  }

  static void link(JdbcTemplate db, String id, List<String> anomalies, String actor, boolean automatic) {
    // Connector/J does not necessarily rewrite JDBC batches. Bound both the statement count
    // and packet size explicitly; only constant placeholders are joined into the SQL.
    for (int start = 0; start < anomalies.size(); start += 100) {
      var batch = anomalies.subList(start, Math.min(start + 100, anomalies.size()));
      var args = new ArrayList<Object>();
      for (String anomaly : batch) {
        Collections.addAll(args, UUID.randomUUID().toString(), id, anomaly, automatic ? 0.95 : 1.0, actor,
            "{\"source\":\"ANOMALY_EVIDENCE\",\"candidateOnly\":" + automatic + "}");
      }
      String values = String.join(",", Collections.nCopies(batch.size(), "(?,?,?,'PRIMARY',?,CURRENT_TIMESTAMP(3),?,?)"));
      db.update("""
          INSERT INTO incident_anomaly_link
            (link_id,incident_id,anomaly_id,relation_kind,confidence,linked_at,linked_by,evidence_json)
          VALUES
          """ + values, args.toArray());
    }
  }

  private String encode(Object value) {
    try {
      return json.writeValueAsString(value);
    } catch (JsonProcessingException e) {
      throw new IllegalStateException("Cannot serialize network evidence", e);
    }
  }

  private ArrayNode array(Object value) {
    try {
      if (json.readTree(value.toString()) instanceof ArrayNode result) return result;
      throw new IllegalStateException("Network evidence must be an array");
    } catch (JsonProcessingException e) {
      throw new IllegalStateException("Invalid network evidence", e);
    }
  }

  void apply(String park, Plan plan) {
    var root = plan.root();
    String incident = root.owner();
    var clues = new ArrayList<>(plan.clues());
    if (incident == null) incident = create(park, plan);
    else if (!plan.additions().isEmpty() && !append(park, plan)) {
      for (var member : plan.additions()) {
        clues.add(new Clue(member.fact(), "故障已进入研判或处置，新增失联设备尚未纳入影响范围"));
      }
    }
    if (!clues.isEmpty()) {
      var rows = new ArrayList<Object[]>();
      for (var clue : clues) rows.add(new Object[]{incident, clue.fact().id(), clue.reason()});
      db.batchUpdate("""
          INSERT INTO incident_correlation_clue(incident_id,anomaly_id,reason)
          VALUES(?,?,?) ON DUPLICATE KEY UPDATE reason=VALUES(reason)
          """, rows);
    }
  }

  private String create(String park, Plan plan) {
    var root = plan.root();
    var anomalies = new ArrayList<Map<String,Object>>();
    anomalies.add(Map.of("anomaly_id", root.id(), "device_id", root.device()));
    var paths = new ArrayList<Map<String,Object>>();
    for (var member : plan.additions()) {
      anomalies.add(Map.of("anomaly_id", member.fact().id(), "device_id", member.fact().device()));
      paths.add(member.edge().evidence(root, member.fact()));
    }
    String incident = create.incident(park, root, anomalies);
    Instant now = Instant.now();
    db.update("""
        INSERT INTO correlation_candidate(candidate_id,incident_id,candidate_root_device_id,
          related_anomaly_ids_json,confidence,evidence_path_json,generated_at,expires_at,window_seconds)
        VALUES(?,?,?,?,0.9500,?,?,?,?)
        """, UUID.randomUUID().toString(), incident, root.device(),
        encode(anomalies.stream().map(a -> a.get("anomaly_id")).toList()), encode(paths),
        DbTime.sql(now), DbTime.sql(now.plusSeconds(300)), window);
    return incident;
  }

  private boolean append(String park, Plan plan) {
    var root = plan.root();
    String incident = root.owner();
    // Never extend a manual group, a closed gate, or a group entering dispatch. Reservations
    // and preparation rows are the fault service's local fence for cross-service operations.
    var rows = db.queryForList("""
        SELECT i.version,c.candidate_id,c.evidence_path_json
        FROM incident i
        JOIN incident_work_order_gate g ON i.incident_id=g.incident_id
        JOIN correlation_candidate c ON i.incident_id=c.incident_id
        WHERE i.incident_id=? AND i.park_id=? AND i.status='PENDING_REVIEW'
          AND i.confirmed_at IS NULL AND i.root_cause_status='UNCONFIRMED'
          AND i.created_by='fault-correlation' AND i.primary_correlation_key=? AND g.gate_status='OPEN'
          AND c.candidate_root_device_id=?
          AND NOT EXISTS(SELECT 1 FROM incident_work_order_reservation r WHERE r.incident_id=i.incident_id)
          AND NOT EXISTS(SELECT 1 FROM issue_work_order_preparation p WHERE p.incident_id=i.incident_id)
          AND NOT EXISTS(SELECT 1 FROM incident_work_order_projection w WHERE w.incident_id=i.incident_id)
        FOR UPDATE
        """, incident, park, "NETWORK/" + root.id(), root.device());
    if (rows.size() != 1) return false;
    var current = rows.getFirst();
    var extra = plan.additions().stream().map(m -> m.fact().id()).toList();
    link(db, incident, extra, "fault-correlation", true);
    var paths = array(current.get("evidence_path_json"));
    for (var member : plan.additions()) paths.add(json.<JsonNode>valueToTree(member.edge().evidence(root, member.fact())));
    // Read all historical members, including ones already recovered. A late report can extend
    // the impact snapshot, never erase a device the operator has already seen.
    var links = db.queryForList("""
        SELECT a.device_id,a.anomaly_id FROM anomaly a JOIN incident_anomaly_link l ON a.anomaly_id=l.anomaly_id
        WHERE l.incident_id=? AND l.unlinked_at IS NULL ORDER BY a.device_id,a.anomaly_id
        """, incident);
    var devices = links.stream().map(l -> l.get("device_id")).distinct().toList();
    var anomalies = links.stream().map(l -> l.get("anomaly_id")).toList();
    long version = Views.version(current);
    if (db.update("""
        UPDATE incident SET impact_snapshot_json=?,version=version+1,updated_at=CURRENT_TIMESTAMP(3)
        WHERE incident_id=? AND version=? AND status='PENDING_REVIEW'
        """, encode(Map.of("actualDeviceIds", devices, "possibleImpactDeviceIds", List.of())), incident, version) != 1)
      throw ApiProblem.conflict("故障研判已变更，等待重新核查");
    db.update("""
        UPDATE correlation_candidate SET related_anomaly_ids_json=?,evidence_path_json=?,
          generated_at=CURRENT_TIMESTAMP(3),expires_at=TIMESTAMPADD(SECOND,300,CURRENT_TIMESTAMP(3)),
          window_seconds=? WHERE candidate_id=?
        """, encode(anomalies), encode(paths), window, current.get("candidate_id"));
    events.append("IncidentImpactExpanded", incident, park, null, Map.of(
        "reason", "补入同一上游故障时段内的失联设备，等待主管核实",
        "addedAnomalyIds", extra, "version", version + 1));
    return true;
  }
}
