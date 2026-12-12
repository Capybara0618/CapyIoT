package io.capyiot.collector;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** Frozen synthetic samples and transport failures. Results are rounds, not field latencies. */
final class ReliabilityReplayTest {
  private static final ObjectMapper JSON = new ObjectMapper();
  private static final Instant START = Instant.parse("2026-01-01T00:00:00Z");
  private final List<Trial> cases = new ArrayList<>();
  @TempDir Path temp;

  record Trial(String kind, String name, Object input, Object expected, Object actual,
               Object detail, boolean passed) {}

  @Test
  void compareFrozenInputs() throws Exception {
    samples("start", "GGG", "?GG");
    samples("restore-access-and-video", "DDDGGG", "??D?GG");
    samples("isolated-access-failure", "GGGDGG", "?GG??G");
    samples("failed-recovery", "GGGDDGDDD", "?GG?????D");
    samples("video-loss-only", "GGGNNNGG", "?GGvvNvG");
    samples("video-gap", "GGGNGG", "?GGvvG");
    samples("access-auth-and-identity", "AGGXGG", "A?GX?G");
    samples("stream-auth", "GGGPGG", "?GGPvG");
    samples("video-loss-at-start", "NNN", "?vN");
    samples("stale-pair", "GGG", "??G", 0, 65, 75);

    media("first-packet-then-silence", "UNAVAILABLE", 400);
    media("repeated-packet", "UNAVAILABLE", 21, 21, 21);
    media("forward-progress", "AVAILABLE", 1, 2);
    media("wraparound", "AVAILABLE", 65535, 0);

    delivery("ack-lost", "GNG", List.of("1", "2", "3"),
        at(0, Fault.ACK_LOST), at(10), at(20));
    delivery("renewal-failure", "GDGG", List.of("1", "", "2,3", "4"),
        at(0), at(845, Fault.DENIED), at(855), at(865));
    delivery("disconnected-before-send", "GDG", List.of("1", "2", "3"),
        at(0), at(10, Fault.DISCONNECTED), at(20));
    delivery("short-outage-with-transitions", "GDNG", List.of("", "", "", "1,2,3,4"),
        at(0, Fault.UNSENT), at(5, Fault.UNSENT), at(10, Fault.UNSENT), at(15));
    delivery("expired-before-retry", "DG", List.of("", "2"),
        at(0, Fault.UNSENT), at(35));
    delivery("expired-while-authorizing", "DG", List.of("", "2"),
        at(0, Fault.SLOW_SESSION), at(40));

    var failed = cases.stream().filter(c -> !c.passed()).map(Trial::name).toList();
    var path = Path.of("target", "reliability-replay.json");
    Files.createDirectories(path.getParent());
    JSON.writerWithDefaultPrettyPrinter().writeValue(path.toFile(),
        Map.of("schema", "collector-replay-v1", "source", "synthetic", "cases", cases,
               "total", cases.size(), "passed", cases.size() - failed.size(), "failed", failed));
    if (!Boolean.getBoolean("capyiot.replay.recordOnly")) assertThat(failed).isEmpty();
  }

  private void samples(String name, String inputs, String expected, int... seconds) {
    var gate = new CameraEvidence();
    var raw = new ArrayList<Object>();
    var actual = new ArrayList<String>();
    var wanted = new ArrayList<String>();
    assertThat(inputs).hasSize(expected.length());
    for (int i = 0; i < inputs.length(); i++) {
      int time = seconds.length == 0 ? i * 10 : seconds[i];
      var sample = observation(inputs.charAt(i));
      raw.add(Map.of("atSeconds", time, "sample", pair(sample)));
      actual.add(pair(gate.accept(sample, START.plusSeconds(time))));
      wanted.add(pair(observation(expected.charAt(i))));
    }
    cases.add(new Trial("decision", name, raw, wanted, actual, "one result per observation", wanted.equals(actual)));
  }

  private static String pair(CameraProbe.Result result) {
    return result.access() + "/" + result.stream();
  }

  private static CameraProbe.Result observation(char code) {
    String access = switch (code) {
      case 'G', 'N', 'v', 'P' -> "AVAILABLE";
      case 'D' -> "UNREACHABLE";
      case 'A' -> "AUTH_FAILED";
      case 'X' -> "ERROR";
      case '?' -> "VERIFYING";
      default -> throw new AssertionError(code);
    };
    String stream = switch (code) {
      case 'G' -> "AVAILABLE";
      case 'N' -> "UNAVAILABLE";
      case 'v' -> "VERIFYING";
      case 'P' -> "AUTH_FAILED";
      default -> "NOT_CHECKED";
    };
    return new CameraProbe.Result(access, stream, null, null, access.equals("AVAILABLE") ? "TEST" : null);
  }

  private void media(String name, String expected, int... sequences) throws Exception {
    String actual = RtspProbeTest.replay(temp, sequences);
    cases.add(new Trial("rtp", name, sequences, expected, actual, "loopback RTSP/TCP", expected.equals(actual)));
  }

  enum Fault { NONE, UNSENT, ACK_LOST, DENIED, DISCONNECTED, SLOW_SESSION }
  record Step(int atSeconds, Fault fault) {}
  private static Step at(int second) { return at(second, Fault.NONE); }
  private static Step at(int second, Fault fault) { return new Step(second, fault); }

  /** Index denotes the input observation, not a sequence assigned by a publisher. */
  private void delivery(String name, String samples, List<String> expected, Step... steps) throws Exception {
    var link = new ScriptedLink();
    var firstSeen = new ArrayList<String>();
    var input = new ArrayList<Object>();
    var attempts = new ArrayList<List<Integer>>();
    assertThat(steps).hasSize(samples.length());
    try (var publisher = new PlatformPublisher("fixture", "local", link, link)) {
      for (int i = 0; i < steps.length; i++) {
        var step = steps[i];
        link.now = START.plusSeconds(step.atSeconds());
        link.fault = step.fault();
        if (step.fault() == Fault.DISCONNECTED) link.connected = false;
        var sample = observation(samples.charAt(i));
        link.expectedSamples.put(link.now, sample);
        var sent = new ArrayList<Integer>();
        attempts.add(sent);
        link.attempts = sent;
        link.arrived.clear();
        input.add(Map.of("step", step, "sample", pair(sample)));
        try {
          publisher.report(sample, link.now);
        } catch (InjectedLoss ignored) {
          // The scheduler moves on to the next sample after a failed send.
        } catch (IOException disconnected) {
          if (step.fault() != Fault.DISCONNECTED ||
              !"PLATFORM_RECONNECT_REQUIRED".equals(disconnected.getMessage())) throw disconnected;
        }
        firstSeen.add(String.join(",", link.arrived));
      }
    }
    cases.add(new Trial("delivery", name, input, expected, firstSeen,
        Map.of("unit", "first received input indices by cycle", "attempts", attempts,
               "sessions", link.sessions, "connections", link.connections), firstSeen.equals(expected)));
  }

  static final class InjectedLoss extends IOException {}

  static final class ScriptedLink extends Clock implements PlatformLink {
    private final Map<Instant,CameraProbe.Result> expectedSamples = new java.util.LinkedHashMap<>();
    private final Map<Instant, JsonNode> attempted = new HashMap<>();
    private final Map<String, JsonNode> received = new HashMap<>();
    private final List<String> arrived = new ArrayList<>();
    private List<Integer> attempts;
    private Instant now;
    private Fault fault;
    private boolean connected;
    private int sessions, connections;
    private long lastSequence;

    @Override public ZoneId getZone() { return ZoneOffset.UTC; }
    @Override public Clock withZone(ZoneId zone) { return Clock.fixed(now, zone); }
    @Override public Instant instant() { return now; }
    @Override public Instant authorize(String session) throws Exception {
      sessions++;
      if (fault == Fault.DENIED) throw new InjectedLoss();
      if (fault == Fault.SLOW_SESSION) now = now.plusSeconds(31);
      return now.plusSeconds(900);
    }
    @Override public void connect() { connections++; connected = true; }
    @Override public boolean connected() { return connected; }
    @Override public void close() { connected = false; }

    @Override public void publish(String topic, byte[] body) throws Exception {
      assertThat(connected).isTrue();
      var data = JSON.readTree(body);
      var time = Instant.parse(data.path("occurredAt").asText());
      int index = new ArrayList<>(expectedSamples.keySet()).indexOf(time) + 1;
      assertThat(index).isPositive();
      var expected = expectedSamples.get(time);
      assertThat(data.at("/payload/deviceAccess").asText()).isEqualTo(expected.access());
      assertThat(data.at("/payload/streamStatus").asText()).isEqualTo(expected.stream());
      JsonNode original = attempted.putIfAbsent(time, data);
      if (original != null) assertThat(data).isEqualTo(original);
      attempts.add(index);
      if (fault == Fault.UNSENT) throw new InjectedLoss();
      var previous = received.putIfAbsent(data.path("eventId").asText(), data);
      if (previous == null) {
        assertThat(data.path("sequence").asLong()).isGreaterThan(lastSequence);
        lastSequence = data.path("sequence").asLong();
        arrived.add(Integer.toString(index));
      } else {
        assertThat(data).isEqualTo(previous);
      }
      if (fault == Fault.ACK_LOST) throw new InjectedLoss();
    }
  }
}
