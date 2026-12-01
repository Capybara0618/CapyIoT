package io.capyiot.collector;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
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

final class PlatformPublisher implements AutoCloseable {
  private static final ObjectMapper JSON=new ObjectMapper();
  private final CameraConfig config;
  private final String api,collector,session=UUID.randomUUID().toString();
  private final SSLContext tls;
  private final HttpClient http;
  private final MqttClient mqtt;
  private Instant expires=Instant.EPOCH;
  private long sequence;
  private ObjectNode pending;
  PlatformPublisher(CameraConfig config,String collector,String api,String broker,String ca)throws Exception {
    this.config=config;this.collector=collector;this.api=api;
    if(!"https".equals(URI.create(api).getScheme())||!"ssl".equals(URI.create(broker).getScheme())||URI.create(api).getUserInfo()!=null||URI.create(broker).getUserInfo()!=null)throw new IllegalArgumentException("PLATFORM_TLS_REQUIRED");
    var certs=CertificateFactory.getInstance("X.509");var trust=KeyStore.getInstance(KeyStore.getDefaultType());trust.load(null,null);
    try(var in=Files.newInputStream(Path.of(ca))){int i=0;for(var cert:certs.generateCertificates(in))trust.setCertificateEntry("ca-"+i++,cert);}
    var managers=TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());managers.init(trust);
    tls=SSLContext.getInstance("TLS");tls.init(null,managers.getTrustManagers(),null);
    http=HttpClient.newBuilder().sslContext(tls).connectTimeout(Duration.ofSeconds(3)).followRedirects(HttpClient.Redirect.NEVER).build();
    mqtt=new MqttClient(broker,config.deviceId(),new MemoryPersistence());mqtt.setTimeToWait(5000);
  }
  void report(CameraProbe.Result result,Instant checkedAt)throws Exception {
    // Keep one unacknowledged observation for a bounded retry; do not build an old-state backlog.
    if(pending!=null) {
      if(Instant.parse(pending.path("occurredAt").asText()).isAfter(Instant.now().minusSeconds(20))) {
        send();return;
      }
      pending=null;
    }
    var p=JSON.createObjectNode().put("collectorId",collector).put("resourceType","DEVICE").put("resourceKey","device")
        .put("deviceAccess",result.access()).put("streamStatus",result.stream());
    if(result.model()!=null)p.put("model",result.model());if(result.firmware()!=null)p.put("firmware",result.firmware());if(result.serial()!=null)p.put("serialNumber",result.serial());
    pending=JSON.createObjectNode().put("eventId",UUID.randomUUID().toString()).put("schemaVersion",1).put("deviceId",config.deviceId())
        .put("sessionId",session).put("eventType","CAMERA_REPORT").put("streamKey","COLLECTION/DEVICE/device").put("sequence",++sequence).put("occurredAt",checkedAt.toString());
    pending.set("payload",p);send();
  }
  private void send()throws Exception {
    if(!expires.isAfter(Instant.now().plusSeconds(60))) {
      var body=JSON.createObjectNode().put("deviceId",config.deviceId()).put("sessionId",session).put("secret",secret(config.deviceSecretFile()));
      var req=HttpRequest.newBuilder(URI.create(api+"/api/v1/device-sessions")).timeout(Duration.ofSeconds(5)).header("Content-Type","application/json")
          .POST(HttpRequest.BodyPublishers.ofByteArray(JSON.writeValueAsBytes(body))).build();
      var response=http.send(req,HttpResponse.BodyHandlers.ofString());
      if(response.statusCode()!=200)throw new java.io.IOException("PLATFORM_SESSION_REJECTED");
      var data=JSON.readTree(response.body()).path("data");String token=data.path("sessionToken").asText();expires=Instant.parse(data.path("expiresAt").asText());
      if(token.isBlank()||!expires.isAfter(Instant.now()))throw new java.io.IOException("INVALID_PLATFORM_SESSION");
      if(mqtt.isConnected())mqtt.disconnect(2000);
      var options=new MqttConnectOptions();options.setSocketFactory(tls.getSocketFactory());options.setHttpsHostnameVerificationEnabled(true);
      options.setUserName(config.deviceId());options.setPassword(token.toCharArray());options.setCleanSession(true);options.setConnectionTimeout(3);options.setKeepAliveInterval(20);
      mqtt.connect(options);
    } else if(!mqtt.isConnected()) { expires=Instant.EPOCH;throw new java.io.IOException("PLATFORM_RECONNECT_REQUIRED"); }
    mqtt.publish("capyiot/v1/devices/"+config.deviceId()+"/sessions/"+session+"/events",JSON.writeValueAsBytes(pending),1,false);
    pending=null;
  }
  static String secret(String path)throws java.io.IOException {
    var file=Path.of(path);if(Files.size(file)>4096)throw new java.io.IOException("INVALID_SECRET_FILE");
    String value=Files.readString(file).stripTrailing();
    if(value.isBlank()||value.length()>256||value.chars().anyMatch(Character::isISOControl))throw new java.io.IOException("INVALID_SECRET_FILE");return value;
  }
  public void close(){try{if(mqtt.isConnected())mqtt.disconnect(1000);mqtt.close();}catch(MqttException ignored){}}
}
