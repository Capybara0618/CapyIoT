package io.capyiot.alarm.fault;

import static io.capyiot.alarm.fault.CorrelationReplay.*;
import static io.capyiot.alarm.fault.FaultProtocolIntegrationTest.actor;

import com.fasterxml.jackson.databind.JsonNode;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;


/**
 * Test adapter for both revisions. Only scenario inputs enter the real observation
 * and correlation services. Compare final active partitions separately from a single
 * operator question per site. No drawing a new label from a model or candidate.
 */
final class DiagnosticReplay {
  private final FaultProtocolIntegrationTest f;
  private final CorrelationReplay replay;

  DiagnosticReplay(FaultProtocolIntegrationTest fixture) {
    f = fixture;
    replay = new CorrelationReplay(f);
  }

  private static String normalize(String group) {
    return group.chars().sorted().collect(StringBuilder::new, StringBuilder::appendCodePoint,
        StringBuilder::append).toString();
  }

  private static final class Score {
    int attempts, located, correct, deferredCases, misdirected, exact, tp, fp, fn, alerts, items;
    int explanations, kindMatches;

    void add(DiagnosticCases.Case label, List<String> groups, String selected, JsonNode advice) {
      var gold = label.groups().equals("-") ? List.<String>of() :
          Arrays.stream(label.groups().split(" ")).map(DiagnosticReplay::normalize).sorted().toList();
      if (!normalize(String.join("", gold)).equals(normalize(String.join("", groups))))
        throw new AssertionError("Active population changed: " + label.site() + " " + groups);
      if (gold.equals(groups)) exact++;
      alerts += String.join("", groups).length();
      items += groups.size();
      var expected = pairs(gold);
      var actual = pairs(groups);
      int common = (int) actual.stream().filter(expected::contains).count();
      tp += common;
      fp += actual.size() - common;
      fn += expected.size() - common;
      if (!selected.equals("-")) attempts++;
      if (label.priority().equals("-")) {
        deferredCases++;
        if (!selected.equals("-")) misdirected++;
      } else {
        located++;
        if (selected.equals(label.priority())) correct++;
      }
      if (advice != null) {
        if (!advice.path("supportingEvidence").isEmpty() && !advice.path("evidenceIds").isEmpty()
            && !advice.path("nextSteps").isEmpty()) explanations++;
        if (label.kind().equals(advice.path("kind").asText())) kindMatches++;
      }
    }

    Map<String, Object> summary() {
      int n = located + deferredCases;
      var result = new LinkedHashMap<String,Object>();
      result.put("cases", n);
      result.put("actionable", located);
      result.put("correctTarget", correct);
      result.put("targetHitRate", (double) correct / located);
      result.put("deferRequired", deferredCases);
      result.put("falseTarget", misdirected);
      result.put("coverage", (double) attempts / n);
      result.put("exactPartitions", exact);
      result.put("activeAnomalies", alerts);
      result.put("investigations", items);
      result.put("unorderedPairs", Map.of("tp", tp, "fp", fp, "fn", fn,
          "f1", (2.0 * tp) / (2 * tp + fp + fn)));
      result.put("explanationsWithEvidenceAndAction", explanations);
      result.put("kindMatches", kindMatches);
      return result;
    }
  }

  private List<String> active() {
    var groups = new HashMap<String,String>();
    for (var row : f.store.db.queryForList("""
        SELECT a.device_id, COALESCE(l.incident_id,a.anomaly_id) AS bucket
        FROM anomaly a LEFT JOIN incident_anomaly_link l
          ON l.anomaly_id=a.anomaly_id AND l.unlinked_at IS NULL
        WHERE a.status='ACTIVE'
        """)) groups.merge(row.get("bucket").toString(), alias(row.get("device_id")), String::concat);
    return groups.values().stream().map(DiagnosticReplay::normalize).sorted().toList();
  }

  private JsonNode exercise(String wiring, String arrivals, String focus) throws Exception {
    replay.prepare(wiring);
    for (String phase : arrivals.split(";")) {
      for (String op : phase.split(" ")) {
        if (op.equals("manual")) {
          var ids = f.store.db.queryForList("SELECT anomaly_id FROM anomaly WHERE status='ACTIVE'", String.class);
          f.faults.create(actor(), f.key(), new FaultModels.Create(
              "现场合并排查", ids, FaultModels.Priority.P2, "尚无共同上游结论"));
        } else replay.publish(op);
      }
      f.faults.correlate("PARK-A");
    }
    var row = f.store.db.queryForMap("""
        SELECT a.anomaly_id, l.incident_id FROM anomaly a LEFT JOIN incident_anomaly_link l
          ON l.anomaly_id=a.anomaly_id AND l.unlinked_at IS NULL
        WHERE a.device_id=? ORDER BY a.first_observed_at DESC LIMIT 1
        """, id(focus));
    return f.json.valueToTree(row.get("incident_id") == null ?
        f.faults.anomalyDetail(actor(), row.get("anomaly_id").toString()) :
        f.faults.detail(actor(), row.get("incident_id").toString()));
  }

  void run(Path output) throws Exception {
    boolean extension = Boolean.getBoolean("capyiot.diagnosis.extension");
    var cases = extension ? CascadeCases.all() : DiagnosticCases.all();
    if (cases.size() != (extension ? 24 : 60)
        || cases.stream().map(DiagnosticCases.Case::site).distinct().count() != cases.size())
      throw new AssertionError("Invalid diagnosis set");
    boolean requireAdvice = Boolean.getBoolean("capyiot.diagnosis.required");
    var single = new Score();
    var site = new Score();
    var records = new ArrayList<Object>();
    for (var c : cases) {
      var detail = exercise(c.wiring(), c.arrivals(), c.focus());
      var groups = active();
      var devices = String.join("", groups).chars().mapToObj(Character::toString).sorted().toList();
      String isolated = devices.contains(c.focus()) ? c.focus() : "-";
      single.add(c, devices, isolated, null);
      var advice = detail.get("diagnosis");
      if (requireAdvice && advice == null) throw new AssertionError("No diagnosis: " + c.site());
      String selected = detail.hasNonNull("candidateRootDeviceId")
          ? alias(detail.get("candidateRootDeviceId").asText()) : isolated;
      if (advice != null) {
        selected = advice.hasNonNull("priorityDeviceId") ? alias(advice.get("priorityDeviceId").asText()) : "-";
        var ids = new HashSet<String>();
        for (var evidence : detail.path("evidenceReferences")) ids.add(evidence.path("evidenceId").asText());
        for (var evidence : advice.path("evidenceIds"))
          if (!ids.contains(evidence.asText())) throw new AssertionError("Foreign evidence: " + c.site());
      }
      site.add(c, groups, selected, advice);
      records.add(Map.of("case", c, "single", isolated, "groups", groups, "firstTarget", selected,
          "advice", advice == null ? Map.of() : advice));
    }
    var report = new LinkedHashMap<String,Object>();
    if (extension) {
      // Same cold identifiers and duplicate-free samples in both versions. Count
      // authority invocations, not network latency (the service boundary is mocked).
      replay.prepare("-");
      for (int i = 1; i <= 20; i++) {
        replay.publish("vx:" + i);
        replay.publish("vz:" + i);
      }
      long reads = org.mockito.Mockito.mockingDetails(f.devices).getInvocations().stream()
          .filter(call -> call.getMethod().getName().equals("device")).count();
      int receipts = f.store.db.queryForObject("SELECT COUNT(*) FROM inbox_event", Integer.class);
      int evidence = f.store.db.queryForObject("SELECT COUNT(*) FROM anomaly_evidence", Integer.class);
      if (receipts != 40 || evidence != 40) throw new AssertionError("Lost repeated observations");
      report.put("repeatedDevices", Map.of("samples", 40, "referenceReads", reads,
          "receipts", receipts, "evidence", evidence));
    }
    report.put("revision", System.getProperty("capyiot.replay.revision", "workspace"));
    report.put("casesSha256", HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
        .digest(f.json.writeValueAsBytes(cases))));
    report.put("scope", "Synthetic operator targets, real fault service/MySQL; topology and orders stubbed. No physical root-cause labels.");
    report.put("baseline", "Single: focused active device. Prior UI proxy: candidate upstream else focused active device. Neither had a diagnosis action; no active focus means defer.");
    report.put("single", single.summary());
    report.put("service", site.summary());
    report.put("records", records);
    Files.createDirectories(output.toAbsolutePath().getParent());
    Files.write(output, f.json.writerWithDefaultPrettyPrinter().writeValueAsBytes(report), StandardOpenOption.CREATE_NEW);
  }
}
