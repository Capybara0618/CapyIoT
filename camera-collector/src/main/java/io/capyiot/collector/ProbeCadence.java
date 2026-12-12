package io.capyiot.collector;

import java.util.ArrayDeque;
import java.util.Set;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.function.LongSupplier;

/** Per-camera scheduling only. The evidence gate, not the timer, decides state transitions. */
final class ProbeCadence {
  private static final Set<String> SENSITIVE = Set.of("AUTH_FAILED", "ERROR");
  private static final int FAST_SLOTS_PER_MINUTE = 3;
  private final ArrayDeque<Long> accelerated = new ArrayDeque<>(FAST_SLOTS_PER_MINUTE);
  private final int normal;
  private int rejections;
  private int deferral;
  private boolean recovering;

  ProbeCadence(int seconds) {
    if (seconds < 5 || seconds > 10) throw new IllegalArgumentException("INVALID_PROBE_INTERVAL");
    normal = seconds;
  }

  /** All durations use monotonic time. The next delay starts after the publish attempt. */
  long after(CameraProbe.Result raw, CameraProbe.Result confirmed, long elapsedMs, long nowMs) {
    if (sensitive(raw)) return backoff();
    rejections = 0;
    boolean check;
    if ("UNREACHABLE".equals(raw.access()) || "UNAVAILABLE".equals(raw.stream())) {
      recovering = true;
      check = "VERIFYING".equals(confirmed.access()) || "VERIFYING".equals(confirmed.stream());
    } else {
      check = recovering && "AVAILABLE".equals(raw.access()) && "AVAILABLE".equals(raw.stream())
          && !"AVAILABLE".equals(confirmed.stream());
      recovering = false;
    }
    // No catch-up burst after a slow camera or a congested publisher. At most two fast
    // follow-ups for a persistent failure plus one for recovery in a rolling minute.
    if (!check || elapsedMs >= normal * 1000L) return normal;
    while (!accelerated.isEmpty() && nowMs - accelerated.getFirst() >= 60_000)
      accelerated.removeFirst();
    if (accelerated.size() >= FAST_SLOTS_PER_MINUTE) {
      // Do not add more waiting when the probe and transport already account for
      // a quarter or more of the normal cycle (elapsed / (elapsed + delay)).
      if (!recovering || 3 * elapsedMs >= normal * 1000L) return normal;
      // Flapping can exhaust the fast budget. A fixed cadence then repeatedly samples
      // the same phase of a periodic outage. Rotate only positive offsets so that
      // inconclusive negative observations cost no extra probes. A positive
      // recovery observation still uses the regular interval above.
      int step = Math.max(1, normal / 4);
      deferral = (deferral + 1) % (step + 1);
      return normal + step + deferral;
    }
    accelerated.addLast(nowMs);
    return Math.max(3, (normal + 2) / 3);
  }

  long incomplete(CameraProbe.Result raw) {
    // Lost telemetry may suppress a fast retry, never a camera credential cooldown.
    recovering = false;
    if (raw != null && sensitive(raw)) return backoff();
    if (raw != null) rejections = 0;
    return rejections > 1 ? 15 : normal;
  }

  private static boolean sensitive(CameraProbe.Result raw) {
    return SENSITIVE.contains(raw.access()) || SENSITIVE.contains(raw.stream());
  }

  private long backoff() {
    recovering = false;
    rejections = Math.min(3, rejections + 1);
    // Leave headroom for the 30-second evidence gap and three media errors
    // in the 60-second alarm window.
    return Math.min(15, normal * (1L << (rejections - 1)));
  }

  /** One outstanding task per camera, including during timeout and shutdown. */
  static void start(ScheduledExecutorService pool, LongSupplier sample, int index) {
    Runnable loop = new Runnable() {
      @Override public void run() {
        long next = sample.getAsLong();
        if (pool.isShutdown() || Thread.currentThread().isInterrupted()) return;
        try {
          pool.schedule(this, next, TimeUnit.SECONDS);
        } catch (RejectedExecutionException closed) {
          if (!pool.isShutdown()) throw closed;
        }
      }
    };
    pool.schedule(loop, index * 250L, TimeUnit.MILLISECONDS);
  }
}
