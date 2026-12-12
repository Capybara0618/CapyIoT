package io.capyiot.alarm.fault;

import java.time.*;
import java.util.*;

/**
 * Matches direct network dependencies only. Input is one park's snapshot. No clock, I/O,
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

  record Member(Fact fact, Edge edge) {}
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
    for (var fact : facts) {
      if (!switches.contains(fact.device) || fact.vetoed || !(fact.automaticRoot || fact.available())) continue;
      if (!Set.of(LOSS, "SWITCH_OVERHEAT", "SWITCH_DEVICE_ERROR").contains(fact.type)) continue;
      roots.computeIfAbsent(fact.device, k -> new ArrayList<>()).add(fact);
    }

    var added = new LinkedHashMap<Fact,List<Member>>();
    var clues = new LinkedHashMap<Fact,List<Clue>>();
    for (var child : facts) {
      if (!child.available() || !LOSS.equals(child.type)) continue;
      var edges = byChild.getOrDefault(child.device, List.of());
      var candidates = new LinkedHashSet<Fact>();
      for (var edge : edges) {
        for (var root : roots.getOrDefault(edge.parent, List.of())) {
          if (Duration.between(root.started, child.started).abs().compareTo(window) > 0) continue;
          if (root.recovered != null && child.started.isAfter(root.recovered)) continue;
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

    var plans = new ArrayList<Plan>();
    for (var root : facts) {
      var members = added.getOrDefault(root, List.of());
      var hints = clues.getOrDefault(root, List.of());
      if (members.isEmpty() && hints.isEmpty()) continue;
      if (!root.automaticRoot && members.stream().map(m -> m.fact.device).distinct().count() < 2) continue;
      plans.add(new Plan(root, List.copyOf(members), List.copyOf(hints)));
    }
    return List.copyOf(plans);
  }

  private static Instant earlier(Fact a, Fact b) {
    return a.started.isBefore(b.started) ? a.started : b.started;
  }

  private static Instant later(Fact a, Fact b) {
    return a.started.isAfter(b.started) ? a.started : b.started;
  }
}
