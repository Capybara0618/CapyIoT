package io.capyiot.alarm.fault;

import io.capyiot.contract.internal.*;
import java.time.Instant;
import java.util.*;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Service;

/** A paged read model over the two existing sources, never a second business aggregate. */
@Service
@ConditionalOnProperty(
    name = "capyiot.faults.clients.enabled",
    havingValue = "true",
    matchIfMissing = true)
final class IssueQueries {
  private final FaultStore store;
  private final FaultService faults;
  private final FaultDevices devices;
  private final RemoteFaultOrders orders;

  IssueQueries(
      FaultStore store, FaultService faults, FaultDevices devices, RemoteFaultOrders orders) {
    this.store = store;
    this.faults = faults;
    this.devices = devices;
    this.orders = orders;
  }

  Map<String, Object> page(
      AuthorizationContext actor,
      String stage,
      String area,
      String device,
      String priority,
      Instant from,
      Instant to,
      int page,
      int size,
      String park) {
    if (!actor.permissions().contains("anomaly.read")
        && !actor.permissions().contains("incident.read")) throw ApiProblem.forbidden();
    if (park != null
        && actor.grants().stream()
            .noneMatch(
                g ->
                    park.equals(g.parkId())
                        && (g.permits("anomaly.read") || g.permits("incident.read"))))
      throw ApiProblem.forbidden();
    if (stage != null
        && !Set.of("ACTIVE", "TODO", "IN_PROGRESS", "WAITING_CONFIRM", "ENDED").contains(stage))
      throw ApiProblem.invalid("处理阶段无效");
    if (priority != null && !Set.of("P1", "P2", "P3", "P4").contains(priority))
      throw ApiProblem.invalid("优先级无效");
    var anomalyVisible = visible(actor, "anomaly.read", park);
    var incidentVisible = visible(actor, "incident.read", park);
    var q =
        new ReadPage()
            .eq("u.park_id", "park", park)
            .eq("u.priority", "priority", priority)
            .range("u.opened_at", from, to);
    q.params
        .addValue("av", anomalyVisible.isEmpty() ? List.of("__none__") : anomalyVisible)
        .addValue("iv", incidentVisible.isEmpty() ? List.of("__none__") : incidentVisible);
    String links =
        " FROM incident_anomaly_link l JOIN anomaly a ON a.anomaly_id=l.anomaly_id WHERE"
            + " l.incident_id=i.incident_id";
    String source =
        "(SELECT CONCAT('anomaly:',a.anomaly_id) issue_key,'anomaly' source_type,a.anomaly_id"
            + " source_id,a.park_id,a.anomaly_type title,CASE WHEN a.severity='FAULT' THEN 'P1'"
            + " WHEN a.severity='WARNING' THEN 'P2' ELSE 'P3' END priority,a.status"
            + " native_status,CASE WHEN a.status='ACTIVE' THEN 'TODO' ELSE 'ENDED' END"
            + " stage,a.first_observed_at opened_at,a.decision_version version,a.updated_at"
            + " handled_at FROM anomaly a WHERE a.device_id IN (:av) AND (a.status IN"
            + " ('ACTIVE','DISMISSED')) AND NOT EXISTS(SELECT 1 FROM incident_anomaly_link l WHERE"
            + " l.anomaly_id=a.anomaly_id AND l.unlinked_at IS NULL) UNION ALL SELECT"
            + " CONCAT('incident:',i.incident_id),'incident',i.incident_id,i.park_id,i.title,i.priority,i.status,CASE"
            + " WHEN i.status IN ('CLOSED','REJECTED','NO_DISPATCH') THEN 'ENDED' WHEN"
            + " i.status='PENDING_CLOSE' THEN 'WAITING_CONFIRM' WHEN i.status='PROCESSING' THEN"
            + " 'IN_PROGRESS' ELSE 'TODO'"
            + " END,i.opened_at,i.version,COALESCE(i.closed_at,i.confirmed_at,i.updated_at) FROM"
            + " incident i WHERE EXISTS(SELECT 1"
            + links
            + ") AND NOT EXISTS(SELECT 1"
            + links
            + " AND (a.device_id IS NULL OR a.device_id NOT IN (:iv)))) u";
    if (stage != null) {
      if (stage.equals("ACTIVE")) q.where.append(" AND u.stage<>'ENDED'");
      else q.eq("u.stage", "stage", stage);
    }
    if (device != null) {
      q.where.append(
          " AND EXISTS(SELECT 1 FROM anomaly f WHERE f.device_id=:device AND"
              + " ((u.source_type='anomaly' AND f.anomaly_id=u.source_id) OR"
              + " (u.source_type='incident' AND EXISTS(SELECT 1 FROM incident_anomaly_link fl WHERE"
              + " fl.incident_id=u.source_id AND fl.anomaly_id=f.anomaly_id))))");
      q.params.addValue("device", device);
    }
    if (area != null) {
      var av = areaIds(actor, "anomaly.read", anomalyVisible, area);
      var iv = areaIds(actor, "incident.read", incidentVisible, area);
      q.params
          .addValue("aa", av.isEmpty() ? List.of("__none__") : av)
          .addValue("ia", iv.isEmpty() ? List.of("__none__") : iv);
      q.where.append(
          " AND EXISTS(SELECT 1 FROM anomaly f WHERE (u.source_type='anomaly' AND"
              + " f.anomaly_id=u.source_id AND f.device_id IN (:aa)) OR (u.source_type='incident'"
              + " AND f.device_id IN (:ia) AND EXISTS(SELECT 1 FROM incident_anomaly_link fl WHERE"
              + " fl.incident_id=u.source_id AND fl.anomaly_id=f.anomaly_id)))");
    }
    final String table = source;
    var result =
        store.read.execute(
            s ->
                q.fetch(
                    store.db,
                    table,
                    "u.*",
                    "ENDED".equals(stage)
                        ? "u.handled_at DESC,u.issue_key"
                        : "u.priority,u.opened_at,u.issue_key",
                    page,
                    size,
                    Views::row));
    @SuppressWarnings("unchecked")
    var rows = (List<Map<String, Object>>) result.get("items");
    enrich(actor, rows);
    return result;
  }

  private Set<String> visible(AuthorizationContext actor, String permission, String park) {
    if (!actor.permissions().contains(permission)) return Set.of();
    if (park != null && actor.require(permission).stream().noneMatch(g -> park.equals(g.parkId())))
      return Set.of();
    return devices.visibleDeviceIds(actor, permission);
  }

  private List<String> areaIds(
      AuthorizationContext actor, String permission, Set<String> ids, String area) {
    return devices.resources(actor, permission, ids).stream()
        .filter(d -> d.ancestorAreaIds().contains(area))
        .map(DeviceApi.Resource::deviceId)
        .toList();
  }

  private List<String> ids(Map<String, Object> row) {
    if (row.get("sourceType").equals("anomaly"))
      return store.db.queryForList(
          "SELECT device_id FROM anomaly WHERE anomaly_id=? AND device_id IS NOT NULL",
          String.class,
          row.get("sourceId"));
    return store.db.queryForList(
        "SELECT DISTINCT a.device_id FROM anomaly a JOIN incident_anomaly_link l ON"
            + " l.anomaly_id=a.anomaly_id WHERE l.incident_id=? AND a.device_id IS NOT NULL ORDER"
            + " BY a.device_id",
        String.class,
        row.get("sourceId"));
  }

  private void enrich(AuthorizationContext actor, List<Map<String, Object>> rows) {
    var all = new LinkedHashSet<String>();
    var perRow = new HashMap<String, List<String>>();
    var refs = new HashMap<String, DeviceApi.Resource>();
    for (var type : List.of("anomaly", "incident")) {
      var group = new LinkedHashSet<String>();
      for (var row : rows)
        if (type.equals(row.get("sourceType"))) {
          var ids = ids(row);
          perRow.put(row.get("issueKey").toString(), ids);
          group.addAll(ids);
        }
      for (var ref :
          devices.resources(
              actor, type.equals("anomaly") ? "anomaly.read" : "incident.read", group))
        refs.put(ref.deviceId(), ref);
      all.addAll(group);
    }
    var runtime = new HashMap<String, DeviceApi.RuntimeState>();
    try {
      var ids = List.copyOf(all);
      for (int i = 0; i < ids.size(); i += 100)
        for (var d : devices.runtime(ids.subList(i, Math.min(i + 100, ids.size()))).devices())
          runtime.put(d.deviceId(), d);
    } catch (io.capyiot.service.ServiceFailure unavailable) {
      runtime.clear();
    }
    Map<String, WorkOrderApi.Summary> summaries = Map.of();
    boolean progressAvailable = true;
    try {
      var incidentIds =
          rows.stream()
              .filter(r -> r.get("sourceType").equals("incident"))
              .map(r -> r.get("sourceId").toString())
              .toList();
      var preparations =
          incidentIds.isEmpty()
              ? List.<WorkOrderApi.Preparation>of()
              : new org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate(store.db)
                      .queryForList(
                          "SELECT operation_id,incident_id FROM issue_work_order_preparation WHERE"
                              + " incident_id IN (:ids) ORDER BY operation_id LIMIT 1001",
                          Map.of("ids", incidentIds))
                      .stream()
                      .map(
                          r ->
                              new WorkOrderApi.Preparation(
                                  r.get("operation_id").toString(),
                                  r.get("incident_id").toString()))
                      .toList();
      summaries = orders.summaries(incidentIds, preparations);
    } catch (io.capyiot.service.ServiceFailure unavailable) {
      progressAvailable = false;
    }
    var health = faults.conditions(all);
    for (var row : rows) {
      var ids = perRow.get(row.get("issueKey").toString());
      var items = new ArrayList<Map<String, Object>>();
      for (var id : ids) {
        var d = refs.get(id);
        var item = new LinkedHashMap<String, Object>();
        item.put("deviceId", id);
        item.put("name", d.name());
        item.put("assetCode", d.assetCode());
        item.put("areaId", d.areaId());
        item.put("areaPath", d.areaPath());
        item.put(
            "connectivityStatus",
            runtime.containsKey(id) ? runtime.get(id).connectivityStatus() : "UNKNOWN");
        var condition = health.get(id);
        item.put("healthStatus", condition.status());
        item.put("healthReason", condition.reason());
        item.put("healthObservedAt", condition.observedAt());
        items.add(item);
      }
      row.put("devices", items);
      row.put("affectedCount", items.size());
      row.put(
          "conditionAvailability", runtime.keySet().containsAll(ids) ? "AVAILABLE" : "UNAVAILABLE");
      row.put(
          "currentCondition",
          !runtime.keySet().containsAll(ids)
                  || items.stream()
                      .anyMatch(
                          d ->
                              "UNKNOWN".equals(d.get("healthStatus"))
                                  || "UNKNOWN".equals(d.get("connectivityStatus")))
              ? "UNKNOWN"
              : items.stream()
                      .anyMatch(
                          d ->
                              !"ONLINE".equals(d.get("connectivityStatus"))
                                  || !"HEALTHY".equals(d.get("healthStatus")))
                  ? "ABNORMAL"
                  : "HEALTHY");
      var summary = summaries.get(row.get("sourceId").toString());
      row.put(
          "workOrdersAvailability",
          row.get("sourceType").equals("anomaly") || progressAvailable
              ? "AVAILABLE"
              : "UNAVAILABLE");
      row.put("workOrderProgress", summary);
      row.put(
          "nextAction",
          row.get("stage").equals("ENDED")
              ? "HISTORY"
              : !progressAvailable && row.get("sourceType").equals("incident")
                  ? "RETRY_PROGRESS"
                  : summary != null && (summary.pending() > 0 || summary.active() > 0)
                      ? "VIEW_WORKORDERS"
                      : row.get("stage").equals("WAITING_CONFIRM")
                          ? "CONFIRM_END"
                          : "ARRANGE_REPAIR");
      if (row.get("sourceType").equals("anomaly"))
        row.put("title", phenomenon(row.get("title").toString()));
      else row.put("title", row.get("title").toString().replace("（待研判）", ""));
    }
  }

  static String phenomenon(String type) {
    return switch (type) {
      case "DEVICE_CONNECTION_LOST" -> "设备失联";
      case "SWITCH_DEVICE_ERROR" -> "交换机运行异常";
      case "SWITCH_OVERHEAT" -> "交换机温度过高";
      case "CAMERA_NO_VIDEO", "VIDEO_LOSS", "VIDEO_SIGNAL_LOSS" -> "视频信号中断";
      case "CAMERA_STREAM_UNAVAILABLE" -> "摄像头视频取流失败";
      case "NVR_RECORDING_STOPPED" -> "录像停止";
      case "SWITCH_PORT_LINK_DOWN" -> "交换机端口断链";
      case "SWITCH_POE_FAULT" -> "交换机供电异常";
      default -> "设备运行异常";
    };
  }

  Map<String, Object> detail(AuthorizationContext actor, String key) {
    var p = key.split(":", 2);
    if (p.length != 2 || !Set.of("anomaly", "incident").contains(p[0]))
      throw ApiProblem.invalid("异常来源无效");
    var detail =
        p[0].equals("incident") ? faults.detail(actor, p[1]) : faults.anomalyDetail(actor, p[1]);
    var row = new LinkedHashMap<String, Object>();
    row.put("issueKey", key);
    row.put("sourceType", p[0]);
    row.put("sourceId", p[1]);
    row.put("detail", detail);
    String status = detail.get("status").toString();
    row.put("nativeStatus", status);
    row.put(
        "version", p[0].equals("incident") ? detail.get("version") : detail.get("decisionVersion"));
    row.put("title", p[0].equals("incident") ? detail.get("title") : detail.get("anomalyType"));
    row.put(
        "priority",
        p[0].equals("incident")
            ? detail.get("priority")
            : "FAULT".equals(detail.get("severity")) ? "P1" : "P2");
    row.put(
        "openedAt",
        p[0].equals("incident") ? detail.get("openedAt") : detail.get("firstObservedAt"));
    row.put(
        "stage",
        Set.of("CLOSED", "REJECTED", "NO_DISPATCH", "RECOVERED", "DISMISSED").contains(status)
            ? "ENDED"
            : status.equals("PROCESSING")
                ? "IN_PROGRESS"
                : status.equals("PENDING_CLOSE") ? "WAITING_CONFIRM" : "TODO");
    enrich(actor, List.of(row));
    if (p[0].equals("incident") && !"AVAILABLE".equals(detail.get("workOrdersAvailability"))) {
      row.put("workOrdersAvailability", detail.get("workOrdersAvailability"));
      row.put("nextAction", "RETRY_PROGRESS");
    }
    row.put(
        "handlingHistory",
        store
            .db
            .queryForList(
                "SELECT event_type,payload_json,created_at FROM outbox_event WHERE aggregate_id=?"
                    + " AND event_type IN"
                    + " ('IncidentCreated','IncidentImpactExpanded','IncidentReviewed','IssueNoDispatch','IssueReopened','IncidentClosed','IncidentPriorityChanged','IncidentRootCauseChanged')"
                    + " ORDER BY id DESC LIMIT 100",
                p[1])
            .stream()
            .map(
                r -> {
                  var event = new LinkedHashMap<String, Object>();
                  event.put("type", r.get("event_type"));
                  event.put("at", Views.row(r).get("createdAt"));
                  try {
                    var payload =
                        new com.fasterxml.jackson.databind.ObjectMapper()
                            .readTree(r.get("payload_json").toString());
                    event.put("reason", payload.path("body").path("reason").asText());
                    event.put("by", payload.path("actor").path("displayName").asText("系统"));
                  } catch (com.fasterxml.jackson.core.JsonProcessingException invalid) {
                    throw new IllegalStateException("Invalid history", invalid);
                  }
                  return event;
                })
            .toList());
    return row;
  }
}
