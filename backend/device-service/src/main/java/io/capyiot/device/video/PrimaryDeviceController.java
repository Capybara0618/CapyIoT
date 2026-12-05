package io.capyiot.device.video;

import com.fasterxml.jackson.databind.ObjectMapper;
import io.capyiot.contract.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.*;

/** Park configuration, separate from device identity and physical network relationships. */
@RestController
class PrimaryDeviceController {
  private final AssetService assets;
  private final AssetStore store;
  private final DeviceIdentity identity;
  private final CommandJournal commands;
  private final LocalEvents events;
  private final ScopedReadCache cache;
  PrimaryDeviceController(AssetService assets, AssetStore store, DeviceIdentity identity,
      ObjectMapper json, ScopedReadCache cache,
      @Value("${capyiot.device.command-fingerprint-key}") String key) {
    this.assets=assets;this.store=store;this.identity=identity;this.cache=cache;
    commands=new CommandJournal(store.db,store.tx,json,key);
    events=new LocalEvents(store.db,json,"device");
  }
  record Configure(@NotBlank @Pattern(regexp="[A-Za-z0-9_-]{1,64}") String deviceId,
                   @NotNull @Min(0) Long expectedVersion) {}

  Object read(AuthorizationContext actor,String park) {
    actor.require("device.read");
    if(assets.parks(actor).stream().noneMatch(p->park.equals(p.get("parkId"))))throw ApiProblem.missing();
    var rows=store.db.queryForList("SELECT device_id,version FROM park_primary_device WHERE park_id=?",park);
    if(rows.isEmpty())return Map.of("configured",false);
    String id=rows.getFirst().get("device_id").toString();
    if(!assets.visibleDeviceIds(actor,"device.read").contains(id))return Map.of("configured",false);
    return Map.of("configured",true,"device",assets.detail(actor,id),"version",rows.getFirst().get("version"));
  }
  Object configure(AuthorizationContext actor,String park,String key,Configure body) {
    var device=assets.requireVisibleDevices(actor,"device.manage",List.of(body.deviceId())).getFirst();
    if(!park.equals(device.parkId())||!"IPC".equals(device.deviceType()))throw ApiProblem.invalid("主监控必须是本园区摄像头");
    var result=commands.execute(park,key,actor.userId(),"ParkPrimaryDeviceConfigured",body,()->{
      store.db.queryForMap("SELECT park_id FROM park WHERE park_id=? FOR UPDATE",park);
      var rows=store.db.queryForList("SELECT version FROM park_primary_device WHERE park_id=?",park);
      long version=rows.isEmpty()?0:((Number)rows.getFirst().get("version")).longValue();
      if(version!=body.expectedVersion())throw ApiProblem.conflict("主监控配置已变更，请刷新");
      var eligible=store.db.queryForObject("SELECT COUNT(*) FROM device d JOIN camera_connection c ON c.device_id=d.id WHERE d.id=? AND d.managed_source='HIKVISION' AND d.asset_status='IN_SERVICE' AND c.enabled=TRUE",Integer.class,body.deviceId());
      if(eligible==null||eligible!=1)throw ApiProblem.invalid("请选择已投用并启用采集的真实摄像头");
      store.db.update("INSERT INTO park_primary_device(park_id,device_id,version) VALUES(?,?,1) ON DUPLICATE KEY UPDATE device_id=VALUES(device_id),version=version+1,updated_at=CURRENT_TIMESTAMP(3)",park,body.deviceId());
      events.append("DevicePrimaryConfigured",body.deviceId(),park,actor,Map.of("deviceId",body.deviceId()));
      return Map.of("parkId",park,"deviceId",body.deviceId(),"version",version+1);
    });
    cache.invalidate();return result;
  }
  @GetMapping("/api/v1/parks/{park}/primary-device")
  ApiResponse<?> get(@AuthenticationPrincipal Jwt jwt,@PathVariable String park,HttpServletRequest req) {
    return ApiResponse.ok(read(identity.current(jwt),park),req.getRequestId());
  }
  @PutMapping("/api/v1/parks/{park}/primary-device")
  ApiResponse<?> put(@AuthenticationPrincipal Jwt jwt,@PathVariable String park,
      @RequestHeader("Idempotency-Key") String key,@Valid @RequestBody Configure body,HttpServletRequest req) {
    return ApiResponse.ok(configure(identity.current(jwt),park,key,body),req.getRequestId());
  }
}
