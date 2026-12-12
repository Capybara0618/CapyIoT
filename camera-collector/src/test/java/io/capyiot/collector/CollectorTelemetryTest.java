package io.capyiot.collector;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;

class CollectorTelemetryTest {
  private static final ObjectMapper JSON = new ObjectMapper();
  private static final CameraProbe.Measurement HEALTHY =
      new CameraProbe.Measurement(
          new CameraProbe.Result(
              "AVAILABLE", "AVAILABLE", "private-model", "private-firmware", "private-serial"),
          12,
          15L);

  @Test
  void telemetryRequiresAnExplicitModeAndCannotBeMixedWithTheLocalIdentityCheck() {
    assertThat(CameraCollector.Mode.parse(new String[] {"config"}))
        .isEqualTo(CameraCollector.Mode.CONTINUOUS);
    assertThat(CameraCollector.Mode.parse(new String[] {"config", "--telemetry"}))
        .isEqualTo(CameraCollector.Mode.TELEMETRY);
    assertThat(CameraCollector.Mode.parse(new String[] {"config", "--probe"}))
        .isEqualTo(CameraCollector.Mode.PROBE);
    assertThat(CameraCollector.Mode.parse(new String[] {"config", "--once"}))
        .isEqualTo(CameraCollector.Mode.ONCE);
    assertThatThrownBy(
            () -> CameraCollector.Mode.parse(new String[] {"config", "--probe", "--telemetry"}))
        .isInstanceOf(IllegalArgumentException.class);
  }

  @Test
  void oneRedactedRowPerCycleIncludesFailedDeliveriesAndSubsequentRetries() throws Exception {
    var bytes = new ByteArrayOutputStream();
    var link = new PublisherReliabilityTest.Link();
    var gate = new CameraEvidence();
    try (var publisher = new PlatformPublisher("private-camera", "private-collector", link, link);
        var log = new CollectorTelemetry(new PrintStream(bytes, true, StandardCharsets.UTF_8))) {
      link.broken = true;
      assertThatThrownBy(() -> CameraCollector.publish(publisher, gate, HEALTHY, link.now, 1, log))
          .isInstanceOf(IOException.class);
      link.broken = false;
      link.now = link.now.plusSeconds(10);
      CameraCollector.publish(publisher, gate, HEALTHY, link.now, 1, log);
    }
    String lines = bytes.toString(StandardCharsets.UTF_8);
    assertThat(lines)
        .doesNotContain(
            "private-",
            "simulated transport loss",
            "eventId",
            "sessionId",
            "payload",
            "serialNumber");
    List<String> rows = lines.lines().toList();
    assertThat(rows).hasSize(2);
    var first = JSON.readTree(rows.getFirst());
    assertThat(first.path("schema").asText()).isEqualTo("camera-cycle-v1");
    assertThat(first.path("camera").asInt()).isEqualTo(1);
    assertThat(first.path("sample").asInt()).isEqualTo(1);
    assertThat(first.path("rawAccess").asText()).isEqualTo("AVAILABLE");
    assertThat(first.path("rawStream").asText()).isEqualTo("AVAILABLE");
    assertThat(first.path("streamStatus").asText()).isEqualTo("NOT_CHECKED");
    assertThat(first.path("deviceAccess").asText()).isEqualTo("VERIFYING");
    assertThat(first.path("error").asText()).isEqualTo("PUBLISH");
    assertThat(first.path("queued").asInt()).isEqualTo(1);
    assertThat(first.path("lastAckSample").isNull()).isTrue();
    assertThat(first.path("lastAckCheckedAt").isNull()).isTrue();
    var second = JSON.readTree(rows.getLast());
    assertThat(second.path("sample").asInt()).isEqualTo(2);
    assertThat(second.path("retries").asInt()).isEqualTo(1);
    assertThat(second.path("publishAcks").asInt()).isEqualTo(2);
    assertThat(second.path("lastAckSample").asInt()).isEqualTo(2);
    assertThat(second.path("lastAckCheckedAt").asText()).isEqualTo(link.now.toString());
    assertThat(second.path("streamStatus").asText()).isEqualTo("AVAILABLE");
    assertThat(second.path("error").isNull()).isTrue();
    assertThat(second.path("heapUsedBytes").asLong()).isPositive();
    assertThat(second.path("threadCount").asInt()).isPositive();
    assertThat(second.path("isapiMs").asLong()).isEqualTo(12);
    assertThat(second.path("rtspMs").asLong()).isEqualTo(15);
    assertThat(second.path("publishMs").asLong()).isGreaterThanOrEqualTo(0L);
  }

  @Test
  void skippedStreamIsNotRecordedAsAVideoAttemptAndAnObserverFailureCannotChangeDelivery()
      throws Exception {
    var link = new PublisherReliabilityTest.Link();
    var evidence = new CameraEvidence();
    var rows = new ArrayList<String>();
    var rejected =
        new CameraProbe.Measurement(
            new CameraProbe.Result("AUTH_FAILED", "NOT_CHECKED", null, null, null), 18, null);
    try (var publisher = new PlatformPublisher("fixture", "local", link, link)) {
      CameraCollector.publish(publisher, evidence, rejected, link.now, 1, rows::add);
      var row = JSON.readTree(rows.getFirst());
      assertThat(row.path("rawStream").asText()).isEqualTo("NOT_CHECKED");
      assertThat(row.path("rtspMs").isNull()).isTrue();
      link.now = link.now.plusSeconds(10);
      CameraCollector.publish(
          publisher,
          evidence,
          HEALTHY,
          link.now,
          1,
          line -> {
            throw new IllegalStateException();
          });
      assertThat(link.sequences()).containsExactly(1L, 2L);
    }
  }

  @Test
  void stalledOutputCannotStopTheSamplingThread() throws Exception {
    var writing = new CountDownLatch(1);
    var release = new CountDownLatch(1);
    try (var sink =
            new PrintStream(new ByteArrayOutputStream()) {
              @Override
              public void println(String ignored) {
                writing.countDown();
                try {
                  release.await(5, TimeUnit.SECONDS);
                } catch (InterruptedException stopped) {
                  Thread.currentThread().interrupt();
                }
              }
            };
        var writer = new CollectorTelemetry(sink)) {
      writer.accept("first");
      try {
        assertThat(writing.await(2, TimeUnit.SECONDS)).isTrue();
        for (int i = 0; i < 100; i++) writer.accept("next");
      } finally {
        release.countDown();
      }
    }
  }
}
