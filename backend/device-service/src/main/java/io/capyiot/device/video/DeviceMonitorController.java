package io.capyiot.device.video;

import io.capyiot.contract.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import java.time.Instant;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/v1/topology")
@ConditionalOnProperty(name="capyiot.assets.enabled",havingValue="true")
class DeviceMonitorController {
    private final AssetService assets;
    private final DeviceIdentity identity;
    DeviceMonitorController(AssetService assets,DeviceIdentity identity){this.assets=assets;this.identity=identity;}
    @GetMapping("/monitor")
    org.springframework.http.ResponseEntity<?> monitor(@AuthenticationPrincipal Jwt jwt,
        @RequestParam(required=false) String parkId,@RequestParam(required=false) String areaId,
        @RequestParam(required=false) AssetModels.DeviceType deviceType,
        @RequestParam(required=false) AssetController.Connectivity connectivityStatus,
        @RequestParam(required=false) String keyword,@RequestParam(defaultValue="1") int page,
        @RequestParam(defaultValue="40") int size,@RequestParam(required=false) String deviceId,@RequestParam(defaultValue="false") boolean overview,HttpServletRequest req){
        var actor=identity.current(jwt);
        var data=overview?assets.monitorOverview(actor,parkId):deviceId==null?assets.monitor(actor,parkId,areaId,deviceType==null?null:deviceType.name(),connectivityStatus==null?null:connectivityStatus.name(),keyword,page,size):assets.monitorContext(actor,parkId,deviceId);
        // A monitoring snapshot has a hard display limit even when its next refresh fails.
        return org.springframework.http.ResponseEntity.ok().header("Cache-Control","no-store")
            .header("X-CapyIoT-Generated-At",Instant.now().toString())
            .header("X-CapyIoT-Valid-Until",Instant.now().plusSeconds(20).toString())
            .body(ApiResponse.ok(data,req.getRequestId()));
    }
}
