package io.capyiot.workflow.work;

import io.capyiot.contract.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.*;

/**
 * Human-visible recovery handle. Current authority and device scope are checked on every lookup.
 */
@RestController
class WorkOperationController {
  private final WorkOperations operations;
  private final WorkIdentity users;
  private final WorkOrderService orders;
  private final DeviceQueryPort devices;
  private final WorkOrderStore store;

  WorkOperationController(
      WorkOperations operations,
      WorkIdentity users,
      WorkOrderService orders,
      DeviceQueryPort devices,
      WorkOrderStore store) {
    this.operations = operations;
    this.users = users;
    this.orders = orders;
    this.devices = devices;
    this.store = store;
  }

  @GetMapping("/api/v1/workorder-operations/{id}")
  ApiResponse<?> status(
      @AuthenticationPrincipal Jwt jwt, @PathVariable String id, HttpServletRequest req) {
    var actor = users.current(jwt);
    var row = operations.row(id);
    if (!actor.userId().equals(row.get("actor_user_id"))) throw ApiProblem.missing();
    actor.require(
        row.get("operation_type").equals("CREATE") ? "workorder.create" : "workorder.reopen");
    if (row.get("work_order_id") != null)
      orders.detail(actor, ((Number) row.get("work_order_id")).longValue());
    else {
      var ids =
          store.db.queryForList(
              "SELECT device_id FROM work_order_operation_device WHERE operation_id=? ORDER BY"
                  + " device_id",
              String.class,
              id);
      if (ids.isEmpty()) throw ApiProblem.missing();
      devices.requireVisibleDevices(
          actor,
          row.get("operation_type").equals("CREATE") ? "workorder.create" : "workorder.reopen",
          ids);
    }
    var result = new java.util.LinkedHashMap<String, Object>();
    result.put("operation", operations.result(id));
    if (row.get("agent_confirmation_id") == null
        && row.get("command_path") != null
        && !java.util.Set.of("COMMITTED", "ABORTED").contains(row.get("state"))) {
      result.put("retryPath", row.get("command_path"));
      result.put("retryBody", row.get("command_json"));
      result.put("idempotencyKey", row.get("idempotency_key"));
    }
    // Keep the established status shape for existing clients.
    var status = operations.result(id);
    result.put("operationId", status.operationId());
    result.put("state", status.state());
    result.put("workOrderId", status.workOrderId());
    result.put("checkedAt", status.checkedAt());
    return ApiResponse.ok(result, req.getRequestId());
  }

  @GetMapping("/api/v1/workorder-operations")
  ApiResponse<?> pending(
      @AuthenticationPrincipal Jwt jwt,
      @RequestParam(required = false) String parkId,
      HttpServletRequest req) {
    var actor = users.current(jwt);
    actor.require("workorder.read");
    var rows =
        store.db.queryForList(
            "SELECT operation_id,campus_id,operation_type FROM work_order_operation WHERE"
                + " actor_user_id=? AND state IN ('PREPARED','RESERVED','RECONCILIATION_REQUIRED')"
                + " AND agent_confirmation_id IS NULL ORDER BY created_at DESC,operation_id DESC"
                + " LIMIT 100",
            actor.userId());
    var result =
        new java.util.ArrayList<io.capyiot.contract.internal.WorkOrderApi.OperationResult>();
    for (var row : rows) {
      if (parkId != null && !parkId.equals(row.get("campus_id"))) continue;
      var ids =
          store.db.queryForList(
              "SELECT device_id FROM work_order_operation_device WHERE operation_id=?",
              String.class,
              row.get("operation_id"));
      try {
        devices.requireVisibleDevices(
            actor,
            row.get("operation_type").equals("CREATE") ? "workorder.create" : "workorder.reopen",
            ids);
        result.add(operations.result(row.get("operation_id").toString()));
      } catch (ApiProblem hidden) {
        if (hidden.status() >= 500) throw hidden;
      }
    }
    return ApiResponse.ok(result, req.getRequestId());
  }

  @PostMapping("/api/v1/workorder-requests/from-issue")
  ApiResponse<?> fromIssue(
      @AuthenticationPrincipal Jwt jwt,
      @RequestHeader("Idempotency-Key") String key,
      @jakarta.validation.Valid @RequestBody WorkOrderModels.FromIssue body,
      HttpServletRequest req) {
    return ApiResponse.ok(
        orders.fromIssue(users.current(jwt), key, req.getRequestId(), body), req.getRequestId());
  }
}
