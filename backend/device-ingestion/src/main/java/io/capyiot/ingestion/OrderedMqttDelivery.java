package io.capyiot.ingestion;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.*;
import org.eclipse.paho.client.mqttv3.MqttException;
import org.eclipse.paho.client.mqttv3.MqttMessage;

/**
 * Bound all retained deliveries, including queued work and successful sends waiting for PUBACK.
 * A device advances after Kafka confirms its predecessor. Unrelated devices can validate in
 * parallel, while MQTT acknowledgments are issued in receive order on the current connection.
 */
final class OrderedMqttDelivery {
  @FunctionalInterface
  interface Publisher {
    CompletableFuture<?> publish(String topic, MqttMessage message, Instant received) throws Exception;
  }

  @FunctionalInterface
  interface Ack {
    void complete(MqttMessage message) throws MqttException;
  }

  private static final class Delivery {
    final String device, topic;
    final MqttMessage message;
    final Instant received;
    final long start, generation;
    boolean confirmed;

    Delivery(String device, String topic, MqttMessage message, Instant received, long start, long generation) {
      this.device = device;
      this.topic = topic;
      this.message = message;
      this.received = received;
      this.start = start;
      this.generation = generation;
    }
  }

  private final int capacity;
  private final Semaphore slots;
  private final ExecutorService workers;
  private final Publisher publisher;
  private final Ack ack;
  private final Runnable reconnect;
  private final Timer queueTime, ackTime;
  private final Counter acknowledgments, failures;
  // All queue ownership, connection changes and ACK decisions use the same monitor.
  private final Map<String, ArrayDeque<Delivery>> devices = new HashMap<>();
  private final ArrayDeque<Delivery> pending = new ArrayDeque<>();
  private long generation;
  private boolean paused, stopping;

  OrderedMqttDelivery(int parallelism, int capacity, MeterRegistry meters, Publisher publisher,
                      Ack ack, Runnable reconnect) {
    if (parallelism < 1 || parallelism > capacity) throw new IllegalArgumentException("Invalid parallelism");
    this.capacity = capacity;
    slots = new Semaphore(capacity);
    this.publisher = publisher;
    this.ack = ack;
    this.reconnect = reconnect;
    workers = new ThreadPoolExecutor(parallelism, parallelism, 0L, TimeUnit.SECONDS,
        new ArrayBlockingQueue<>(capacity), Thread.ofPlatform().name("mqtt-publish-", 0).factory());
    queueTime = meters.timer("capyiot.mqtt.queue");
    ackTime = meters.timer("capyiot.mqtt.delivery");
    acknowledgments = meters.counter("capyiot.mqtt.ack");
    failures = meters.counter("capyiot.mqtt.delivery.failures");
    meters.gauge("capyiot.mqtt.inflight", slots, s -> capacity - s.availablePermits());
  }

  void receive(String topic, MqttMessage message) throws InterruptedException, MqttException {
    Instant received = Instant.now();
    long start = System.nanoTime();
    long seen;
    synchronized (this) {
      seen = generation;
      requireActive(seen);
    }
    // Block the broker callback only for intentional backpressure, not for a remote lookup.
    while (!slots.tryAcquire(200, TimeUnit.MILLISECONDS)) requireActive(seen);
    synchronized (this) {
      try {
        requireActive(seen);
      } catch (MqttException closed) {
        slots.release();
        throw closed;
      }
      String[] parts = topic.split("/", 5);
      String device = parts.length == 5 ? parts[3] : "";
      var job = new Delivery(device, topic, message, received, start, seen);
      pending.addLast(job);
      var lane = devices.computeIfAbsent(device, key -> new ArrayDeque<>());
      lane.addLast(job);
      if (lane.size() == 1) schedule(job);
    }
  }

  private synchronized void requireActive(long seen) throws MqttException {
    if (stopping || paused || seen != generation)
      throw new MqttException(MqttException.REASON_CODE_CLIENT_DISCONNECTING);
  }

  private void schedule(Delivery job) {
    workers.execute(() -> {
      synchronized (this) {
        if (generation != job.generation) {
          finish(job, null);
          return;
        }
      }
      queueTime.record(System.nanoTime() - job.start, TimeUnit.NANOSECONDS);
      try {
        publisher.publish(job.topic, job.message, job.received)
            .whenComplete((result, failure) -> finish(job, failure));
      } catch (Exception failure) {
        finish(job, failure);
      }
    });
  }

  private synchronized void finish(Delivery job, Throwable failure) {
    if (job.generation != generation) {
      slots.release(); // invalidated while the authority or Kafka request was outstanding
    } else {
      job.confirmed = true;
      if (failure == null) {
        try {
          while (!pending.isEmpty() && pending.getFirst().confirmed) {
            var head = pending.getFirst();
            ack.complete(head.message);
            pending.removeFirst();
            slots.release();
            acknowledgments.increment();
            ackTime.record(System.nanoTime() - head.start, TimeUnit.NANOSECONDS);
          }
        } catch (MqttException | RuntimeException ackFailure) {
          failure = ackFailure;
        }
      }
      if (failure != null) {
        failures.increment();
        pause();
        reconnect.run();
      }
    }
    var lane = devices.get(job.device);
    lane.removeFirst();
    // Never dispatch queued work from a failed connection. The persistent subscription
    // redelivers it, and the new attempt must perform the full session check again.
    while (!lane.isEmpty() && lane.getFirst().generation != generation) {
      lane.removeFirst();
      slots.release();
    }
    if (lane.isEmpty()) devices.remove(job.device);
    else schedule(lane.getFirst());
  }

  synchronized void pause() {
    generation++;
    paused = true;
    // Waiting or executing deliveries still own their permits until their lane drains.
    for (var entry : pending) if (entry.confirmed) slots.release();
    pending.clear();
  }

  synchronized void resume() {
    if (!stopping) paused = false;
  }

  void stop() {
    synchronized (this) {
      stopping = true;
    }
    try {
      if (slots.tryAcquire(capacity, 30, TimeUnit.SECONDS)) slots.release(capacity);
    } catch (InterruptedException interrupted) {
      Thread.currentThread().interrupt();
    } finally {
      pause();
      workers.shutdownNow();
    }
  }
}
