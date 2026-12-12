package io.capyiot.alarm.fault;

import static io.capyiot.alarm.fault.NetworkCorrelation.*;
import static org.junit.jupiter.api.Assertions.*;

import java.time.Instant;
import java.util.*;
import org.junit.jupiter.api.Test;

class NetworkCorrelationTest {
  private static final Instant ZERO = Instant.parse("2026-04-01T00:00:00Z");
  private final NetworkCorrelation rules = new NetworkCorrelation(120, 300);

  private Fact loss(String device, long started, long delay) {
    var onset = ZERO.plusSeconds(started);
    return new Fact(device, device, LOSS, onset, onset.plusSeconds(delay), null, 1, null, false, false);
  }

  private Edge cable(String child) {
    return new Edge("wire-" + child, "s", child, "p", 7L, ZERO.minusSeconds(120), null);
  }

  @Test
  void edgesHaveToSpanBothOnsetsButArrivalTimeIsAnIndependentBound() {
    var root = loss("s", 0, 0);
    var early = loss("a", -120, 300);
    var late = loss("b", 120, 0);
    var stale = loss("c", 2, 301);
    var outside = loss("d", 121, 0);
    var plan = rules.match(List.of(late, outside, stale, root, early),
        List.of(cable("a"), cable("b"), cable("c"), cable("d"))).getFirst();
    assertEquals(List.of(late, early), plan.additions().stream().map(Member::fact).toList());
    assertEquals(List.of(new Clue(stale, DELAYED)), plan.clues());
    var proof = cable("a").evidence(root, early);
    assertEquals(-120.0, proof.get("deltaSeconds"));
    assertEquals(7L, proof.get("version"));
  }

  @Test
  void noAutomaticSelectionBetweenCompetingPathsOrUpstreamSymptoms() {
    var root = loss("s", 0, 0);
    var child = loss("a", 2, 0);
    var second = loss("b", 1, 0);
    var rival = new Fact("heat", "s", "SWITCH_OVERHEAT", ZERO, ZERO, null, 0, null, false, false);
    var competing = new Edge("other", "t", "a", "q", 3, ZERO.plusSeconds(2), null);
    assertTrue(rules.match(List.of(root, child, second), List.of(cable("a"), competing, cable("b"))).isEmpty());
    assertTrue(rules.match(List.of(root, rival, child, second), List.of(cable("a"), cable("b"))).isEmpty());
  }

  @Test
  void relayProofUsesAdjacentObservationsAndRequiresTwoAffectedBranches() {
    var local = new Fact("error", "s", "SWITCH_DEVICE_ERROR", ZERO, ZERO, null, 1, null, false, false);
    var relay = loss("t", 2, 0);
    var camera = loss("camera", 7, 0);
    var direct = loss("direct", 5, 0);
    var leaf = new Edge("down", "t", "camera", "port", 9, ZERO, null);
    var edges = List.of(cable("t"), leaf, cable("direct"));
    var plan = rules.match(List.of(local, relay, camera, direct), edges).getFirst();
    assertEquals(local, plan.root());
    assertEquals(3, plan.additions().size());
    assertTrue(plan.clues().isEmpty());
    var proof = plan.additions().stream().filter(m -> m.fact().equals(camera))
        .findFirst().orElseThrow().evidence(local);
    assertEquals("t", proof.get("upstreamSwitchId"));
    assertEquals(5.0, proof.get("deltaSeconds"));
    assertEquals(2, proof.get("depth"));
    assertTrue(rules.match(List.of(local, relay, camera), edges).isEmpty());
    assertTrue(rules.match(List.of(loss("s", 0, 0), relay, camera, direct), edges).isEmpty());
    // A contradiction anywhere on the path or outside the overall time window prevents promotion.
    var reversed = new Edge("reverse", "t", "s", "other", 1, ZERO, null);
    assertTrue(rules.match(List.of(local, relay, camera, direct),
        List.of(cable("t"), leaf, cable("direct"), reversed)).isEmpty());
    assertTrue(rules.match(List.of(local, relay, loss("camera", 121, 0), direct), edges).isEmpty());
  }

  @Test
  void recoveredEpisodeEndsBeforeNewSymptomsAtTheSameTimestamp() {
    var prior = new Fact("s", "s", LOSS, ZERO, ZERO, ZERO.plusSeconds(5), 2, "inc", true, false);
    assertTrue(rules.match(List.of(prior, loss("a", 5, 0)), List.of(cable("a"))).isEmpty());
    assertEquals(1, rules.match(List.of(prior, loss("a", 4, 50)), List.of(cable("a"))).size());
  }

  @Test
  void noAutomaticReassignmentOfOwnedOrRecoveredAnomalies() {
    var existing = new Fact("s", "s", LOSS, ZERO, ZERO, null, 1, "inc", true, false);
    var assigned = new Fact("a", "a", LOSS, ZERO, ZERO, null, 1, "other", false, false);
    var resolved = new Fact("b", "b", LOSS, ZERO, ZERO, ZERO.plusSeconds(2), 1, null, false, false);
    var late = loss("c", 1, 2);
    var plan = rules.match(List.of(existing, assigned, resolved, late),
        List.of(cable("a"), cable("b"), cable("c"))).getFirst();
    assertEquals(List.of(new Member(late, cable("c"))), plan.additions());
    var vetoed = new Fact("s", "s", LOSS, ZERO, ZERO, null, 1, null, false, true);
    assertTrue(rules.match(List.of(vetoed, late, loss("a", 2, 0)),
        List.of(cable("c"), cable("a"))).isEmpty());
  }
}
