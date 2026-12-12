package io.capyiot.alarm.fault;

import java.time.*;
import java.util.*;

/**
 * Matches direct dependencies and corroborated two-hop failures in one park. No clock, I/O,
 * work orders or probability estimates. A topology window is never a message delay budget.
 */
final class NetworkCorrelation {
  static final String LOSS = "DEVICE_CONNECTION_LOST";
  static final String MOVED = "故障期间上联关系变化或存在多条记录，请核实接线";
  static final String DELAYED = "上报延迟超出自动关联范围，请核实采集时间";
  static final String CONFLICT = "存在多个上游异常或级联故障，请人工核查";

  record Fact(String id, String device, String type, Instant started, Instant received,
              Instant recovered, long version, String owner, boolean automaticRoot, boolean vetoed) {
    boolean available() {
      return owner == null && recovered == null;
    }
  }

  record Edge(String id, String parent, String child, String port, long version,
              Instant from, Instant until) {
    boolean overlaps(Instant first, Instant last) {
      return !from.isAfter(last) && (until == null || until.isAfter(first));
    }

    boolean covers(Instant first, Instant last) {
      return !from.isAfter(first) && (until == null || until.isAfter(last));
    }

    Map<String,Object> evidence(Fact root, Fact downstream) {
      var proof = new LinkedHashMap<String,Object>();
      proof.put("relationId", id);
      proof.put("upstreamSwitchId", parent);
      proof.put("downstreamDeviceId", child);
      proof.put("upstreamPortRef", port);
      proof.put("version", version);
      proof.put("validFrom", from.toString());
      proof.put("validTo", until == null ? null : until.toString());
      proof.put("rootObservedAt", root.started.toString());
      proof.put("downstreamObservedAt", downstream.started.toString());
      proof.put("deltaSeconds", Duration.between(root.started, downstream.started).toMillis() / 1000.0);
      proof.put("rootAnomalyType", root.type);
      return proof;
    }
  }

  record Member(Fact fact, Edge edge, Fact relay) {
    Member(Fact fact, Edge edge) {
      this(fact, edge, null);
    }

    Map<String, Object> evidence(Fact root) {
      // Persist one actual hop per member, never an invented root-to-camera cable.
      var hop = edge.evidence(relay == null ? root : relay, fact);
      if (relay != null) hop.put("depth", 2);
      return hop;
    }
  }
  record Clue(Fact fact, String reason) {}
  record Plan(Fact root, List<Member> additions, List<Clue> clues) {}

  private final Duration window;
  private final Duration lateness;

  NetworkCorrelation(long windowSeconds, long latenessSeconds) {
    if (windowSeconds < 1 || latenessSeconds < 0) throw new IllegalArgumentException("Invalid correlation limits");
    window = Duration.ofSeconds(windowSeconds);
    lateness = Duration.ofSeconds(latenessSeconds);
  }

  private boolean late(Fact value) {
    return Duration.between(value.started, value.received).compareTo(lateness) > 0;
  }

  List<Plan> match(List<Fact> facts, List<Edge> history) {
    var byChild = new HashMap<String,List<Edge>>();
    var switches = new HashSet<String>();
    for (var edge : history) {
      if (edge.child.equals(edge.parent)) continue;
      byChild.computeIfAbsent(edge.child, k -> new ArrayList<>()).add(edge);
      switches.add(edge.parent);
    }
    var roots = new HashMap<String,List<Fact>>();
    var trunkOwners = new HashSet<String>();
    for (var fact : facts)
      if (fact.automaticRoot && !fact.vetoed && fact.recovered == null && "SWITCH_DEVICE_ERROR".equals(fact.type))
        trunkOwners.add(fact.owner);
    for (var fact : facts) {
      if (!switches.contains(fact.device) || fact.vetoed) continue;
      // An already linked relay can explain a late leaf, but cannot start a second incident.
      boolean linkedRelay = fact.owner != null && trunkOwners.contains(fact.owner)
          && fact.recovered == null && LOSS.equals(fact.type);
      if (!(fact.automaticRoot || fact.available() || linkedRelay)) continue;
      if (!Set.of(LOSS, "SWITCH_OVERHEAT", "SWITCH_DEVICE_ERROR").contains(fact.type)) continue;
      roots.computeIfAbsent(fact.device, k -> new ArrayList<>()).add(fact);
    }

    var added = new LinkedHashMap<Fact,List<Member>>();
    var clues = new LinkedHashMap<Fact,List<Clue>>();
    for (var child : facts) {
      if (!child.available() || child.vetoed || !LOSS.equals(child.type)) continue;
      var edges = byChild.getOrDefault(child.device, List.of());
      var candidates = new LinkedHashSet<Fact>();
      for (var edge : edges) {
        for (var root : roots.getOrDefault(edge.parent, List.of())) {
          if (Duration.between(root.started, child.started).abs().compareTo(window) > 0) continue;
          if (root.recovered != null && !child.started.isBefore(root.recovered)) continue;
          if (edge.overlaps(earlier(root, child), later(root, child))) candidates.add(root);
        }
      }
      for (var root : candidates) {
        var first = earlier(root, child);
        var last = later(root, child);
        var path = edges.stream().filter(e -> e.overlaps(first, last)).toList();
        String reason = null;
        if (candidates.size() > 1 || roots.containsKey(child.device)) reason = CONFLICT;
        else if (path.size() != 1 || !path.getFirst().covers(first, last)) reason = MOVED;
        else if (late(root) || late(child)) reason = DELAYED;
        if (reason != null) clues.computeIfAbsent(root, k -> new ArrayList<>()).add(new Clue(child, reason));
        else added.computeIfAbsent(root, k -> new ArrayList<>()).add(new Member(child, path.getFirst()));
      }
    }

    joinBranches(roots, byChild, added, clues);
    var plans = new ArrayList<Plan>();
    for (var root : facts) {
      if (root.owner != null && !root.automaticRoot) continue;
      var members = added.getOrDefault(root, List.of());
      var hints = clues.getOrDefault(root, List.of());
      if (members.isEmpty() && hints.isEmpty()) continue;
      if (!root.automaticRoot && members.stream().map(m -> m.fact.device).distinct().count() < 2) continue;
      plans.add(new Plan(root, List.copyOf(members), List.copyOf(hints)));
    }
    return List.copyOf(plans);
  }

  private record Branch(Fact relay, Edge trunk, List<Member> leaves) {}

  /**
   * A local equipment error is stronger than simultaneous reachability loss. Require
   * independent branches and an observed relay outage on every indirect path. Resolve
   * from the original direct matches, so this is bounded to two hops even in a cycle.
   */
  private void joinBranches(Map<String,List<Fact>> roots, Map<String,List<Edge>> byChild,
                            Map<Fact,List<Member>> added, Map<Fact,List<Clue>> clues) {
    var branches = new LinkedHashMap<Fact,List<Branch>>();
    for (var entry : added.entrySet()) {
      Fact relay = entry.getKey();
      if (!LOSS.equals(relay.type) || relay.automaticRoot || relay.recovered != null
          || roots.get(relay.device).size() != 1) continue;
      // Inspect every historical parent, then prove uniqueness across the full interval.
      for (var trunk : byChild.getOrDefault(relay.device, List.of())) {
        var upstream = roots.getOrDefault(trunk.parent, List.of());
        if (upstream.size() != 1) continue;
        Fact root = upstream.getFirst();
        if (!"SWITCH_DEVICE_ERROR".equals(root.type) || root.recovered != null || late(root)
            || relay.owner != null && !relay.owner.equals(root.owner)) continue;
        if (entry.getValue().stream().allMatch(leaf -> stable(root, relay, trunk, leaf, byChild))) {
          branches.computeIfAbsent(root, k -> new ArrayList<>())
              .add(new Branch(relay, trunk, entry.getValue()));
        }
      }
    }
    branches.forEach((root, paths) -> {
      int count = added.getOrDefault(root, List.of()).size() + paths.size();
      if (!root.automaticRoot && count < 2) return;
      var members = added.computeIfAbsent(root, k -> new ArrayList<>());
      var hints = clues.computeIfAbsent(root, k -> new ArrayList<>());
      for (var branch : paths) {
        var relay = branch.relay;
        added.remove(relay);
        hints.removeIf(clue -> clue.fact.equals(relay));
        if (relay.available()) members.add(new Member(relay, branch.trunk));
        for (var leaf : branch.leaves) members.add(new Member(leaf.fact, leaf.edge, relay));
        hints.addAll(clues.getOrDefault(relay, List.of()));
        clues.remove(relay);
      }
    });
  }

  private boolean stable(Fact root, Fact relay, Edge trunk, Member leaf, Map<String,List<Edge>> byChild) {
    Instant first = earlier(root, relay), last = later(root, relay);
    if (leaf.fact.started.isBefore(first)) first = leaf.fact.started;
    if (leaf.fact.started.isAfter(last)) last = leaf.fact.started;
    for (var edge : byChild.getOrDefault(root.device, List.of()))
      if (edge.parent.equals(relay.device) && edge.overlaps(first, last)) return false;
    return Duration.between(first, last).compareTo(window) <= 0
        && uninterrupted(trunk, first, last, byChild)
        && uninterrupted(leaf.edge, first, last, byChild);
  }

  private boolean uninterrupted(Edge edge, Instant first, Instant last, Map<String,List<Edge>> byChild) {
    return edge.covers(first, last) && byChild.get(edge.child).stream()
        .filter(e -> e.overlaps(first, last)).limit(2).count() == 1;
  }

  private static Instant earlier(Fact a, Fact b) {
    return a.started.isBefore(b.started) ? a.started : b.started;
  }

  private static Instant later(Fact a, Fact b) {
    return a.started.isAfter(b.started) ? a.started : b.started;
  }
}
