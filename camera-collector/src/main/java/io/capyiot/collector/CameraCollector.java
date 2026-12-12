package io.capyiot.collector;

import com.fasterxml.jackson.databind.*;
import java.io.IOException;
import java.nio.file.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Consumer;
import java.util.function.LongSupplier;

public final class CameraCollector {
  private static final ObjectMapper JSON =
      new ObjectMapper()
          .enable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
          .enable(com.fasterxml.jackson.core.JsonParser.Feature.STRICT_DUPLICATE_DETECTION);

  enum Mode {
    CONTINUOUS,
    ONCE,
    PROBE,
    DIAGNOSE,
    TELEMETRY;

    static Mode parse(String[] args) {
      if (args.length == 1) return CONTINUOUS;
      if (args.length != 2) throw new IllegalArgumentException("CONFIG_PATH_REQUIRED");
      return switch (args[1]) {
        case "--probe" -> PROBE;
        case "--diagnose" -> DIAGNOSE;
        case "--once" -> ONCE;
        case "--telemetry" -> TELEMETRY;
        default -> throw new IllegalArgumentException("INVALID_COLLECTOR_MODE");
      };
    }
  }

  public static void main(String[] args) {
    try {
      run(args);
    } catch (Exception failure) {
      System.err.println("采集器运行失败，请核对本地配置、凭据文件与证书。");
      System.exit(1);
    }
  }

  static void run(String[] args) throws Exception {
    var mode = Mode.parse(args);
    var root = JSON.readTree(Files.readString(Path.of(args[0])));
    if (!root.isObject()
        || root.size() != 6
        || !root.has("collectorId")
        || !root.has("apiUrl")
        || !root.has("mqttUrl")
        || !root.has("caFile")
        || !root.has("intervalSeconds")
        || !root.has("cameras")) throw new IllegalArgumentException("INVALID_CONFIG");
    String collector = root.path("collectorId").asText();
    int interval = root.path("intervalSeconds").asInt();
    if (!collector.matches("[A-Za-z0-9_-]{1,64}")
        || interval < 5
        || interval > 10
        || !root.path("cameras").isArray()
        || root.path("cameras").size() < 1
        || root.path("cameras").size() > 4) throw new IllegalArgumentException("INVALID_CONFIG");

    var workers = Executors.newScheduledThreadPool(root.path("cameras").size());
    var publishers = new ArrayList<PlatformPublisher>();
    var telemetry = mode == Mode.TELEMETRY ? new CollectorTelemetry(System.out) : null;
    var released = new CountDownLatch(1);
    try {
      var failures = new AtomicInteger();
      var tasks = new ArrayList<LongSupplier>();
      var ids = new HashSet<String>();
      // Validate every camera before the first task can send an observation.
      for (var node : root.path("cameras")) {
        var config = JSON.treeToValue(node, CameraConfig.class);
        if (!ids.add(config.deviceId())) throw new IllegalArgumentException("DUPLICATE_DEVICE");
        var camera = new CameraProbe();
        var evidence = new CameraEvidence();
        var cadence = new ProbeCadence(interval);
        int cameraNumber = tasks.size() + 1;
        String password = PlatformPublisher.secret(config.passwordFile());
        PlatformPublisher publisher =
            mode == Mode.PROBE || mode == Mode.DIAGNOSE
                ? null
                : new PlatformPublisher(
                    config,
                    collector,
                    root.path("apiUrl").asText(),
                    root.path("mqttUrl").asText(),
                    root.path("caFile").asText());
        if (publisher != null) publishers.add(publisher);
        tasks.add(
            () -> {
              CameraProbe.Measurement measured = null;
              try {
                long started = System.nanoTime();
                measured = camera.measure(config, password);
                var checkedAt = Instant.now();
                if (mode == Mode.DIAGNOSE) {
                  var result = measured.result();
                  System.out.println(JSON.createObjectNode()
                      .put("camera", cameraNumber)
                      .put("checkedAt", checkedAt.toString())
                      .put("identityMatches", config.expectedSerial().equals(result.serial()))
                      .put("access", result.access()).put("stream", result.stream())
                      .put("phase", measured.phase()).put("rtspStatus", measured.status())
                      .put("isapiMs", measured.isapiMs()).put("rtspMs", measured.rtspMs()));
                  return interval;
                }
                if (mode == Mode.PROBE) {
                  printLocalIdentity(config, measured.result());
                  return interval;
                }
                if (TimeUnit.NANOSECONDS.toSeconds(System.nanoTime() - started)
                    >= PlatformPublisher.MAX_AGE_SECONDS) {
                  evidence.reset();
                  throw new IOException("STALE_CAMERA_PROBE");
                }
                var confirmed = publish(publisher, evidence, measured, checkedAt, cameraNumber, telemetry);
                long finished = System.nanoTime();
                return cadence.after(measured.result(), confirmed,
                    TimeUnit.NANOSECONDS.toMillis(finished - started),
                    TimeUnit.NANOSECONDS.toMillis(finished));
              } catch (Exception failure) {
                if (failure instanceof InterruptedException) Thread.currentThread().interrupt();
                failures.incrementAndGet();
                System.err.println("采集或平台上报未完成，请核查监测链路。");
                return cadence.incomplete(measured == null ? null : measured.result());
              }
            });
      }
      if (mode == Mode.PROBE || mode == Mode.DIAGNOSE || mode == Mode.ONCE) {
        tasks.forEach(LongSupplier::getAsLong);
        if (failures.get() > 0) throw new IOException("COLLECTION_INCOMPLETE");
        return;
      }
      for (int i = 0; i < tasks.size(); i++) ProbeCadence.start(workers, tasks.get(i), i);
      var done = new CountDownLatch(1);
      Runtime.getRuntime()
          .addShutdownHook(
              new Thread(
                  () -> {
                    done.countDown();
                    try {
                      released.await(15, TimeUnit.SECONDS);
                    } catch (InterruptedException interrupted) {
                      Thread.currentThread().interrupt();
                    }
                  }));
      done.await();
    } finally {
      workers.shutdownNow();
      try {
        workers.awaitTermination(10, TimeUnit.SECONDS);
      } finally {
        try {
          publishers.forEach(PlatformPublisher::close);
          if (telemetry != null) telemetry.close();
        } finally {
          released.countDown();
        }
      }
    }
  }

  /**
   * Only the explicit local identity check prints a serial number. This is not a telemetry mode.
   */
  private static void printLocalIdentity(CameraConfig config, CameraProbe.Result sample) {
    System.out.println(
        JSON.createObjectNode()
            .put("deviceId", config.deviceId())
            .put("deviceAccess", sample.access())
            .put("streamStatus", sample.stream())
            .put("model", sample.model())
            .put("firmware", sample.firmware())
            .put("serialNumber", sample.serial()));
  }

  static CameraProbe.Result publish(
      PlatformPublisher publisher,
      CameraEvidence evidence,
      CameraProbe.Measurement measured,
      Instant checkedAt,
      int cameraNumber,
      Consumer<String> telemetry)
      throws Exception {
    var confirmed = evidence.accept(measured.result(), checkedAt);
    long started = System.nanoTime();
    try {
      publisher.report(confirmed, checkedAt);
      var cycle = publisher.cycle();
      if (!Objects.equals(cycle.lastAckSample, cycle.sample))
        throw new IOException("CURRENT_SAMPLE_UNACKNOWLEDGED");
      return confirmed;
    } finally {
      if (telemetry != null) {
        long publishMs = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
        try {
          telemetry.accept(
              CollectorTelemetry.line(
                  cameraNumber,
                  checkedAt,
                  Instant.now(),
                  measured,
                  confirmed,
                  publisher.cycle(),
                  publishMs));
        } catch (RuntimeException unavailable) {
          // An optional observation failure must not change report delivery or its outcome.
          System.err.println("本轮采集观测无法写出，请检查观察程序。");
        }
      }
    }
  }
}
