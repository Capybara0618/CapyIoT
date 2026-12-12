package io.capyiot.collector;

import java.time.Instant;

/** Counts for one sampling cycle. MQTT acknowledgements do not imply platform consumption. */
final class DeliveryCycle {
  enum Failure {
    REJECTED_TIME,
    EXPIRED,
    OVERFLOW,
    SESSION,
    AUTHORIZATION,
    AUTH_BACKOFF,
    CONNECT,
    PUBLISH,
    ENCODING
  }

  final long sample;
  int sessionAttempts, sessionSuccesses;
  int renewalAttempts, renewalSuccesses;
  int reconnectAttempts, reconnectSuccesses;
  int publishAttempts, publishAcks, retries;
  int expired, superseded, rejected, overflow, queued;
  long oldestPendingMs;
  Long lastAckSample;
  Instant lastAckCheckedAt;
  Failure error;

  DeliveryCycle(long sample) {
    this.sample = sample;
  }
}
