package io.capyiot.alarm.fault;

import static io.capyiot.alarm.fault.FaultModels.*;

import com.fasterxml.jackson.databind.*;
import java.time.Instant;
import java.util.*;
import java.util.function.Supplier;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Service;

@Service
@ConditionalOnProperty(name = "capyiot.faults.enabled", havingValue = "true")
public class FaultService implements HealthQueryPort, IncidentLookup, EvidenceQueryPort {
  private final FaultGate gate;
  private final FaultProgress progress;
  private final FaultOrders authority;
  private final FaultStore store;
  private final DeviceQueryPort devices;
  private final ObjectProvider<WorkOrderQueryPort> orders;
  private final ObjectMapper json;
  private final CommandJournal commands;
  private final LocalEvents events;
  private final long correlationSeconds, healthySeconds;
  private final CorrelationCoordinator correlation;
  private final FaultDiagnosis diagnosis;
  private final ObservationIdentities observationIdentities;
  private final CorrelationCoordinator.Mode mode;

  public FaultService(
      FaultStore store,
      DeviceQueryPort devices,
      ObjectProvider<WorkOrderQueryPort> orders,
      FaultGate gate,
      FaultProgress progress,
      FaultOrders authority,
      ObjectMapper json,
      @Value("${capyiot.faults.command-fingerprint-key}") String key,
      @Value("${capyiot.faults.correlation-window-seconds:120}") long correlationSeconds,
      @Value("${capyiot.faults.correlation-lateness-seconds:300}") long latenessSeconds,
      @Value("${capyiot.faults.correlation-mode:ACTIVE}") CorrelationCoordinator.Mode mode,
      @Value("${capyiot.faults.health-observation-seconds:120}") long healthySeconds,
      @Value("${capyiot.faults.identity-cache-seconds:300}") long identitySeconds) {
    observationIdentities = new ObservationIdentities(devices, System::nanoTime, 4096,
        java.time.Duration.ofSeconds(identitySeconds));
    this.authority = authority;
    this.gate = gate;
    this.progress = progress;
    this.store = store;
    this.devices = devices;
    this.orders = orders;
    this.json = json;
    commands = new CommandJournal(store.db, store.tx, json, key);
    events = new LocalEvents(store.db, json, "fault");
    if (correlationSeconds < 1 || healthySeconds < 1)
      throw new IllegalArgumentException("Fault observation windows must be positive");
    this.correlationSeconds = correlationSeconds;
    this.healthySeconds = healthySeconds;
    this.mode = mode;
    var writer = new CorrelationWriter(store.db, json, events, correlationSeconds,
        (park, root, group) -> createIncident(
            park, "交换机及下联设备通信异常（待研判）", "P2",
            "上游交换机发生异常，至少两条下联支路在相近时段受影响。请核查现场原因。",
            group, root.device(), "fault-correlation", "NETWORK/" + root.id(), null));
    this.correlation = new CorrelationCoordinator(store, devices, correlationSeconds, latenessSeconds, writer);
    this.diagnosis = new FaultDiagnosis(correlationSeconds, latenessSeconds);
  }

  private Map<String, Object> anomaly(String id) {
    var rows = store.db.queryForList("SELECT * FROM anomaly WHERE anomaly_id=?", id);
    if (rows.isEmpty()) throw ApiProblem.missing();
    return rows.getFirst();
  }

  @Override
  public boolean visibleEvidence(
      AuthorizationContext actor, String id, Collection<String> targets) {
    var ids =
        store.db.queryForList(
            "SELECT a.device_id FROM anomaly_evidence e JOIN anomaly a ON a.anomaly_id=e.anomaly_id"
                + " WHERE e.evidence_id=? AND a.device_id IS NOT NULL",
            String.class,
            id);
    if (ids.isEmpty() || !new HashSet<>(targets).containsAll(ids)) return false;
    try {
      devices.requireVisibleDevices(actor, "anomaly.read", ids);
      return true;
    } catch (ApiProblem hidden) {
      return false;
    }
  }

  private Map<String, Object> incident(String id) {
    var rows = store.db.queryForList("SELECT * FROM incident WHERE incident_id=?", id);
    if (rows.isEmpty()) throw ApiProblem.missing();
    return rows.getFirst();
  }

  private Set<String> incidentDevices(String id) {
    return new HashSet<>(
        store.db.queryForList(
            "SELECT DISTINCT a.device_id FROM anomaly a JOIN incident_anomaly_link l ON"
                + " l.anomaly_id=a.anomaly_id WHERE l.incident_id=? AND a.device_id IS NOT NULL",
            String.class,
            id));
  }

  private void visible(AuthorizationContext actor, String permission, Map<String, Object> anomaly) {
    if (anomaly.get("device_id") == null) throw ApiProblem.missing();
    devices.requireVisibleDevices(actor, permission, List.of(anomaly.get("device_id").toString()));
  }

  @Override
  public IncidentRef requireIncident(AuthorizationContext actor, String permission, String id) {
    var i = incident(id);
    Set<String> ids = incidentDevices(id);
    if (ids.isEmpty()) throw ApiProblem.missing();
    devices.requireVisibleDevices(actor, permission, ids);
    return new IncidentRef(
        id,
        i.get("park_id").toString(),
        i.get("status").toString(),
        i.get("priority").toString(),
        Views.version(i));
  }

  @Override
  public Map<String, String> deviceHealth(Set<String> ids) {
    Map<String, String> result = new HashMap<>();
    conditions(ids).forEach((id, value) -> result.put(id, value.status()));
    return result;
  }

  Map<String, DeviceCondition> conditions(Set<String> ids) {
    Map<String, DeviceCondition> result = new HashMap<>();
    if (ids.isEmpty()) return result;
    // Completeness is a park-wide consumer condition, not a per-device database lookup.
    if (!progress.healthComplete()) {
      ids.forEach(id -> result.put(id, new DeviceCondition("UNKNOWN", "事件消费尚未追平", null)));
      return result;
    }
    String placeholders = String.join(",", Collections.nCopies(ids.size(), "?"));
    var active = store.db.queryForList(
        "SELECT device_id,severity FROM anomaly WHERE status='ACTIVE' AND device_id IN ("
            + placeholders + ")", ids.toArray());
    Map<String, String> severity = new HashMap<>();
    for (var row : active) {
      String id = row.get("device_id").toString();
      severity.merge(id, row.get("severity").toString(),
          (left, right) -> left.equals("FAULT") || right.equals("FAULT") ? "FAULT" : "WARNING");
    }
    var observed = new HashMap<String, Instant>();
    var args = new ArrayList<Object>(ids);
    args.add(io.capyiot.contract.CameraReport.STREAM);
    args.addAll(ids);
    var evidence = store.db.queryForList(
        "SELECT device_id,last_good_observed_at,NULL AS camera_sample_at,NULL AS camera_access,"
            + " NULL AS camera_stream FROM fault_device_observation WHERE device_id IN (" + placeholders + ")"
            + " UNION ALL SELECT device_id,NULL,camera_sample_at,camera_access,camera_stream"
            + " FROM fault_observation_cursor WHERE stream_key=? AND device_id IN (" + placeholders + ")",
        args.toArray());
    Instant now = Instant.now();
    for (var row : evidence) {
      var id = row.get("device_id").toString();
      if (row.get("last_good_observed_at") != null)
        observed.put(id, DbTime.instant(row.get("last_good_observed_at")));
      else if (row.get("camera_sample_at") != null)
        result.put(id, DeviceCondition.resolve(severity.get(id), null,
            DbTime.instant(row.get("camera_sample_at")), (String) row.get("camera_access"),
            (String) row.get("camera_stream"), now, healthySeconds));
    }
    for (String id : ids)
      result.computeIfAbsent(id, key -> DeviceCondition.resolve(severity.get(key), observed.get(key),
          null, null, null, now, healthySeconds));
    return result;
  }

  public Map<String, Object> anomalies(
      AuthorizationContext actor,
      String deviceId,
      String type,
      String severity,
      String status,
      Instant from,
      Instant to,
      int page,
      int size) {
    return anomalies(actor, deviceId, type, severity, status, from, to, page, size, null);
  }

  public Map<String, Object> anomalies(
      AuthorizationContext actor,
      String deviceId,
      String type,
      String severity,
      String status,
      Instant from,
      Instant to,
      int page,
      int size,
      String park) {
    ReadPage.park(actor, "anomaly.read", park);
    Set<String> visible = devices.visibleDeviceIds(actor, "anomaly.read");
    var q =
        new ReadPage()
            .eq("device_id", "device", deviceId)
            .eq("anomaly_type", "type", type)
            .eq("severity", "severity", severity)
            .eq("status", "status", status)
            .eq("park_id", "park", park)
            .range("last_observed_at", from, to);
    if (visible.isEmpty()) q.where.append(" AND 1=0");
    else {
      q.where.append(" AND device_id IN (:visible)");
      q.params.addValue("visible", visible);
    }
    return q.fetch(
        store.db,
        "anomaly",
        "*",
        "last_observed_at DESC,anomaly_id",
        page,
        size,
        this::anomalySummary);
  }

  public Map<String, Object> anomalyDetail(AuthorizationContext actor, String id) {
    var raw = anomaly(id);
    visible(actor, "anomaly.read", raw);
    var result = Views.row(raw);
    result.remove("activeDedupeKey");
    var evidence = store.db.queryForList(
        "SELECT * FROM anomaly_evidence WHERE anomaly_id=? ORDER BY received_at,evidence_id", id)
        .stream().map(Views::row).toList();
    result.put("evidenceReferences", evidence);
    var symptom = new FaultDiagnosis.Symptom((String) raw.get("device_id"),
        (String) raw.get("anomaly_type"), DbTime.instant(raw.get("first_observed_at")),
        (String) raw.get("status"), (String) raw.get("last_evidence_ref"));
    result.put("diagnosis", diagnosis.assess(List.of(symptom), evidence, List.of(), symptom.status(), null));
    result.put(
        "legacyMappings",
        store.db.queryForList(
            "SELECT legacy_alarm_id AS legacyAlarmId,mapping_reason AS mappingReason FROM"
                + " legacy_alarm_mapping WHERE target_type='ANOMALY' AND target_id=?",
            id));
    return result;
  }

  private Map<String, Object> anomalySummary(Map<String, Object> raw) {
    var result = Views.row(raw);
    result.remove("activeDedupeKey");
    return result;
  }

  public JsonNode dismiss(AuthorizationContext actor, String key, String id, Reason c) {
    var a = anomaly(id);
    visible(actor, "anomaly.dismiss", a);
    String park = a.get("park_id").toString();
    var result =
        write(
            actor,
            key,
            park,
            "AnomalyDismissed",
            Map.of("id", id, "body", c),
            () -> {
              var current = anomaly(id);
              Views.version(current, c.expectedVersion());
              if (!current.get("status").equals("ACTIVE")) throw ApiProblem.conflict("异常已终结");
              store.db.update(
                  "UPDATE anomaly SET"
                      + " status='DISMISSED',active_dedupe_key=NULL,resolution_reason=?,version=version+1,decision_version=decision_version+1,updated_at=CURRENT_TIMESTAMP(3)"
                      + " WHERE anomaly_id=?",
                  c.reason(),
                  id);
              progress.healthChanged(a.get("device_id").toString());
              events.append("AnomalyDismissed", id, park, actor, Map.of("reason", c.reason()));
              return Map.of(
                  "anomalyId", id, "status", "DISMISSED", "version", c.expectedVersion() + 1);
            });
    return result;
  }

  public Map<String, Object> incidents(
      AuthorizationContext actor,
      String status,
      String priority,
      String deviceId,
      String areaId,
      Instant from,
      Instant to,
      int page,
      int size) {
    return incidents(actor, status, priority, deviceId, areaId, from, to, page, size, null);
  }

  public Map<String, Object> incidents(
      AuthorizationContext actor,
      String status,
      String priority,
      String deviceId,
      String areaId,
      Instant from,
      Instant to,
      int page,
      int size,
      String park) {
    ReadPage.park(actor, "incident.read", park);
    Set<String> visible = devices.visibleDeviceIds(actor, "incident.read");
    var q =
        new ReadPage()
            .eq("i.status", "status", status)
            .eq("i.priority", "priority", priority)
            .eq("i.park_id", "park", park)
            .range("i.opened_at", from, to);
    String links =
        " FROM incident_anomaly_link l JOIN anomaly a ON a.anomaly_id=l.anomaly_id WHERE"
            + " l.incident_id=i.incident_id";
    q.where.append(" AND EXISTS(SELECT 1").append(links).append(")");
    if (visible.isEmpty()) q.where.append(" AND 1=0");
    else {
      q.where
          .append(" AND NOT EXISTS(SELECT 1")
          .append(links)
          .append(" AND (a.device_id IS NULL OR a.device_id NOT IN (:visible)))");
      q.params.addValue("visible", visible);
    }
    if (deviceId != null) {
      q.where.append(" AND EXISTS(SELECT 1").append(links).append(" AND a.device_id=:device)");
      q.params.addValue("device", deviceId);
    }
    if (areaId != null) {
      Set<String> areaDevices = new HashSet<>();
      var ids = new ArrayList<>(visible);
      for (int start = 0; start < ids.size(); start += 100)
        for (var ref :
            devices.requireVisibleDevices(
                actor, "incident.read", ids.subList(start, Math.min(start + 100, ids.size()))))
          if (areaId.equals(ref.areaId())) areaDevices.add(ref.deviceId());
      if (areaDevices.isEmpty()) q.where.append(" AND 1=0");
      else {
        q.where
            .append(" AND EXISTS(SELECT 1")
            .append(links)
            .append(" AND a.device_id IN (:areaDevices))");
        q.params.addValue("areaDevices", areaDevices);
      }
    }
    return q.fetch(
        store.db,
        "incident i",
        "i.*",
        "i.opened_at DESC,i.incident_id",
        page,
        size,
        this::incidentSummary);
  }

  private Map<String, Object> incidentSummary(Map<String, Object> raw) {
    var result = Views.row(raw);
    result.remove("impactSnapshotJson");
    result.remove("primaryCorrelationKey");
    return result;
  }

  public Map<String, Object> detail(AuthorizationContext actor, String id) {
    var authorized = requireIncident(actor, "incident.read", id);
    var raw = incident(id);
    var result = incidentSummary(raw);
    result.put("impactSnapshot", parse(raw.get("impact_snapshot_json").toString()));
    var symptoms = new ArrayList<FaultDiagnosis.Symptom>();
    var links = store.db.queryForList("""
        SELECT l.*,a.device_id,a.anomaly_type,a.first_observed_at,a.status AS symptom_status,a.last_evidence_ref
        FROM incident_anomaly_link l JOIN anomaly a ON a.anomaly_id=l.anomaly_id WHERE incident_id=?
        ORDER BY a.first_observed_at,a.anomaly_id
        """, id);
    for (var link : links) {
      var symptom = new FaultDiagnosis.Symptom((String) link.get("device_id"),
          (String) link.remove("anomaly_type"), DbTime.instant(link.remove("first_observed_at")),
          (String) link.remove("symptom_status"), (String) link.remove("last_evidence_ref"));
      if (link.get("unlinked_at") == null) symptoms.add(symptom);
    }
    result.put("anomalyLinks", links.stream().map(Views::row).toList());
    var evidence = store.db.queryForList("""
        SELECT e.* FROM anomaly_evidence e JOIN incident_anomaly_link l
        ON l.anomaly_id=e.anomaly_id WHERE l.incident_id=? ORDER BY e.received_at
        """, id).stream().map(Views::row).toList();
    result.put("evidenceReferences", evidence);
    var allowed = incidentDevices(id);
    var clues = raw.get("candidate_root_device_id") == null || "REJECTED".equals(raw.get("status"))
        ? List.of() : visibleClues(actor, id);
    var candidates = store
            .db
            .queryForList("SELECT * FROM correlation_candidate WHERE incident_id=?", id)
            .stream()
            .map(
                rawCandidate -> {
                  var candidate = Views.row(rawCandidate);
                  Object path = candidate.get("evidencePathJson");
                  var filtered = json.createArrayNode();
                  if (path instanceof JsonNode snapshot && snapshot.isArray())
                    for (var edge : snapshot)
                      if (allowed.contains(edge.path("upstreamSwitchId").asText())
                          && allowed.contains(edge.path("downstreamDeviceId").asText()))
                        filtered.add(edge);
                  candidate.put(
                      "evidencePathCompleteness",
                      path instanceof JsonNode snapshot
                              && snapshot.isArray()
                              && snapshot.size() == filtered.size()
                          ? "COMPLETE"
                          : "INCOMPLETE");
                  candidate.put("evidencePathJson", filtered);
                  int depth = 1;
                  for (var edge : filtered)
                    depth = Math.max(depth, edge.path("depth").asInt(1));
                  candidate.put("rule", depth >= 3 ? "THREE_HOP_UPLINK"
                      : depth == 2 ? "TWO_HOP_UPLINK" : "DIRECT_UPLINK");
                  candidate.put("lateClues", clues);
                  var missing = new ArrayList<String>();
                  if (candidate.get("windowSeconds") == null || "INCOMPLETE".equals(candidate.get("evidencePathCompleteness")))
                    missing.add("历史记录缺少完整的上联或时间信息");
                  if (!"CONFIRMED".equals(raw.get("root_cause_status")) && !"REJECTED".equals(raw.get("status")))
                    missing.add("共同上联仅是排查线索，仍需核实现场原因");
                  candidate.put("missingEvidence", missing);
                  if (!allowed.contains(candidate.get("candidateRootDeviceId")))
                    candidate.put("candidateRootDeviceId", null);
                  return candidate;
                })
            .toList();
    result.put("correlationCandidates", candidates);
    result.put("diagnosis", diagnosis.assess(symptoms, evidence, candidates,
        (String) raw.get("status"), (String) raw.get("root_cause_status")));
    try {
      var actual = authority.state(id);
      result.put(
          "workOrders",
          actual.orders().stream()
              .map(
                  o ->
                      new WorkOrderQueryPort.OrderRef(
                          Long.parseLong(o.workOrderId()),
                          o.workOrderNo(),
                          id,
                          o.status().name(),
                          o.version()))
              .toList());
      result.put("pendingWorkOrderOperations", actual.pendingOperationIds());
      result.put("workOrdersCheckedAt", actual.checkedAt());
      result.put("workOrdersAvailability", actual.complete() ? "AVAILABLE" : "INCOMPLETE");
      result.put("completeness", actual.complete() ? "COMPLETE" : "PARTIAL");
    } catch (io.capyiot.service.ServiceFailure unavailable) {
      result.put("workOrders", null);
      result.put("workOrdersAvailability", "UNAVAILABLE");
      result.put("completeness", "PARTIAL");
    }
    // An incremental expansion may have added devices outside this reader's scope between
    // the authorization lookup and the detail queries. Force a fresh authorization in that case.
    Views.version(incident(id), authorized.version());
    return result;
  }

  private List<Map<String,Object>> visibleClues(AuthorizationContext actor, String id) {
    if (!actor.permissions().contains("anomaly.read")) return List.of();
    var rows = store.db.queryForList("""
        SELECT a.anomaly_id,a.device_id,a.first_observed_at AS observed_at,h.reason
        FROM incident_correlation_clue h JOIN anomaly a ON a.anomaly_id=h.anomaly_id
        WHERE h.incident_id=? AND a.status='ACTIVE' AND NOT EXISTS (
          SELECT 1 FROM incident_anomaly_link l WHERE l.anomaly_id=a.anomaly_id AND l.unlinked_at IS NULL)
        ORDER BY a.first_observed_at,a.device_id,a.anomaly_id
        """, id);
    if (rows.isEmpty()) return List.of();
    var visible = devices.visibleDeviceIds(actor, "anomaly.read");
    return rows.stream().filter(row -> visible.contains(row.get("device_id"))).map(Views::row).toList();
  }

  public JsonNode create(AuthorizationContext actor, String key, Create c) {
    actor.require("incident.review");
    var anomalies = c.anomalyIds().stream().distinct().map(this::anomaly).toList();
    if (anomalies.size() != c.anomalyIds().size()) throw ApiProblem.invalid("异常不能重复");
    anomalies.forEach(a -> visible(actor, "incident.review", a));
    String park = anomalies.getFirst().get("park_id").toString();
    if (anomalies.stream().anyMatch(a -> !park.equals(a.get("park_id"))))
      throw ApiProblem.invalid("故障不能跨园区");
    return write(
        actor,
        key,
        park,
        "IncidentCreated",
        c,
        () -> {
          var current = c.anomalyIds().stream().map(this::anomaly).toList();
          if (current.stream().anyMatch(a -> !a.get("status").equals("ACTIVE")))
            throw ApiProblem.conflict("只能关联活动异常");
          String id =
              createIncident(
                  park,
                  c.title(),
                  c.priority().name(),
                  c.reason(),
                  current,
                  null,
                  actor.userId(),
                  null,
                  actor);
          return Map.of("incidentId", id, "status", "PENDING_REVIEW", "version", 0);
        });
  }

  public JsonNode review(AuthorizationContext actor, String key, String id, Review c) {
    var i = requireIncident(actor, "incident.review", id);
    return write(
        actor,
        key,
        i.parkId(),
        "IncidentReviewed",
        Map.of("id", id, "body", c),
        () -> {
          var current = lockIncident(id);
          Views.version(current, c.expectedVersion());
          if (!current.get("status").equals("PENDING_REVIEW"))
            throw ApiProblem.conflict("故障不在待研判状态");
          String next = c.decision() == Decision.CONFIRM ? "OPEN" : "REJECTED";
          store.db.update(
              "UPDATE incident SET"
                  + " status=?,confirmed_at=CURRENT_TIMESTAMP(3),confirmed_by=?,version=version+1,updated_at=CURRENT_TIMESTAMP(3),primary_correlation_key=CASE"
                  + " WHEN ?='REJECTED' THEN NULL ELSE primary_correlation_key END WHERE"
                  + " incident_id=?",
              next,
              actor.userId(),
              next,
              id);
          if (c.decision() == Decision.REJECT) {
            store.db.update(
                "UPDATE incident_work_order_gate SET"
                    + " gate_status='CLOSED',terminal_reason=?,version=version+1 WHERE"
                    + " incident_id=?",
                c.reason(),
                id);
            store.db.update(
                "UPDATE incident_anomaly_link SET unlinked_at=CURRENT_TIMESTAMP(3),unlinked_by=?"
                    + " WHERE incident_id=? AND unlinked_at IS NULL",
                actor.userId(),
                id);
          }
          events.append(
              "IncidentReviewed",
              id,
              i.parkId(),
              actor,
              Map.of("status", next, "reason", c.reason()));
          return Map.of("incidentId", id, "status", next, "version", c.expectedVersion() + 1);
        });
  }

  public JsonNode priority(AuthorizationContext actor, String key, String id, ChangePriority c) {
    var i = requireIncident(actor, "incident.priority.change", id);
    return write(
        actor,
        key,
        i.parkId(),
        "IncidentPriorityChanged",
        Map.of("id", id, "body", c),
        () -> {
          var current = lockIncident(id);
          Views.version(current, c.expectedVersion());
          nonterminal(current);
          store.db.update(
              "UPDATE incident SET"
                  + " priority=?,priority_reason=?,version=version+1,updated_at=CURRENT_TIMESTAMP(3)"
                  + " WHERE incident_id=?",
              c.priority().name(),
              c.reason(),
              id);
          events.append(
              "IncidentPriorityChanged",
              id,
              i.parkId(),
              actor,
              Map.of("priority", c.priority().name(), "reason", c.reason()));
          return Map.of("incidentId", id, "version", c.expectedVersion() + 1);
        });
  }

  public JsonNode cause(AuthorizationContext actor, String key, String id, Cause c) {
    var i = requireIncident(actor, "incident.review", id);
    return write(
        actor,
        key,
        i.parkId(),
        "IncidentRootCauseReviewed",
        Map.of("id", id, "body", c),
        () -> {
          var current = lockIncident(id);
          Views.version(current, c.expectedVersion());
          nonterminal(current);
          if (c.rootCauseStatus() == RootCause.CONFIRMED
              && (c.confirmedRootCauseText() == null
                  || c.confirmedRootCauseText().isBlank()
                  || c.evidenceReferenceIds() == null
                  || c.evidenceReferenceIds().isEmpty())) throw ApiProblem.invalid("确认根因必须有结论和证据");
          for (String evidence :
              c.evidenceReferenceIds() == null ? List.<String>of() : c.evidenceReferenceIds())
            if (!Boolean.TRUE.equals(
                store.db.queryForObject(
                    "SELECT COUNT(*)>0 FROM anomaly_evidence e JOIN incident_anomaly_link l ON"
                        + " l.anomaly_id=e.anomaly_id WHERE l.incident_id=? AND e.evidence_id=? AND"
                        + " l.unlinked_at IS NULL",
                    Boolean.class,
                    id,
                    evidence))) throw ApiProblem.invalid("根因证据不属于该故障");
          store.db.update(
              "UPDATE incident SET"
                  + " root_cause_status=?,confirmed_root_cause_text=?,version=version+1,updated_at=CURRENT_TIMESTAMP(3)"
                  + " WHERE incident_id=?",
              c.rootCauseStatus().name(),
              c.rootCauseStatus() == RootCause.CONFIRMED ? c.confirmedRootCauseText() : null,
              id);
          events.append(
              "IncidentRootCauseReviewed",
              id,
              i.parkId(),
              actor,
              Map.of(
                  "rootCauseStatus",
                  c.rootCauseStatus().name(),
                  "reason",
                  c.reason(),
                  "evidenceReferenceIds",
                  c.evidenceReferenceIds() == null ? List.of() : c.evidenceReferenceIds()));
          return Map.of("incidentId", id, "version", c.expectedVersion() + 1);
        });
  }

  public JsonNode close(AuthorizationContext actor, String key, String id, Close c) {
    return gate.close(actor, key, id, c);
  }

  public Map<String, Object> closureCheck(AuthorizationContext actor, String id) {
    return gate.closureCheck(actor, id);
  }

  public void workOrderEvent(JsonNode event) {
    var body = event.path("body");
    if (!body.path("sourceType").asText().equals("INCIDENT")) return;
    String incident = body.path("incidentId").asText(),
        eventId = event.path("eventId").asText(),
        order = body.path("workOrderId").asText();
    if (!incident.matches("[A-Za-z0-9_-]{1,64}") || !order.matches("[1-9][0-9]{0,18}"))
      throw ApiProblem.invalid("工单事件关联无效");
    var port = orders.getIfAvailable();
    if (port == null)
      throw new io.capyiot.service.ServiceFailure(
          503,
          "WORKORDER_AUTHORITY_UNAVAILABLE",
          io.capyiot.contract.internal.ServiceId.WORKFLOW,
          true,
          io.capyiot.service.ServiceFailure.Outcome.UNKNOWN);
    // Projections are hints only: legacy/missing versions and gaps all reload main-store authority
    // outside locks.
    var actual =
        port.forIncident(incident).stream()
            .filter(o -> Long.toString(o.workOrderId()).equals(order))
            .findFirst()
            .orElseThrow(
                () ->
                    io.capyiot.service.ServiceFailure.unavailable(
                        "WORKORDER_AUTHORITY_INCOMPLETE",
                        io.capyiot.contract.internal.ServiceId.WORKFLOW,
                        false));
    store.tx.executeWithoutResult(
        status -> {
          store.db.update(
              "INSERT INTO command_lock(scope_id) VALUES(?) ON DUPLICATE KEY UPDATE"
                  + " scope_id=VALUES(scope_id)",
              incident(incident).get("park_id"));
          store.db.queryForObject(
              "SELECT scope_id FROM command_lock WHERE scope_id=? FOR UPDATE",
              String.class,
              incident(incident).get("park_id"));
          lockIncident(incident);
          if (store.db.update(
                  "INSERT IGNORE INTO inbox_event(consumer_group,event_id)"
                      + " VALUES('fault-workorder-v1',?)",
                  eventId)
              == 0) return;
          var versions =
              store.db.queryForList(
                  "SELECT aggregate_version FROM incident_work_order_projection WHERE"
                      + " work_order_id=? FOR UPDATE",
                  Long.class,
                  actual.workOrderId());
          if (versions.isEmpty() || versions.getFirst() < actual.version())
            store.db.update(
                "INSERT INTO"
                    + " incident_work_order_projection(work_order_id,incident_id,status,aggregate_version)"
                    + " VALUES(?,?,?,?) ON DUPLICATE KEY UPDATE"
                    + " status=VALUES(status),aggregate_version=VALUES(aggregate_version),updated_at=CURRENT_TIMESTAMP(3)",
                actual.workOrderId(),
                incident,
                actual.status(),
                actual.version());
          progress.pending(
              incident(incident).get("park_id").toString(),
              Instant.parse(event.path("occurredAt").asText()));
        });
  }

  public void reevaluateClosure(String id) {
    var actual = authority.state(id);
    store.tx.executeWithoutResult(
        status -> {
          var i = lockIncident(id);
          if (!Set.of("OPEN", "PROCESSING", "PENDING_CLOSE").contains(i.get("status"))) return;
          boolean active =
              Boolean.TRUE.equals(
                  store.db.queryForObject(
                      "SELECT COUNT(*)>0 FROM anomaly a JOIN incident_anomaly_link l ON"
                          + " l.anomaly_id=a.anomaly_id WHERE l.incident_id=? AND l.unlinked_at IS"
                          + " NULL AND a.status='ACTIVE'",
                      Boolean.class,
                      id));
          boolean unresolved =
              Boolean.TRUE.equals(
                  store.db.queryForObject(
                      "SELECT COUNT(*)>0 FROM incident_work_order_reservation WHERE incident_id=?"
                          + " AND status IN('RESERVED','RECONCILIATION_REQUIRED')",
                      Boolean.class,
                      id));
          boolean completed = actual.allTerminal();
          String next =
              !active && !unresolved && completed
                  ? "PENDING_CLOSE"
                  : actual.orders().isEmpty() ? "OPEN" : "PROCESSING";
          if (!i.get("status").equals(next)) {
            store.db.update(
                "UPDATE incident SET status=?,version=version+1,updated_at=CURRENT_TIMESTAMP(3)"
                    + " WHERE incident_id=?",
                next,
                id);
            events.append(
                "IncidentReadinessChanged",
                id,
                i.get("park_id").toString(),
                null,
                Map.of(
                    "status",
                    next,
                    "reason",
                    next.equals("PENDING_CLOSE") ? "异常处置与工单条件齐备，仍需主管最终核查" : "关闭准备条件已失效"));
          }
        });
  }

  private Map<String, Object> lockIncident(String id) {
    var rows = store.db.queryForList("SELECT * FROM incident WHERE incident_id=? FOR UPDATE", id);
    if (rows.isEmpty()) throw ApiProblem.missing();
    return rows.getFirst();
  }

  private record SourceIssue(
      String kind, String id, String park, Map<String, Object> row, Set<String> deviceIds) {}

  private SourceIssue sourceIssue(AuthorizationContext actor, String key, String permission) {
    var parts = key.split(":", 2);
    if (parts.length != 2 || !Set.of("anomaly", "incident").contains(parts[0]))
      throw ApiProblem.invalid("异常来源无效");
    var row = parts[0].equals("anomaly") ? anomaly(parts[1]) : incident(parts[1]);
    var ids =
        parts[0].equals("anomaly")
            ? Set.of(row.get("device_id").toString())
            : incidentDevices(parts[1]);
    devices.requireVisibleDevices(actor, permission, ids);
    return new SourceIssue(parts[0], parts[1], row.get("park_id").toString(), row, ids);
  }

  private String confirmedSource(
      SourceIssue source, long expected, String reason, AuthorizationContext actor) {
    if (source.kind().equals("anomaly")) {
      var current = anomaly(source.id());
      if (((Number) current.get("decision_version")).longValue() != expected)
        throw ApiProblem.conflict("异常状态已变更，请刷新后重新核查");
      if (!Set.of("ACTIVE", "RECOVERED").contains(current.get("status")))
        throw ApiProblem.conflict("设备异常状态已变更，请重新确认");
      if (Boolean.TRUE.equals(
          store.db.queryForObject(
              "SELECT COUNT(*)>0 FROM incident_anomaly_link WHERE anomaly_id=? AND unlinked_at IS"
                  + " NULL",
              Boolean.class,
              source.id()))) throw ApiProblem.conflict("该异常已有处理记录，请打开原记录");
      String id =
          createIncident(
              source.park(),
              IssueQueries.phenomenon(current.get("anomaly_type").toString()),
              current.get("severity").equals("FAULT") ? "P1" : "P2",
              reason,
              List.of(current),
              null,
              actor.userId(),
              null,
              actor);
      store.db.update(
          "UPDATE incident SET"
              + " status='OPEN',confirmed_by=?,confirmed_at=CURRENT_TIMESTAMP(3),version=version+1"
              + " WHERE incident_id=?",
          actor.userId(),
          id);
      return id;
    }
    var current = lockIncident(source.id());
    Views.version(current, expected);
    nonterminal(current);
    var currentGate =
        store.db.queryForMap(
            "SELECT gate_status FROM incident_work_order_gate WHERE incident_id=? FOR UPDATE",
            source.id());
    if (!"OPEN".equals(currentGate.get("gate_status")))
      throw ApiProblem.conflict("处理结果正在确认，请刷新后重新操作");
    if ("PENDING_REVIEW".equals(current.get("status"))) {
      store.db.update(
          "UPDATE incident SET"
              + " status='OPEN',confirmed_by=?,confirmed_at=CURRENT_TIMESTAMP(3),version=version+1,updated_at=CURRENT_TIMESTAMP(3)"
              + " WHERE incident_id=?",
          actor.userId(),
          source.id());
      events.append(
          "IncidentReviewed",
          source.id(),
          source.park(),
          actor,
          Map.of("status", "OPEN", "reason", reason));
    }
    return source.id();
  }

  io.capyiot.contract.internal.FaultApi.IncidentRef prepareIssue(
      AuthorizationContext actor, io.capyiot.contract.internal.FaultApi.PrepareIssue c) {
    if (actor.sessionId().startsWith("delegation:")) throw ApiProblem.forbidden();
    actor.require("incident.review");
    var source = sourceIssue(actor, c.issueKey(), "workorder.create");
    devices.requireVisibleDevices(actor, "incident.review", source.deviceIds());
    if (!source.deviceIds().containsAll(c.deviceIds())) throw ApiProblem.invalid("维修设备必须来自本次异常");
    var prior =
        commands.replay(
            source.park(),
            "issue-prepare:" + c.operationId(),
            actor.userId(),
            "IssueWorkOrderPrepared",
            c);
    if (prior.isPresent()) {
      var r = prior.get();
      return new io.capyiot.contract.internal.FaultApi.IncidentRef(
          r.path("incidentId").asText(),
          r.path("parkId").asText(),
          r.path("status").asText(),
          r.path("priority").asText(),
          r.path("version").asLong());
    }
    var operation = authority.operation(c.operationId());
    if (operation.binding() == null
        || !operation.binding().actorUserId().equals(actor.userId())
        || operation.binding().operation()
            != io.capyiot.contract.internal.WorkOrderApi.Operation.CREATE
        || !Set.of(
                io.capyiot.contract.internal.WorkOrderApi.OperationState.PREPARED,
                io.capyiot.contract.internal.WorkOrderApi.OperationState.RESERVED,
                io.capyiot.contract.internal.WorkOrderApi.OperationState.RECONCILIATION_REQUIRED)
            .contains(operation.state())) throw ApiProblem.conflict("原工单操作不可继续");
    var result =
        write(
            actor,
            "issue-prepare:" + c.operationId(),
            source.park(),
            "IssueWorkOrderPrepared",
            c,
            () -> {
              String id = confirmedSource(source, c.expectedVersion(), c.reason(), actor);
              store.db.update(
                  "INSERT INTO"
                      + " issue_work_order_preparation(operation_id,incident_id,issue_key,source_version,actor_user_id)"
                      + " VALUES(?,?,?,?,?)",
                  c.operationId(),
                  id,
                  c.issueKey(),
                  c.expectedVersion(),
                  actor.userId());
              store.db.update(
                  "UPDATE incident_work_order_gate SET version=version+1 WHERE incident_id=?", id);
              var row = incident(id);
              return Map.of(
                  "incidentId",
                  id,
                  "parkId",
                  source.park(),
                  "status",
                  row.get("status"),
                  "priority",
                  row.get("priority"),
                  "version",
                  Views.version(row));
            });
    return new io.capyiot.contract.internal.FaultApi.IncidentRef(
        result.path("incidentId").asText(),
        result.path("parkId").asText(),
        result.path("status").asText(),
        result.path("priority").asText(),
        result.path("version").asLong());
  }

  public JsonNode noDispatch(
      AuthorizationContext actor, String key, String issue, Reason c, boolean acknowledgeActive) {
    var source = sourceIssue(actor, issue, "incident.review");
    var body = Map.of("issueKey", issue, "body", c, "acknowledgeActive", acknowledgeActive);
    var replay = commands.replay(source.park(), key, actor.userId(), "IssueNoDispatch", body);
    if (replay.isPresent()) return replay.get();
    long gateVersion = -1;
    if (source.kind().equals("incident")) {
      gateVersion =
          store.db.queryForObject(
              "SELECT version FROM incident_work_order_gate WHERE incident_id=?",
              Long.class,
              source.id());
      var state = authority.state(source.id());
      if (!state.complete() || !state.orders().isEmpty() || !state.pendingOperationIds().isEmpty())
        throw ApiProblem.conflict("已有维修工单或待核查操作，请先在维修工单中处理");
      for (var operation :
          store.db.queryForList(
              "SELECT operation_id FROM issue_work_order_preparation WHERE incident_id=?",
              String.class,
              source.id()))
        if (authority.operation(operation).state()
            != io.capyiot.contract.internal.WorkOrderApi.OperationState.ABORTED)
          throw ApiProblem.conflict("派修操作尚未结束，请查询原操作结果");
    }
    final long checkedGate = gateVersion;
    return write(
        actor,
        key,
        source.park(),
        "IssueNoDispatch",
        body,
        () -> {
          if (source.kind().equals("incident")) {
            var gate =
                store.db.queryForMap(
                    "SELECT * FROM incident_work_order_gate WHERE incident_id=? FOR UPDATE",
                    source.id());
            if (((Number) gate.get("version")).longValue() != checkedGate
                || !"OPEN".equals(gate.get("gate_status")))
              throw ApiProblem.conflict("派修进度已变更，请刷新后重新决定");
            if (Boolean.TRUE.equals(
                store.db.queryForObject(
                    "SELECT COUNT(*)>0 FROM incident_work_order_reservation WHERE incident_id=? AND"
                        + " status<>'RELEASED'",
                    Boolean.class,
                    source.id()))) throw ApiProblem.conflict("已有维修预约，不能无需派修结束");
          }
          String id = confirmedSource(source, c.expectedVersion(), c.reason(), actor);
          boolean active =
              Boolean.TRUE.equals(
                  store.db.queryForObject(
                      "SELECT COUNT(*)>0 FROM anomaly a JOIN incident_anomaly_link l ON"
                          + " l.anomaly_id=a.anomaly_id WHERE l.incident_id=? AND l.unlinked_at IS"
                          + " NULL AND a.status='ACTIVE'",
                      Boolean.class,
                      id));
          if (active && !acknowledgeActive) throw ApiProblem.invalid("设备异常仍在持续，请明确确认本次无需派修");
          store.db.update(
              "UPDATE incident SET"
                  + " status='NO_DISPATCH',no_dispatch_reason=?,no_dispatch_by=?,no_dispatch_at=CURRENT_TIMESTAMP(3),closed_at=CURRENT_TIMESTAMP(3),closed_by=?,resolved_disposition='NO_DISPATCH',version=version+1,updated_at=CURRENT_TIMESTAMP(3)"
                  + " WHERE incident_id=?",
              c.reason(),
              actor.userId(),
              actor.userId(),
              id);
          store.db.update(
              "UPDATE incident_work_order_gate SET"
                  + " gate_status='CLOSED',terminal_reason=?,version=version+1 WHERE incident_id=?",
              c.reason(),
              id);
          events.append(
              "IssueNoDispatch",
              id,
              source.park(),
              actor,
              Map.of("reason", c.reason(), "activeAnomalyAcknowledged", active));
          return Map.of(
              "issueKey",
              "incident:" + id,
              "incidentId",
              id,
              "status",
              "NO_DISPATCH",
              "version",
              Views.version(incident(id)));
        });
  }

  public JsonNode reopenIssue(AuthorizationContext actor, String key, String issue, Reason c) {
    var source = sourceIssue(actor, issue, "incident.review");
    if (!source.kind().equals("incident")) throw ApiProblem.invalid("仅无需派修记录可重新处理");
    return write(
        actor,
        key,
        source.park(),
        "IssueReopened",
        Map.of("issueKey", issue, "body", c),
        () -> {
          var current = lockIncident(source.id());
          Views.version(current, c.expectedVersion());
          if (!"NO_DISPATCH".equals(current.get("status")))
            throw ApiProblem.conflict("记录已变更或不允许重新处理");
          store.db.update(
              "UPDATE incident SET"
                  + " status='OPEN',closed_at=NULL,closed_by=NULL,resolved_disposition=NULL,version=version+1,updated_at=CURRENT_TIMESTAMP(3)"
                  + " WHERE incident_id=?",
              source.id());
          store.db.update(
              "UPDATE incident_work_order_gate SET"
                  + " gate_status='OPEN',terminal_reason=NULL,version=version+1 WHERE"
                  + " incident_id=?",
              source.id());
          events.append(
              "IssueReopened", source.id(), source.park(), actor, Map.of("reason", c.reason()));
          return Map.of("issueKey", issue, "status", "OPEN", "version", c.expectedVersion() + 1);
        });
  }

  private static void nonterminal(Map<String, Object> i) {
    if (Set.of("CLOSED", "REJECTED", "NO_DISPATCH").contains(i.get("status")))
      throw ApiProblem.conflict("故障已终结");
  }

  private JsonNode write(
      AuthorizationContext actor,
      String key,
      String park,
      String type,
      Object command,
      Supplier<?> mutation) {
    store.db.update(
        "INSERT INTO command_lock(scope_id) VALUES(?) ON DUPLICATE KEY UPDATE"
            + " scope_id=VALUES(scope_id)",
        park);
    return commands.execute(
        park,
        key,
        actor.userId(),
        type,
        command,
        () -> {
          var value = mutation.get();
          progress.pending(park, Instant.now());
          return value;
        });
  }

  private String createIncident(
      String park,
      String title,
      String priority,
      String reason,
      List<Map<String, Object>> anomalies,
      String root,
      String actor,
      String correlation,
      AuthorizationContext actorContext) {
    String id = UUID.randomUUID().toString();
    var deviceIds =
        anomalies.stream().map(a -> a.get("device_id").toString()).distinct().sorted().toList();
    store.db.update(
        "INSERT INTO"
            + " incident(incident_id,incident_no,park_id,title,status,priority,priority_reason,root_cause_status,candidate_root_device_id,impact_snapshot_json,primary_correlation_key,opened_at,created_by)"
            + " VALUES(?,?,?,?,'PENDING_REVIEW',?,?,?,?,?,?,CURRENT_TIMESTAMP(3),?)",
        id,
        "INC-" + id.substring(0, 12).toUpperCase(Locale.ROOT),
        park,
        title,
        priority,
        reason,
        root == null ? "UNKNOWN" : "UNCONFIRMED",
        root,
        serialize(Map.of("actualDeviceIds", deviceIds, "possibleImpactDeviceIds", List.of())),
        correlation,
        actor);
    store.db.update("INSERT INTO incident_work_order_gate(incident_id) VALUES(?)", id);
    CorrelationWriter.link(store.db, id,
        anomalies.stream().map(a -> a.get("anomaly_id").toString()).toList(), actor, root != null);
    events.append(
        "IncidentCreated",
        id,
        park,
        actorContext,
        Map.of(
            "incidentId",
            id,
            "rootCauseStatus",
            root == null ? "UNKNOWN" : "UNCONFIRMED",
            "reason",
            reason));
    return id;
  }

  public void observation(JsonNode event) {
    String eventId = event.path("eventId").asText(),
        type = event.path("eventType").asText(),
        deviceId = event.path("aggregateId").asText(),
        park = event.path("parkId").asText();
    JsonNode body = event.path("body");
    if (!Set.of("DeviceConnectionLost", "DeviceConnectionRestored", "DeviceObservationAccepted")
        .contains(type)) return;
    String deviceType = observationIdentities.type(deviceId, park);
    if (type.equals("DeviceObservationAccepted")) {
      if (!Set.of("STATUS_OBSERVATION", "DEVICE_FAULT", "DEVICE_RECOVERED", "CAMERA_REPORT")
          .contains(body.path("eventType").asText())) throw ApiProblem.invalid("观察事件类型无效");
      io.capyiot.contract.VideoDeviceMessage.validatePayload(
          body.path("payload"),
          deviceType,
          body.path("eventType").asText(),
          body.path("streamKey").asText());
    }
    store.tx.execute(
        status -> {
          // Commands, correlation and closure hold an exclusive lock on the same park row.
          // READ_COMMITTED lets observations share it while still fencing those writers.
          if (store.db.queryForList("SELECT scope_id FROM command_lock WHERE scope_id=? FOR SHARE",
                  String.class, park).isEmpty()) {
            store.db.update(
                "INSERT INTO command_lock(scope_id) VALUES(?) ON DUPLICATE KEY UPDATE"
                    + " scope_id=VALUES(scope_id)", park);
          }
          try {
            // V2 defines only PRIMARY KEY (consumer_group,event_id). A duplicate waits
            // for the winner to commit; a rolled-back winner leaves this insert eligible.
            store.db.update(
                "INSERT INTO inbox_event(consumer_group,event_id) VALUES('fault-observation-v1',?)",
                eventId);
          } catch (org.springframework.dao.DuplicateKeyException duplicateReceipt) {
            return false;
          }
          // The version upsert locks this device until commit, before any state/cursor read.
          progress.healthChanged(deviceId);
          String stream, anomalyType = null, resource = "device";
          boolean recovering = false;
          long epoch, sequence;
          Instant received =
              body.has("receivedAt")
                  ? Instant.parse(body.path("receivedAt").asText())
                  : Instant.parse(event.path("occurredAt").asText());
          Instant occurred =
              body.has("occurredAt") ? Instant.parse(body.path("occurredAt").asText()) : received;
          Instant ingested = body.hasNonNull("ingestedAt")
              ? Instant.parse(body.path("ingestedAt").asText()) : received;
          boolean connectivityFact =
              Set.of("DeviceConnectionLost", "DeviceConnectionRestored").contains(type);
          if (connectivityFact) {
            stream = "CONNECTIVITY";
            epoch = 0;
            sequence = body.path("stateVersion").asLong();
            anomalyType = "DEVICE_CONNECTION_LOST";
            recovering = type.equals("DeviceConnectionRestored");
          } else if (type.equals("DeviceObservationAccepted")) {
            stream = body.path("streamKey").asText();
            epoch = body.path("sessionEpoch").asLong();
            sequence = body.path("sequence").asLong();
            var payload = body.path("payload");
            resource = payload.path("resourceKey").asText();
            String eventType = body.path("eventType").asText();
            if (eventType.equals("CAMERA_REPORT")) {
              if (payload.path("deviceAccess").asText().equals("AVAILABLE")
                  && Set.of("AVAILABLE", "UNAVAILABLE").contains(payload.path("streamStatus").asText())) {
                anomalyType = "CAMERA_STREAM_UNAVAILABLE";
                recovering = payload.path("streamStatus").asText().equals("AVAILABLE");
              }
            } else if (Set.of("DEVICE_FAULT", "DEVICE_RECOVERED").contains(eventType)) {
              anomalyType = payload.path("faultCode").asText();
              recovering = eventType.equals("DEVICE_RECOVERED");
            } else if (eventType.equals("STATUS_OBSERVATION")
                && payload.path("quality").asText().equals("GOOD")) {
              String value = payload.path("value").asText();
              switch (payload.path("observationType").asText()) {
                case "VIDEO_SIGNAL" -> {
                  if (Set.of("LOST", "PRESENT").contains(value)) {
                    anomalyType = "CAMERA_NO_VIDEO";
                    recovering = value.equals("PRESENT");
                  }
                }
                case "RECORDING_STATUS" -> {
                  if (Set.of("NOT_RECORDING", "RECORDING").contains(value)) {
                    anomalyType = "NVR_RECORDING_STOPPED";
                    recovering = value.equals("RECORDING");
                  }
                }
                case "LINK_STATUS" -> {
                  if (Set.of("DOWN", "UP").contains(value)) {
                    anomalyType = "SWITCH_PORT_LINK_DOWN";
                    recovering = value.equals("UP");
                  }
                }
                case "POE_STATUS" -> {
                  if (Set.of("UNPOWERED", "FAULT", "POWERED").contains(value)) {
                    anomalyType = "SWITCH_POE_FAULT";
                    recovering = value.equals("POWERED");
                  }
                }
                default -> {}
              }
            }
          } else return false;
          progress.applied(deviceId, stream, eventId, epoch, sequence);
          var cursors =
              store.db.queryForList(
                  "SELECT * FROM fault_observation_cursor WHERE device_id=? AND stream_key=?",
                  deviceId,
                  stream);
          if (!cursors.isEmpty()) {
            var prior = cursors.getFirst();
            long oldEpoch = ((Number) prior.get("session_epoch")).longValue(),
                oldSeq = ((Number) prior.get("sequence_no")).longValue();
            if (epoch < oldEpoch || epoch == oldEpoch && sequence <= oldSeq) return false;
          }
          var failures = StreamFailureWindow.EMPTY;
          if (type.equals("DeviceObservationAccepted")
              && io.capyiot.contract.CameraReport.TYPE.equals(body.path("eventType").asText())) {
            var payload = body.path("payload");
            failures = StreamFailureWindow.restore(cursors.isEmpty() ? null : cursors.getFirst(), epoch)
                .observe(payload.path("deviceAccess").asText(), payload.path("streamStatus").asText(), occurred);
            if (failures.confirmedFrom() != null) anomalyType = "CAMERA_STREAM_UNAVAILABLE";
          }
          boolean cameraSample = io.capyiot.contract.CameraReport.TYPE.equals(body.path("eventType").asText())
              && io.capyiot.contract.CameraReport.STREAM.equals(stream);
          store.db.update("""
              INSERT INTO fault_observation_cursor
                (device_id, stream_key, session_epoch, sequence_no, received_at,
                 media_older_failure_at, media_last_failure_at,camera_sample_at,camera_access,camera_stream)
              VALUES (?,?,?,?,?,?,?,?,?,?)
              ON DUPLICATE KEY UPDATE
                session_epoch=VALUES(session_epoch), sequence_no=VALUES(sequence_no),
                received_at=VALUES(received_at), media_older_failure_at=VALUES(media_older_failure_at),
                media_last_failure_at=VALUES(media_last_failure_at),camera_sample_at=VALUES(camera_sample_at),
                camera_access=VALUES(camera_access),camera_stream=VALUES(camera_stream)
              """, deviceId, stream, epoch, sequence, DbTime.sql(received),
              DbTime.sql(failures.older()), DbTime.sql(failures.latest()), cameraSample ? DbTime.sql(occurred) : null,
              cameraSample ? body.at("/payload/deviceAccess").asText() : null,
              cameraSample ? body.at("/payload/streamStatus").asText() : null);
          if (type.equals("DeviceObservationAccepted")
              && (body.path("eventType").asText().equals("CAMERA_REPORT") && io.capyiot.contract.CameraReport.good(body.path("payload"))
                  || body.path("eventType").asText().equals("DEVICE_RECOVERED")
                  || body.path("eventType").asText().equals("STATUS_OBSERVATION")
                      && body.path("payload").path("quality").asText().equals("GOOD")
                      && !body.path("payload").path("value").asText().equals("UNKNOWN")))
            store.db.update(
                "INSERT INTO fault_device_observation(device_id,last_good_observed_at) VALUES(?,?)"
                    + " ON DUPLICATE KEY UPDATE"
                    + " last_good_observed_at=GREATEST(last_good_observed_at,VALUES(last_good_observed_at))",
                deviceId,
                DbTime.sql(received));
          if (anomalyType == null) return false;
          String dedupe = sha("DEVICE|" + deviceId + "|" + anomalyType + "|" + resource);
          var active =
              store.db.queryForList(
                  "SELECT * FROM anomaly WHERE park_id=? AND active_dedupe_key=? FOR UPDATE",
                  park,
                  dedupe);
          if (recovering && active.isEmpty()) return false;
          String anomalyId;
          if (active.isEmpty()) {
            anomalyId = UUID.randomUUID().toString();
            var previous =
                store.db.queryForList(
                    "SELECT anomaly_id FROM anomaly WHERE park_id=? AND device_id=? AND"
                        + " anomaly_type=? AND resource_key=? ORDER BY last_observed_at DESC LIMIT"
                        + " 1",
                    String.class,
                    park,
                    deviceId,
                    anomalyType,
                    resource);
            store.db.update(
                "INSERT INTO"
                    + " anomaly(anomaly_id,park_id,subject_kind,subject_id,device_id,anomaly_type,resource_key,active_dedupe_key,status,severity,first_observed_at,last_observed_at,previous_anomaly_id)"
                    + " VALUES(?,?,'DEVICE',?,?,?,?,?,'ACTIVE','FAULT',?,?,?)",
                anomalyId,
                park,
                deviceId,
                deviceId,
                anomalyType,
                resource,
                dedupe,
                DbTime.sql(occurred),
                DbTime.sql(received),
                previous.isEmpty() ? null : previous.getFirst());
          } else {
            var old = active.getFirst();
            anomalyId = old.get("anomaly_id").toString();
            // Connectivity is a single authoritative state-version stream. Receipt timestamps
            // can go backwards when a pre-timeout heartbeat was processed after the sweep.
            // Cross-stream resource recoveries retain both time/evidence guards below.
            if (recovering
                && !connectivityFact
                && received.isBefore(DbTime.instant(old.get("last_observed_at")))) return false;
            if (recovering && !connectivityFact) {
              var evidenceTimes =
                  store.db.queryForList(
                      "SELECT occurred_at FROM anomaly_evidence WHERE anomaly_id=? ORDER BY"
                          + " received_at DESC,evidence_id DESC LIMIT 1",
                      Object.class,
                      anomalyId);
              if (!evidenceTimes.isEmpty()
                  && occurred.isBefore(DbTime.instant(evidenceTimes.getFirst()))) return false;
            }
            store.db.update(
                "UPDATE anomaly SET"
                    + " decision_version=decision_version+IF(status<>?,1,0),status=?,active_dedupe_key=?,last_observed_at=GREATEST(last_observed_at,?),recovered_at=?,observation_count=observation_count+1,version=version+1,updated_at=CURRENT_TIMESTAMP(3)"
                    + " WHERE anomaly_id=?",
                recovering ? "RECOVERED" : "ACTIVE",
                recovering ? "RECOVERED" : "ACTIVE",
                recovering ? null : dedupe,
                DbTime.sql(received),
                recovering
                    ? DbTime.sql(
                        connectivityFact
                                && received.isBefore(DbTime.instant(old.get("last_observed_at")))
                            ? DbTime.instant(old.get("last_observed_at"))
                            : received)
                    : null,
                anomalyId);
          }
          var summary = new LinkedHashMap<String, Object>();
          summary.put("deviceId", deviceId);
          summary.put("anomalyType", anomalyType);
          summary.put("resourceKey", resource);
          summary.put("streamKey", stream);
          summary.put("sequence", sequence);
          if (failures.confirmedFrom() != null) {
            summary.put("streamStatus", body.path("payload").path("streamStatus").asText());
            summary.put("failedProbeTimes", List.of(failures.confirmedFrom().toString(),
                failures.older().toString(), failures.latest().toString()));
          }
          String evidence = UUID.randomUUID().toString();
          store.db.update(
              "INSERT INTO"
                  + " anomaly_evidence(evidence_id,anomaly_id,source_context,source_type,source_id,event_id,evidence_type,occurred_at,received_at,ingested_at,summary_json)"
                  + " VALUES(?,?,'DEVICE',?,?,?,?,?,?,?,?)",
              evidence,
              anomalyId,
              type,
              eventId,
              body.path("eventId").isTextual() ? body.path("eventId").asText() : null,
              recovering ? "RECOVERY" : "OBSERVATION",
              DbTime.sql(occurred),
              DbTime.sql(received),
              DbTime.sql(ingested),
              serialize(summary));
          store.db.update(
              "UPDATE anomaly SET last_evidence_ref=? WHERE anomaly_id=?", evidence, anomalyId);
          progress.pending(park, received);
          events.append(
              recovering ? "AnomalyRecovered" : "AnomalyObserved",
              anomalyId,
              park,
              null,
              Map.of("deviceId", deviceId, "anomalyId", anomalyId));
          return true;
        });
  }

  public void processReviews() {
    for (var task :
        store.db.queryForList(
            "SELECT * FROM fault_pending_review WHERE next_attempt_at<=CURRENT_TIMESTAMP(3) ORDER"
                + " BY next_attempt_at,park_id LIMIT 10")) {
      String park = task.get("park_id").toString();
      try {
        correlate(park);
        var ids =
            store.db.queryForList(
                "SELECT incident_id FROM incident WHERE park_id=? AND incident_id>? AND status"
                    + " IN('OPEN','PROCESSING','PENDING_CLOSE') ORDER BY incident_id LIMIT 101",
                String.class,
                park,
                Objects.toString(task.get("after_incident_id"), ""));
        for (String id : ids.stream().limit(100).toList()) {
          gate.reconcile(id);
          reevaluateClosure(id);
          store.db.update(
              "UPDATE fault_pending_review SET"
                  + " after_incident_id=GREATEST(COALESCE(after_incident_id,''),?),last_error=NULL"
                  + " WHERE park_id=? AND generation=?",
              id,
              park,
              task.get("generation"));
        }
        if (ids.size() <= 100)
          store.db.update(
              "DELETE FROM fault_pending_review WHERE park_id=? AND generation=?",
              park,
              task.get("generation"));
      } catch (RuntimeException error) {
        store.db.update(
            "UPDATE fault_pending_review SET"
                + " attempts=attempts+1,last_error=?,next_attempt_at=TIMESTAMPADD(SECOND,LEAST(300,5*POW(2,LEAST(attempts,6))),CURRENT_TIMESTAMP(3))"
                + " WHERE park_id=? AND generation=?",
            error instanceof io.capyiot.service.ServiceFailure failure
                ? failure.code()
                : "REVIEW_REQUIRED",
            park,
            task.get("generation"));
      }
    }
  }

  public void correlate(String park) {
    if (mode == CorrelationCoordinator.Mode.ACTIVE) {
      correlation.apply(park);
      return;
    }
    if (mode == CorrelationCoordinator.Mode.SHADOW) correlation.shadow(park);
    correlateLegacy(park);
  }

  private void correlateLegacy(String park) {
    // Read topology before the short Fault transaction. The candidate records its evidence
    // snapshot.
    Instant at = Instant.now();
    Object observed =
        store.db.queryForObject(
            "SELECT MAX(first_observed_at) FROM anomaly WHERE park_id=? AND status='ACTIVE' AND"
                + " anomaly_type"
                + " IN('DEVICE_CONNECTION_LOST','SWITCH_DEVICE_ERROR','SWITCH_OVERHEAT')",
            Object.class,
            park);
    if (observed == null) return;
    Instant asOf = DbTime.instant(observed);
    var network = devices.networkRelations(park, asOf);
    Map<String, String> parent = new HashMap<>();
    for (var edge : network)
      parent.put(
          edge.get("downstreamDeviceId").toString(), edge.get("upstreamSwitchId").toString());
    store.db.update(
        "INSERT INTO command_lock(scope_id) VALUES(?) ON DUPLICATE KEY UPDATE"
            + " scope_id=VALUES(scope_id)",
        park);
    store.tx.executeWithoutResult(
        status -> {
          store.db.queryForObject(
              "SELECT scope_id FROM command_lock WHERE scope_id=? FOR UPDATE", String.class, park);
          var anomalies =
              store.db.queryForList(
                  "SELECT a.* FROM anomaly a WHERE a.park_id=? AND a.status='ACTIVE' AND"
                      + " a.anomaly_type"
                      + " IN('DEVICE_CONNECTION_LOST','SWITCH_DEVICE_ERROR','SWITCH_OVERHEAT') AND"
                      + " a.last_observed_at>=? AND a.first_observed_at<=? AND NOT EXISTS(SELECT 1"
                      + " FROM incident_anomaly_link l WHERE l.anomaly_id=a.anomaly_id AND"
                      + " l.unlinked_at IS NULL) AND NOT " + CorrelationCoordinator.ROOT_REJECTED,
                  park,
                  DbTime.sql(asOf.minusSeconds(correlationSeconds)),
                  DbTime.sql(asOf));
          for (var root : anomalies) {
            String rootId = root.get("device_id").toString();
            if (!network.stream().anyMatch(edge -> rootId.equals(edge.get("upstreamSwitchId"))))
              continue;
            var group = new ArrayList<Map<String, Object>>();
            group.add(root);
            for (var candidate : anomalies) {
              String candidateId = candidate.get("device_id").toString();
              if (candidate.get("anomaly_type").equals("DEVICE_CONNECTION_LOST")
                  && !candidateId.equals(rootId)
                  && rootId.equals(parent.get(candidateId))) group.add(candidate);
            }
            if (group.size() < 3) continue;
            String correlation = "NETWORK/" + root.get("anomaly_id");
            if (Boolean.TRUE.equals(
                store.db.queryForObject(
                    "SELECT COUNT(*)>0 FROM incident WHERE park_id=? AND primary_correlation_key=?",
                    Boolean.class,
                    park,
                    correlation))) continue;
            if (group.stream()
                .anyMatch(
                    a ->
                        Boolean.TRUE.equals(
                            store.db.queryForObject(
                                "SELECT COUNT(*)>0 FROM incident_anomaly_link WHERE anomaly_id=?"
                                    + " AND unlinked_at IS NULL",
                                Boolean.class,
                                a.get("anomaly_id"))))) continue;
            String id =
                createIncident(
                    park,
                    "交换机及下联设备通信异常（待研判）",
                    "P2",
                    "共同上游、交换机自身异常与下联设备失联的相近时间证据；并非已确认根因",
                    group,
                    rootId,
                    "fault-correlation",
                    correlation,
                    null);
            store.db.update(
                "INSERT INTO"
                    + " correlation_candidate(candidate_id,incident_id,candidate_root_device_id,related_anomaly_ids_json,confidence,evidence_path_json,generated_at,expires_at)"
                    + " VALUES(?,?,?,?,0.9500,?,?,?)",
                UUID.randomUUID().toString(),
                id,
                rootId,
                serialize(group.stream().map(a -> a.get("anomaly_id")).toList()),
                serialize(
                    network.stream()
                        .filter(
                            edge ->
                                group.stream()
                                        .anyMatch(
                                            a ->
                                                a.get("device_id")
                                                    .equals(edge.get("downstreamDeviceId")))
                                    && group.stream()
                                        .anyMatch(
                                            a ->
                                                a.get("device_id")
                                                    .equals(edge.get("upstreamSwitchId"))))
                        .toList()),
                DbTime.sql(at),
                DbTime.sql(at.plusSeconds(300)));
          }
        });
  }

  private static String sha(String value) {
    try {
      return HexFormat.of()
          .formatHex(
              java.security.MessageDigest.getInstance("SHA-256")
                  .digest(value.getBytes(java.nio.charset.StandardCharsets.UTF_8)));
    } catch (Exception e) {
      throw new IllegalStateException(e);
    }
  }

  private JsonNode parse(String value) {
    try {
      return json.readTree(value);
    } catch (Exception e) {
      throw new IllegalStateException(e);
    }
  }

  private String serialize(Object value) {
    try {
      return json.writeValueAsString(value);
    } catch (Exception e) {
      throw new IllegalStateException(e);
    }
  }
}
