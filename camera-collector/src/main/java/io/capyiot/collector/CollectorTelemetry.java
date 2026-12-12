package io.capyiot.collector;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.PrintStream;
import java.lang.management.ManagementFactory;
import java.time.Instant;
import java.util.Set;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Consumer;

/** Explicit opt-in only. The output queue never receives identities, payloads or exceptions. */
final class CollectorTelemetry implements AutoCloseable, Consumer<String> {
  private static final ObjectMapper JSON = new ObjectMapper();
  private static final Set<String> ACCESS =
      Set.of("AVAILABLE", "UNREACHABLE", "AUTH_FAILED", "ERROR", "VERIFYING");
  private static final Set<String> STREAM =
      Set.of("AVAILABLE", "UNAVAILABLE", "AUTH_FAILED", "ERROR", "VERIFYING", "NOT_CHECKED");
  private final PrintStream sink;
  private final ThreadPoolExecutor writer;
  private final AtomicBoolean warned = new AtomicBoolean();

  CollectorTelemetry(PrintStream sink) {
    this.sink = sink;
    // A slow or abandoned observer must not hold up camera probes. Gaps in the per-camera
    // sample sequence remain visible to the observer when it catches up.
    writer =
        new ThreadPoolExecutor(
            1,
            1,
            0,
            TimeUnit.MILLISECONDS,
            new ArrayBlockingQueue<>(32),
            Thread.ofPlatform().name("collector-telemetry").daemon(true).factory(),
            (task, executor) -> warn());
  }

  @Override
  public void accept(String line) {
    writer.execute(
        () -> {
          sink.println(line);
          if (sink.checkError()) warn();
          else warned.set(false);
        });
  }

  private void warn() {
    if (warned.compareAndSet(false, true)) System.err.println("采集观测输出不完整，请检查观察程序及样本序号。");
  }

  @Override
  public void close() {
    writer.shutdown();
    try {
      if (!writer.awaitTermination(1, TimeUnit.SECONDS)) writer.shutdownNow();
    } catch (InterruptedException interrupted) {
      writer.shutdownNow();
      Thread.currentThread().interrupt();
    }
  }

  static String line(
      int camera,
      Instant checkedAt,
      Instant finishedAt,
      CameraProbe.Measurement measured,
      CameraProbe.Result confirmed,
      DeliveryCycle delivery,
      long publishMs) {
    var raw = measured.result();
    var row =
        JSON.createObjectNode()
            .put("schema", "camera-cycle-v1")
            .put("camera", camera)
            .put("sample", delivery.sample)
            .put("checkedAt", checkedAt.toString())
            .put("finishedAt", finishedAt.toString())
            .put("rawAccess", ACCESS.contains(raw.access()) ? raw.access() : "ERROR")
            .put("rawStream", STREAM.contains(raw.stream()) ? raw.stream() : "ERROR")
            .put("deviceAccess", ACCESS.contains(confirmed.access()) ? confirmed.access() : "ERROR")
            .put("streamStatus", STREAM.contains(confirmed.stream()) ? confirmed.stream() : "ERROR")
            .put("isapiMs", measured.isapiMs())
            .put("rtspMs", measured.rtspMs())
            .put("publishMs", publishMs)
            .put("sessionAttempts", delivery.sessionAttempts)
            .put("sessionSuccesses", delivery.sessionSuccesses)
            .put("renewalAttempts", delivery.renewalAttempts)
            .put("renewalSuccesses", delivery.renewalSuccesses)
            .put("reconnectAttempts", delivery.reconnectAttempts)
            .put("reconnectSuccesses", delivery.reconnectSuccesses)
            .put("publishAttempts", delivery.publishAttempts)
            .put("publishAcks", delivery.publishAcks)
            .put("retries", delivery.retries)
            .put("expired", delivery.expired)
            .put("superseded", delivery.superseded)
            .put("overflow", delivery.overflow)
            .put("rejected", delivery.rejected)
            .put("queued", delivery.queued)
            .put("oldestPendingMs", delivery.oldestPendingMs)
            .put("lastAckSample", delivery.lastAckSample)
            .put(
                "lastAckCheckedAt",
                delivery.lastAckCheckedAt == null ? null : delivery.lastAckCheckedAt.toString())
            .put("error", delivery.error == null ? null : delivery.error.name())
            .put(
                "heapUsedBytes", ManagementFactory.getMemoryMXBean().getHeapMemoryUsage().getUsed())
            .put("threadCount", ManagementFactory.getThreadMXBean().getThreadCount());
    return row.toString();
  }
}
