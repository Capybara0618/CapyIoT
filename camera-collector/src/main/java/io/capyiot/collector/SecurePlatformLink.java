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
  private static final ObjectMapper JSON=new ObjectMapper();
  private final CameraConfig config;
  private final String api;
  private final SSLContext tls;
  private final HttpClient http;
  private final MqttClient mqtt;
  private String token;
  SecurePlatformLink(CameraConfig config,String api,String broker,String ca)throws Exception {
    this.config=config;this.api=api;
    if(!"https".equals(URI.create(api).getScheme())||!"ssl".equals(URI.create(broker).getScheme())||URI.create(api).getUserInfo()!=null||URI.create(broker).getUserInfo()!=null)throw new IllegalArgumentException("PLATFORM_TLS_REQUIRED");
    var certs=CertificateFactory.getInstance("X.509");var trust=KeyStore.getInstance(KeyStore.getDefaultType());trust.load(null,null);
    try(var in=Files.newInputStream(Path.of(ca))){int i=0;for(var cert:certs.generateCertificates(in))trust.setCertificateEntry("ca-"+i++,cert);}
    var managers=TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());managers.init(trust);
    tls=SSLContext.getInstance("TLS");tls.init(null,managers.getTrustManagers(),null);
    http=HttpClient.newBuilder().sslContext(tls).connectTimeout(Duration.ofSeconds(3)).followRedirects(HttpClient.Redirect.NEVER).build();
    mqtt=new MqttClient(broker,config.deviceId(),new MemoryPersistence());mqtt.setTimeToWait(5000);
  }
  @Override public Instant authorize(String session)throws Exception {
      var body=JSON.createObjectNode().put("deviceId",config.deviceId()).put("sessionId",session).put("secret",PlatformPublisher.secret(config.deviceSecretFile()));
      var req=HttpRequest.newBuilder(URI.create(api+"/api/v1/device-sessions")).timeout(Duration.ofSeconds(5)).header("Content-Type","application/json")
          .POST(HttpRequest.BodyPublishers.ofByteArray(JSON.writeValueAsBytes(body))).build();
      var response=http.send(req,HttpResponse.BodyHandlers.ofString());
      if(response.statusCode()!=200)throw new java.io.IOException("PLATFORM_SESSION_REJECTED");
      var data=JSON.readTree(response.body()).path("data");token=data.path("sessionToken").asText();Instant expires=Instant.parse(data.path("expiresAt").asText());
      if(token.isBlank()||!expires.isAfter(Instant.now()))throw new java.io.IOException("INVALID_PLATFORM_SESSION");
      return expires;
  }
  @Override public boolean connected(){return mqtt.isConnected();}
  @Override public void connect()throws Exception {
      if(mqtt.isConnected())mqtt.disconnect(2000);
      var options=new MqttConnectOptions();options.setSocketFactory(tls.getSocketFactory());options.setHttpsHostnameVerificationEnabled(true);
      options.setUserName(config.deviceId());options.setPassword(token.toCharArray());options.setCleanSession(true);options.setConnectionTimeout(3);options.setKeepAliveInterval(20);
      mqtt.connect(options);
  }
  @Override public void publish(String topic,byte[] body)throws Exception {
    mqtt.publish(topic,body,1,false);
  }
  @Override public void close(){try{if(mqtt.isConnected())mqtt.disconnect(1000);mqtt.close();}catch(MqttException ignored){}}
}
