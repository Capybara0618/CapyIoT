package io.capyiot.collector;

import static org.assertj.core.api.Assertions.assertThat;

import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.nio.file.Path;
import java.time.Instant;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class CameraEvidenceTest {
  private static final Instant START = Instant.parse("2026-01-01T00:00:00Z");

  private static CameraProbe.Result success(String identity) {
    return new CameraProbe.Result("AVAILABLE", "AVAILABLE", null, null, identity);
  }

  @Test
  void everyConfirmationNeedsTwoRecentSamplesForTheSameCamera() {
    var evidence = new CameraEvidence();
    assertThat(evidence.accept(success("camera-a"), START).stream()).isEqualTo("NOT_CHECKED");
    assertThat(evidence.accept(success("camera-a"), START.plusSeconds(10)).stream())
        .isEqualTo("AVAILABLE");
    assertThat(evidence.accept(success("camera-b"), START.plusSeconds(20)).access())
        .isEqualTo("VERIFYING");
    assertThat(evidence.accept(success("camera-b"), START.plusSeconds(30)).stream())
        .isEqualTo("AVAILABLE");
    assertThat(evidence.accept(success(null), START.plusSeconds(40)).access()).isEqualTo("ERROR");
    assertThat(evidence.accept(success("camera-b"), START.plusSeconds(50)).stream())
        .isEqualTo("NOT_CHECKED");
    assertThat(evidence.accept(success("camera-b"), START.plusSeconds(81)).stream())
        .isEqualTo("NOT_CHECKED");
    assertThat(evidence.accept(success("camera-b"), START.plusSeconds(111)).stream())
        .isEqualTo("AVAILABLE");
  }

  @Test
  void reorderedAndDuplicateResultsCannotPromoteAnOldSuccess() {
    var evidence = new CameraEvidence();
    var sample = success("fixture");
    evidence.accept(sample, START);
    for (int seconds : new int[] {0, -1, 10}) {
      assertThat(evidence.accept(sample, START.plusSeconds(seconds)).stream())
          .isEqualTo("NOT_CHECKED");
    }
    assertThat(evidence.accept(sample, START.plusSeconds(20)).stream()).isEqualTo("AVAILABLE");
  }

  @Test
  void videoProgressDoesNotMixSourcesOrCountReorderedPackets() {
    var progress = new RtspProbe.VideoProgress();
    var packet = new byte[13];
    packet[3] = 16;
    assertThat(progress.advanced(packet)).isFalse();
    packet[3] = 15;
    assertThat(progress.advanced(packet)).isFalse();
    packet[3] = 16;
    assertThat(progress.advanced(packet)).isFalse();
    packet[11] = 1;
    packet[3] = 17;
    assertThat(progress.advanced(packet)).isFalse();
    packet[3] = 19;
    assertThat(progress.advanced(packet)).isTrue();
  }

  @Test
  void unsupportedAuthenticationIsNotAnOutageOrAStreamAttempt(@TempDir Path temp) throws Exception {
    var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
    server.createContext(
        "/ISAPI/System/deviceInfo",
        exchange -> {
          try (exchange) {
            assertThat(exchange.getRequestHeaders().getFirst("Authorization")).isNull();
            exchange.getResponseHeaders().set("WWW-Authenticate", "Basic realm=\"fixture\"");
            exchange.sendResponseHeaders(401, -1);
          }
        });
    server.start();
    try {
      var config =
          new CameraConfig(
              "camera",
              "127.0.0.1",
              server.getAddress().getPort(),
              1,
              "http",
              "operator",
              temp.resolve("camera").toString(),
              temp.resolve("device").toString(),
              "expected",
              "/Streaming/Channels/101");
      var measured = new CameraProbe().measure(config, "fixture-only");
      assertThat(measured.result().access()).isEqualTo("AUTH_FAILED");
      assertThat(measured.result().stream()).isEqualTo("NOT_CHECKED");
      assertThat(measured.rtspMs()).isNull();
      assertThat(measured.isapiMs()).isNotNegative();
    } finally {
      server.stop(0);
    }
  }
}
