package io.capyiot.contract;

import com.fasterxml.jackson.databind.JsonNode;
import java.time.Instant;
import java.util.Set;

/** Collector evidence, deliberately distinct from a camera's own heartbeat. */
public final class CameraReport {
  private CameraReport() {}
  public static final String TYPE = "CAMERA_REPORT";
  public static final String STREAM = "COLLECTION/DEVICE/device";
  public static final Set<String> ACCESS = Set.of("AVAILABLE", "UNREACHABLE", "AUTH_FAILED", "ERROR", "VERIFYING");
  public static final Set<String> VIDEO = Set.of("AVAILABLE", "UNAVAILABLE", "AUTH_FAILED", "ERROR", "NOT_CHECKED", "VERIFYING");
  public static void validate(JsonNode p) {
    Set<String> allowed = Set.of("collectorId", "deviceAccess", "streamStatus", "resourceType", "resourceKey", "model", "firmware", "serialNumber");
    if (!p.isObject()) throw new IllegalArgumentException("Invalid camera report");
    p.fieldNames().forEachRemaining(k -> { if (!allowed.contains(k)) throw new IllegalArgumentException("Invalid camera report field"); });
    String id = p.path("collectorId").asText();
    if (!p.path("collectorId").isTextual() || !id.matches("[A-Za-z0-9_-]{1,64}")
        || !ACCESS.contains(p.path("deviceAccess").asText()) || !VIDEO.contains(p.path("streamStatus").asText())
        || !"DEVICE".equals(p.path("resourceType").asText()) || !"device".equals(p.path("resourceKey").asText()))
      throw new IllegalArgumentException("Invalid camera report");
    for (String field : Set.of("model", "firmware", "serialNumber")) {
      if (p.has(field) && (!p.get(field).isTextual() || p.get(field).asText().length() > (field.equals("serialNumber") ? 128 : 100)
          || p.get(field).asText().chars().anyMatch(c -> Character.isISOControl(c)))) throw new IllegalArgumentException("Invalid camera identity");
    }
    if (!p.path("deviceAccess").asText().equals("AVAILABLE") && !p.path("streamStatus").asText().equals("NOT_CHECKED"))
      throw new IllegalArgumentException("Unavailable camera cannot assert video state");
  }
  public static boolean fresh(Instant checked, Instant now) {
    return !checked.isBefore(now.minusSeconds(30)) && !checked.isAfter(now.plusSeconds(5));
  }
  public static boolean good(JsonNode p) {
    return p.path("deviceAccess").asText().equals("AVAILABLE") && p.path("streamStatus").asText().equals("AVAILABLE");
  }
}
