package io.capyiot.alarm.fault;

import io.capyiot.contract.CameraReport;
import java.time.Instant;

/** A current reading, separate from historical fault attribution and workflow state. */
record DeviceCondition(String status, String reason, Instant observedAt) {
  static DeviceCondition resolve(String severity, Instant good, Instant probe, String access,
                                 String stream, Instant now, long validitySeconds) {
    if (probe != null) {
      if (!CameraReport.fresh(probe, now))
        return new DeviceCondition("UNKNOWN", "摄像机观测超出有效时间，请核对采集任务和时钟", probe);
      if (!"AVAILABLE".equals(access))
        return new DeviceCondition("UNKNOWN", "AUTH_FAILED".equals(access)
            ? "访问鉴权失败，无法核实设备视频" : "设备访问尚未核实，不能据此判断视频状态", probe);
      if (!"AVAILABLE".equals(stream)) {
        String reason = switch (stream == null ? "" : stream) {
          case "UNAVAILABLE" -> "设备可访问，视频取流不可用";
          case "AUTH_FAILED" -> "设备可访问，取流鉴权失败";
          case "ERROR" -> "设备可访问，本次取流探测出错";
          case "VERIFYING" -> "设备可访问，取流结果仍待核实";
          default -> "设备可访问，暂无有效取流结果";
        };
        // StreamFailureWindow alone promotes transient rejections to persistent faults.
        return new DeviceCondition(severity == null ? "UNKNOWN" : severity, reason, probe);
      }
      if (severity == null) return new DeviceCondition("HEALTHY", "采样时设备可访问且收到视频数据", probe);
    }
    if (severity != null) return new DeviceCondition(severity, "仍有未恢复的设备异常", probe);
    if (good == null || !good.isAfter(now.minusSeconds(validitySeconds)) || good.isAfter(now.plusSeconds(5)))
      return new DeviceCondition("UNKNOWN", "暂无有效的健康观测", good);
    return new DeviceCondition("HEALTHY", "近期有正常观测，未发现活动异常", good);
  }
}
