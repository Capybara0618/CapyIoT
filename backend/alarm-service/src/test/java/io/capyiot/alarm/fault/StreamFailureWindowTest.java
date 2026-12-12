package io.capyiot.alarm.fault;

import static org.junit.jupiter.api.Assertions.*;

import java.time.Instant;
import java.util.Map;
import org.junit.jupiter.api.Test;

class StreamFailureWindowTest {
  private static final Instant START = Instant.parse("2026-01-02T00:00:00Z");

  private StreamFailureWindow reject(StreamFailureWindow window, int seconds) {
    return window.observe("AVAILABLE", "AUTH_FAILED", START.plusSeconds(seconds));
  }

  @Test
  void windowSlidesWithoutCountingAReplayedOrProvisionalSample() {
    var initial = reject(StreamFailureWindow.EMPTY, 0);
    var pair = reject(initial, 45);
    assertNull(pair.confirmedFrom());
    assertNull(reject(pair, 45).confirmedFrom());
    assertNull(reject(initial, 0).observe("AVAILABLE", "ERROR", START.plusSeconds(10)).confirmedFrom());
    assertNull(reject(pair, 61).confirmedFrom());
    assertEquals(START, reject(pair, 60).confirmedFrom());
    var waiting = reject(pair, 61).observe("AVAILABLE", "VERIFYING", START.plusSeconds(71));
    assertNull(waiting.confirmedFrom());
    assertEquals(START.plusSeconds(45), reject(waiting, 81).confirmedFrom());
  }

  @Test
  void accessLossConfirmedSuccessAndSessionReplacementClearTheWindow() {
    var pair = reject(reject(StreamFailureWindow.EMPTY, 0), 10);
    assertSame(StreamFailureWindow.EMPTY,
        pair.observe("UNREACHABLE", "NOT_CHECKED", START.plusSeconds(20)));
    assertSame(StreamFailureWindow.EMPTY,
        pair.observe("AVAILABLE", "AVAILABLE", START.plusSeconds(20)));
    var row = Map.<String, Object>of(
        "session_epoch", 2L, "media_older_failure_at", START,
        "media_last_failure_at", START.plusSeconds(10));
    assertNull(reject(StreamFailureWindow.restore(row, 3), 20).confirmedFrom());
    assertEquals(START, reject(StreamFailureWindow.restore(row, 2), 20).confirmedFrom());
  }
}
