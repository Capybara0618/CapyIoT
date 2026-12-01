package io.capyiot.collector;

import static org.assertj.core.api.Assertions.*;
import com.sun.net.httpserver.HttpServer;
import java.net.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class CameraProbeTest {
  @TempDir Path temp;
  CameraConfig config(int port,String serial) {
    return new CameraConfig("camera-test","127.0.0.1",port,1,"http","admin",temp.resolve("password").toString(),temp.resolve("platform").toString(),serial,"/Streaming/Channels/101");
  }
  @Test void distinguishesAuthenticationFromUnreachableAndRejectsXmlEntities()throws Exception {
    var server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
    server.createContext("/ISAPI/System/deviceInfo",exchange->{exchange.getResponseHeaders().add("WWW-Authenticate","Digest realm=\"fixture\",nonce=\"nonce\",qop=\"auth\"");exchange.sendResponseHeaders(401,-1);exchange.close();});
    server.start();int port=server.getAddress().getPort();
    try { assertThat(new CameraProbe().inspect(config(port,"SERIAL"),"fixture-password").access()).isEqualTo("AUTH_FAILED"); }
    finally {server.stop(0);}
    assertThat(new CameraProbe().inspect(config(port,"SERIAL"),"fixture-password").access()).isEqualTo("UNREACHABLE");
    var xml=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
    xml.createContext("/ISAPI/System/deviceInfo",exchange->{var bytes="<!DOCTYPE DeviceInfo [<!ENTITY x SYSTEM 'file:///never-read'>]><DeviceInfo><serialNumber>&x;</serialNumber></DeviceInfo>".getBytes(StandardCharsets.UTF_8);exchange.sendResponseHeaders(200,bytes.length);exchange.getResponseBody().write(bytes);exchange.close();});
    xml.start();
    try { assertThat(new CameraProbe().inspect(config(xml.getAddress().getPort(),"SERIAL"),"fixture-password").access()).isEqualTo("ERROR"); }
    finally {xml.stop(0);}
  }
  @Test void identityMustMatchBeforeAnyRtspConnection()throws Exception {
    var server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
    server.createContext("/ISAPI/System/deviceInfo",exchange->{var bytes="<DeviceInfo xmlns='http://www.hikvision.com/ver20/XMLSchema'><model>fixture-camera</model><firmwareVersion>fixture-1</firmwareVersion><serialNumber>ACTUAL</serialNumber></DeviceInfo>".getBytes(StandardCharsets.UTF_8);exchange.sendResponseHeaders(200,bytes.length);exchange.getResponseBody().write(bytes);exchange.close();});
    server.start();
    try {
      var result=new CameraProbe().inspect(config(server.getAddress().getPort(),"EXPECTED"),"fixture-password");
      assertThat(result.access()).isEqualTo("ERROR");assertThat(result.serial()).isEqualTo("ACTUAL");assertThat(result.stream()).isEqualTo("NOT_CHECKED");
    }finally {server.stop(0);}
  }
}
