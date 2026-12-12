package io.capyiot.collector;

import java.time.Instant;

/** HTTPS session and MQTTS I/O, independent of observation and delivery policy. */
interface PlatformLink extends AutoCloseable {
  final class AuthorizationDenied extends java.io.IOException {
    final long retryAfterSeconds;

    AuthorizationDenied(long retryAfterSeconds) {
      super("PLATFORM_SESSION_DENIED");
      this.retryAfterSeconds = retryAfterSeconds;
    }
  }

  Instant authorize(String session) throws Exception;

  boolean connected();

  void connect() throws Exception;

  void publish(String topic, byte[] body) throws Exception;

  @Override
  void close();
}
