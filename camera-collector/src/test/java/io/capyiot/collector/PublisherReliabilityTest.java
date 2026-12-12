package io.capyiot.collector;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.net.URI;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.Test;

class PublisherReliabilityTest {
  private static final Instant START = Instant.parse("2026-01-01T00:00:00Z");
  private static final CameraProbe.Result ONLINE =
      new CameraProbe.Result("AVAILABLE", "AVAILABLE", null, null, "fixture");
  private static final CameraProbe.Result OFFLINE =
      new CameraProbe.Result("UNREACHABLE", "NOT_CHECKED", null, null, null);
  private final Link link = new Link();
  private final PlatformPublisher publisher = new PlatformPublisher("fixture", "local", link, link);

  private DeliveryCycle send(int second, CameraProbe.Result result) throws Exception {
    link.now = START.plusSeconds(second);
    publisher.report(result, link.now);
    return publisher.cycle();
  }

  private DeliveryCycle fail(int second, CameraProbe.Result result, DeliveryCycle.Failure cause) {
    assertThatThrownBy(() -> send(second, result)).isInstanceOf(IOException.class);
    var cycle = publisher.cycle();
    assertThat(cycle.error).isEqualTo(cause);
    return cycle;
  }

  @Test
  void anUnacknowledgedFaultIsRetriedBeforeItsRecoveryWithIdenticalBytes() throws Exception {
    link.broken = true;
    var loss = fail(0, OFFLINE, DeliveryCycle.Failure.PUBLISH);
    assertThat(loss.queued).isEqualTo(1);
    assertThat(loss.publishAcks).isZero();
    assertThat(loss.lastAckSample).isNull();
    link.broken = false;
    var recovered = send(10, ONLINE);
    assertThat(link.bodies.get(0)).containsExactly(link.bodies.get(1));
    assertThat(link.sequences()).containsExactly(1L, 1L, 2L);
    assertThat(recovered.retries).isEqualTo(1);
    assertThat(recovered.reconnectAttempts).isEqualTo(1);
    assertThat(recovered.reconnectSuccesses).isEqualTo(1);
    assertThat(recovered.publishAcks).isEqualTo(2);
    assertThat(recovered.queued).isZero();
    assertThat(recovered.lastAckSample).isEqualTo(2L);
    assertThat(recovered.lastAckCheckedAt).isEqualTo(link.now);
  }

  @Test
  void coalescingOnlyReplacesAnUnsentContinuationAndKeepsTheTransition() throws Exception {
    link.connectFailure = true;
    fail(0, ONLINE, DeliveryCycle.Failure.CONNECT);
    fail(5, OFFLINE, DeliveryCycle.Failure.CONNECT);
    fail(10, OFFLINE, DeliveryCycle.Failure.CONNECT);
    var replaced = fail(15, OFFLINE, DeliveryCycle.Failure.CONNECT);
    assertThat(replaced.queued).isEqualTo(3);
    assertThat(replaced.superseded).isEqualTo(1);
    assertThat(replaced.oldestPendingMs).isEqualTo(15000L);
    link.connectFailure = false;
    var delivered = send(20, ONLINE);
    assertThat(delivered.expired).isEqualTo(1);
    assertThat(delivered.retries).isZero();
    assertThat(link.sequences()).containsExactly(2L, 4L, 5L);
  }

  @Test
  void outOfCadenceBurstHasAHardLimitAndExposesLoss() throws Exception {
    link.connectFailure = true;
    for (int i = 0; i < PlatformPublisher.MAX_PENDING; i++) {
      var cycle = fail(i, i % 2 == 0 ? ONLINE : OFFLINE, DeliveryCycle.Failure.CONNECT);
      assertThat(cycle.overflow).isZero();
    }
    var overflow = fail(4, ONLINE, DeliveryCycle.Failure.CONNECT);
    assertThat(overflow.queued).isEqualTo(PlatformPublisher.MAX_PENDING);
    assertThat(overflow.overflow).isEqualTo(1);
    link.connectFailure = false;
    var latest = send(5, OFFLINE);
    assertThat(latest.overflow).isEqualTo(1);
    assertThat(latest.queued).isZero();
    assertThat(link.sequences()).containsExactly(1L, 4L, 5L, 6L);
  }

  @Test
  void aSlowAcknowledgementCannotCauseTheNextQueuedSampleToOutliveItsDeadline() throws Exception {
    link.broken = true;
    fail(0, OFFLINE, DeliveryCycle.Failure.PUBLISH);
    link.broken = false;
    link.ackDelaySeconds = 20;
    var cycle = send(10, ONLINE);
    assertThat(link.sequences()).containsExactly(1L, 1L);
    assertThat(cycle.expired).isEqualTo(1);
    assertThat(cycle.queued).isZero();
    assertThat(cycle.lastAckSample).isEqualTo(1L);
  }

  @Test
  void aDeniedSessionUsesBackoffAndARejectedCredentialCannotBeBypassedByChangingTheSessionId()
      throws Exception {
    link.denied = true;
    var rejected = fail(0, ONLINE, DeliveryCycle.Failure.AUTHORIZATION);
    assertThat(rejected.sessionSuccesses).isZero();
    var blocked = fail(10, OFFLINE, DeliveryCycle.Failure.AUTH_BACKOFF);
    assertThat(blocked.sessionAttempts).isZero();
    assertThat(link.bodies).isEmpty();
    link.denied = false;
    var restored = send(601, ONLINE);
    assertThat(restored.expired).isEqualTo(2);
    assertThat(link.sequences()).containsExactly(3L);
    assertThat(link.sessionIds).hasSize(2).containsOnly(link.sessionIds.getFirst());
  }

  @Test
  void oneRenewalIsCountedIndependentlyFromMqttReconnection() throws Exception {
    var first = send(0, ONLINE);
    assertThat(first.sessionSuccesses).isEqualTo(1);
    assertThat(first.renewalAttempts).isZero();
    assertThat(first.reconnectAttempts).isZero();
    assertThat(send(839, ONLINE).sessionAttempts).isZero();
    link.connectFailure = true;
    var broken = fail(840, OFFLINE, DeliveryCycle.Failure.CONNECT);
    assertThat(broken.renewalAttempts).isEqualTo(1);
    assertThat(broken.renewalSuccesses).isEqualTo(1);
    assertThat(broken.reconnectAttempts).isEqualTo(1);
    assertThat(broken.reconnectSuccesses).isZero();
    link.connectFailure = false;
    var retry = send(850, ONLINE);
    assertThat(retry.renewalAttempts).isZero();
    assertThat(retry.reconnectSuccesses).isEqualTo(1);
    assertThat(link.sequences()).containsExactly(1L, 2L, 3L, 4L);
  }

  @Test
  void staleDuplicateFutureAndReorderedSamplesDoNotRefreshThePlatform() throws Exception {
    send(10, OFFLINE);
    link.now = START.plusSeconds(40);
    for (int time : new int[] {10, 9, 46, 20}) {
      publisher.report(ONLINE, START.plusSeconds(time));
      var cycle = publisher.cycle();
      assertThat(cycle.expired + cycle.rejected).isEqualTo(1);
      assertThat(cycle.publishAttempts).isZero();
    }
    assertThat(link.sequences()).containsExactly(1L);
    assertThat(send(41, ONLINE).publishAcks).isEqualTo(1);
  }

  @Test
  void platformCredentialsStayOutOfUrlsAndBothLinksRequireTls() {
    SecurePlatformLink.requireAddress(URI.create("https://platform.test"), "https");
    SecurePlatformLink.requireAddress(URI.create("ssl://broker.test:8883"), "ssl");
    for (String address :
        List.of(
            "http://platform.test",
            "https://user@platform.test",
            "https://platform.test?token=x",
            "https:/path")) {
      assertThatThrownBy(() -> SecurePlatformLink.requireAddress(URI.create(address), "https"))
          .isInstanceOf(IllegalArgumentException.class)
          .hasMessage("PLATFORM_TLS_REQUIRED");
    }
  }

  static final class Link extends Clock implements PlatformLink {
    final List<byte[]> bodies = new ArrayList<>();
    final List<String> sessionIds = new ArrayList<>();
    boolean connected, connectFailure, broken, denied;
    int ackDelaySeconds;
    Instant now = START;

    @Override
    public Instant instant() {
      return now;
    }

    @Override
    public ZoneId getZone() {
      return ZoneOffset.UTC;
    }

    @Override
    public Clock withZone(ZoneId zone) {
      return Clock.fixed(now, zone);
    }

    @Override
    public Instant authorize(String session) throws IOException {
      sessionIds.add(session);
      if (denied) throw new AuthorizationDenied(601);
      return now.plusSeconds(900);
    }

    @Override
    public boolean connected() {
      return connected;
    }

    @Override
    public void connect() throws IOException {
      if (connectFailure) throw new IOException("connection failed");
      connected = true;
    }

    @Override
    public void publish(String topic, byte[] body) throws IOException {
      bodies.add(body.clone());
      now = now.plusSeconds(ackDelaySeconds);
      if (broken) throw new IOException("simulated transport loss");
    }

    List<Long> sequences() throws IOException {
      var mapper = new ObjectMapper();
      var numbers = new ArrayList<Long>();
      for (var body : bodies) {
        JsonNode data = mapper.readTree(body);
        numbers.add(data.path("sequence").asLong());
      }
      return numbers;
    }

    @Override
    public void close() {
      connected = false;
    }
  }
}
