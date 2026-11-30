package io.capyiot.alarm.fault;

import io.capyiot.contract.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import java.time.Instant;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/v1/issues")
@ConditionalOnProperty(name="capyiot.faults.clients.enabled",havingValue="true",matchIfMissing=true)
class IssueController {
  private final IssueQueries queries;private final FaultIdentity identity;
  IssueController(IssueQueries queries,FaultIdentity identity){this.queries=queries;this.identity=identity;}
  @GetMapping
  ApiResponse<?> page(@AuthenticationPrincipal Jwt jwt,@RequestParam(defaultValue="ACTIVE") String stage,@RequestParam(required=false) String areaId,@RequestParam(required=false) String deviceId,@RequestParam(required=false) String priority,@RequestParam(required=false) Instant from,@RequestParam(required=false) Instant to,@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="20") int size,@RequestParam(required=false) String parkId,HttpServletRequest req){
    return ApiResponse.ok(queries.page(identity.current(jwt),stage,areaId,deviceId,priority,from,to,page,size,parkId),req.getRequestId());
  }
  @GetMapping("/{key}")
  ApiResponse<?> detail(@AuthenticationPrincipal Jwt jwt,@PathVariable String key,HttpServletRequest req){return ApiResponse.ok(queries.detail(identity.current(jwt),key),req.getRequestId());}
}
