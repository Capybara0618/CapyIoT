package io.capyiot.alarm.fault;

import java.time.*;
import java.util.*;

/**
 * Matches direct dependencies and corroborated cascades in one park. No clock, I/O,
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

  record Member(Fact fact, Edge edge, Fact relay, int depth) {
    Member(Fact fact, Edge edge) {
      this(fact, edge, null, 1);
    }

    Member(Fact fact, Edge edge, Fact relay) {
      this(fact, edge, relay, 2);
    }

    Map<String, Object> evidence(Fact root) {
      // Persist one actual hop per member, never an invented root-to-camera cable.
      var hop = edge.evidence(relay == null ? root : relay, fact);
      if (relay != null) hop.put("depth", depth);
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
    return Duration.between(value.started, value.received).abs().compareTo(lateness) > 0;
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

  static final int MAX_HOPS = 3;
  private record Branch(List<Member> path, List<Member> leaves) {}

  /**
   * A local equipment error is stronger than simultaneous reachability loss. Require
   * independent branches and an observed relay outage on every indirect path. Resolve
   * from original direct matches only. A camera and two relays sharing the same first
   * hop count as one affected branch. Older incidents retain ownership of every member.
   */
  private void joinBranches(Map<String,List<Fact>> roots, Map<String,List<Edge>> byChild,
                            Map<Fact,List<Member>> added, Map<Fact,List<Clue>> clues) {
    var branches = new LinkedHashMap<Fact,List<Branch>>();
    for (var entry : added.entrySet()) {
      ascend(entry.getKey(), List.of(), entry.getValue(), roots, byChild, branches);
    }
    branches.forEach((root, paths) -> {
      var direct = new HashSet<String>();
      for (var child : added.getOrDefault(root, List.of())) direct.add(child.fact.device);
      for (var path : paths) direct.add(path.path.getFirst().fact.device);
      if (!root.automaticRoot && direct.size() < 2) return;
      var members = added.computeIfAbsent(root, k -> new ArrayList<>());
      var hints = clues.computeIfAbsent(root, k -> new ArrayList<>());
      var assigned = new HashSet<Fact>();
      for (var branch : paths) {
        Fact parent = root;
        int depth = 0;
        for (var hop : branch.path) {
          depth++;
          var relay = hop.fact;
          if (assigned.add(relay)) {
            added.remove(relay);
            if (relay.available()) members.add(new Member(relay, hop.edge, depth == 1 ? null : parent, depth));
            hints.addAll(clues.getOrDefault(relay, List.of()));
            clues.remove(relay);
          }
          parent = relay;
        }
        for (var leaf : branch.leaves) members.add(new Member(leaf.fact, leaf.edge, parent, depth + 1));
      }
      hints.removeIf(clue -> assigned.contains(clue.fact));
    });
  }

  private void ascend(Fact relay, List<Member> tail, List<Member> leaves,
                      Map<String,List<Fact>> roots, Map<String,List<Edge>> byChild,
                      Map<Fact,List<Branch>> branches) {
    if (tail.size() >= MAX_HOPS - 1 || !LOSS.equals(relay.type) || relay.automaticRoot
        || relay.recovered != null || late(relay) || roots.get(relay.device).size() != 1
        || tail.stream().anyMatch(m -> m.fact.device.equals(relay.device))) return;
    for (var edge : byChild.getOrDefault(relay.device, List.of())) {
      // Prune old wiring before following parent links. Ambiguity at a relay's own
      // onset alone suffices to stop; the full interval is checked on the final path.
      if (!edge.covers(relay.started, relay.started)) continue;
      if (!uninterrupted(edge, relay.started, relay.started, byChild)) return;
      var upstream = roots.getOrDefault(edge.parent, List.of());
      if (upstream.size() != 1) continue;
      Fact parent = upstream.getFirst();
      var path = new ArrayList<Member>();
      path.add(new Member(relay, edge));
      path.addAll(tail);
      if (LOSS.equals(parent.type)) {
        ascend(parent, path, leaves, roots, byChild, branches);
      } else if ("SWITCH_DEVICE_ERROR".equals(parent.type) && parent.recovered == null && !late(parent)
          && path.stream().allMatch(m -> m.fact.owner == null || m.fact.owner.equals(parent.owner))
          && leaves.stream().allMatch(leaf -> stable(parent, path, leaf, byChild))) {
        branches.computeIfAbsent(parent, k -> new ArrayList<>()).add(new Branch(path, leaves));
      }
    }
  }

  private boolean stable(Fact root, List<Member> path, Member leaf, Map<String,List<Edge>> byChild) {
    Instant first = earlier(root, leaf.fact), last = later(root, leaf.fact);
    for (var hop : path) {
      if (hop.fact.started.isBefore(first)) first = hop.fact.started;
      if (hop.fact.started.isAfter(last)) last = hop.fact.started;
    }
    for (var edge : byChild.getOrDefault(root.device, List.of()))
      if (edge.overlaps(first, last) && path.stream().anyMatch(hop -> edge.parent.equals(hop.fact.device)))
        return false;
    if (Duration.between(first, last).compareTo(window) > 0) return false;
    for (var hop : path) if (!uninterrupted(hop.edge, first, last, byChild)) return false;
    return uninterrupted(leaf.edge, first, last, byChild);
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
