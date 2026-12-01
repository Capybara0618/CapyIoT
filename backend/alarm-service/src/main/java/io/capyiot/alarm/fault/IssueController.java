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
@ConditionalOnProperty(
    name = "capyiot.faults.clients.enabled",
    havingValue = "true",
    matchIfMissing = true)
class IssueController {
  private final IssueQueries queries;
  private final FaultIdentity identity;
  private final FaultService faults;

  IssueController(IssueQueries queries, FaultIdentity identity, FaultService faults) {
    this.queries = queries;
    this.identity = identity;
    this.faults = faults;
  }

  @GetMapping
  ApiResponse<?> page(
      @AuthenticationPrincipal Jwt jwt,
      @RequestParam(defaultValue = "ACTIVE") String stage,
      @RequestParam(required = false) String areaId,
      @RequestParam(required = false) String deviceId,
      @RequestParam(required = false) String priority,
      @RequestParam(required = false) Instant from,
      @RequestParam(required = false) Instant to,
      @RequestParam(defaultValue = "1") int page,
      @RequestParam(defaultValue = "20") int size,
      @RequestParam(required = false) String parkId,
      HttpServletRequest req) {
    return ApiResponse.ok(
        queries.page(
            identity.current(jwt), stage, areaId, deviceId, priority, from, to, page, size, parkId),
        req.getRequestId());
  }

  @GetMapping("/{key}")
  ApiResponse<?> detail(
      @AuthenticationPrincipal Jwt jwt, @PathVariable String key, HttpServletRequest req) {
    return ApiResponse.ok(queries.detail(identity.current(jwt), key), req.getRequestId());
  }

  record Disposition(
      @jakarta.validation.constraints.NotBlank @jakarta.validation.constraints.Size(max = 1000)
          String reason,
      @jakarta.validation.constraints.NotNull @jakarta.validation.constraints.Min(0)
          Long expectedVersion,
      boolean acknowledgeActive) {}

  @PostMapping("/{key}/no-dispatch")
  ApiResponse<?> noDispatch(
      @AuthenticationPrincipal Jwt jwt,
      @PathVariable String key,
      @RequestHeader("Idempotency-Key") String command,
      @jakarta.validation.Valid @RequestBody Disposition body,
      HttpServletRequest req) {
    return ApiResponse.ok(
        faults.noDispatch(
            identity.current(jwt),
            command,
            key,
            new FaultModels.Reason(body.reason(), body.expectedVersion()),
            body.acknowledgeActive()),
        req.getRequestId());
  }

  @PostMapping("/{key}/reopen")
  ApiResponse<?> reopen(
      @AuthenticationPrincipal Jwt jwt,
      @PathVariable String key,
      @RequestHeader("Idempotency-Key") String command,
      @jakarta.validation.Valid @RequestBody FaultModels.Reason body,
      HttpServletRequest req) {
    return ApiResponse.ok(
        faults.reopenIssue(identity.current(jwt), command, key, body), req.getRequestId());
  }
}
