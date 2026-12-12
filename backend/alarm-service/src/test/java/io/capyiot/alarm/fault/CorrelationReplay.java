package io.capyiot.alarm.fault;

import static io.capyiot.alarm.fault.FaultProtocolIntegrationTest.actor;
import static org.mockito.Mockito.*;

import com.fasterxml.jackson.databind.node.ObjectNode;
import io.capyiot.contract.CameraReport;
import io.capyiot.contract.internal.WorkOrderApi;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.time.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import org.mockito.stubbing.Answer;

/**
 * Shared test fixture for the baseline and current code. Calls the real fault service and MySQL.
 * Only the historical topology provider and work order authority are test doubles.
 * Each row is labelled independently of the production rules. No result is used to label another.
 */
final class CorrelationReplay {
  private static final String PARK = "PARK-A";
  private static final Instant ZERO = Instant.parse("2026-10-01T00:00:00Z");
  private final FaultProtocolIntegrationTest f;
  private final AtomicReference<Runnable> onRead = new AtomicReference<>();
  private final AtomicInteger reads = new AtomicInteger();
  private final AtomicInteger returned = new AtomicInteger();

  CorrelationReplay(FaultProtocolIntegrationTest fixture) {
    f = fixture;
  }

  // s,t,u are switches, remaining aliases are cameras. Topology sab@0:90 means s -> a,b
  // for [0,90). Event a:4:20 occurred at 4s and was received at 20s. Prefixes h/e mean
  // switch heat/error, v/f/q stream loss/auth failure/verifying, + recovery, % new cycle.
  // Repeated tokens are the very same event. Semicolons are review checkpoints.
  // In a label each group starts with the expected upstream. A single letter is independent.
  record Scenario(String suite, String name, String edges, String arrivals, String labels) {}

  static List<Scenario> scenarios() {
    return List.of(
        new Scenario("dev", "third-camera", "sabc", "s a b;c:5", "sab;sabc"),
        new Scenario("dev", "reject-retry", "sab", "s a b;reject", "sab;s a b"),
        new Scenario("dev", "one-pair", "sa", "s a", "s a"),
        new Scenario("dev", "recent-unrelated", "sab", "t:301 s a b", "t sab"),
        new Scenario("dev", "topology-after", "sab@-10:5 tb@5:50", "s a:1 b:7", "s a b"),
        new Scenario("dev", "root-error", "sab", "es a:2 b:20", "sab"),
        new Scenario("dev", "old-session", "sab", "+b:20 s a b", "s a"),
        new Scenario("dev", "switch-only", "sabc", "s", "s"),
        new Scenario("dev", "video-check", "sa", "qa", "-"),
        new Scenario("dev", "two-roots", "sab tcd", "s a t b c d", "sab tcd"),
        new Scenario("dev", "delay", "sab", "s a b:3:800", "s a b"),
        new Scenario("dev", "confirmed", "sabc", "s a b;confirm c", "sab;sab c"),

        new Scenario("common", "three-downstream", "sabc", "s:5 a:6 b:19 c:25", "sabc"),
        new Scenario("common", "heat-alarm", "tabc", "a:2 ht:7 c:8", "tac"),
        new Scenario("common", "error-and-unrelated", "sabc td", "es:5 b:6 c:12 d:12", "sbc d"),
        new Scenario("common", "different-branches", "sabcd te", "s a:5 b:6 c:6 d:10 t e", "sabcd t e"),
        new Scenario("common", "asymmetric", "sacde", "a:-90 c:-65 s e:57", "sace"),
        new Scenario("common", "mixed-stream-loss", "sabc", "s va b:8 c:9", "sbc a"),

        new Scenario("late", "two-waves", "sabcd", "s:2 a:4 b:6;d:11;c:7", "sab;sabd;sabcd"),
        new Scenario("late", "earlier-third", "tacd", "t:40 c:42 d:44;a:18:52", "tcd;tacd"),
        new Scenario("late", "batch-of-two", "sabcd", "hs a b;d:2 c:1", "sab;sabcd"),
        new Scenario("late", "old-and-new", "tabc sd", "et:2 a:3 b:4;d:200 c:6:210", "tab;tabc d"),
        new Scenario("late", "replay-third", "sabc", "s a:8 c:17;b:25 b:25;retry", "sac;sabc;sabc"),
        new Scenario("late", "expired-arrival", "sabc", "s a b;c:16:317", "sab;sab c"),

        new Scenario("separate", "adjacent-wings", "sab tcd", "s:1 t:3 a:5 b:8 d:12 c:15", "sab tcd"),
        new Scenario("separate", "newer-first", "sac tbd", "t:180 d:181 b:182 s:2 c:4 a:6", "sac tbd"),
        new Scenario("separate", "older-first", "sabc tde", "s a:2 b:3 c:5 t:300 d:302 e:304", "sabc tde"),
        new Scenario("separate", "partial-groups", "sa tbc ud", "s a t b c u d", "s a tbc u d"),
        new Scenario("separate", "independent-symptoms", "sab tcd uef", "es a b ht c d e f", "sab tcd e f"),
        new Scenario("separate", "late-both", "sabc tdef", "s a b t d e;c:9 f:12", "sab tde;sabc tdef"),

        new Scenario("reorder", "upstream-last", "tabc", "b:6 c:9;a:8 t:2", "b c;tabc"),
        new Scenario("reorder", "duplicate-all", "sabc", "es a c a es c;es a c", "sac;sac"),
        new Scenario("reorder", "recovered-before-loss", "sabc", "s a +b:4 b:1 c:3", "sac"),
        new Scenario("reorder", "recovered-switch", "sab", "a:2 +s:50 b:3 s", "a b"),
        new Scenario("reorder", "out-of-order-onsets", "sabc", "c:85;b:21;s:3 a:60", "c;b c;sabc"),
        new Scenario("reorder", "root-much-later", "sabc", "a b c;es:2:303", "a b c;s a b c"),

        new Scenario("independent", "no-upstream-observation", "sabc", "a b:9 c:13", "a b c"),
        new Scenario("independent", "isolated-device", "sab", "a", "a"),
        new Scenario("independent", "unknown-cabling", "-", "s a b", "s a b"),
        new Scenario("independent", "missing-second-edge", "sa", "s a b c", "s a b c"),
        new Scenario("independent", "distinct-switches", "sa tb uc", "s a t b c", "s a t b c"),
        new Scenario("independent", "contradictory-upstreams", "sa tb sb", "s a b", "s a b"),

        new Scenario("other", "stream-only", "sab", "va vb", "a b"),
        new Scenario("other", "one-drop-one-video", "tab", "t a vb", "t a b"),
        new Scenario("other", "auth-and-no-data", "sabc", "s fa fb", "s"),
        new Scenario("other", "rechecking-stream", "sabc", "s qa qb vc", "s c"),
        new Scenario("other", "auth-after-stream", "sab", "va fa:5 vb fb:7 s", "a b s"),
        new Scenario("other", "missing-samples", "sabc", "hs a;retry", "s a;s a"),

        new Scenario("boundary", "inclusive", "sab", "s a:119 b:120", "sab"),
        new Scenario("boundary", "outside", "sab", "s a:120 b:121", "s a b"),
        new Scenario("boundary", "edge-ended", "sab@-10:6 tb@6:20", "s a:3 b:6", "s a b"),
        new Scenario("boundary", "new-edge-mid-event", "sa tb@-20:4 sb@4:80", "s a:1 b:5", "s a b"),
        new Scenario("boundary", "edge-after-recovery-window", "sab@-10:60 tb@60:200", "s a:2 b:4 c:90", "sab c"),
        new Scenario("boundary", "edge-start-inclusive", "tab@5:9", "t:5 a:5 b:8", "tab"),

        new Scenario("human", "reject-then-replay", "tab", "et a:1 b:3;reject et a:1 b:3", "tab;t a b"),
        new Scenario("human", "rejected-next-cycle", "sab", "s a b;reject retry;+s:30 +a:31 +b:32;%s:60 %a:61 %b:62", "sab;s a b;-;sab"),
        new Scenario("human", "dispatch-protected", "sabcd", "s a b;dispatch c:7 d:12", "sab;sab c d"),
        new Scenario("human", "concurrent-confirmation", "tabc", "t a b;race c:15", "tab;tab c"),
        new Scenario("human", "concurrent-first", "sab", "hs:5 a:8 b:11 parallel", "sab"),
        new Scenario("human", "concurrent-append", "tabcd", "t a b;c:3 d:4 parallel", "tab;tabcd"));
  }

  private record Edge(String parent, String child, Instant from, Instant to) {
    Map<String, Object> row() {
      return Map.of("upstreamSwitchId", parent, "downstreamDeviceId", child,
          "relationId", parent + "-" + child + "-" + from.getEpochSecond(),
          "version", 1L, "validFrom", from, "validTo", to);
    }
  }

  static String id(String alias) {
    return ("stu".contains(alias) ? "sw-" : "mn".contains(alias) ? "nvr-" : "ipc-") + alias;
  }

  void prepare(String wiring) throws Exception {
    f.reset();
    topology(history(wiring));
  }

  private static List<Edge> history(String input) {
    var edges = new ArrayList<Edge>();
    if (!input.equals("-")) for (String wire : input.split(" ")) {
      String[] fields = wire.split("@");
      String[] range = (fields.length == 2 ? fields[1] : "-1000:1000").split(":");
      for (int i = 1; i < fields[0].length(); i++) {
        edges.add(new Edge(id(wire.substring(0, 1)), id(wire.substring(i, i+1)),
            ZERO.plusSeconds(Integer.parseInt(range[0])), ZERO.plusSeconds(Integer.parseInt(range[1]))));
      }
    }
    return edges;
  }

  private void topology(List<Edge> edges) throws Exception {
    reads.set(0);
    returned.set(0);
    onRead.set(null);
    Answer<List<Map<String, Object>>> history = inv -> {
      f.outside();
      reads.incrementAndGet();
      var action = onRead.getAndSet(null);
      if (action != null) action.run();
      Instant from = inv.getArgument(1);
      Instant to = inv.getArguments().length == 2 ? from : inv.getArgument(2);
      var rows = edges.stream().filter(e -> !e.from.isAfter(to) && e.to.isAfter(from))
          .map(Edge::row).toList();
      returned.addAndGet(rows.size());
      return rows;
    };
    doAnswer(history).when(f.devices).networkRelations(eq(PARK), any());
    // The legacy port only offers point-in-time reads. Provide the same history to both ports.
    for (var method : DeviceQueryPort.class.getMethods()) {
      if (method.getName().equals("networkRelations") && method.getParameterCount() == 3)
        method.invoke(doAnswer(history).when(f.devices), eq(PARK), any(Instant.class), any(Instant.class));
    }
  }

  void publish(String token) {
    String[] fields = token.split(":");
    String op = fields[0].substring(0, fields[0].length() - 1);
    String device = id(fields[0].substring(op.length()));
    long offset = fields.length > 1 ? Long.parseLong(fields[1]) : 0;
    long received = fields.length > 2 ? Long.parseLong(fields[2]) : offset;
    String type = switch (op) {
      case "h","e","v","f","q","y","r" -> "DeviceObservationAccepted";
      case "+" -> "DeviceConnectionRestored";
      case "", "%" -> "DeviceConnectionLost";
      default -> throw new IllegalArgumentException(token);
    };
    var event = (ObjectNode) f.connection(device, type, op.equals("+") ? 2 : op.equals("%") ? 3 : 1);
    event.put("eventId", UUID.nameUUIDFromBytes(token.getBytes(StandardCharsets.UTF_8)).toString());
    event.put("occurredAt", ZERO.plusSeconds(offset).toString());
    var body = (ObjectNode) event.get("body");
    body.put("occurredAt", ZERO.plusSeconds(offset).toString())
        .put("receivedAt", ZERO.plusSeconds(received).toString());
    if (type.equals("DeviceObservationAccepted")) {
      body.put("sessionEpoch", 1).put("sequence", offset + 1000);
      var payload = body.putObject("payload").put("resourceType", "DEVICE").put("resourceKey","device");
      if (op.equals("r")) {
        body.put("eventType","STATUS_OBSERVATION").put("streamKey","STATUS/VIDEO_CHANNEL/channel:1/RECORDING_STATUS");
        payload.put("resourceType","VIDEO_CHANNEL").put("resourceKey","channel:1")
            .put("observationType","RECORDING_STATUS").put("quality","GOOD").put("value","NOT_RECORDING");
      } else if (op.equals("e") || op.equals("h")) {
        body.put("eventType","DEVICE_FAULT").put("streamKey","EVENT/DEVICE/device");
        payload.put("faultCode",op.equals("e") ? "SWITCH_DEVICE_ERROR" : "SWITCH_OVERHEAT");
      } else {
        body.put("eventType", CameraReport.TYPE).put("streamKey", CameraReport.STREAM);
        payload.put("collectorId","simulation")
            .put("deviceAccess", op.equals("f") ? "AUTH_FAILED" : "AVAILABLE")
            .put("streamStatus", op.equals("f") ? "NOT_CHECKED" : op.equals("v") ? "UNAVAILABLE"
                : op.equals("y") ? "AUTH_FAILED" : "VERIFYING");
      }
    }
    f.faults.observation(event);
  }

  private String decide(boolean reject, boolean dispatch) {
    String incident = f.store.db.queryForObject(
        "SELECT incident_id FROM incident WHERE status='PENDING_REVIEW'", String.class);
    f.faults.review(actor(), f.key(), incident, new FaultModels.Review(
        reject ? FaultModels.Decision.REJECT : FaultModels.Decision.CONFIRM,
        "现场主管核查", f.version(incident)));
    if (dispatch) {
      var binding = f.binding(incident);
      var reservation = f.gate.reserve(actor(), incident, binding);
      f.state(binding, WorkOrderApi.OperationState.COMMITTED, reservation.reservationId(), "42", 3L);
      f.gate.reconcile(incident);
    }
    return incident;
  }

  private static List<String> labelled(String label) {
    if (label.equals("-")) return List.of();
    return Arrays.stream(label.split(" ")).map(group -> group.charAt(0)
        + Arrays.stream(group.substring(1).split("")).sorted().reduce("",String::concat)).sorted().toList();
  }

  static Set<String> pairs(List<String> groups) {
    var pairs = new TreeSet<String>();
    for (String group : groups) {
      char[] aliases = group.toCharArray();
      Arrays.sort(aliases);
      for (int i = 0; i < aliases.length; i++)
        for (int j = i+1; j < aliases.length; j++) pairs.add("" + aliases[i] + aliases[j]);
    }
    return pairs;
  }

  static String alias(Object id) {
    return id.toString().substring(id.toString().indexOf('-') + 1);
  }

  record Checkpoint(List<String> expected, List<String> actual, Map<String,String> byRoot,
                    List<String> violations, long processingMicros) {}

  private Checkpoint observe(String label, Map<String,String> previous, String decision, boolean reject,
                             boolean dispatch, long started) {
    var violations = new ArrayList<String>();
    var actual = new ArrayList<String>();
    var members = new HashMap<String, List<String>>();
    var byRoot = new TreeMap<String,String>();
    for (var row : f.store.db.queryForList("""
        SELECT a.device_id,l.incident_id FROM anomaly a LEFT JOIN incident_anomaly_link l
          ON l.anomaly_id=a.anomaly_id AND l.unlinked_at IS NULL WHERE a.status='ACTIVE'
        """)) {
      String device = alias(row.get("device_id"));
      if (row.get("incident_id") == null) actual.add(device);
      else members.computeIfAbsent(row.get("incident_id").toString(), k -> new ArrayList<>()).add(device);
    }
    for (var row : f.store.db.queryForList("SELECT * FROM incident")) {
      String incident = row.get("incident_id").toString();
      String status = !incident.equals(decision) ? "PENDING_REVIEW" : reject ? "REJECTED" : dispatch ? "PROCESSING" : "OPEN";
      if (!status.equals(row.get("status")) || !"UNCONFIRMED".equals(row.get("root_cause_status")))
        violations.add("unexpected human decision or cause: " + row.get("status"));
      if ("REJECTED".equals(row.get("status"))) continue;
      String root = alias(row.get("candidate_root_device_id"));
      if (byRoot.put(root, incident) != null) violations.add("multiple incidents for " + root);
      if (previous.containsKey(root) && !incident.equals(previous.get(root))) violations.add("changed incident identity");
      var links = members.getOrDefault(incident, new ArrayList<>());
      if (!links.remove(root)) violations.add("missing root");
      Collections.sort(links);
      actual.add(root + String.join("", links));
    }
    if (decision != null && f.store.db.queryForObject("SELECT COUNT(*) FROM incident WHERE incident_id=?",
        Integer.class, decision) != 1) violations.add("human decision disappeared");
    if (f.store.db.queryForObject("SELECT COUNT(*) FROM incident_work_order_reservation",
        Integer.class) != (dispatch ? 1 : 0)) violations.add("unexpected reservation count");
    if (dispatch && f.store.db.queryForObject("""
        SELECT COUNT(*) FROM incident_work_order_reservation
        WHERE incident_id=? AND status='COMMITTED' AND work_order_id=42
        """, Integer.class, decision) != 1) violations.add("committed dispatch changed");
    Collections.sort(actual);
    var expected = labelled(label);
    if (!actual.equals(expected)) violations.add("partition or root mismatch");
    return new Checkpoint(expected, actual, byRoot, violations, (System.nanoTime()-started)/1000);
  }

  record Result(Scenario scenario, List<Checkpoint> timeline, String outcome, int tp, int fp, int fn,
                boolean independentMerged, int historyRequests, int historyRows) {}

  private Result execute(Scenario scenario) {
    var timeline = new ArrayList<Checkpoint>();
    String error = null;
    try {
      f.reset();
      topology(history(scenario.edges));
      var phases = scenario.arrivals.split(";");
      var labels = scenario.labels.split(";");
      if (phases.length != labels.length) throw new IllegalArgumentException("Invalid checkpoints");
      var decided = new AtomicReference<String>();
      boolean rejected = false, dispatched = false;
      Map<String,String> previous = Map.of();
      for (int i=0; i<phases.length; i++) {
        boolean parallel = false;
        for (String op : phases[i].split(" ")) {
          switch (op) {
            case "retry" -> {}
            case "parallel" -> parallel = true;
            case "reject","confirm","dispatch" -> {
              rejected = op.equals("reject");
              dispatched = op.equals("dispatch");
              decided.set(decide(rejected, dispatched));
            }
            case "race" -> onRead.set(() -> decided.set(decide(false, false)));
            default -> publish(op);
          }
        }
        long started = System.nanoTime();
        if (parallel) {
          var first = CompletableFuture.runAsync(() -> f.faults.correlate(PARK));
          var second = CompletableFuture.runAsync(() -> f.faults.correlate(PARK));
          CompletableFuture.allOf(first, second).get(30, TimeUnit.SECONDS);
        } else f.faults.correlate(PARK);
        var checkpoint = observe(labels[i], previous, decided.get(), rejected, dispatched, started);
        if (onRead.get() != null) checkpoint.violations.add("concurrent decision not exercised");
        if (checkpoint.processingMicros > 30_000_000) checkpoint.violations.add("timeout");
        previous = checkpoint.byRoot;
        timeline.add(checkpoint);
      }
    } catch (Exception | AssertionError failure) {
      error = failure.getClass().getSimpleName() + ": " + failure.getMessage();
    }
    var gold = labelled(scenario.labels.substring(scenario.labels.lastIndexOf(';') + 1));
    var actual = timeline.isEmpty() || error != null ? List.<String>of() : timeline.getLast().actual;
    var predicted = pairs(actual);
    var expected = pairs(gold);
    int truePositive = (int) predicted.stream().filter(expected::contains).count();
    boolean independentMerged = gold.stream().filter(s -> s.length()==1)
        .anyMatch(a -> actual.stream().anyMatch(g -> g.length() > 1 && g.contains(a)));
    String outcome = error != null ? "ERROR: " + error :
        timeline.stream().anyMatch(c -> !c.violations.isEmpty()) ? "FAIL" : "PASS";
    return new Result(scenario, timeline, outcome, truePositive, predicted.size()-truePositive,
        expected.size()-truePositive, independentMerged, reads.get(), returned.get());
  }

  private Map<String, Long> counters() {
    var result = new TreeMap<String, Long>();
    for (var row : f.store.db.queryForList("""
        SHOW GLOBAL STATUS WHERE Variable_name IN
        ('Com_select','Com_insert','Com_update','Com_delete','Rows_sent','Innodb_row_lock_time')
        """)) {
      result.put(row.get("Variable_name").toString(), Long.parseLong(row.get("Value").toString()));
    }
    return result;
  }

  private Map<String,Object> batch(int switches, int perSwitch) throws Exception {
    f.reset();
    var edges = new ArrayList<Edge>();
    var expected = new TreeMap<String, Set<String>>();
    for (int i = 0; i < switches; i++) {
      String root = "sw-" + i;
      var nodes = new TreeSet<String>();
      nodes.add(root);
      for (int k = 0; k < perSwitch; k++) {
        String node = "ipc-" + i + "-" + k;
        edges.add(new Edge(root, node, ZERO.minusSeconds(10), ZERO.plusSeconds(60)));
        nodes.add(node);
      }
      for (String node : nodes) {
        var event = (ObjectNode) f.connection(node, "DeviceConnectionLost", 1);
        event.put("eventId", UUID.nameUUIDFromBytes(node.getBytes(StandardCharsets.UTF_8)).toString());
        event.put("occurredAt", ZERO.toString());
        ((ObjectNode) event.get("body")).put("receivedAt", ZERO.toString());
        f.faults.observation(event);
      }
      expected.put(root, nodes);
    }
    topology(edges);
    var before = counters();
    long begin = System.nanoTime();
    f.faults.correlate(PARK);
    long elapsed = System.nanoTime() - begin;
    var changes = counters();
    changes.replaceAll((name, value) -> value - before.get(name));
    // The first SHOW GLOBAL STATUS also returned one row per requested counter.
    changes.computeIfPresent("Rows_sent", (name, value) -> value - before.size());
    var actual = new TreeMap<String,Set<String>>();
    for (var row : f.store.db.queryForList("""
        SELECT i.candidate_root_device_id AS root, a.device_id AS device
        FROM incident i JOIN incident_anomaly_link l ON l.incident_id=i.incident_id
        JOIN anomaly a ON l.anomaly_id=a.anomaly_id WHERE l.unlinked_at IS NULL
        """)) actual.computeIfAbsent(row.get("root").toString(), k -> new TreeSet<>())
            .add(row.get("device").toString());
    return Map.of("switches", switches, "childrenPerSwitch", perSwitch,
        "correct", expected.equals(actual), "correlateMicros", elapsed / 1000,
        "mysqlGlobalStatusDelta", changes, "historyRequests", reads.get(), "historyRows", returned.get());
  }

  private static Map<String,Object> totals(List<Result> cases) {
    return Map.of("size", cases.size(),
        "passed", cases.stream().filter(r -> r.outcome.equals("PASS")).count(),
        "errors", cases.stream().filter(r -> r.outcome.startsWith("ERROR")).count(),
        "independentMerged", cases.stream().filter(Result::independentMerged).count(),
        "tp", cases.stream().mapToInt(Result::tp).sum(),
        "fp", cases.stream().mapToInt(Result::fp).sum(),
        "fn", cases.stream().mapToInt(Result::fn).sum());
  }

  // Micro-average within scenarios, at the last checkpoint only. Pairs are unordered;
  // a camera and its switch count the same as two cameras. Never compare across scenarios.
  private static Map<String, Object> metrics(List<Result> rows) {
    var data = new LinkedHashMap<>(totals(rows));
    long positives = (int) data.get("tp");
    long falsePositives = (int) data.get("fp");
    long falseNegatives = (int) data.get("fn");
    long pairs = 0, anomalies = 0, investigations = 0, labelledItems = 0;
    for (var row : rows) {
      if (row.outcome.startsWith("ERROR")) return data;
      var last = row.timeline.getLast();
      var expected = last.expected.stream().flatMapToInt(String::chars).sorted().toArray();
      var observed = last.actual.stream().flatMapToInt(String::chars).sorted().toArray();
      if (!Arrays.equals(expected, observed) || Arrays.stream(expected).distinct().count() != expected.length) {
        data.put("invalidPopulation", row.scenario.name);
        return data;
      }
      anomalies += expected.length;
      pairs += (long) expected.length * (expected.length - 1) / 2;
      investigations += last.actual.size();
      labelledItems += last.expected.size();
    }
    data.put("unorderedPairs", pairs);
    data.put("tn", pairs - positives - falsePositives - falseNegatives);
    data.put("accuracy", ratio(pairs - falsePositives - falseNegatives, pairs));
    data.put("precision", ratio(positives, positives + falsePositives));
    data.put("recall", ratio(positives, positives + falseNegatives));
    data.put("f1", ratio(2 * positives, 2 * positives + falsePositives + falseNegatives));
    data.put("anomalies", anomalies);
    data.put("investigations", investigations);
    data.put("labelledInvestigations", labelledItems);
    data.put("itemReduction", ratio(anomalies - investigations, anomalies));
    data.put("scenariosWithFalsePairs", rows.stream().filter(r -> r.fp > 0).count());
    data.put("scenariosWithIndependentItems", rows.stream().filter(r ->
        r.timeline.getLast().expected.stream().anyMatch(g -> g.length() == 1)).count());
    return data;
  }

  private static Double ratio(long numerator, long denominator) {
    return denominator == 0 ? null : (double) numerator / denominator;
  }

  void run(Path report) throws Exception {
    var scenarios = scenarios();
    var results = scenarios.stream().map(this::execute).toList();
    var output = new LinkedHashMap<String,Object>();
    output.put("source", "synthetic, MySQL test container; topology/authority stubbed; no device or Kafka latency");
    output.put("revision", System.getProperty("capyiot.replay.revision", "workspace"));
    output.put("mode", System.getProperty("capyiot.faults.correlation-mode", "baseline/default"));
    output.put("recordedAt", Instant.now().toString());
    output.put("role", "OPS_SUPERVISOR");
    output.put("timeOrigin", ZERO.toString());
    output.put("checkpointLimitSeconds", 30);
    output.put("scenarioSha256", HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
        .digest(f.json.writeValueAsBytes(scenarios))));
    output.put("development", totals(results.stream().filter(r -> r.scenario.suite.equals("dev")).toList()));
    output.put("evaluation", metrics(results.stream().filter(r -> !r.scenario.suite.equals("dev")).toList()));
    output.put("results", results);
    var frozen = CorrelationHoldout.scenarios();
    var holdout = frozen.stream().map(this::execute).toList();
    output.put("holdoutSha256", HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
        .digest(f.json.writeValueAsBytes(frozen))));
    output.put("holdout", metrics(holdout));
    output.put("holdoutResults", holdout);
    Files.createDirectories(report.toAbsolutePath().getParent());
    var writer = f.json.writerWithDefaultPrettyPrinter();
    Files.write(report, writer.writeValueAsBytes(output), StandardOpenOption.CREATE_NEW);
    if (!Boolean.getBoolean("capyiot.replay.skipBatch")) {
      output.put("batch", List.of(batch(2, 4), batch(10, 24)));
      Files.write(report, writer.writeValueAsBytes(output), StandardOpenOption.TRUNCATE_EXISTING);
    }
    if (java.util.stream.Stream.concat(results.stream(), holdout.stream())
        .anyMatch(r -> r.outcome.startsWith("ERROR")))
      throw new AssertionError("Invalid replay, see " + report);
  }
}
