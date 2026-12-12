package io.capyiot.collector;

import static io.capyiot.collector.DeliveryCycle.Failure.*;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.UUID;

/** Single owner per device. Never carries deliveries across a publisher/session replacement. */
final class PlatformPublisher implements AutoCloseable {
  private static final ObjectMapper JSON = new ObjectMapper();
  // Leave ten seconds of the platform's thirty-second admission window for transport and ingestion.
  static final int MAX_AGE_SECONDS = 20;
  private static final int RENEW_BEFORE_SECONDS = 60;
  // A quick follow-up requires a current ACK (empty queue). With pending deliveries the
  // normal delay of at least five seconds bounds the queue to four unexpired samples.
  static final int MAX_PENDING = 4;

  private static final class Pending {
    final long sample;
    final Instant checkedAt;
    final CameraProbe.Result state;
    final byte[] body;
    boolean attempted;

    Pending(long sample, Instant checkedAt, CameraProbe.Result state, byte[] body) {
      this.sample = sample;
      this.checkedAt = checkedAt;
      this.state = state;
      this.body = body;
    }
  }

  private final String device, collector, session = UUID.randomUUID().toString(), topic;
  private final PlatformLink link;
  private final Clock clock;
  private final ArrayDeque<Pending> pending = new ArrayDeque<>(MAX_PENDING);
  private Instant expires = Instant.EPOCH;
  private Instant retryAuthorizationAt = Instant.EPOCH;
  private Instant lastAccepted;
  private boolean connectedOnce, reconnectRequired;
  private long sequence;
  private DeliveryCycle cycle;

  PlatformPublisher(CameraConfig config, String collector, String api, String broker, String ca)
      throws Exception {
    this(
        config.deviceId(),
        collector,
        new SecurePlatformLink(config, api, broker, ca),
        Clock.systemUTC());
  }

  PlatformPublisher(String device, String collector, PlatformLink link, Clock clock) {
    this.device = device;
    this.collector = collector;
    this.link = link;
    this.clock = clock;
    this.topic = "capyiot/v1/devices/" + device + "/sessions/" + session + "/events";
  }

  DeliveryCycle cycle() {
    return cycle;
  }

  void report(CameraProbe.Result result, Instant checkedAt) throws Exception {
    cycle = new DeliveryCycle(++sequence);
    try {
      var now = clock.instant();
      discardExpired(now);
      if (checkedAt.isAfter(now.plusSeconds(5))
          || lastAccepted != null && !checkedAt.isAfter(lastAccepted)) {
        cycle.rejected++;
        cycle.error = REJECTED_TIME;
        return;
      }
      if (expired(checkedAt, now)) {
        cycle.expired++;
        cycle.error = EXPIRED;
        return;
      }

      // Record the new observation before retrying an older message. Never change the identity
      // or bytes of a message whose broker acknowledgement may have been lost.
      enqueue(result, checkedAt);
      lastAccepted = checkedAt;
      ensureConnected();
      while (!pending.isEmpty()) {
        // Session acquisition, connecting and each QoS 1 acknowledgement can all block.
        now = clock.instant();
        discardExpired(now);
        if (pending.isEmpty()) break;
        if (!expires.isAfter(now) || !link.connected()) {
          cycle.error = CONNECT;
          reconnectRequired = true;
          throw new IOException("PLATFORM_CONNECTION_EXPIRED");
        }
        var delivery = pending.getFirst();
        if (delivery.attempted) cycle.retries++;
        delivery.attempted = true;
        cycle.publishAttempts++;
        try {
          link.publish(topic, delivery.body);
        } catch (Exception loss) {
          cycle.error = PUBLISH;
          reconnectRequired = true;
          throw loss;
        }
        cycle.publishAcks++;
        cycle.lastAckSample = delivery.sample;
        cycle.lastAckCheckedAt = delivery.checkedAt;
        pending.removeFirst();
      }
    } finally {
      var now = clock.instant();
      discardExpired(now);
      cycle.queued = pending.size();
      if (!pending.isEmpty()) {
        cycle.oldestPendingMs =
            Math.max(0, Duration.between(pending.getFirst().checkedAt, now).toMillis());
      }
    }
  }

  private void ensureConnected() throws Exception {
    var now = clock.instant();
    boolean renewal = connectedOnce && !expires.isAfter(now.plusSeconds(RENEW_BEFORE_SECONDS));
    if (connectedOnce && !renewal && !reconnectRequired && link.connected()) return;
    if (now.isBefore(retryAuthorizationAt)) {
      cycle.error = AUTH_BACKOFF;
      throw new IOException("PLATFORM_AUTH_BACKOFF");
    }
    reconnectRequired = true;
    cycle.sessionAttempts++;
    if (renewal) cycle.renewalAttempts++;
    Instant grantedUntil;
    try {
      grantedUntil = link.authorize(session);
      if (!grantedUntil.isAfter(clock.instant())) throw new IOException("INVALID_PLATFORM_SESSION");
    } catch (PlatformLink.AuthorizationDenied denied) {
      // Do not repeatedly submit a rejected credential or create a fresh session to evade
      // revocation.
      retryAuthorizationAt = clock.instant().plusSeconds(denied.retryAfterSeconds);
      cycle.error = AUTHORIZATION;
      throw denied;
    } catch (Exception failure) {
      cycle.error = SESSION;
      throw failure;
    }
    cycle.sessionSuccesses++;
    if (renewal) cycle.renewalSuccesses++;
    expires = grantedUntil;
    if (connectedOnce) cycle.reconnectAttempts++;
    try {
      link.connect();
      if (!link.connected()) throw new IOException("PLATFORM_CONNECT_INCOMPLETE");
    } catch (Exception failure) {
      cycle.error = CONNECT;
      throw failure;
    }
    if (connectedOnce) cycle.reconnectSuccesses++;
    connectedOnce = true;
    reconnectRequired = false;
  }

  private static boolean expired(Instant checkedAt, Instant now) {
    return !checkedAt.isAfter(now.minusSeconds(MAX_AGE_SECONDS));
  }

  private void discardExpired(Instant now) {
    while (!pending.isEmpty() && expired(pending.getFirst().checkedAt, now)) {
      pending.removeFirst();
      cycle.expired++;
      if (cycle.error == null) cycle.error = EXPIRED;
    }
    // A wall-clock correction must not make queued reports appear to come from the future.
    while (!pending.isEmpty() && pending.getLast().checkedAt.isAfter(now.plusSeconds(5))) {
      pending.removeLast();
      cycle.rejected++;
      if (cycle.error == null) cycle.error = REJECTED_TIME;
    }
  }

  private void enqueue(CameraProbe.Result state, Instant checkedAt) throws IOException {
    byte[] body;
    try {
      body = encode(state, checkedAt);
    } catch (IOException failure) {
      cycle.error = ENCODING;
      throw failure;
    }
    // Keep the first occurrence of a change. Only coalesce identical, never-attempted
    // continuations. A loss followed by a recovery therefore survives a short outage.
    if (pending.size() >= 2) {
      var it = pending.descendingIterator();
      var latest = it.next();
      if (!latest.attempted && latest.state.equals(state) && it.next().state.equals(state)) {
        pending.removeLast();
        cycle.superseded++;
      }
    }
    if (pending.size() >= MAX_PENDING) {
      // Only possible outside the normal sampling cadence. Protect the unacknowledged head
      // and the latest state; make any loss of intermediate evidence explicit.
      var it = pending.iterator();
      it.next();
      it.next();
      it.remove();
      cycle.overflow++;
      cycle.error = OVERFLOW;
    }
    pending.addLast(new Pending(cycle.sample, checkedAt, state, body));
  }

  private byte[] encode(CameraProbe.Result result, Instant checkedAt) throws IOException {
    var payload =
        JSON.createObjectNode()
            .put("collectorId", collector)
            .put("resourceType", "DEVICE")
            .put("resourceKey", "device")
            .put("deviceAccess", result.access())
            .put("streamStatus", result.stream());
    if (result.model() != null) payload.put("model", result.model());
    if (result.firmware() != null) payload.put("firmware", result.firmware());
    if (result.serial() != null) payload.put("serialNumber", result.serial());
    var event =
        JSON.createObjectNode()
            .put("eventId", UUID.randomUUID().toString())
            .put("schemaVersion", 1)
            .put("deviceId", device)
            .put("sessionId", session)
            .put("eventType", "CAMERA_REPORT")
            .put("streamKey", "COLLECTION/DEVICE/device")
            .put("sequence", cycle.sample)
            .put("occurredAt", checkedAt.toString());
    event.set("payload", payload);
    return JSON.writeValueAsBytes(event);
  }

  static String secret(String path) throws IOException {
    var file = Path.of(path);
    if (Files.size(file) > 4096) throw new IOException("INVALID_SECRET_FILE");
    String value = Files.readString(file).stripTrailing();
    if (value.isBlank() || value.length() > 256 || value.chars().anyMatch(Character::isISOControl))
      throw new IOException("INVALID_SECRET_FILE");
    return value;
  }

  @Override
  public void close() {
    pending.clear();
    link.close();
  }
}
