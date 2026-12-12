package io.capyiot.collector;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Instant;
import java.util.UUID;

final class PlatformPublisher implements AutoCloseable {
  private static final ObjectMapper JSON = new ObjectMapper();
  private final String device, collector, session = UUID.randomUUID().toString();
  private final PlatformLink link;
  private final Clock clock;
  private Instant expires = Instant.EPOCH;
  private long sequence;
  private ObjectNode pending;

  PlatformPublisher(CameraConfig config, String collector, String api, String broker, String ca) throws Exception {
    this(config.deviceId(), collector, new SecurePlatformLink(config, api, broker, ca), Clock.systemUTC());
  }

  PlatformPublisher(String device, String collector, PlatformLink link, Clock clock) {
    this.device = device;
    this.collector = collector;
    this.link = link;
    this.clock = clock;
  }
  void report(CameraProbe.Result result,Instant checkedAt)throws Exception {
    // Keep one unacknowledged observation for a bounded retry; do not build an old-state backlog.
    if(pending!=null) {
      if(Instant.parse(pending.path("occurredAt").asText()).isAfter(clock.instant().minusSeconds(20))) {
        send();return;
      }
      pending=null;
    }
    var p=JSON.createObjectNode().put("collectorId",collector).put("resourceType","DEVICE").put("resourceKey","device")
        .put("deviceAccess",result.access()).put("streamStatus",result.stream());
    if(result.model()!=null)p.put("model",result.model());if(result.firmware()!=null)p.put("firmware",result.firmware());if(result.serial()!=null)p.put("serialNumber",result.serial());
    pending=JSON.createObjectNode().put("eventId",UUID.randomUUID().toString()).put("schemaVersion",1).put("deviceId",device)
        .put("sessionId",session).put("eventType","CAMERA_REPORT").put("streamKey","COLLECTION/DEVICE/device").put("sequence",++sequence).put("occurredAt",checkedAt.toString());
    pending.set("payload",p);send();
  }
  private void send()throws Exception {
    if(!expires.isAfter(clock.instant().plusSeconds(60))) {
      expires = link.authorize(session);
      link.connect();
    } else if(!link.connected()) { expires=Instant.EPOCH;throw new java.io.IOException("PLATFORM_RECONNECT_REQUIRED"); }
    link.publish("capyiot/v1/devices/"+device+"/sessions/"+session+"/events", JSON.writeValueAsBytes(pending));
    pending = null;
  }
  static String secret(String path)throws java.io.IOException {
    var file=Path.of(path);if(Files.size(file)>4096)throw new java.io.IOException("INVALID_SECRET_FILE");
    String value=Files.readString(file).stripTrailing();
    if(value.isBlank()||value.length()>256||value.chars().anyMatch(Character::isISOControl))throw new java.io.IOException("INVALID_SECRET_FILE");return value;
  }
  @Override public void close(){link.close();}
}
