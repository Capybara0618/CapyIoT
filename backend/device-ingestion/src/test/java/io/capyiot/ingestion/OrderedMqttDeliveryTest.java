package io.capyiot.ingestion;

import static org.assertj.core.api.Assertions.*;
import static org.awaitility.Awaitility.await;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import org.eclipse.paho.client.mqttv3.*;
import org.junit.jupiter.api.Test;

class OrderedMqttDeliveryTest {
  private static final String A = "capyiot/v1/devices/one/sessions/boot/events";
  private static final String A_NEW = "capyiot/v1/devices/one/sessions/replaced/events";
  private static final String B = "capyiot/v1/devices/two/sessions/boot/events";
  private static final Duration LIMIT = Duration.ofSeconds(5);
  private final SimpleMeterRegistry meters = new SimpleMeterRegistry();
  private final List<MqttMessage> acks = new CopyOnWriteArrayList<>();
  private final AtomicInteger reconnects = new AtomicInteger();

  private OrderedMqttDelivery delivery(int size, OrderedMqttDelivery.Publisher publisher) {
    return new OrderedMqttDelivery(2, size, meters, publisher, acks::add, reconnects::incrementAndGet);
  }

  private double inflight() {
    return meters.get("capyiot.mqtt.inflight").gauge().value();
  }

  @Test
  void parallelAuthorityReadsDoNotOvertakeEarlierDeviceMessageOrAcknowledgeOutOfOrder() throws Exception {
    var first = new MqttMessage();
    var next = new MqttMessage();
    var other = new MqttMessage();
    var remote = new CountDownLatch(1);
    var firstKafka = new CompletableFuture<>();
    List<MqttMessage> started = new CopyOnWriteArrayList<>();
    var deliveries = delivery(4, (topic, message, instant) -> {
      started.add(message);
      if (message == first) {
        remote.await();
        return firstKafka;
      }
      return CompletableFuture.completedFuture(null);
    });
    try {
      deliveries.receive(A, first);
      deliveries.receive(A_NEW, next);
      deliveries.receive(B, other);
      await().atMost(LIMIT).untilAsserted(() -> assertThat(started).containsExactlyInAnyOrder(first, other));
      remote.countDown();
      assertThat(acks).isEmpty();
      assertThat(inflight()).isEqualTo(3);
      firstKafka.complete(null);
      await().atMost(LIMIT).untilAsserted(() -> assertThat(acks).containsExactly(first, next, other));
      assertThat(started).endsWith(next);
      await().atMost(LIMIT).until(() -> inflight() == 0);
      assertThat(meters.get("capyiot.mqtt.queue").timer().count()).isEqualTo(3);
    } finally {
      remote.countDown();
      firstKafka.cancel(false);
      deliveries.stop();
    }
  }

  @Test
  void aFailedHeadInvalidatesQueuedWorkAndUnconfirmedAcksUntilPersistentRedelivery() throws Exception {
    var first = new MqttMessage();
    var queued = new MqttMessage();
    var other = new MqttMessage();
    var firstKafka = new CompletableFuture<>();
    List<MqttMessage> published = new CopyOnWriteArrayList<>();
    var deliveries = delivery(3, (topic, message, instant) -> {
      published.add(message);
      return message == first ? firstKafka : CompletableFuture.completedFuture(null);
    });
    try {
      deliveries.receive(A, first);
      deliveries.receive(A, queued);
      deliveries.receive(B, other);
      await().atMost(LIMIT).until(() -> published.size() == 2);
      firstKafka.completeExceptionally(new IllegalStateException("Kafka failed"));
      await().atMost(LIMIT).until(() -> inflight() == 0);
      assertThat(reconnects.get()).isOne();
      assertThat(published).doesNotContain(queued);
      assertThat(acks).isEmpty();
      assertThatThrownBy(() -> deliveries.receive(B, other)).isInstanceOf(MqttException.class);
      deliveries.resume();
      deliveries.receive(A, queued);
      await().atMost(LIMIT).untilAsserted(() -> assertThat(acks).containsExactly(queued));
    } finally {
      firstKafka.cancel(false);
      deliveries.stop();
    }
  }

  @Test
  void oldConnectionCannotAcknowledgeAPacketIdReusedAfterReconnect() throws Exception {
    var previous = new MqttMessage();
    var replay = new MqttMessage();
    var sent = new CountDownLatch(1);
    var late = new CompletableFuture<>();
    var deliveries = delivery(2, (topic, message, instant) -> {
      sent.countDown();
      return message == previous ? late : CompletableFuture.completedFuture(null);
    });
    try {
      deliveries.receive(A, previous);
      assertThat(sent.await(5, TimeUnit.SECONDS)).isTrue();
      deliveries.pause();
      deliveries.resume();
      deliveries.receive(A, replay);
      late.complete(null);
      await().atMost(LIMIT).until(() -> inflight() == 0);
      assertThat(acks).containsExactly(replay);
    } finally {
      late.cancel(false);
      deliveries.stop();
    }
  }

  @Test
  void boundedWindowIncludesConfirmedMessagesWaitingForEarlierAcknowledgments() throws Exception {
    var slow = new MqttMessage();
    var other = new MqttMessage();
    var third = new MqttMessage();
    var late = new CompletableFuture<>();
    var deliveries = delivery(2, (topic, message, instant) ->
        message == slow ? late : CompletableFuture.completedFuture(null));
    try {
      deliveries.receive(A, slow);
      deliveries.receive(B, other);
      await().atMost(LIMIT).until(() -> meters.get("capyiot.mqtt.queue").timer().count() == 2);
      var waiting = CompletableFuture.runAsync(() -> {
        try { deliveries.receive(B, third); }
        catch (Exception failure) { throw new CompletionException(failure); }
      });
      assertThatThrownBy(() -> waiting.get(150, TimeUnit.MILLISECONDS)).isInstanceOf(TimeoutException.class);
      assertThat(inflight()).isEqualTo(2);
      late.complete(null);
      waiting.get(5, TimeUnit.SECONDS);
      await().atMost(LIMIT).until(() -> inflight() == 0);
      assertThat(acks).containsExactly(slow, other, third);
    } finally {
      late.cancel(false);
      deliveries.stop();
    }
  }

  @Test
  void failedManualAcknowledgmentRequestsReconnectWithoutLeavingAStuckPermit() throws Exception {
    var deliveries = new OrderedMqttDelivery(1, 1, meters,
        (topic, message, instant) -> CompletableFuture.completedFuture(null),
        message -> { throw new MqttException(MqttException.REASON_CODE_CLIENT_NOT_CONNECTED); },
        reconnects::incrementAndGet);
    try {
      deliveries.receive(A, new MqttMessage());
      await().atMost(LIMIT).until(() -> reconnects.get() == 1);
      assertThat(inflight()).isZero();
      assertThat(meters.get("capyiot.mqtt.ack").counter().count()).isZero();
    } finally {
      deliveries.stop();
    }
  }
}
