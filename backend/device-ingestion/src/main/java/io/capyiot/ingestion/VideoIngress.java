package io.capyiot.ingestion;

import com.fasterxml.jackson.databind.*;
import io.capyiot.contract.*;
import io.capyiot.service.ServiceFailure;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import java.time.*;
import java.util.HexFormat;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import org.eclipse.paho.client.mqttv3.*;
import org.eclipse.paho.client.mqttv3.persist.MemoryPersistence;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.actuate.health.*;
import org.springframework.context.SmartLifecycle;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Component;

@Component("mqttHealthIndicator")
@org.springframework.boot.autoconfigure.condition.ConditionalOnProperty(name="capyiot.mqtt-enabled",havingValue="true",matchIfMissing=true)
class VideoIngress implements SmartLifecycle, HealthIndicator {
  private static final System.Logger LOG = System.getLogger(VideoIngress.class.getName());
  private final KafkaTemplate<String, String> kafka;
  private final ObjectMapper json;
  private final DeviceAuthorityClient devices;
  private final MqttAsyncClient mqtt;
  private final String clientId, ca;
  private final ScheduledExecutorService connection = Executors.newSingleThreadScheduledExecutor();
  private final AtomicBoolean reconnect = new AtomicBoolean();
  private final OrderedMqttDelivery deliveries;
  private final Timer authorityTime, kafkaTime;
  private volatile boolean running, subscribed, stopping;
  private volatile Instant renewAt = Instant.EPOCH;

  VideoIngress(
      KafkaTemplate<String, String> kafka,
      ObjectMapper json,
      MeterRegistry meters,
      @Value("${capyiot.mqtt-url}") String url,
      @Value("${capyiot.mqtt-client-id}") String clientId,
      @Value("${MQTT_CA_FILE:../var/tls/ca.pem}") String ca,
      DeviceAuthorityClient devices)
      throws MqttException {
    if (!url.startsWith("ssl://")) throw new IllegalArgumentException("A09 requires MQTTS");
    this.kafka = kafka;
    this.json =
        json.copy()
            .enable(com.fasterxml.jackson.core.JsonParser.Feature.STRICT_DUPLICATE_DETECTION);
    this.clientId = clientId;
    this.ca = ca;
    this.devices = devices;
    authorityTime = meters.timer("capyiot.mqtt.authority");
    kafkaTime = meters.timer("capyiot.mqtt.kafka");
    mqtt = new MqttAsyncClient(url, clientId, new MemoryPersistence());
    mqtt.setManualAcks(true);
    deliveries = new OrderedMqttDelivery(8, 128, meters, this::publish, message -> {
      if (!mqtt.isConnected()) throw new MqttException(MqttException.REASON_CODE_CLIENT_NOT_CONNECTED);
      mqtt.messageArrivedComplete(message.getId(), message.getQos());
    }, () -> {
      subscribed = false;
      reconnect.set(true);
      LOG.log(System.Logger.Level.WARNING, "MQTT delivery interrupted; unacknowledged messages will be retried");
    });
    mqtt.setCallback(
        new MqttCallback() {
          @Override
          public void connectionLost(Throwable cause) {
            deliveries.pause();
            subscribed = false;
          }

          @Override
          public void deliveryComplete(IMqttDeliveryToken token) {}

          @Override
          public void messageArrived(String topic, MqttMessage message) throws Exception {
            deliveries.receive(topic, message);
          }
        });
  }

  CompletableFuture<?> publish(String topic, MqttMessage message) throws Exception {
    return publish(topic, message, Instant.now());
  }

  private CompletableFuture<?> publish(String topic, MqttMessage message, Instant received) throws Exception {
    VideoDeviceEvent event;
    try {
      if (message.getPayload().length > 16384 || message.getQos() != 1 || message.isRetained())
        throw new IllegalArgumentException();
      JsonNode wire = json.readTree(message.getPayload());
      String[] parts = topic.split("/", -1);
      if (parts.length != 7
          || !parts[0].equals("capyiot")
          || !parts[1].equals("v1")
          || !parts[2].equals("devices")
          || !parts[4].equals("sessions")
          || !parts[6].equals("events")) throw new IllegalArgumentException();
      if (!parts[3].matches("[A-Za-z0-9_-]{1,64}") || !parts[5].matches("[A-Za-z0-9_-]{1,64}"))
        throw new IllegalArgumentException();
      // A subscriber cannot read a publisher's CONNECT password. Broker validates RS256/ACL;
      // ingestion independently reloads the authoritative live session on every message.
      var context = authorityTime.record(() -> devices.session(parts[3], parts[5]));
      if (context == null) throw new IllegalStateException("Session context unavailable");
      var parsed = VideoDeviceMessage.validate(wire, topic, context.deviceType(), received);
      if (parsed.payload().has("monitoringPointId")
          && (context.monitoringPointId() == null
              || !parsed
                  .payload()
                  .path("monitoringPointId")
                  .asText()
                  .equals(context.monitoringPointId()))) throw new IllegalArgumentException();
      event =
          new VideoDeviceEvent(
              parsed.eventId(),
              1,
              parsed.deviceId(),
              parsed.sessionId(),
              parsed.eventType(),
              parsed.streamKey(),
              parsed.sequence(),
              parsed.occurredAt(),
              parsed.payload(),
              context.parkId(),
              context.deviceType(),
              context.source(),
              context.sessionEpoch(),
              context.credentialVersion(),
              received,
              UUID.randomUUID().toString(),
              "device-ingestion");
    } catch (ServiceFailure unavailable) {
      if (!Set.of("DEVICE_AUTHENTICATION_FAILED", "RESOURCE_NOT_FOUND")
          .contains(unavailable.code())) throw unavailable;
      return reject(message, received);
    } catch (IllegalArgumentException
        | com.fasterxml.jackson.core.JsonProcessingException invalid) {
      return reject(message, received);
    }
    String target =
        switch (event.eventType()) {
          case "HEARTBEAT" -> VideoDeviceMessage.HEARTBEAT_TOPIC;
          case "STATUS_OBSERVATION", "CAMERA_REPORT" -> VideoDeviceMessage.STATUS_TOPIC;
          default -> VideoDeviceMessage.EVENT_TOPIC;
        };
    return send(target, event.deviceId(), json.writeValueAsString(event));
  }

  private CompletableFuture<?> send(String topic, String key, String payload) {
    long start = System.nanoTime();
    return kafka.send(topic, key, payload).whenComplete((result, error) ->
        kafkaTime.record(System.nanoTime() - start, TimeUnit.NANOSECONDS));
  }

  private CompletableFuture<?> reject(MqttMessage message, Instant received) throws Exception {
    String hash =
        HexFormat.of()
            .formatHex(
                java.security.MessageDigest.getInstance("SHA-256").digest(message.getPayload()));
    return send(
        "capyiot.device.rejected.v1",
        hash,
        json.writeValueAsString(
            Map.of(
                "source",
                "device-ingestion",
                "receivedAt",
                received,
                "reason",
                "INVALID_DEVICE_MESSAGE",
                "payloadSha256",
                hash)));
  }

  @Override
  public void start() {
    running = true;
    connection.scheduleWithFixedDelay(this::maintain, 0, 1, TimeUnit.SECONDS);
  }

  private void maintain() {
    if (!running) return;
    try {
      if ((reconnect.getAndSet(false) || Instant.now().isAfter(renewAt)) && mqtt.isConnected()) {
        subscribed = false;
        deliveries.pause();
        mqtt.disconnectForcibly(1000, 1000, false);
      }
      if (!mqtt.isConnected()) {
        // Fence the previous connection even if the transport has not yet notified connectionLost.
        deliveries.pause();
        var identity = devices.credential(clientId);
        if (identity == null || identity.token().isBlank())
          throw new IllegalStateException("Ingestion credential unavailable");
        var options = new MqttConnectOptions();
        options.setCleanSession(false);
        options.setConnectionTimeout(10);
        options.setKeepAliveInterval(30);
        options.setSocketFactory(LocalTls.sockets(ca));
        options.setHttpsHostnameVerificationEnabled(true);
        options.setUserName("device-ingestion");
        options.setPassword(identity.token().toCharArray());
        // Persistent messages can arrive as soon as CONNACK is processed.
        if (stopping) return;
        deliveries.resume();
        mqtt.connect(options).waitForCompletion(15000);
        mqtt.subscribe("capyiot/v1/devices/+/sessions/+/events", 1).waitForCompletion(15000);
        renewAt = Instant.now().plusSeconds(720);
        subscribed = true;
      }
    } catch (Exception failure) {
      deliveries.pause();
      subscribed = false;
      reconnect.set(true);
      LOG.log(
          System.Logger.Level.WARNING,
          "Secure MQTT connection will retry: "
              + (failure instanceof ServiceFailure service
                  ? service.code()
                  : failure instanceof MqttException mqttFailure
                      ? "MQTT_" + mqttFailure.getReasonCode()
                      : failure.getClass().getSimpleName()));
    }
  }

  @Override
  public void stop() {
    stopping = true;
    running = false;
    connection.shutdownNow();
    // Keep the persistent subscription. Only Kafka-acknowledged callbacks may acknowledge MQTT.
    deliveries.stop();
    try {
      mqtt.disconnectForcibly(1000, 1000, false);
      mqtt.close();
    } catch (MqttException ignored) {
    }
  }

  @Override
  public boolean isRunning() {
    return running;
  }

  @Override public int getPhase() { return Integer.MAX_VALUE; }

  @Override
  public Health health() {
    return subscribed && !reconnect.get() && mqtt.isConnected() ? Health.up().build() : Health.down().build();
  }
}
