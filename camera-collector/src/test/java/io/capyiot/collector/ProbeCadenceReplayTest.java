package io.capyiot.collector;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

/** Deterministic phase sweep. Both schedules use production evidence, serialization and retry logic. */
class ProbeCadenceReplayTest {
  private static final ObjectMapper JSON = new ObjectMapper();
  private static final Instant START = Instant.parse("2026-01-01T00:00:00Z");

  enum Scenario {
    HEALTHY, LOST, NO_VIDEO, RTSP_TIMEOUT, LINK_GLITCH, VIDEO_GLITCH,
    FALSE_RECOVERY, ACCESS_AUTH, STREAM_AUTH, COLLECTOR_GAP, PUBLISH_GAP, FLAPPING
  }

  record Trial(Scenario scenario, int phaseMs, int intervalSeconds, boolean adaptive,
      int probes, int accelerated, int authAttempts, int unacknowledged, int expired,
      int maxQueue, int falseOutages, int falseRecoveries, long maxObservedGapMs,
      Long confirmMs, Long recoveryMs) {}

  static final class LocalLink extends Clock implements PlatformLink {
    long time;
    boolean online;
    boolean interrupted;

    @Override public Instant instant() { return START.plusMillis(time); }
    @Override public ZoneId getZone() { return ZoneOffset.UTC; }
    @Override public Clock withZone(ZoneId zone) { return Clock.fixed(instant(), zone); }
    @Override public Instant authorize(String session) { return instant().plusSeconds(900); }
    @Override public void connect() { online = true; }
    @Override public boolean connected() { return online; }
    @Override public void close() { online = false; }
    @Override public void publish(String topic, byte[] message) throws IOException {
      if (interrupted) throw new IOException("injected transport failure");
      Instant observed = Instant.parse(JSON.readTree(message).path("occurredAt").asText());
      assertThat(observed).isAfter(instant().minusSeconds(20)).isBeforeOrEqualTo(instant());
    }
  }

  private static CameraProbe.Result raw(String access, String stream) {
    return new CameraProbe.Result(access, stream, null, null,
        access.equals("AVAILABLE") ? "synthetic" : null);
  }

  private static Trial run(Scenario scenario, int phase, int interval, boolean adaptive,
      int periodMs) throws Exception {
    var cadence = new ProbeCadence(interval);
    var gate = new CameraEvidence();
    var link = new LocalLink();
    long onset = 40_000L + phase;
    boolean glitch = scenario == Scenario.LINK_GLITCH || scenario == Scenario.VIDEO_GLITCH;
    long restore = onset + (glitch ? 5000 : 90_000);
    int probes = 0, accelerated = 0, auth = 0, missing = 0, expired = 0, queue = 0;
    int falseOutages = 0, falseRecoveries = 0;
    Long confirmMs = null, recoveryMs = null;
    long last = 0, maxGap = 0;
    try (var publisher = new PlatformPublisher("fixture", "local", link, link)) {
      while (link.time < 200_000) {
        long start = link.time;
        boolean affected = start >= onset && start < restore;
        if (affected && scenario == Scenario.COLLECTOR_GAP) {
          link.time = restore;
          continue;
        }
        boolean bounce = affected && scenario == Scenario.FALSE_RECOVERY
            && (start - onset) % 24_000 < 2000 && start - onset >= 24_000;
        boolean unstable = scenario == Scenario.FLAPPING && (start - onset) % periodMs >= 4500;
        var observation = !affected || bounce || unstable ? raw("AVAILABLE", "AVAILABLE")
            : switch (scenario) {
                case LOST, LINK_GLITCH, FALSE_RECOVERY, FLAPPING -> raw("UNREACHABLE", "NOT_CHECKED");
                case RTSP_TIMEOUT, NO_VIDEO, VIDEO_GLITCH -> raw("AVAILABLE", "UNAVAILABLE");
                case ACCESS_AUTH -> raw("AUTH_FAILED", "NOT_CHECKED");
                case STREAM_AUTH -> raw("AVAILABLE", "AUTH_FAILED");
                default -> raw("AVAILABLE", "AVAILABLE");
              };
        long duration = observation.access().equals("UNREACHABLE") ? 2000
            : affected && scenario == Scenario.RTSP_TIMEOUT ? 8100 : 180;
        link.time += duration;
        probes++;
        if (observation.access().equals("AUTH_FAILED") || observation.stream().equals("AUTH_FAILED"))
          auth++;
        var measured = new CameraProbe.Measurement(observation,
            observation.access().equals("AVAILABLE") ? 100 : duration,
            observation.access().equals("AVAILABLE") ? duration - 100 : null);
        link.interrupted = affected && scenario == Scenario.PUBLISH_GAP;
        long delay;
        try {
          var result = CameraCollector.publish(publisher, gate, measured, link.instant(), 1, null);
          maxGap = Math.max(maxGap, link.time - last);
          last = link.time;
          boolean failure = result.access().equals("UNREACHABLE") || result.stream().equals("UNAVAILABLE");
          if (failure && confirmMs == null) {
            confirmMs = link.time - onset;
            if (glitch || !affected || scenario == Scenario.FLAPPING) falseOutages++;
          }
          if (confirmMs != null && result.stream().equals("AVAILABLE") && recoveryMs == null) {
            if (affected) falseRecoveries++;
            else recoveryMs = link.time - restore;
          }
          delay = adaptive ? cadence.after(observation, result, duration, link.time) : interval;
        } catch (IOException outage) {
          if (!link.interrupted) throw outage;
          missing++;
          delay = adaptive ? cadence.incomplete(observation) : interval;
        }
        queue = Math.max(queue, publisher.cycle().queued);
        expired += publisher.cycle().expired;
        if (delay < interval) accelerated++;
        link.time += delay * 1000L;
      }
    }
    return new Trial(scenario, phase, interval, adaptive, probes, accelerated, auth, missing,
        expired, queue, falseOutages, falseRecoveries, maxGap, confirmMs, recoveryMs);
  }

  /** Historical readings remain at their original timestamps. No hypothetical resampling. */
  private static Map<String, Object> replayHistory(Path path) throws Exception {
    var gate = new CameraEvidence();
    int samples = 0, playable = 0, denied = 0, offline = 0, streamLost = 0;
    for (String line : Files.readAllLines(path)) {
      if (line.isBlank()) continue;
      var row = JSON.readTree(line);
      String access = row.has("rawAccess") ? row.path("rawAccess").asText() : row.path("access").asText();
      String stream = row.has("rawStream") ? row.path("rawStream").asText() : row.path("stream").asText();
      var verdict = gate.accept(raw(access, stream), Instant.parse(row.get("checkedAt").asText()));
      samples++;
      if (stream.equals("AVAILABLE")) playable++;
      if (stream.equals("AUTH_FAILED")) denied++;
      if (verdict.access().equals("UNREACHABLE")) offline++;
      if (verdict.stream().equals("UNAVAILABLE")) streamLost++;
    }
    assertThat(samples).isPositive();
    return Map.of("samples", samples, "rawValidStream", playable, "rawStreamAuthFailure", denied,
        "confirmedOffline", offline, "confirmedStreamUnavailable", streamLost);
  }

  @Test void compareEquivalentVirtualInputs() throws Exception {
    var cases = new ArrayList<Trial>();
    for (int interval : new int[] {5, 10}) {
      for (var scenario : Scenario.values()) {
        for (int phase = 0; phase < interval * 1000; phase += 1000) {
          var old = run(scenario, phase, interval, false, 12_000);
          var updated = run(scenario, phase, interval, true, 12_000);
          cases.add(old);
          cases.add(updated);
          for (var t : List.of(old, updated)) {
            assertThat(t.maxQueue()).isLessThanOrEqualTo(PlatformPublisher.MAX_PENDING);
            if (scenario != Scenario.FLAPPING) {
              assertThat(t.falseOutages()).as(t.toString()).isZero();
              assertThat(t.falseRecoveries()).as(t.toString()).isZero();
            }
            switch (scenario) {
              case LOST, NO_VIDEO, RTSP_TIMEOUT, FALSE_RECOVERY -> {
                assertThat(t.confirmMs()).isPositive();
                assertThat(t.recoveryMs()).isPositive();
              }
              case ACCESS_AUTH, STREAM_AUTH, HEALTHY -> {
                assertThat(t.accelerated()).isZero();
                assertThat(t.confirmMs()).isNull();
              }
              case PUBLISH_GAP, COLLECTOR_GAP -> {
                assertThat(t.maxObservedGapMs()).isGreaterThan(60_000);
                assertThat(t.confirmMs()).isNull();
                assertThat(t.accelerated()).isZero();
              }
              default -> { }
            }
          }
          if (scenario == Scenario.HEALTHY) assertThat(updated.probes()).isEqualTo(old.probes());
          if (scenario == Scenario.LOST || scenario == Scenario.NO_VIDEO)
            assertThat(updated.confirmMs()).isLessThan(old.confirmMs());
          if (scenario == Scenario.STREAM_AUTH || scenario == Scenario.ACCESS_AUTH)
            assertThat(updated.authAttempts()).isLessThanOrEqualTo(old.authAttempts());
        }
      }
    }
    var report = JSON.createObjectNode()
        .put("scope", "Synthetic observation-start fault timeline, virtual clock, collector confirmation only. No broker, platform processing or real cable timing.")
        .put("protocol", "200 s per trial, fault starts at 40 s + phase, duration 90 s (glitches 5 s), healthy/fast observations 180 ms, link loss 2000 ms, RTSP timeout 8100 ms. Reconnect flicker 2 s every 24 s. Flapping is exploratory.")
        .put("historyScope", "Optional historical physical telemetry replay at observed timestamps. Not a timing comparison or a downstream alarm count.");
    report.set("trials", JSON.valueToTree(cases));
    // Blind spots vary with the error duration plus sleep interval. Retain both
    // regressions and improvements across a contiguous range of cycle lengths.
    var periodic = report.putArray("periodSweep");
    for (int seconds = 9; seconds <= 24; seconds++) {
      if (seconds == 12) continue; // already included above
      for (int interval : new int[] {5, 10}) {
        for (int phase = 0; phase < interval * 1000; phase += 1000) {
          for (boolean adaptive : new boolean[] {false, true}) {
            var row = periodic.addObject().put("periodSeconds", seconds);
            row.set("trial", JSON.valueToTree(
                run(Scenario.FLAPPING, phase, interval, adaptive, seconds * 1000)));
          }
        }
      }
    }
    for (String key : List.of("history", "spot")) {
      String source = System.getProperty("camera.replay." + key);
      if (source != null) report.set(key, JSON.valueToTree(replayHistory(Path.of(source))));
    }
    String out = System.getProperty("camera.replay.output");
    if (out != null) JSON.writerWithDefaultPrettyPrinter().writeValue(Path.of(out).toFile(), report);
  }
}
