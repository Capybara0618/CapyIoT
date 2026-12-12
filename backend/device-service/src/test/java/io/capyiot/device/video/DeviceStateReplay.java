package io.capyiot.device.video;

import static io.capyiot.device.video.AssetModels.*;
import static org.junit.jupiter.api.Assertions.*;

import io.capyiot.contract.CameraReport;
import io.capyiot.contract.VideoDeviceEvent;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.*;

/**
 * An opt-in, single-threaded replay against an isolated MySQL. Only DeviceStateService.accept
 * is timed. JSON construction, onboarding, startup, probes and assertions are outside the timers.
 */
final class DeviceStateReplay {
  private final DeviceAssetIntegrationTest fixture;

  DeviceStateReplay(DeviceAssetIntegrationTest fixture) {
    this.fixture = fixture;
  }

  private static String stableId(String value) {
    return UUID.nameUUIDFromBytes(value.getBytes(StandardCharsets.UTF_8)).toString();
  }

  private record Input(String expected, VideoDeviceEvent event) {}

  private Input input(String id, DeviceSessions.SessionResult session, boolean camera, int i, boolean stale) {
    String key = (camera ? "camera" : "heartbeat") + i + (stale ? "-stale" : "");
    var payload = fixture.json.createObjectNode();
    if (camera) {
      String access = i >= 81 && i <= 90 ? "UNREACHABLE" : i >= 101 && i <= 104 ? "AUTH_FAILED" : "AVAILABLE";
      String stream = !access.equals("AVAILABLE") ? "NOT_CHECKED"
          : i >= 45 && i <= 52 ? "UNAVAILABLE" : i == 53 ? "VERIFYING" : "AVAILABLE";
      payload.put("collectorId", "fixture").put("resourceType","DEVICE").put("resourceKey","device")
          .put("deviceAccess",access).put("streamStatus",stream);
      if ("AVAILABLE".equals(access)) payload.put("serialNumber","TEST-CAMERA");
    } else payload.put("bootId", "fixture");
    // A higher sequence on an older camera sample is stale. A heartbeat tests the cursor guard.
    long sequence = stale ? i + (camera ? 1 : -1) : i;
    var occurred = origin.plusMillis(5L * i - (stale ? 2 : 0));
    return new Input(stale ? "IGNORED_STALE" : "APPLIED", new VideoDeviceEvent(
        stableId(key), 1, id, "replay", camera ? CameraReport.TYPE : "HEARTBEAT",
        camera ? CameraReport.STREAM : "HEARTBEAT", sequence, occurred, payload, "CAMPUS-A",
        "IPC", camera ? "HIKVISION" : "SIMULATOR", session.sessionEpoch(), session.credentialVersion(),
        occurred.plusMillis(2), stableId(key + "-trace"), "device-ingestion"));
  }

  private Instant origin;

  private Map<String,Long> counters() {
    var result = new TreeMap<String, Long>();
    for (var row : fixture.store.db.queryForList("""
        SHOW GLOBAL STATUS WHERE Variable_name IN ('Com_select','Com_insert','Com_update','Com_delete')
        """)) result.put(row.get("Variable_name").toString(),Long.parseLong(row.get("Value").toString()));
    assertEquals(4, result.size());
    return result;
  }

  private static String hash(List<String> rows) throws Exception {
    return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
        .digest(String.join("\n",rows).getBytes(StandardCharsets.UTF_8)));
  }

  private Map<String,Object> run(boolean camera) throws Exception {
    var created = camera ? fixture.create("CAMERA-REPLAY", DeviceType.IPC, "AREA-1-1", Map.of())
        : fixture.activeDevice("HEARTBEAT-REPLAY");
    String id = created.path("device").path("deviceId").asText();
    if (camera) {
      fixture.cameras.configure(fixture.supervisor, id, fixture.key(),
          new CameraConnections.Configure("fixture", "TEST-CAMERA", true, 0L));
      fixture.assets.updateDevice(fixture.supervisor, fixture.key(), id,
          new UpdateDevice(null,null,null,null,null,null,null,null,AssetStatus.IN_SERVICE, 1L));
    }
    var session = fixture.sessions.create(new DeviceSessions.SessionCommand(
        id,created.path("deviceSecret").asText(),"replay"));
    origin = Instant.now().truncatedTo(ChronoUnit.MILLIS).minusSeconds(1);
    var batch = new ArrayList<Input>();
    for (int i = 1; i <= 140; i++) {
      var valid = input(id,session,camera,i,false);
      if (i <= 20) {
        assertEquals("APPLIED",fixture.states.accept(valid.event,0,i));
        continue;
      }
      batch.add(valid);
      if ((i-20)%10 == 0) batch.add(new Input("DUPLICATE",valid.event));
      if ((i-20)%15 == 0) batch.add(input(id,session,camera,i,true));
    }
    List<String> relativeInputs = batch.stream().map(r -> r.expected + "|" + r.event.eventId()
        + "|" + r.event.sequence() + "|" + origin.until(r.event.occurredAt(), ChronoUnit.MILLIS)
        + "|" + r.event.payload()).toList();
    var timings = new ArrayList<Long>();
    var results = new TreeMap<String,Integer>();
    long offset = 20;
    var before = counters();
    for (var value : batch) {
      long start = System.nanoTime();
      String result = fixture.states.accept(value.event,0,++offset);
      timings.add(System.nanoTime() - start);
      assertEquals(value.expected,result);
      results.merge(result,1,Integer::sum);
    }
    var delta = counters();
    delta.replaceAll((name,value) -> value - before.get(name));
    assertEquals(Map.of("APPLIED",120,"DUPLICATE",12,"IGNORED_STALE",8),results);
    var db = fixture.store.db;
    var facts = new TreeMap<String,Object>();
    var state = db.queryForMap("SELECT * FROM device_runtime_state WHERE device_id=?",id);
    assertEquals("ONLINE",state.get("connectivity_status"));
    assertEquals(origin.plusMillis(camera ? 700 : 702),DbTime.instant(state.get("last_heartbeat_received_at")));
    assertEquals(camera ? "FRESH" : "NO_DATA",state.get("data_freshness"));
    assertEquals(140L,db.queryForObject("SELECT last_sequence FROM device_stream_cursor WHERE device_id=?",Long.class,id));
    assertEquals(148,db.queryForObject("SELECT COUNT(*) FROM device_event_receipt WHERE device_id=?",Integer.class,id));
    assertEquals(camera ? 148 : 0,db.queryForObject("SELECT COUNT(*) FROM device_event WHERE device_id=?",Integer.class,id));
    facts.put("stateVersion",state.get("version"));
    facts.put("heartbeatGeneration",state.get("heartbeat_generation"));
    facts.put("receipts",hash(db.queryForList("""
        SELECT CONCAT(event_id,'|',processing_status) FROM device_event_receipt
        WHERE device_id=? ORDER BY event_id
        """,String.class,id)));
    if (camera) {
      var latest = db.queryForMap("SELECT * FROM camera_collection_state WHERE device_id=?",id);
      assertEquals(origin.plusMillis(700),DbTime.instant(latest.get("checked_at")));
      assertEquals(origin.plusMillis(702),DbTime.instant(latest.get("received_at")));
      assertEquals("AVAILABLE",latest.get("stream_status"));
      assertEquals("AVAILABLE",latest.get("device_access"));
    }
    var events = db.queryForList("""
        SELECT event_type, JSON_UNQUOTE(JSON_EXTRACT(payload_json,'$.body.eventId')) AS source_id,
               JSON_UNQUOTE(JSON_EXTRACT(payload_json,'$.body.stateVersion')) AS revision,
               JSON_UNQUOTE(JSON_EXTRACT(payload_json,'$.body.payload.streamStatus')) AS stream_status
        FROM outbox_event WHERE aggregate_id=? AND event_type IN
          ('DeviceObservationAccepted','DeviceRuntimeStateChanged','DeviceConnectionLost','DeviceConnectionRestored')
        ORDER BY id
        """,id);
    var counts = new TreeMap<String,Integer>();
    for (var event : events) counts.merge(event.get("event_type").toString(),1,Integer::sum);
    assertEquals(camera
        ? Map.of("DeviceConnectionLost",1,"DeviceConnectionRestored",3,
            // First sample, stream loss/recheck/recovery, offline/online and auth loss/recovery.
            "DeviceRuntimeStateChanged",8,"DeviceObservationAccepted",140)
        : Map.of("DeviceRuntimeStateChanged",1,"DeviceConnectionRestored",1), counts);
    facts.put("eventCounts",counts);
    facts.put("orderedEvents",hash(events.stream().map(Object::toString).toList()));
    var positions = db.queryForList("""
        SELECT p.stream_key,p.sequence_no,o.event_type FROM device_fault_position p
        JOIN outbox_event o ON o.id=p.source_outbox_id AND p.event_id=o.event_id AND p.device_id=o.aggregate_id
        WHERE p.device_id=? ORDER BY p.stream_key
        """,id);
    assertEquals(camera ? 2 : 1,positions.size());
    facts.put("positions",positions);
    var ordered = timings.stream().sorted().toList();
    return Map.of("inputHash",hash(relativeInputs),"outcomes",results,"factsIncludingWarmup",facts,
        "mysqlCommandDelta",delta,"p95Ms",ordered.get((int)Math.ceil(ordered.size()*.95)-1)/1e6,
        "meanMs",ordered.stream().mapToLong(Long::longValue).average().orElseThrow()/1e6,"samplesNs",timings);
  }

  void write(Path report) throws Exception {
    var output = new LinkedHashMap<String,Object>();
    output.put("revision",System.getProperty("capyiot.state.revision","workspace"));
    output.put("scope","Synthetic protocol replay; MySQL 8.4.11; serial accept transaction only; excludes Kafka and delivery");
    output.put("warmupPerStream",20);
    output.put("heartbeat",run(false));
    output.put("camera",run(true));
    Files.createDirectories(report.toAbsolutePath().getParent());
    Files.write(report,fixture.json.writerWithDefaultPrettyPrinter().writeValueAsBytes(output),StandardOpenOption.CREATE_NEW);
  }
}
