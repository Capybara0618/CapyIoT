package io.capyiot.device.video;

import static org.junit.jupiter.api.Assertions.*;

import io.capyiot.contract.CameraReport;
import io.capyiot.contract.VideoDeviceEvent;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicLong;
import org.springframework.jdbc.core.JdbcTemplate;

/**
 * Opt-in short replay. Same fixture and assertions on both revisions, real MySQL and transactions.
 * Seed directly to exclude onboarding costs. No physical devices, Kafka, alarm or UI in this timing.
 */
final class DeviceFleetReplay {
  private final DeviceAssetIntegrationTest f;
  private final JdbcTemplate db;
  private static final int WORKERS = 8;
  private final AtomicLong offset = new AtomicLong();

  DeviceFleetReplay(DeviceAssetIntegrationTest f) {
    this.f = f;
    db = f.store.db;
  }

  private void seed(int count) {
    f.reset();
    var rows = new StringJoiner(",");
    for (int i = 0; i < count; i++) {
      String id = "ipc-" + i;
      rows.add("('" + id + "','" + id + "','CAMPUS-A','IPC','IPC','fixture','AREA-1-1',"
          + "'fixture','IN_SERVICE','HIKVISION','fleet',1)");
    }
    db.update("""
        INSERT INTO device(id,device_code,campus_id,type,device_type,name,area_id,password_hash,
          asset_status,managed_source,active_session_id,session_epoch) VALUES
        """ + rows);
    db.update("""
        INSERT INTO device_session(device_id,session_id,session_epoch,status,expires_at)
        SELECT id,'fleet',1,'ACTIVE',CURRENT_TIMESTAMP(3)+INTERVAL 1 HOUR FROM device
        """);
    db.update("""
        INSERT INTO device_runtime_state(device_id,connectivity_status,data_freshness,session_epoch,
          last_heartbeat_received_at,last_business_data_received_at,version)
        SELECT id,'ONLINE','FRESH',1,UTC_TIMESTAMP(3)-INTERVAL 2 SECOND,
          UTC_TIMESTAMP(3)-INTERVAL 2 SECOND,1 FROM device
        """);
    db.update("""
        INSERT INTO camera_connection(device_id,collector_id,expected_serial,enabled)
        SELECT id,'fleet',id,TRUE FROM device
        """);
    db.update("""
        INSERT INTO camera_collection_state(device_id,collector_id,device_access,stream_status,
          checked_at,received_at,serial_number)
        SELECT id,'fleet','AVAILABLE','AVAILABLE',UTC_TIMESTAMP(3)-INTERVAL 2 SECOND,
          UTC_TIMESTAMP(3)-INTERVAL 2 SECOND,id FROM device
        """);
  }

  private VideoDeviceEvent sample(int index, int wave, Instant at) {
    String device = "ipc-" + index;
    boolean offline = wave == 2 && index % 5 == 0;
    boolean videoLost = wave == 2 && index % 10 == 1;
    var payload = f.json.createObjectNode().put("collectorId", "fleet")
        .put("resourceType", "DEVICE").put("resourceKey", "device")
        .put("deviceAccess", offline ? "UNREACHABLE" : "AVAILABLE")
        .put("streamStatus", offline ? "NOT_CHECKED" : videoLost ? "UNAVAILABLE" : "AVAILABLE");
    if (!offline) payload.put("serialNumber", device);
    String event = UUID.nameUUIDFromBytes((device + "/" + wave).getBytes(StandardCharsets.UTF_8)).toString();
    return new VideoDeviceEvent(event, 1, device, "fleet", CameraReport.TYPE, CameraReport.STREAM,
        wave, at, payload, "CAMPUS-A", "IPC", "HIKVISION", 1, 1, at.plusMillis(1), event, "device-ingestion");
  }

  private record Sample(String id, String expected, long nanos) {}

  private void deliver(List<Sample> times, VideoDeviceEvent e, String expected) {
    long index = offset.incrementAndGet();
    long start = System.nanoTime();
    String outcome = f.states.accept(e, 0, index);
    long elapsed = System.nanoTime() - start;
    assertEquals(expected, outcome, e.deviceId());
    times.add(new Sample(e.eventId(), expected, elapsed));
  }

  private List<Sample> send(int first, int size, int wave) {
    var samples = new ArrayList<Sample>();
    for (int i = first; i < size; i += WORKERS) {
      // Regenerate wall times at source to avoid ageing unsent reports in the worker queue.
      Instant at = Instant.now().truncatedTo(ChronoUnit.MILLIS).minusMillis(12 - wave);
      var e = sample(i, wave, at);
      deliver(samples, e, "APPLIED");
      if (wave == 3 && i % 10 == 0) {
        deliver(samples, e, "DUPLICATE");
        // Even a higher sequence cannot override a more recent physical measurement.
        deliver(samples, sample(i, 4, at.minusMillis(2)), "IGNORED_STALE");
      }
    }
    return samples;
  }

  private Map<String,Long> counters() {
    var values = new TreeMap<String,Long>();
    for (var r : db.queryForList("""
        SHOW GLOBAL STATUS WHERE Variable_name IN
          ('Com_select','Com_insert','Com_update','Com_update_multi','Com_delete')
        """)) values.put(r.get("Variable_name").toString(), Long.parseLong(r.get("Value").toString()));
    assertEquals(5, values.size());
    return values;
  }

  private void count(int expected, String sql) {
    assertEquals(expected, db.queryForObject(sql, Integer.class), sql);
  }

  private Map<String,Object> check(int size, String policy) throws Exception {
    count(size, """
        SELECT COUNT(*) FROM device_runtime_state s
        JOIN camera_collection_state c ON c.device_id=s.device_id
        JOIN device_stream_cursor u ON u.device_id=s.device_id AND u.session_epoch=1
        JOIN device_event e ON e.device_id=s.device_id AND e.event_id=u.last_event_id
        WHERE u.last_sequence=3 AND e.sequence_no=3 AND s.version=4 AND s.connectivity_status='ONLINE'
          AND s.data_freshness='FRESH' AND c.device_access='AVAILABLE' AND c.stream_status='AVAILABLE'
          AND c.serial_number=c.device_id AND c.checked_at=s.last_heartbeat_received_at
          AND c.checked_at=s.last_business_data_received_at AND c.received_at=u.received_at
          AND c.received_at=TIMESTAMPADD(MICROSECOND,1000,c.checked_at)
        """);
    count(3 * size + size / 10, "SELECT COUNT(*) FROM device_event_receipt");
    count(3 * size + size / 10, "SELECT COUNT(*) FROM device_event");
    count(size / 10, "SELECT COUNT(*) FROM device_event WHERE processing_status='IGNORED_STALE'");
    count(size / 5, "SELECT COUNT(*) FROM device_status_history WHERE new_value='OFFLINE'");
    count(size / 5, "SELECT COUNT(*) FROM device_status_history WHERE new_value='ONLINE'");
    count(size + size / 5, "SELECT COUNT(*) FROM device_fault_position");
    count(size + size / 5, """
        SELECT COUNT(*) FROM device_fault_position p JOIN outbox_event o
          ON p.source_outbox_id=o.id AND p.device_id=o.aggregate_id AND p.event_id=o.event_id
        WHERE (p.stream_key='CONNECTIVITY' AND p.session_epoch=0 AND p.sequence_no=4
          AND o.event_type='DeviceConnectionRestored')
          OR (p.stream_key='COLLECTION/DEVICE/device' AND p.session_epoch=1 AND p.sequence_no=3
          AND o.event_type='DeviceObservationAccepted')
        """);
    int notices = switch (policy) {
      case "every-sample" -> 3 * size;
      case "changes" -> 6 * size / 10;
      default -> throw new IllegalArgumentException("Specify the expected runtime notification policy");
    };
    count(notices, "SELECT COUNT(*) FROM outbox_event WHERE event_type='DeviceRuntimeStateChanged'");
    count(3 * size, "SELECT COUNT(*) FROM outbox_event WHERE event_type='DeviceObservationAccepted'");
    count(size / 5, "SELECT COUNT(*) FROM outbox_event WHERE event_type='DeviceConnectionLost'");
    count(size / 5, "SELECT COUNT(*) FROM outbox_event WHERE event_type='DeviceConnectionRestored'");
    var facts = db.queryForList("""
        SELECT CONCAT(aggregate_id,'|',event_type,'|',payload_json->>'$.body.eventId','|',
          payload_json->>'$.body.stateVersion','|',COALESCE(payload_json->>'$.body.payload.streamStatus','-'))
        FROM outbox_event WHERE event_type<>'DeviceRuntimeStateChanged' ORDER BY aggregate_id,id
        """, String.class);
    var digest = MessageDigest.getInstance("SHA-256").digest(
        String.join("\n", facts).getBytes(StandardCharsets.UTF_8));
    return Map.of("runtimeNotifications", notices, "observations", 3 * size, "lost", size / 5,
        "restored", size / 5, "faultInputDigest", HexFormat.of().formatHex(digest));
  }

  private Map<String,Object> run(ExecutorService pool, int size, String policy) throws Exception {
    seed(size);
    var times = new ArrayList<Sample>();
    var before = counters();
    long start = System.nanoTime();
    for (int wave = 1; wave <= 3; wave++) {
      var workers = new ArrayList<Future<List<Sample>>>();
      int phase = wave;
      for (int i = 0; i < WORKERS; i++) {
        int first = i;
        workers.add(pool.submit(() -> send(first, size, phase)));
      }
      for (var worker : workers) times.addAll(worker.get(120, TimeUnit.SECONDS));
    }
    long elapsed = System.nanoTime() - start;
    var delta = counters();
    delta.replaceAll((k,v) -> v - before.get(k));
    assertEquals(32 * size / 10, times.size());
    var ordered = times.stream().mapToLong(Sample::nanos).sorted().toArray();
    return Map.of("devices", size, "transactions", times.size(), "elapsedNs", elapsed,
        "transactionsPerSecond", times.size() * 1e9 / elapsed,
        "p95Ms", ordered[(int)Math.ceil(ordered.length * .95) - 1] / 1e6,
        "mysql", delta, "asserted", check(size, policy), "samples", times);
  }

  void write(Path report) throws Exception {
    var policy = System.getProperty("capyiot.fleet.policy");
    var results = new ArrayList<Map<String,Object>>();
    try (var pool = Executors.newFixedThreadPool(WORKERS)) {
      run(pool, 20, policy);
      for (int size : List.of(100, 500, 1000)) results.add(run(pool, size, policy));
    }
    Files.createDirectories(report.toAbsolutePath().getParent());
    Files.write(report, f.json.writerWithDefaultPrettyPrinter().writeValueAsBytes(Map.of(
        "revision", System.getProperty("capyiot.fleet.revision"), "policy", policy, "workers", WORKERS,
        "scope", "Synthetic camera protocol, MySQL 8.4.11, state transactions only. No Kafka or devices.",
        "warmupDevices", 20, "stages", results)), StandardOpenOption.CREATE_NEW);
  }
}
