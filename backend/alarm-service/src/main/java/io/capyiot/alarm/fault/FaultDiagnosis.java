package io.capyiot.alarm.fault;

import com.fasterxml.jackson.databind.JsonNode;
import io.capyiot.contract.CameraReport;
import java.time.*;
import java.util.*;

/** Read-only triage of the incident as observed. Never changes a link, a review, or a work order. */
final class FaultDiagnosis {
  record Symptom(String device, String type, Instant started, String status, String lastEvidence) {}
  record Advice(String kind, String priorityDeviceId, String summary, List<String> supportingEvidence,
                List<String> counterEvidence, List<String> nextSteps, List<String> evidenceIds,
                Instant observedAt) {}

  private final Duration window;
  private final Duration delay;

  FaultDiagnosis(long seconds, long lateness) {
    window = Duration.ofSeconds(seconds);
    delay = Duration.ofSeconds(lateness);
  }

  private static class Trace {
    final List<String> support = new ArrayList<>();
    final List<String> limits = new ArrayList<>();
    final Set<String> ids = new LinkedHashSet<>();
    Instant latest;

    Advice suggest(String kind, String device, String summary, String next) {
      return new Advice(kind, device, summary, List.copyOf(support), List.copyOf(limits),
          List.of(next), List.copyOf(ids), latest);
    }

    Advice defer(String reason) {
      limits.add(reason);
      return suggest("INSUFFICIENT", null, "暂不指定优先排查设备", "核对原始观测时间、设备范围及事发时的网络接线。");
    }
  }

  Advice assess(List<Symptom> symptoms, List<Map<String,Object>> evidence,
                List<Map<String,Object>> candidates, String status, String cause) {
    var trace = new Trace();
    if ("REJECTED".equals(status) || symptoms.isEmpty())
      return trace.defer("没有仍在关联的异常，不沿用原候选设备。");
    var records = new HashMap<String,Map<String,Object>>();
    for (var row : evidence) records.put((String) row.get("evidenceId"), row);
    var members = new HashMap<String,Symptom>();
    var summaries = new HashMap<String,JsonNode>();
    int recovered = 0;
    boolean delayed = false;
    for (var symptom : symptoms) {
      var row = records.get(symptom.lastEvidence);
      if (row == null || !(row.get("summaryJson") instanceof JsonNode summary)
          || !(row.get("occurredAt") instanceof Instant at)
          || !summary.path("deviceId").asText().equals(symptom.device)
          || !summary.path("anomalyType").asText().equals(symptom.type))
        return trace.defer("关联异常缺少可复核的设备、时间或观测记录。");
      trace.ids.add(symptom.lastEvidence);
      if (trace.latest == null || at.isAfter(trace.latest)) trace.latest = at;
      var received = row.get("ingestedAt") instanceof Instant ingested
          ? ingested : (Instant) row.get("receivedAt");
      if (received == null || Duration.between(at, received).abs().compareTo(delay) > 0
          || (CameraReport.STREAM.equals(summary.path("streamKey").asText())
              && !CameraReport.fresh(at, received))) delayed = true;
      if ("RECOVERED".equals(symptom.status) && "RECOVERY".equals(row.get("evidenceType"))) {
        recovered++;
        continue;
      }
      if (!"ACTIVE".equals(symptom.status) || !"OBSERVATION".equals(row.get("evidenceType")))
        return trace.defer("观测与异常处置状态不一致，需要复核。");
      if (members.put(symptom.device, symptom) != null)
        return trace.defer("同一设备存在多项异常，需要先核对各自的发生顺序。");
      summaries.put(symptom.device, summary);
    }
    trace.support.add("已核对 " + symptoms.size() + " 条异常的末次观测，其中 " + recovered + " 条已有恢复记录。");
    if (delayed) return trace.defer("观测时间与平台接收时间偏差过大，不能当作同期证据。");
    if (members.isEmpty()) {
      trace.limits.add("异常恢复不能证明录像完整或维修已验收。");
      return trace.suggest("RECOVERED", null, "关联异常均已有恢复记录", "复核后续采样和验收记录，再决定是否关闭故障。");
    }
    if ("CONFIRMED".equals(cause)) return trace.defer("已有人工确认的根因，排查应以确认记录为准。");
    if ("CLOSED".equals(status) || recovered > 0)
      return trace.defer("当前活动范围已变化，原始影响范围不能直接用于再次派修。");
    if (members.size() > 1 || !candidates.isEmpty()) return network(trace, members, candidates);
    var item = members.values().iterator().next();
    var summary = summaries.get(item.device);
    return switch (item.type) {
      case "CAMERA_STREAM_UNAVAILABLE", "CAMERA_NO_VIDEO" -> {
        boolean auth = "AUTH_FAILED".equals(summary.path("streamStatus").asText());
        if (CameraReport.STREAM.equals(summary.path("streamKey").asText())) {
          trace.support.add("采样时设备可访问，视频探测未通过。");
          if (summary.path("failedProbeTimes").size() == 3)
            trace.support.add("同一采集会话的短时窗口内累计三次探测失败。");
        } else trace.support.add("设备报告视频信号异常。");
        trace.limits.add("单条视频异常不足以认定设备断网或录像中断。");
        yield trace.suggest("STREAM", item.device, auth ? "优先核对取流鉴权" : "优先核查视频通路",
            auth ? "核对媒体账号权限、通道配置和后续鉴权结果。" : "核对通道配置和后续取流探测，再单独检查播放器。");
      }
      case "NVR_RECORDING_STOPPED" -> {
        trace.support.add("录像端报告写入停止。");
        trace.limits.add("不能由此推断前端摄像机离线。");
        yield trace.suggest("RECORDING", item.device, "优先核查录像端", "检查录像计划、磁盘和对应时段的写入记录。");
      }
      case "DEVICE_CONNECTION_LOST", "SWITCH_DEVICE_ERROR", "SWITCH_OVERHEAT",
           "SWITCH_PORT_LINK_DOWN", "SWITCH_POE_FAULT", "CAMERA_DEVICE_ERROR" -> {
        boolean loss = NetworkCorrelation.LOSS.equals(item.type);
        trace.support.add(loss ? "该设备有连接中断记录。" : "该设备有本地故障报告。");
        trace.limits.add("当前记录不能单独证明设备损坏或上游故障。");
        yield trace.suggest("DEVICE", item.device, "先核查该设备的现场状态",
            loss ? "核对同一时段的心跳、采集进程和设备上联端口。" : "核对故障码、接口状态与现场供电。");
      }
      default -> trace.defer("当前异常类型没有可靠的定位依据。");
    };
  }

  private Advice network(Trace trace, Map<String,Symptom> members, List<Map<String,Object>> candidates) {
    if (candidates.size() != 1) return trace.defer("多台设备被一起记录，尚无唯一的共同上游证据。");
    var candidate = candidates.getFirst();
    var root = members.get(candidate.get("candidateRootDeviceId"));
    if (root == null || !"COMPLETE".equals(candidate.get("evidencePathCompleteness"))
        || !(candidate.get("evidencePathJson") instanceof JsonNode edges)
        || !edges.isArray() || edges.size() != members.size()-1 || edges.size() < 2)
      return trace.defer("上游异常或历史接线记录不完整。");
    var parents = new HashMap<String,String>();
    for (var hop : edges) {
      var parent = members.get(hop.path("upstreamSwitchId").asText());
      var child = members.get(hop.path("downstreamDeviceId").asText());
      if (child == null || parent == null || child.equals(root)
          || !NetworkCorrelation.LOSS.equals(child.type)
          || parents.put(child.device, parent.device) != null || !covers(hop, parent, child))
        return trace.defer("接线关系、异常对象或时间窗口存在冲突。");
    }
    int direct = 0, deepest = 0;
    for (String device : parents.keySet()) {
      var first = root.started;
      var last = root.started;
      int depth = 0;
      for (String node = device; !root.device.equals(node); node = parents.get(node)) {
        if (node == null || ++depth > NetworkCorrelation.MAX_HOPS)
          return trace.defer("无法还原有界且无环的网络路径。");
        Instant at = members.get(node).started;
        if (at.isBefore(first)) first = at;
        if (at.isAfter(last)) last = at;
      }
      if (Duration.between(first, last).compareTo(window) > 0)
        return trace.defer("整条支路的异常发生时间跨度超出关联窗口。");
      if (depth == 1) direct++;
      deepest = Math.max(deepest, depth);
    }
    if (direct < 2) return trace.defer("缺少两条独立下联支路的共同异常。");
    if (deepest > 1 && !"SWITCH_DEVICE_ERROR".equals(root.type))
      return trace.defer("级联失联缺少上游交换机本地故障证据。");
    if (deepest > 1) trace.support.add("最长网络路径为 " + deepest + " 跳，沿途交换机均有同期异常。");
    trace.support.add("事发时有 " + direct + " 条直连支路受影响，共核对 " + edges.size() + " 条有效网络关系。");
    trace.support.add("SWITCH_DEVICE_ERROR".equals(root.type)
        ? "上游交换机同时报告设备故障。" : "上游交换机也有同期异常记录。");
    trace.limits.add("网络依赖只能指示排查顺序，不能区分供电、线路或交换机本身故障。");
    return trace.suggest("UPSTREAM", root.device, "先核查共同上游，再逐支路排查",
        "核对事发时上联端口、交换机日志和供电记录，再复查仍未恢复的下联。");
  }

  private boolean covers(JsonNode edge, Symptom parent, Symptom child) {
    try {
      Instant from = Instant.parse(edge.path("validFrom").asText());
      Instant to = edge.hasNonNull("validTo") ? Instant.parse(edge.get("validTo").asText()) : Instant.MAX;
      return parent.started.equals(Instant.parse(edge.path("rootObservedAt").asText()))
          && child.started.equals(Instant.parse(edge.path("downstreamObservedAt").asText()))
          && !parent.started.isBefore(from) && !child.started.isBefore(from)
          && parent.started.isBefore(to) && child.started.isBefore(to)
          && Duration.between(parent.started, child.started).abs().compareTo(window) <= 0;
    } catch (DateTimeException invalidHistory) {
      return false;
    }
  }
}
