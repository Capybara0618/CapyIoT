package io.capyiot.device.video;

import io.capyiot.contract.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.*;

/** Authorization only. Video bytes go directly through the authenticated edge proxy. */
@RestController
class LivePreviewController {
  private final AssetService assets;
  private final AssetStore store;
  private final DeviceIdentity identity;
  private final Set<String> enabled;

  LivePreviewController(AssetService assets, AssetStore store, DeviceIdentity identity,
      @Value("${CAMERA_PREVIEW_DEVICE_IDS:}") String ids) {
    this.assets=assets; this.store=store; this.identity=identity;
    enabled=new HashSet<>(Arrays.asList(ids.split(",")));
  }

  Map<String,Object> authorize(AuthorizationContext actor, String id) {
    // Re-check live authorization on every playlist/segment request; no playback bearer in URLs.
    assets.requireVisibleDevices(actor,"device.read",List.of(id));
    if(!id.matches("[A-Za-z0-9_-]{1,64}") || !enabled.contains(id))
      throw new ApiProblem(403,"LIVE_PREVIEW_DISABLED","该设备尚未配置实时预览");
    var rows=store.db.queryForList("SELECT d.device_type,d.managed_source,d.asset_status,c.enabled FROM device d JOIN camera_connection c ON c.device_id=d.id WHERE d.id=?",id);
    if(rows.size()!=1)throw ApiProblem.forbidden();
    var row=rows.getFirst();
    if(!"IPC".equals(row.get("device_type")) || !"HIKVISION".equals(row.get("managed_source"))
        || !"IN_SERVICE".equals(row.get("asset_status")) || !Boolean.TRUE.equals(row.get("enabled")))
      throw new ApiProblem(403,"LIVE_PREVIEW_DISABLED","设备未投用或真实采集已停用");
    return Map.of("deviceId",id,"streamPath","/live/"+id+"/index.m3u8","recording",false);
  }

  @GetMapping("/api/v1/devices/{id}/live-preview")
  ResponseEntity<?> preview(@AuthenticationPrincipal Jwt jwt,@PathVariable String id,HttpServletRequest req) {
    return ResponseEntity.ok().header("Cache-Control","no-store")
        .body(ApiResponse.ok(authorize(identity.current(jwt),id),req.getRequestId()));
  }
}
