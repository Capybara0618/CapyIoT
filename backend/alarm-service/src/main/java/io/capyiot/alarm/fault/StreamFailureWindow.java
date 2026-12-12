package io.capyiot.alarm.fault;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Map;

/**
 * A single media probe rejection is a diagnostic, not a device outage.
 * Keep only the two preceding failures needed for a three-sample decision.
 * The cursor and alarm change in the same transaction, including after a restart.
 */
record StreamFailureWindow(Instant older, Instant latest, Instant confirmedFrom) {
  static final StreamFailureWindow EMPTY = new StreamFailureWindow(null, null, null);
  private static final long WINDOW_SECONDS = 60;

  static StreamFailureWindow restore(Map<String, Object> cursor, long epoch) {
    if (cursor == null || ((Number) cursor.get("session_epoch")).longValue() != epoch)
      return EMPTY;
    return new StreamFailureWindow(
        DbTime.instant(cursor.get("media_older_failure_at")),
        DbTime.instant(cursor.get("media_last_failure_at")), null);
  }

  StreamFailureWindow observe(String access, String stream, Instant sampledAt) {
    // AVAILABLE / UNAVAILABLE are already confirmed by the collector. Access loss
    // starts a different investigation. VERIFYING cannot prove recovery.
    if (!"AVAILABLE".equals(access)) return EMPTY;
    Instant now = sampledAt.truncatedTo(ChronoUnit.MILLIS);
    Instant cutoff = now.minusSeconds(WINDOW_SECONDS);
    Instant first = recent(older, cutoff);
    Instant last = recent(latest, cutoff);
    if ("VERIFYING".equals(stream)) return new StreamFailureWindow(first, last, null);
    if (!"AUTH_FAILED".equals(stream) && !"ERROR".equals(stream)) return EMPTY;
    if (last != null && !now.isAfter(last)) return new StreamFailureWindow(first, last, null);
    return new StreamFailureWindow(last, now, first);
  }

  private static Instant recent(Instant sample, Instant cutoff) {
    return sample == null || sample.isBefore(cutoff) ? null : sample;
  }
}
