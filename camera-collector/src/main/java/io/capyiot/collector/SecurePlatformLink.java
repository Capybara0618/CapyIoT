package io.capyiot.collector;

import com.fasterxml.jackson.databind.*;
import java.net.*;
import java.net.http.*;
import java.nio.file.*;
import java.security.*;
import java.security.cert.CertificateFactory;
import java.time.*;
import java.util.*;
import javax.net.ssl.*;
import org.eclipse.paho.client.mqttv3.*;
import org.eclipse.paho.client.mqttv3.persist.MemoryPersistence;

final class SecurePlatformLink implements PlatformLink {
  private static final ObjectMapper JSON = new ObjectMapper();
  private final CameraConfig config;
  private final String api;
  private final SSLContext tls;
  private final HttpClient http;
  private final MqttClient mqtt;
  private String token;
  private long epoch = -1;
  private long credentialVersion = -1;

  SecurePlatformLink(CameraConfig config, String api, String broker, String ca) throws Exception {
    this.config = config;
    this.api = api;
    requireAddress(URI.create(api), "https");
    requireAddress(URI.create(broker), "ssl");
    var certs = CertificateFactory.getInstance("X.509");
    var trust = KeyStore.getInstance(KeyStore.getDefaultType());
    trust.load(null, null);
    try (var in = Files.newInputStream(Path.of(ca))) {
      int i = 0;
      for (var cert : certs.generateCertificates(in)) trust.setCertificateEntry("ca-" + i++, cert);
    }
    var managers = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
    managers.init(trust);
    tls = SSLContext.getInstance("TLS");
    tls.init(null, managers.getTrustManagers(), null);
    http =
        HttpClient.newBuilder()
            .sslContext(tls)
            .connectTimeout(Duration.ofSeconds(3))
            .followRedirects(HttpClient.Redirect.NEVER)
            .build();
    mqtt = new MqttClient(broker, config.deviceId(), new MemoryPersistence());
    mqtt.setTimeToWait(5000);
  }

  static void requireAddress(URI address, String scheme) {
    if (!scheme.equals(address.getScheme())
        || address.getHost() == null
        || address.getRawUserInfo() != null
        || address.getRawQuery() != null
        || address.getRawFragment() != null) {
      throw new IllegalArgumentException("PLATFORM_TLS_REQUIRED");
    }
  }

  @Override
  public Instant authorize(String session) throws Exception {
    token = null;
    var body =
        JSON.createObjectNode()
            .put("deviceId", config.deviceId())
            .put("sessionId", session)
            .put("secret", PlatformPublisher.secret(config.deviceSecretFile()));
    var req =
        HttpRequest.newBuilder(URI.create(api + "/api/v1/device-sessions"))
            .timeout(Duration.ofSeconds(5))
            .header("Content-Type", "application/json")
            .POST(HttpRequest.BodyPublishers.ofByteArray(JSON.writeValueAsBytes(body)))
            .build();
    var response = http.send(req, HttpResponse.BodyHandlers.ofString());
    // The server counts credential failures over ten minutes and locks for five minutes.
    if (response.statusCode() == 401 || response.statusCode() == 403)
      throw new AuthorizationDenied(601);
    if (response.statusCode() == 429) throw new AuthorizationDenied(300);
    if (response.statusCode() != 200) throw new java.io.IOException("PLATFORM_SESSION_REJECTED");
    var data = JSON.readTree(response.body()).path("data");
    long nextEpoch = data.path("sessionEpoch").asLong(-1);
    long nextCredential = data.path("credentialVersion").asLong(-1);
    String nextToken = data.path("sessionToken").textValue();
    Instant expires = Instant.parse(data.path("expiresAt").asText());
    if (nextToken == null
        || nextToken.isBlank()
        || nextEpoch < 1
        || nextCredential < 0
        || !expires.isAfter(Instant.now()))
      throw new java.io.IOException("INVALID_PLATFORM_SESSION");
    if (epoch != -1 && (epoch != nextEpoch || credentialVersion != nextCredential))
      throw new AuthorizationDenied(601);
    token = nextToken;
    epoch = nextEpoch;
    credentialVersion = nextCredential;
    return expires;
  }

  @Override
  public boolean connected() {
    return mqtt.isConnected();
  }

  @Override
  public void connect() throws Exception {
    if (token == null) throw new java.io.IOException("NO_PLATFORM_SESSION");
    String freshToken = token;
    token = null;
    if (mqtt.isConnected()) mqtt.disconnect(2000);
    var options = new MqttConnectOptions();
    options.setSocketFactory(tls.getSocketFactory());
    options.setHttpsHostnameVerificationEnabled(true);
    options.setUserName(config.deviceId());
    options.setPassword(freshToken.toCharArray());
    options.setCleanSession(true);
    options.setConnectionTimeout(3);
    options.setKeepAliveInterval(20);
    mqtt.connect(options);
  }

  @Override
  public void publish(String topic, byte[] body) throws Exception {
    mqtt.publish(topic, body, 1, false);
  }

  @Override
  public void close() {
    token = null;
    try {
      if (mqtt.isConnected()) mqtt.disconnect(1000);
    } catch (MqttException ignored) {
    }
    try {
      mqtt.close();
    } catch (MqttException ignored) {
    }
    http.shutdownNow();
  }
}
