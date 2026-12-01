package io.capyiot.collector;

import java.net.*;
import java.nio.file.Path;
import java.util.*;

record CameraConfig(String deviceId,String host,int httpPort,int rtspPort,String scheme,String username,
    String passwordFile,String deviceSecretFile,String expectedSerial,String rtspPath) {
  CameraConfig {
    if(deviceId==null||!deviceId.matches("[A-Za-z0-9_-]{1,64}")||host==null||!host.matches("[0-9.]+")
        ||httpPort<1||httpPort>65535||rtspPort<1||rtspPort>65535||!Set.of("http","https").contains(scheme)
        ||username==null||username.isBlank()||username.length()>64||username.chars().anyMatch(Character::isISOControl)
        ||passwordFile==null||deviceSecretFile==null||expectedSerial==null||expectedSerial.isBlank()||expectedSerial.length()>128
        ||rtspPath==null||!rtspPath.matches("/Streaming/Channels/[1-9][0-9]{0,5}"))throw new IllegalArgumentException("INVALID_CAMERA_CONFIGURATION");
    try {
      var ip=InetAddress.getByName(host);
      if(!(ip instanceof Inet4Address)||!ip.getHostAddress().equals(host)||!(ip.isSiteLocalAddress()||ip.isLoopbackAddress()))throw new IllegalArgumentException("PRIVATE_IPV4_REQUIRED");
    }catch(UnknownHostException e){throw new IllegalArgumentException("PRIVATE_IPV4_REQUIRED");}
    if(!Path.of(passwordFile).isAbsolute()||!Path.of(deviceSecretFile).isAbsolute())throw new IllegalArgumentException("ABSOLUTE_SECRET_PATH_REQUIRED");
  }
  @Override public String toString(){return "CameraConfig[REDACTED]";}
  URI infoUri(){return URI.create(scheme+"://"+host+":"+httpPort+"/ISAPI/System/deviceInfo");}
  String rtspUri(){return "rtsp://"+host+":"+rtspPort+rtspPath;}
}
