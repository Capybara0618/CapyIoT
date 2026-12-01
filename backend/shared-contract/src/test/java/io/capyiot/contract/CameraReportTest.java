package io.capyiot.contract;

import static org.assertj.core.api.Assertions.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.Instant;
import org.junit.jupiter.api.Test;

class CameraReportTest {
  private final ObjectMapper json=new ObjectMapper();
  @Test void rejectsSecretsAndImpossibleVideoEvidence() throws Exception {
    var report=json.readTree("{\"collectorId\":\"camera-local\",\"resourceType\":\"DEVICE\",\"resourceKey\":\"device\",\"deviceAccess\":\"UNREACHABLE\",\"streamStatus\":\"NOT_CHECKED\"}");
    CameraReport.validate(report);
    var secret=report.deepCopy();((com.fasterxml.jackson.databind.node.ObjectNode)secret).put("password","secret");
    assertThatThrownBy(()->CameraReport.validate(secret)).isInstanceOf(IllegalArgumentException.class);
    ((com.fasterxml.jackson.databind.node.ObjectNode)report).put("streamStatus","AVAILABLE");
    assertThatThrownBy(()->CameraReport.validate(report)).isInstanceOf(IllegalArgumentException.class);
  }
  @Test void staleOrFutureEvidenceCannotRefreshCurrentState() {
    var now=Instant.parse("2026-12-01T08:00:00Z");
    assertThat(CameraReport.fresh(now.minusSeconds(31),now)).isFalse();
    assertThat(CameraReport.fresh(now.plusSeconds(6),now)).isFalse();
    assertThat(CameraReport.fresh(now.minusSeconds(5),now)).isTrue();
  }
}
