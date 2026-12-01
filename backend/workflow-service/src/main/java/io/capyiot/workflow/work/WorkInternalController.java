package io.capyiot.workflow.work;

import io.capyiot.contract.ApiResponse;
import io.capyiot.contract.internal.*;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.web.bind.annotation.*;

@RestController
class WorkInternalController {
  private final WorkFacts facts;
  private final WorkOperations operations;
  private final WorkOrderStore store;

  WorkInternalController(WorkFacts facts, WorkOperations operations, WorkOrderStore store) {
    this.facts = facts;
    this.operations = operations;
    this.store = store;
  }

  @PostMapping("/internal/v1/incidents/order-summaries")
  ApiResponse<?> summaries(@RequestBody WorkOrderApi.SummaryRequest body, HttpServletRequest req) {
    return ok(store.read.execute(s -> summaries(body)), req);
  }

  private WorkOrderApi.Summaries summaries(WorkOrderApi.SummaryRequest body) {
    var params =
        new org.springframework.jdbc.core.namedparam.MapSqlParameterSource(
            "ids", body.incidentIds());
    var db = new org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate(store.db);
    var orders =
        db.queryForList(
            "SELECT incident_id,COUNT(*) total,SUM(status NOT IN ('CLOSED','CANCELLED'))"
                + " active,SUM(status='VERIFYING') verifying FROM work_order WHERE incident_id IN"
                + " (:ids) GROUP BY incident_id",
            params);
    var pending =
        db.queryForList(
            "SELECT incident_id,COUNT(*) pending FROM work_order_operation WHERE incident_id IN"
                + " (:ids) AND state NOT IN ('COMMITTED','ABORTED') GROUP BY incident_id",
            params);
    var result = new java.util.ArrayList<WorkOrderApi.Summary>();
    var additional = new java.util.HashMap<String, Long>();
    if (!body.preparations().isEmpty()) {
      var operations =
          db.queryForList(
              "SELECT operation_id,incident_id,state FROM work_order_operation WHERE operation_id"
                  + " IN (:operations)",
              new org.springframework.jdbc.core.namedparam.MapSqlParameterSource(
                  "operations",
                  body.preparations().stream()
                      .map(WorkOrderApi.Preparation::operationId)
                      .toList()));
      for (var prepared : body.preparations()) {
        var actual =
            operations.stream()
                .filter(r -> prepared.operationId().equals(r.get("operation_id")))
                .findFirst();
        if (actual.isEmpty()
            || (!java.util.Set.of("COMMITTED", "ABORTED").contains(actual.get().get("state"))
                && !prepared.incidentId().equals(actual.get().get("incident_id"))))
          additional.merge(prepared.incidentId(), 1L, Long::sum);
      }
    }
    var at = java.time.Instant.now();
    for (var id : body.incidentIds()) {
      var o =
          orders.stream()
              .filter(r -> id.equals(r.get("incident_id")))
              .findFirst()
              .orElse(java.util.Map.of());
      var p =
          pending.stream()
              .filter(r -> id.equals(r.get("incident_id")))
              .findFirst()
              .orElse(java.util.Map.of());
      result.add(
          new WorkOrderApi.Summary(
              id,
              ((Number) o.getOrDefault("total", 0)).longValue(),
              ((Number) o.getOrDefault("active", 0)).longValue(),
              ((Number) o.getOrDefault("verifying", 0)).longValue(),
              ((Number) p.getOrDefault("pending", 0)).longValue() + additional.getOrDefault(id, 0L),
              at));
    }
    return new WorkOrderApi.Summaries(result);
  }

  private <T> ApiResponse<T> ok(T value, HttpServletRequest req) {
    return ApiResponse.ok(value, req.getRequestId());
  }

  @GetMapping("/internal/v1/operations/{id}")
  ApiResponse<?> operation(@PathVariable String id, HttpServletRequest req) {
    return ok(operations.result(id), req);
  }

  @GetMapping("/internal/v1/incidents/{id}/order-state")
  ApiResponse<?> incident(@PathVariable String id, HttpServletRequest req) {
    return ok(facts.incident(id, null), req);
  }

  @PostMapping("/internal/v1/incidents/{id}/order-state-page")
  ApiResponse<?> page(
      @PathVariable String id,
      @RequestBody WorkOrderApi.IncidentOrdersPageRequest body,
      HttpServletRequest req) {
    return ok(facts.incident(id, body.cursor()), req);
  }

  @PostMapping("/internal/v1/assignments/scope-facts")
  ApiResponse<?> assigned(
      @RequestBody WorkOrderApi.AssignmentRequest body, HttpServletRequest req) {
    return ok(facts.assigned(body), req);
  }

  @GetMapping("/internal/v1/reservations/{id}/operation")
  ApiResponse<?> legacy(@PathVariable String id, HttpServletRequest req) {
    return ok(operations.legacy(id), req);
  }
}
