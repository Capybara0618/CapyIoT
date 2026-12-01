package io.capyiot.device.video;

import io.capyiot.contract.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.*;

@RestController
@ConditionalOnProperty(name="capyiot.assets.enabled",havingValue="true")
class CameraConnectionController {
  private final CameraConnections cameras;
  private final DeviceIdentity identity;
  CameraConnectionController(CameraConnections cameras,DeviceIdentity identity){this.cameras=cameras;this.identity=identity;}
  @PutMapping("/api/v1/devices/{id}/camera-connection")
  ApiResponse<?> configure(@AuthenticationPrincipal Jwt jwt,@PathVariable String id,
      @RequestHeader("Idempotency-Key") String key,@Valid @RequestBody CameraConnections.Configure body,HttpServletRequest req) {
    return ApiResponse.ok(cameras.configure(identity.current(jwt),id,key,body),req.getRequestId());
  }
}
