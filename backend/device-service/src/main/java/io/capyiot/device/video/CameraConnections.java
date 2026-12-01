package io.capyiot.device.video;

import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.validation.constraints.*;
import java.util.*;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Service;

@Service
@ConditionalOnProperty(name="capyiot.assets.enabled",havingValue="true")
public class CameraConnections {
  private final AssetService assets;
  private final AssetStore store;
  private final CommandJournal commands;
  private final LocalEvents events;
  private final ObjectProvider<ScopedReadCache> cache;
  public CameraConnections(AssetService assets, AssetStore store, ObjectMapper json,
      @Value("${capyiot.device.command-fingerprint-key}") String key, ObjectProvider<ScopedReadCache> cache) {
    this.assets=assets; this.store=store; this.cache=cache;
    commands=new CommandJournal(store.db,store.tx,json,key);events=new LocalEvents(store.db,json,"device");
  }
  public record Configure(@NotBlank @Pattern(regexp="[A-Za-z0-9_-]{1,64}") String collectorId,
      @NotNull @Size(max=128) String expectedSerial, boolean enabled, @NotNull @Min(0) Long expectedVersion) {}
  public Object configure(AuthorizationContext actor,String id,String key,Configure c) {
    var d=assets.requireVisibleDevices(actor,"device.manage",List.of(id)).getFirst();
    if(!d.deviceType().equals("IPC"))throw ApiProblem.invalid("只有摄像机可配置真实采集");
    if(c.enabled()&&c.expectedSerial().isBlank())throw ApiProblem.invalid("启用前请从实机核实序列号");
    if(c.expectedSerial().chars().anyMatch(Character::isISOControl))throw ApiProblem.invalid("序列号无效");
    var result=commands.execute(d.parkId(),key,actor.userId(),"DeviceCameraConnectionConfigured",Map.of("deviceId",id,"body",c),()->{
      var row=store.db.queryForMap("SELECT * FROM device WHERE id=? FOR UPDATE",id);
      if(((Number)row.get("version")).longValue()!=c.expectedVersion())throw ApiProblem.conflict("记录已变更，请刷新后重试");
      if("RETIRED".equals(row.get("asset_status")))throw ApiProblem.conflict("退役设备不能配置采集");
      // Switching an active simulator into a physical camera would preserve an old publisher.
      if(!"HIKVISION".equals(row.get("managed_source"))&&row.get("active_session_id")!=null)
        throw ApiProblem.conflict("请先停用设备并撤销原上报会话，再切换真实采集");
      store.db.update("INSERT INTO camera_connection(device_id,collector_id,expected_serial,enabled) VALUES(?,?,?,?) ON DUPLICATE KEY UPDATE collector_id=VALUES(collector_id),expected_serial=VALUES(expected_serial),enabled=VALUES(enabled),version=version+1,updated_at=CURRENT_TIMESTAMP(3)",id,c.collectorId(),c.expectedSerial(),c.enabled());
      store.db.update("UPDATE device SET managed_source='HIKVISION',version=version+1 WHERE id=?",id);
      store.db.update("DELETE FROM camera_collection_state WHERE device_id=?",id);
      store.db.update("UPDATE device_runtime_state SET connectivity_status='UNKNOWN',operating_mode='UNKNOWN',data_freshness='NO_DATA',last_heartbeat_received_at=NULL,last_business_data_received_at=NULL,version=version+1 WHERE device_id=?",id);
      events.append("DeviceCameraConnectionConfigured",id,d.parkId(),actor,Map.of("collectorId",c.collectorId(),"enabled",c.enabled()));
      return Map.of("deviceId",id,"version",c.expectedVersion()+1,"collectorId",c.collectorId(),"enabled",c.enabled());
    });
    var value=cache.getIfAvailable();if(value!=null)value.invalidate();return result;
  }
}
