package io.capyiot.alarm.fault;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

import com.fasterxml.jackson.databind.*;
import io.capyiot.contract.internal.*;
import io.capyiot.service.ServiceFailure;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicReference;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.*;
import org.springframework.context.annotation.*;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.*;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.testcontainers.containers.MySQLContainer;
import org.testcontainers.junit.jupiter.*;

// JUnit closes extensions in reverse order. Release Spring's scheduler and pool while MySQL is still up.
@Testcontainers
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(
    classes = io.capyiot.alarm.AlarmServiceApplication.class,
    properties = {
      "server.ssl.enabled=false",
      "capyiot.faults.clients.enabled=false",
      "capyiot.fault-runtime.enabled=false",
      "capyiot.domain-runtime.enabled=false"
    })
@Import(FaultProtocolIntegrationTest.Dependencies.class)
@AutoConfigureMockMvc
class FaultProtocolIntegrationTest {
  @Container
  static final MySQLContainer<?> MYSQL =
      new MySQLContainer<>("mysql:8.4.11")
          .withDatabaseName("fault_test")
          .withUsername("fault_user")
          .withPassword("test");

  @DynamicPropertySource
  static void properties(DynamicPropertyRegistry r) {
    r.add("spring.datasource.url", MYSQL::getJdbcUrl);
    r.add("spring.datasource.username", MYSQL::getUsername);
    r.add("spring.datasource.password", MYSQL::getPassword);
    r.add(
        "capyiot.faults.command-fingerprint-key",
        () -> "stable-fault-test-fingerprint-key-over-32-chars");
  }

  @TestConfiguration(proxyBeanMethods = false)
  static class Dependencies {
    @Bean
    FaultDevices devices() {
      return mock(FaultDevices.class);
    }

    @Bean
    TestOrders orders() {
      return new TestOrders();
    }

    @Bean
    FaultIdentity identities() {
      return jwt -> actor();
    }

    @Bean
    JwtDecoder userTokens() {
      return token -> {
        throw new org.springframework.security.oauth2.jwt.BadJwtException(
            "Explicit test credential required");
      };
    }
  }

  static AuthorizationContext actor() {
    return new AuthorizationContext(
        "supervisor",
        "supervisor",
        "主管",
        1,
        "session",
        List.of(
            new AuthorizationContext.Grant(
                "g", "OPS_SUPERVISOR", "PARK", "PARK-A", List.of(), null)));
  }

  static class TestOrders implements FaultOrders, WorkOrderQueryPort {
    final Map<String, WorkOrderApi.OperationResult> legacy = new ConcurrentHashMap<>();
    final Map<String, WorkOrderApi.OperationResult> operations = new ConcurrentHashMap<>();
    final Map<String, FaultOrders.State> states = new ConcurrentHashMap<>();
    volatile boolean unavailable;
    volatile java.util.function.Function<String, FaultOrders.State> hook;

    public WorkOrderApi.OperationResult legacy(String reservation) {
      assertFalse(TransactionSynchronizationManager.isActualTransactionActive());
      var value = legacy.get(reservation);
      if (value == null) throw ServiceFailure.denied(404, "RESOURCE_NOT_FOUND");
      return value;
    }

    public WorkOrderApi.OperationResult operation(String id) {
      assertFalse(TransactionSynchronizationManager.isActualTransactionActive());
      if (unavailable)
        throw ServiceFailure.unavailable(
            "WORKORDER_AUTHORITY_UNAVAILABLE", ServiceId.WORKFLOW, true);
      return operations.getOrDefault(
          id,
          new WorkOrderApi.OperationResult(
              id, WorkOrderApi.OperationState.UNKNOWN, null, null, null, null, Instant.now()));
    }

    public FaultOrders.State state(String id) {
      assertFalse(TransactionSynchronizationManager.isActualTransactionActive());
      if (unavailable)
        throw ServiceFailure.unavailable(
            "WORKORDER_AUTHORITY_UNAVAILABLE", ServiceId.WORKFLOW, true);
      if (hook != null) return hook.apply(id);
      return states.getOrDefault(
          id, new FaultOrders.State(id, List.of(), List.of(), true, Instant.now()));
    }

    public List<OrderRef> forIncident(String id) {
      return state(id).orders().stream()
          .map(
              o ->
                  new OrderRef(
                      Long.parseLong(o.workOrderId()),
                      o.workOrderNo(),
                      id,
                      o.status().name(),
                      o.version()))
          .toList();
    }

    public Optional<OrderRef> forReservation(String reservation) {
      return Optional.empty();
    }
  }

  @Autowired FaultStore store;
  @Autowired FaultService faults;
  @Autowired FaultGate gate;
  @Autowired FaultDevices devices;
  @Autowired TestOrders orders;
  @Autowired FaultProgress progress;
  @Autowired ObjectMapper json;
  @Autowired MockMvc http;
  final AtomicReference<List<DeviceApi.ObservationPosition>> required =
      new AtomicReference<>(List.of());

  @BeforeEach
  void reset() {
    for (String table :
        List.of(
            "alarm_evidence",
            "alarm",
            "fault_consumer_blocker",
            "fault_pending_review",
            "fault_health_version",
            "fault_applied_position",
            "incident_work_order_projection",
            "issue_work_order_preparation",
            "incident_work_order_reservation",
            "incident_work_order_gate",
            "correlation_candidate",
            "incident_anomaly_link",
            "anomaly_evidence",
            "legacy_alarm_mapping",
            "incident",
            "anomaly",
            "fault_observation_cursor",
            "fault_device_observation",
            "inbox_event",
            "command_request",
            "outbox_event",
            "command_lock")) store.db.update("DELETE FROM " + table);
    orders.operations.clear();
    orders.legacy.clear();
    orders.states.clear();
    orders.unavailable = false;
    orders.hook = null;
    required.set(List.of());
    org.mockito.Mockito.reset(devices);
    when(devices.device(anyString()))
        .thenAnswer(
            inv -> {
              outside();
              String id = inv.getArgument(0);
              return new DeviceQueryPort.DeviceRef(
                  id,
                  id.startsWith("foreign") ? "PARK-B" : "PARK-A",
                  "AREA-A",
                  id,
                  id.startsWith("sw") ? "SWITCH" : id.startsWith("nvr") ? "NVR" : "IPC",
                  id,
                  "IN_SERVICE");
            });
    when(devices.requireVisibleDevices(any(), anyString(), anyCollection()))
        .thenAnswer(
            inv -> {
              outside();
              AuthorizationContext actor = inv.getArgument(0);
              String permission = inv.getArgument(1);
              actor.require(permission);
              Collection<String> ids = inv.getArgument(2);
              if (ids.stream().anyMatch(id -> id.startsWith("foreign"))) throw ApiProblem.missing();
              return ids.stream().map(devices::device).toList();
            });
    when(devices.visibleDeviceIds(any(), anyString())).thenReturn(Set.of("ipc-1", "ipc-2", "sw-1"));
    when(devices.networkRelations(anyString(), any()))
        .thenAnswer(
            inv -> {
              outside();
              return List.of();
            });
    when(devices.runtime(anyList()))
        .thenAnswer(
            inv -> {
              outside();
              List<String> ids = inv.getArgument(0);
              return new DeviceApi.RuntimeResult(
                  ids.stream()
                      .map(
                          id ->
                              new DeviceApi.RuntimeState(
                                  id,
                                  "ONLINE",
                                  "NORMAL",
                                  "FRESH",
                                  1,
                                  Instant.now(),
                                  Instant.now(),
                                  required.get()))
                      .toList(),
                  Instant.now(),
                  true);
            });
  }

  void outside() {
    assertFalse(TransactionSynchronizationManager.isActualTransactionActive());
  }

  String key() {
    return UUID.randomUUID().toString();
  }

  JsonNode connection(String device, String type, long version) {
    var e =
        json.createObjectNode()
            .put("eventId", key())
            .put("sourceContext", "device")
            .put("producer", "device-service")
            .put("schemaVersion", 1)
            .put("eventType", type)
            .put("aggregateId", device)
            .put("parkId", device.startsWith("foreign") ? "PARK-B" : "PARK-A")
            .put("occurredAt", Instant.now().toString());
    e.putObject("body").put("stateVersion", version).put("receivedAt", Instant.now().toString());
    return e;
  }

  @Test
  void repeatedDeliveryHasOneReceiptOneVersionAndOneEvidence() throws Exception {
    store.db.update("INSERT INTO command_lock(scope_id) VALUES('PARK-A')");
    var event = connection("ipc-1", "DeviceConnectionLost", 1);
    var start = new CountDownLatch(1);
    try (var executor = Executors.newFixedThreadPool(3)) {
      var tasks = new ArrayList<Future<?>>();
      for (int i = 0; i < 3; i++) tasks.add(executor.submit(() -> {
        start.await();
        faults.observation(event);
        return null;
      }));
      start.countDown();
      for (var task : tasks) task.get(10, TimeUnit.SECONDS);
    }
    assertEquals(1, store.db.queryForObject("SELECT COUNT(*) FROM inbox_event", Integer.class));
    assertEquals(1L, store.db.queryForObject("SELECT version FROM fault_health_version", Long.class));
    assertEquals(1, store.db.queryForObject("SELECT COUNT(*) FROM anomaly_evidence", Integer.class));
  }

  @Test
  void parkReadersAllowOtherDevicesButWaitForSameDeviceAndExclusiveCommands() throws Exception {
    store.db.update("INSERT INTO command_lock(scope_id) VALUES('PARK-A')");
    var first = connection("ipc-1", "DeviceConnectionLost", 1);
    var second = connection("ipc-2", "DeviceConnectionLost", 1);
    try (var pool = Executors.newFixedThreadPool(2)) {
      var sameDevice = store.tx.execute(tx -> {
        store.db.queryForObject("SELECT scope_id FROM command_lock WHERE scope_id='PARK-A' FOR SHARE",
            String.class);
        progress.healthChanged("ipc-1");
        var held = pool.submit(() -> faults.observation(first));
        var independent = pool.submit(() -> faults.observation(second));
        assertDoesNotThrow(() -> { independent.get(8, TimeUnit.SECONDS); });
        assertThrows(TimeoutException.class, () -> held.get(200, TimeUnit.MILLISECONDS));
        return held;
      });
      sameDevice.get(8, TimeUnit.SECONDS);
      var afterCommand = store.tx.execute(tx -> {
        store.db.queryForObject("SELECT scope_id FROM command_lock WHERE scope_id='PARK-A' FOR UPDATE",
            String.class);
        var held = pool.submit(() -> faults.observation(connection("ipc-2", "DeviceConnectionRestored", 2)));
        assertThrows(TimeoutException.class, () -> held.get(200, TimeUnit.MILLISECONDS));
        return held;
      });
      afterCommand.get(8, TimeUnit.SECONDS);
      assertEquals(1, store.db.queryForObject(
          "SELECT COUNT(*) FROM anomaly WHERE status='ACTIVE' AND device_id='ipc-1'", Integer.class));
      assertEquals(1, store.db.queryForObject(
          "SELECT COUNT(*) FROM anomaly WHERE status='RECOVERED' AND device_id='ipc-2'", Integer.class));
    }
  }

  String open() {
    faults.observation(connection("ipc-1", "DeviceConnectionLost", 1));
    String anomaly =
        store.db.queryForObject("SELECT anomaly_id FROM anomaly LIMIT 1", String.class);
    String id =
        faults
            .create(
                actor(),
                key(),
                new FaultModels.Create("视频设备失联", List.of(anomaly), FaultModels.Priority.P2, "证据核查"))
            .path("incidentId")
            .asText();
    faults.review(
        actor(), key(), id, new FaultModels.Review(FaultModels.Decision.CONFIRM, "确认故障", 0L));
    return id;
  }

  @Test
  void noDispatchRetainsActiveFactsAndLinksThenReopensWithAudit() {
    var id = open();
    var command = key();
    var c = new FaultModels.Reason("现场确认本次无需派修", version(id));
    assertThrows(
        ApiProblem.class, () -> faults.noDispatch(actor(), key(), "incident:" + id, c, false));
    var result = faults.noDispatch(actor(), command, "incident:" + id, c, true);
    assertEquals("NO_DISPATCH", result.path("status").asText());
    var replay = faults.noDispatch(actor(), command, "incident:" + id, c, true);
    assertEquals(result.path("incidentId").asText(), replay.path("incidentId").asText());
    assertEquals(result.path("version").asLong(), replay.path("version").asLong());
    assertEquals(
        1,
        store.db.queryForObject(
            "SELECT COUNT(*) FROM anomaly WHERE status='ACTIVE'", Integer.class));
    assertEquals(
        1,
        store.db.queryForObject(
            "SELECT COUNT(*) FROM incident_anomaly_link WHERE unlinked_at IS NULL", Integer.class));
    assertThrows(ApiProblem.class, () -> gate.reserve(actor(), id, binding(id)));
    faults.reopenIssue(
        actor(), key(), "incident:" + id, new FaultModels.Reason("重新安排核查", version(id)));
    assertEquals("OPEN", faults.detail(actor(), id).get("status"));
    assertEquals("现场确认本次无需派修", faults.detail(actor(), id).get("noDispatchReason"));
    assertEquals(
        1,
        store.db.queryForObject(
            "SELECT COUNT(*) FROM outbox_event WHERE event_type='IssueReopened'", Integer.class));
  }

  @Test
  void standaloneDispositionIsAtomicAndRecoveryDoesNotEraseTheDecision() {
    faults.observation(connection("ipc-1", "DeviceConnectionLost", 1));
    String id = store.db.queryForObject("SELECT anomaly_id FROM anomaly", String.class);
    var c = new FaultModels.Reason("已现场核查无需维修", 0L);
    var result = faults.noDispatch(actor(), key(), "anomaly:" + id, c, true);
    assertEquals("NO_DISPATCH", result.path("status").asText());
    assertEquals(1, store.db.queryForObject("SELECT COUNT(*) FROM incident", Integer.class));
    faults.observation(connection("ipc-1", "DeviceConnectionRestored", 2));
    faults.processReviews();
    assertEquals(
        "NO_DISPATCH", faults.detail(actor(), result.path("incidentId").asText()).get("status"));
    faults.observation(connection("ipc-1", "DeviceConnectionLost", 3));
    assertEquals(2, store.db.queryForObject("SELECT COUNT(*) FROM anomaly", Integer.class));
  }

  @Test
  void noDispatchFailsClosedForUnavailableAuthorityOrConcurrentReservation() {
    var id = open();
    var c = new FaultModels.Reason("无需维修", version(id));
    orders.unavailable = true;
    assertThrows(
        ServiceFailure.class, () -> faults.noDispatch(actor(), key(), "incident:" + id, c, true));
    orders.unavailable = false;
    var b = binding(id);
    orders.hook =
        ignored -> {
          orders.hook = null;
          gate.reserve(actor(), id, b);
          return new FaultOrders.State(id, List.of(), List.of(), true, Instant.now());
        };
    assertThrows(
        ApiProblem.class, () -> faults.noDispatch(actor(), key(), "incident:" + id, c, true));
    assertEquals("OPEN", faults.detail(actor(), id).get("status"));
  }

  @Test
  void historicalRejectedCaseRetainsAuthorizedLinksAndEvidence() {
    var id = open();
    store.db.update("UPDATE incident SET status='PENDING_REVIEW' WHERE incident_id=?", id);
    faults.review(
        actor(),
        key(),
        id,
        new FaultModels.Review(FaultModels.Decision.REJECT, "关联不成立", version(id)));
    var page = faults.incidents(actor(), "REJECTED", null, null, null, null, null, 1, 20);
    assertEquals(1L, ((Number) page.get("total")).longValue());
    assertFalse(((List<?>) faults.detail(actor(), id).get("anomalyLinks")).isEmpty());
    assertFalse(((List<?>) faults.detail(actor(), id).get("evidenceReferences")).isEmpty());
  }

  @Test
  void repeatedEvidenceDoesNotInvalidateHumanDecisionButRecoveryDoes() {
    faults.observation(connection("ipc-1", "DeviceConnectionLost", 1));
    String id = store.db.queryForObject("SELECT anomaly_id FROM anomaly", String.class);
    faults.observation(connection("ipc-1", "DeviceConnectionLost", 2));
    assertTrue(
        store.db.queryForObject("SELECT version FROM anomaly WHERE anomaly_id=?", Long.class, id)
            > 0);
    assertEquals(
        0L,
        store.db.queryForObject(
            "SELECT decision_version FROM anomaly WHERE anomaly_id=?", Long.class, id));
    var result =
        faults.noDispatch(
            actor(), key(), "anomaly:" + id, new FaultModels.Reason("同一异常重复观测，决定无需派修", 0L), true);
    assertEquals("NO_DISPATCH", result.path("status").asText());
    faults.observation(connection("ipc-1", "DeviceConnectionRestored", 3));
    assertEquals(
        1L,
        store.db.queryForObject(
            "SELECT decision_version FROM anomaly WHERE anomaly_id=?", Long.class, id));
    assertThrows(
        ApiProblem.class,
        () ->
            faults.noDispatch(
                actor(), key(), "anomaly:" + id, new FaultModels.Reason("过期依据", 0L), true));
  }

  @Test
  void unifiedQueueIncludesStandaloneAndDeduplicatesLinkedSourcesBeforePagination() {
    var id = open();
    faults.observation(connection("ipc-2", "DeviceConnectionLost", 1));
    when(devices.resources(any(), anyString(), anyCollection()))
        .thenAnswer(
            inv -> {
              outside();
              Collection<String> ids = inv.getArgument(2);
              return ids.stream()
                  .map(
                      d ->
                          new DeviceApi.Resource(
                              d,
                              "PARK-A",
                              "AREA-A",
                              d,
                              "IPC",
                              d,
                              "IN_SERVICE",
                              List.of("ROOT", "AREA-A"),
                              0,
                              "入口 / 门岗"))
                  .toList();
            });
    var remote = mock(RemoteFaultOrders.class);
    when(remote.summaries(anyList(), anyList()))
        .thenReturn(Map.of(id, new WorkOrderApi.Summary(id, 0, 0, 0, 0, Instant.now())));
    var queries = new IssueQueries(store, faults, devices, remote);
    var page = queries.page(actor(), "ACTIVE", "ROOT", null, null, null, null, 1, 1, "PARK-A");
    assertEquals(2L, ((Number) page.get("total")).longValue());
    assertEquals(1, ((List<?>) page.get("items")).size());
    assertThrows(
        ApiProblem.class,
        () -> queries.page(actor(), "ACTIVE", null, null, null, null, null, 1, 101, "PARK-A"));

    faults.noDispatch(
        actor(), key(), "incident:" + id, new FaultModels.Reason("无需派修", version(id)), true);
    var standalone =
        store.db.queryForObject(
            "SELECT anomaly_id FROM anomaly WHERE device_id='ipc-2'", String.class);
    var newer =
        faults.noDispatch(
            actor(), key(), "anomaly:" + standalone, new FaultModels.Reason("已核查", 0L), true);
    var newerId = newer.path("incidentId").asText();
    assertFalse(newerId.isBlank());
    store.db.update(
        "UPDATE incident SET priority='P1',closed_at='2026-11-01 10:00:00' WHERE incident_id=?",
        id);
    store.db.update(
        "UPDATE incident SET priority='P4',closed_at='2026-11-02 10:00:00' WHERE incident_id=?",
        newerId);
    var history = queries.page(actor(), "ENDED", null, null, null, null, null, 1, 1, "PARK-A");
    assertEquals(2L, ((Number) history.get("total")).longValue());
    assertEquals(
        newerId, ((Map<?, ?>) ((List<?>) history.get("items")).getFirst()).get("sourceId"));
  }

  long version(String id) {
    return ((Number)
            store
                .db
                .queryForMap("SELECT version FROM incident WHERE incident_id=?", id)
                .get("version"))
        .longValue();
  }

  void recovered(String id) {
    faults.observation(connection("ipc-1", "DeviceConnectionRestored", 2));
    faults.processReviews();
  }

  WorkOrderApi.CommandBinding binding(String id) {
    var b =
        new WorkOrderApi.CommandBinding(
            key(), id, WorkOrderApi.Operation.CREATE, actor().userId(), key(), "a".repeat(64));
    state(b, WorkOrderApi.OperationState.PREPARED, null, null, null);
    return b;
  }

  void state(
      WorkOrderApi.CommandBinding b,
      WorkOrderApi.OperationState state,
      String reservation,
      String order,
      Long version) {
    orders.operations.put(
        b.operationId(),
        new WorkOrderApi.OperationResult(
            b.operationId(), state, b, reservation, order, version, Instant.now()));
  }

  @Test
  void reserveResponseLossReplaysOneImmutableReservation() {
    String id = open();
    var b = binding(id);
    var first = gate.reserve(actor(), id, b);
    var replay = gate.reserve(actor(), id, b);
    assertEquals(first.reservationId(), replay.reservationId());
    assertEquals(first.reservationId(), gate.query(b.operationId()).reservationId());
    assertEquals(
        1,
        store.db.queryForObject(
            "SELECT COUNT(*) FROM incident_work_order_reservation", Integer.class));
    var different =
        new WorkOrderApi.CommandBinding(
            key(), id, b.operation(), b.actorUserId(), b.idempotencyKey(), "b".repeat(64));
    state(different, WorkOrderApi.OperationState.PREPARED, null, null, null);
    assertThrows(ApiProblem.class, () -> gate.reserve(actor(), id, different));
  }

  @Test
  void unknown404AndAgeNeverProveAbort() {
    String id = open();
    var b = binding(id);
    var r = gate.reserve(actor(), id, b);
    orders.operations.clear();
    orders.legacy.clear();
    store.db.update(
        "UPDATE incident_work_order_reservation SET"
            + " created_at=TIMESTAMPADD(DAY,-10,CURRENT_TIMESTAMP(3))");
    gate.reconcile(id);
    assertEquals(
        FaultApi.ReservationState.RECONCILIATION_REQUIRED, gate.query(b.operationId()).state());
    assertThrows(
        ServiceFailure.class,
        () -> gate.abort(r.reservationId(), new FaultApi.AbortAcknowledgement(b, "取消")));
    assertNotEquals(
        "RELEASED",
        store.db.queryForObject(
            "SELECT status FROM incident_work_order_reservation", String.class));
  }

  @Test
  void commitNotificationLossReconcilesAgainstTheOperationAuthority() {
    String id = open();
    var b = binding(id);
    var r = gate.reserve(actor(), id, b);
    state(b, WorkOrderApi.OperationState.COMMITTED, r.reservationId(), "42", 3L);
    gate.reconcile(id);
    assertEquals(FaultApi.ReservationState.COMMITTED, gate.query(b.operationId()).state());
    assertEquals(
        "42", gate.commit(r.reservationId(), new FaultApi.Commit(b, "42", 3)).workOrderId());
    assertThrows(
        ServiceFailure.class,
        () -> gate.commit(r.reservationId(), new FaultApi.Commit(b, "43", 3)));
  }

  @Test
  void abortRequiresMatchingAuthorityAndReleasedReservationsRejectLateCommit() {
    String id = open();
    var b = binding(id);
    var r = gate.reserve(actor(), id, b);
    state(b, WorkOrderApi.OperationState.ABORTED, r.reservationId(), null, null);
    assertEquals(
        FaultApi.ReservationState.RELEASED,
        gate.abort(r.reservationId(), new FaultApi.AbortAcknowledgement(b, "已终止")).state());
    state(b, WorkOrderApi.OperationState.COMMITTED, r.reservationId(), "42", 1L);
    assertThrows(
        ApiProblem.class, () -> gate.commit(r.reservationId(), new FaultApi.Commit(b, "42", 1)));
  }

  @Test
  void activeAuthorityOrderAndUnknownOperationBlockFinalClose() {
    String id = open();
    recovered(id);
    orders.states.put(
        id,
        new FaultOrders.State(
            id,
            List.of(
                new WorkOrderApi.OrderRef("42", "WO-42", WorkOrderApi.OrderStatus.IN_PROGRESS, 3)),
            List.of(),
            true,
            Instant.now()));
    assertThrows(
        ApiProblem.class,
        () ->
            faults.close(actor(), key(), id, new FaultModels.Close("REPAIRED", "核查", version(id))));
    orders.states.put(
        id,
        new FaultOrders.State(id, List.of(), List.of("pending-operation"), true, Instant.now()));
    assertThrows(
        ApiProblem.class,
        () ->
            faults.close(actor(), key(), id, new FaultModels.Close("REPAIRED", "核查", version(id))));
    assertEquals(
        "OPEN",
        store.db.queryForObject("SELECT gate_status FROM incident_work_order_gate", String.class));
  }

  @Test
  void closurePreviewIsReadOnlyAndNeverTreatsUnknownAuthorityAsReady() {
    String id = open();
    var beforeIncident = store.db.queryForMap("SELECT * FROM incident WHERE incident_id=?", id);
    var beforeGate =
        store.db.queryForMap("SELECT * FROM incident_work_order_gate WHERE incident_id=?", id);
    var beforeOutbox = store.db.queryForObject("SELECT COUNT(*) FROM outbox_event", Integer.class);
    var beforeJournal =
        store.db.queryForObject("SELECT COUNT(*) FROM command_request", Integer.class);
    for (int i = 0; i < 3; i++) assertEquals(false, gate.closureCheck(actor(), id).get("eligible"));
    assertEquals(
        beforeIncident, store.db.queryForMap("SELECT * FROM incident WHERE incident_id=?", id));
    assertEquals(
        beforeGate,
        store.db.queryForMap("SELECT * FROM incident_work_order_gate WHERE incident_id=?", id));
    assertEquals(
        beforeOutbox, store.db.queryForObject("SELECT COUNT(*) FROM outbox_event", Integer.class));
    assertEquals(
        beforeJournal,
        store.db.queryForObject("SELECT COUNT(*) FROM command_request", Integer.class));
    recovered(id);
    orders.states.put(id, new FaultOrders.State(id, List.of(), List.of(), false, Instant.now()));
    var preview = gate.closureCheck(actor(), id);
    assertEquals(false, preview.get("eligible"));
    assertTrue(preview.get("checks").toString().contains("UNKNOWN"));
  }

  @Test
  void healthyCloseCommitsJournalAndOutboxAndReplaysWithoutAnotherClose() throws Exception {
    String id = open();
    recovered(id);
    long expected = version(id);
    var c = new FaultModels.Close("NO_REPAIR_REQUIRED", "恢复事实已核查", expected);
    var result = faults.close(actor(), "close-same-key", id, c);
    assertEquals("CLOSED", result.path("status").asText());
    assertEquals(
        new com.fasterxml.jackson.databind.ObjectMapper().readTree(result.toString()),
        faults.close(actor(), "close-same-key", id, c));
    assertEquals(
        1,
        store.db.queryForObject(
            "SELECT COUNT(*) FROM outbox_event WHERE event_type='IncidentClosed'", Integer.class));
  }

  @Test
  void missingOrPendingDeviceOutboxFactsBlockClose() {
    String id = open();
    recovered(id);
    required.set(
        List.of(
            new DeviceApi.ObservationPosition(
                "not-applied", "STATUS/DEVICE/device/VIDEO_SIGNAL", 2, 1)));
    var failure =
        assertThrows(
            ApiProblem.class,
            () ->
                faults.close(
                    actor(), key(), id, new FaultModels.Close("REPAIRED", "核查", version(id))));
    assertEquals("FAULT_EVIDENCE_INCOMPLETE", failure.code());
    assertNotEquals("CLOSED", gate.incident(id).get("status"));
  }

  private void cameraSnapshot(
      JsonNode observation, String connectivity, String freshness, DeviceApi.CameraRecovery recovery) {
    var position = new DeviceApi.ObservationPosition(
        observation.path("eventId").asText(), io.capyiot.contract.CameraReport.STREAM,
        1, observation.path("body").path("sequence").asLong());
    doAnswer(inv -> {
      outside();
      var state = new DeviceApi.RuntimeState("ipc-1", connectivity, "UNKNOWN", freshness,
          3, Instant.now(), Instant.now(), List.of(position), recovery);
      return new DeviceApi.RuntimeResult(List.of(state), Instant.now(), true);
    }).when(devices).runtime(List.of("ipc-1"));
  }

  private void assertRecoveryBlocked(String id, String reason) {
    var preview = gate.closureCheck(actor(), id);
    assertEquals(false, preview.get("eligible"));
    assertTrue(preview.get("checks").toString().contains(reason), preview::toString);
    var failure = assertThrows(ApiProblem.class, () -> faults.close(
        actor(), key(), id, new FaultModels.Close("REPAIRED", "重新核查", version(id))));
    assertEquals("CAMERA_RECOVERY_UNVERIFIED", failure.code());
    assertTrue(failure.getMessage().contains(reason));
    assertNotEquals("CLOSED", gate.incident(id).get("status"));
    assertEquals("OPEN", store.db.queryForObject(
        "SELECT gate_status FROM incident_work_order_gate WHERE incident_id=?", String.class, id));
  }

  @Test
  void physicalCameraCannotCloseOnConnectivityAloneOrAfterLosingFreshEvidence() {
    String id = open();
    recovered(id);
    var observation = cameraReport(1, "VERIFYING");
    faults.observation(observation);
    var now = Instant.now();
    cameraSnapshot(observation, "ONLINE", "FRESH", null);
    assertRecoveryBlocked(id, "缺少摄像头当前采集结果");
    cameraSnapshot(observation, "UNKNOWN", "NO_DATA",
        new DeviceApi.CameraRecovery(true, true, null, null, null));
    assertRecoveryBlocked(id, "尚未收到当前采集会话");
    cameraSnapshot(observation, "ONLINE", "FRESH",
        new DeviceApi.CameraRecovery(true, true, "AVAILABLE", "VERIFYING", now));
    assertRecoveryBlocked(id, "尚未确认视频取流恢复");
    cameraSnapshot(observation, "ONLINE", "FRESH",
        new DeviceApi.CameraRecovery(true, true, "AVAILABLE", "AVAILABLE", now.minusSeconds(61)));
    assertRecoveryBlocked(id, "已过期");
    cameraSnapshot(observation, "ONLINE", "FRESH",
        new DeviceApi.CameraRecovery(true, true, "AVAILABLE", "AVAILABLE", now.plusSeconds(600)));
    assertRecoveryBlocked(id, "时间异常");
    cameraSnapshot(observation, "ONLINE", "FRESH",
        new DeviceApi.CameraRecovery(true, true, "AVAILABLE", "AVAILABLE", now.minusSeconds(20)));
    assertRecoveryBlocked(id, "本次故障后");
    cameraSnapshot(observation, "UNKNOWN", "FRESH",
        new DeviceApi.CameraRecovery(true, true, "AUTH_FAILED", "NOT_CHECKED", now));
    assertRecoveryBlocked(id, "尚未确认摄像头可访问");
    cameraSnapshot(observation, "UNKNOWN", "NO_DATA",
        new DeviceApi.CameraRecovery(true, false, null, null, null));
    assertRecoveryBlocked(id, "采集未启用");
    cameraSnapshot(observation, "UNKNOWN", "NO_DATA",
        new DeviceApi.CameraRecovery(false, true, null, null, null));
    assertRecoveryBlocked(id, "未在役");

    var restored = cameraReport(2, "AVAILABLE");
    faults.observation(restored);
    var success = new DeviceApi.CameraRecovery(true, true, "AVAILABLE", "AVAILABLE", Instant.now());
    cameraSnapshot(restored, "ONLINE", "FRESH", success);
    assertEquals(true, gate.closureCheck(actor(), id).get("eligible"));
    // The collector stopped between preview and submit. Even an unchanged watermark
    // and a previously successful observation cannot replace a fresh command check.
    cameraSnapshot(restored, "UNKNOWN", "STALE", success);
    assertRecoveryBlocked(id, "已过期");
    cameraSnapshot(restored, "ONLINE", "FRESH", success);
    assertEquals("CLOSED", faults.close(actor(), key(), id,
        new FaultModels.Close("REPAIRED", "最新采集已核查", version(id))).path("status").asText());
  }

  @Test
  void aNewerCameraReportInvalidatesTheOldRecoverySnapshotForAStreamIncident() {
    faults.observation(cameraReport(1, "UNAVAILABLE"));
    String anomaly = store.db.queryForObject("SELECT anomaly_id FROM anomaly", String.class);
    String id = faults.create(actor(), key(), new FaultModels.Create(
        "摄像头取流中断", List.of(anomaly), FaultModels.Priority.P2, "检查视频"))
        .path("incidentId").asText();
    faults.review(actor(), key(), id,
        new FaultModels.Review(FaultModels.Decision.CONFIRM, "确认故障", 0L));
    var restored = cameraReport(2, "AVAILABLE");
    faults.observation(restored);
    faults.processReviews();
    cameraSnapshot(restored, "ONLINE", "FRESH",
        new DeviceApi.CameraRecovery(true, true, "AVAILABLE", "AVAILABLE", Instant.now()));
    assertEquals(true, gate.closureCheck(actor(), id).get("eligible"));
    var checking = cameraReport(3, "VERIFYING");
    faults.observation(checking);
    assertEquals(false, gate.closureCheck(actor(), id).get("eligible"));
    var failure = assertThrows(ApiProblem.class, () -> faults.close(
        actor(), key(), id, new FaultModels.Close("REPAIRED", "重新核查", version(id))));
    assertEquals("FAULT_EVIDENCE_INCOMPLETE", failure.code());
    cameraSnapshot(checking, "ONLINE", "FRESH",
        new DeviceApi.CameraRecovery(true, true, "AVAILABLE", "VERIFYING", Instant.now()));
    assertRecoveryBlocked(id, "尚未确认视频取流恢复");
  }

  @Test
  void oldClosingThreadCannotCrossARecoveredAndRefrozenGate() throws Exception {
    String id = open();
    recovered(id);
    long expected = version(id);
    var entered = new CountDownLatch(1);
    var resume = new CountDownLatch(1);
    orders.hook =
        target -> {
          entered.countDown();
          try {
            assertTrue(resume.await(10, TimeUnit.SECONDS));
          } catch (InterruptedException e) {
            throw new IllegalStateException(e);
          }
          return new FaultOrders.State(target, List.of(), List.of(), true, Instant.now());
        };
    try (var executor = Executors.newSingleThreadExecutor()) {
      var close =
          executor.submit(
              () ->
                  assertThrows(
                      ApiProblem.class,
                      () ->
                          faults.close(
                              actor(),
                              key(),
                              id,
                              new FaultModels.Close("REPAIRED", "核查", expected))));
      try {
        assertTrue(entered.await(10, TimeUnit.SECONDS));
        store.db.update(
            "UPDATE incident_work_order_gate SET"
                + " closing_at=TIMESTAMPADD(MINUTE,-2,CURRENT_TIMESTAMP(3))");
        gate.recoverClosingGates();
        var replacement = gate.freeze(id, expected);
        resume.countDown();
        close.get(10, TimeUnit.SECONDS);
        assertEquals(
            replacement.attempt(),
            store.db.queryForObject(
                "SELECT close_attempt_id FROM incident_work_order_gate", String.class));
        assertEquals(
            "CLOSING",
            store.db.queryForObject(
                "SELECT gate_status FROM incident_work_order_gate", String.class));
      } finally {
        resume.countDown();
      }
    }
  }

  @Test
  void reserveCannotCrossClosingGateAndRecoveryCannotReleasePendingReservations() {
    String id = open();
    var b = binding(id);
    var fence = gate.freeze(id, version(id));
    assertThrows(ApiProblem.class, () -> gate.reserve(actor(), id, b));
    gate.restore(fence);
    var r = gate.reserve(actor(), id, b);
    store.db.update(
        "UPDATE incident_work_order_reservation SET operation_id=NULL WHERE reservation_id=?",
        r.reservationId());
    gate.reconcile(id);
    assertEquals(
        "RECONCILIATION_REQUIRED",
        store.db.queryForObject(
            "SELECT status FROM incident_work_order_reservation", String.class));
  }

  @Test
  void ignoredQualityStillAdvancesProcessingProgressAndDuplicateDoesNotReapply() {
    var e =
        (com.fasterxml.jackson.databind.node.ObjectNode)
            connection("ipc-1", "DeviceObservationAccepted", 0);
    var b = (com.fasterxml.jackson.databind.node.ObjectNode) e.path("body");
    b.put("eventType", "STATUS_OBSERVATION")
        .put("streamKey", "STATUS/DEVICE/device/VIDEO_SIGNAL")
        .put("sessionEpoch", 2)
        .put("sequence", 1);
    b.putObject("payload")
        .put("resourceType", "DEVICE")
        .put("resourceKey", "device")
        .put("quality", "BAD")
        .put("observationType", "VIDEO_SIGNAL")
        .put("value", "LOST");
    faults.observation(e);
    faults.observation(e);
    assertEquals(
        1, store.db.queryForObject("SELECT COUNT(*) FROM fault_applied_position", Integer.class));
    assertEquals(0, store.db.queryForObject("SELECT COUNT(*) FROM anomaly", Integer.class));
    assertEquals(1, store.db.queryForObject("SELECT COUNT(*) FROM inbox_event", Integer.class));
    assertEquals(
        0, store.db.queryForObject("SELECT COUNT(*) FROM fault_pending_review", Integer.class));
  }

  @Test
  void poisonIsDurableIdempotentAndNeverMasqueradesAsHealthyOrComplete() {
    var record =
        new ConsumerRecord<String, String>(
            "capyiot.domain.device.v1", 0, 11, "device", "sensitive raw message");
    progress.poison(record, "INVALID_DOMAIN_ENVELOPE");
    progress.poison(record, "INVALID_DOMAIN_ENVELOPE");
    assertFalse(progress.healthComplete());
    assertEquals(
        1, store.db.queryForObject("SELECT COUNT(*) FROM fault_consumer_blocker", Integer.class));
    assertEquals(1, store.db.queryForObject("SELECT COUNT(*) FROM outbox_event", Integer.class));
    assertFalse(
        store
            .db
            .queryForList("SELECT payload_json FROM outbox_event")
            .toString()
            .contains("sensitive raw message"));
    assertThrows(ApiProblem.class, () -> progress.ready("PARK-A", List.of()));
    progress.processed(record);
    assertFalse(progress.healthComplete());
  }

  @Test
  void validDependencyPauseRecoversOnlyAfterSuccessfulReprocessing() {
    var record =
        new ConsumerRecord<String, String>("capyiot.domain.device.v1", 1, 12, "ipc-1", "{}");
    progress.paused(record, "DEPENDENCY_TIMEOUT");
    assertFalse(progress.healthComplete());
    progress.processed(record);
    assertTrue(progress.healthComplete());
    assertEquals(0, store.db.queryForObject("SELECT COUNT(*) FROM outbox_event", Integer.class));
  }

  private static final Instant BEGIN = Instant.parse("2026-11-20T00:00:00Z");

  private void loss(String id, long seconds, long delay) {
    var event = connection(id, "DeviceConnectionLost", 1);
    var at = BEGIN.plusSeconds(seconds);
    ((com.fasterxml.jackson.databind.node.ObjectNode) event.path("body"))
        .put("receivedAt", at.toString()).put("occurredAt", at.toString())
        .put("ingestedAt", at.plusSeconds(delay).toString());
    faults.observation(event);
  }

  private void networkFixture() {
    List<Map<String,Object>> edges = new ArrayList<>();
    for (int i=1; i<=4; i++) edges.add(Map.of(
        "upstreamSwitchId", "sw-1", "downstreamDeviceId", "ipc-" + i,
        "validFrom", BEGIN.minusSeconds(10), "version", 3L, "relationId", "uplink-" + i));
    doReturn(edges).when(devices).networkRelations(eq("PARK-A"), any(), any());
    doReturn(edges).when(devices).networkRelations(eq("PARK-A"), any());
    loss("sw-1", 0, 0);
    loss("ipc-1", 1, 0);
    loss("ipc-2", 2, 0);
  }

  private String singleIncident() {
    return store.db.queryForObject("SELECT incident_id FROM incident", String.class);
  }

  @Test
  void crossBranchCandidateRetainsBothHopsWithoutImportingOtherParkAnomalies() {
    List<Map<String,Object>> edges = new ArrayList<>();
    for (var pair : List.of(List.of("sw-1", "sw-2"), List.of("sw-1", "ipc-1"),
        List.of("sw-2", "ipc-2"), List.of("sw-2", "foreign-1"))) {
      edges.add(Map.of("upstreamSwitchId", pair.getFirst(), "downstreamDeviceId", pair.getLast(),
          "validFrom", BEGIN.minusSeconds(10), "version", 3L, "relationId", "uplink-" + pair.getLast()));
    }
    doReturn(edges).when(devices).networkRelations(eq("PARK-A"), any(), any());
    var local = connection("sw-1", "DeviceObservationAccepted", 1);
    var body = (com.fasterxml.jackson.databind.node.ObjectNode) local.path("body");
    body.put("eventType", "DEVICE_FAULT").put("streamKey", "EVENT/DEVICE/device")
        .put("occurredAt", BEGIN.toString()).put("receivedAt", BEGIN.toString())
        .put("sessionEpoch", 1).put("sequence", 1);
    body.putObject("payload").put("resourceType", "DEVICE").put("resourceKey", "device")
        .put("faultCode", "SWITCH_DEVICE_ERROR");
    faults.observation(local);
    loss("sw-2", 1, 0);
    loss("ipc-1", 2, 0);
    loss("ipc-2", 3, 0);
    loss("foreign-1", 4, 0);
    faults.correlate("PARK-A");
    JsonNode detail = json.valueToTree(faults.detail(actor(), singleIncident()));
    assertEquals("UNCONFIRMED", detail.path("rootCauseStatus").asText());
    assertEquals(4, detail.path("anomalyLinks").size());
    assertFalse(detail.toString().contains("foreign-1"));
    var candidate = detail.at("/correlationCandidates/0");
    assertEquals("TWO_HOP_UPLINK", candidate.path("rule").asText());
    assertEquals(3, candidate.path("evidencePathJson").size());
    assertEquals("COMPLETE", candidate.path("evidencePathCompleteness").asText());
    assertEquals("UPSTREAM", detail.at("/diagnosis/kind").asText());
    assertEquals("sw-1", detail.at("/diagnosis/priorityDeviceId").asText());
    assertEquals(4, detail.at("/diagnosis/evidenceIds").size());
    assertEquals(0, version(singleIncident()));
    store.db.update("UPDATE correlation_candidate SET evidence_path_json=JSON_SET(evidence_path_json,"
        + " '$[0].validTo','2025-01-01T00:00:00Z')");
    JsonNode conflict = json.valueToTree(faults.detail(actor(), singleIncident()));
    assertEquals("INSUFFICIENT", conflict.at("/diagnosis/kind").asText());
    assertFalse(conflict.at("/diagnosis").hasNonNull("priorityDeviceId"));
    assertEquals("UNCONFIRMED", conflict.path("rootCauseStatus").asText());
    assertEquals(0, version(singleIncident()));
  }

  @Test
  void rejectedCandidateCannotReturnThroughHistoricalDiagnosis() {
    networkFixture();
    faults.correlate("PARK-A");
    String id = singleIncident();
    faults.review(actor(), key(), id, new FaultModels.Review(FaultModels.Decision.REJECT, "无共同故障", version(id)));
    var detail = json.valueToTree(faults.detail(actor(), id)).path("diagnosis");
    assertEquals("INSUFFICIENT", detail.path("kind").asText());
    assertTrue(detail.path("evidenceIds").isEmpty());
    assertFalse(detail.hasNonNull("priorityDeviceId"));
  }

  @Test
  void delayedLinkExpandsOnePendingIncidentOnceAndInvalidatesEarlierReview() {
    networkFixture();
    faults.correlate("PARK-A");
    String id = singleIncident();
    assertEquals(0, version(id));
    loss("ipc-3", 4, 20);
    faults.correlate("PARK-A");
    faults.correlate("PARK-A");
    assertEquals(id, singleIncident());
    assertEquals(1, version(id));
    assertEquals(1, store.db.queryForObject(
        "SELECT COUNT(*) FROM outbox_event WHERE event_type='IncidentImpactExpanded'", Integer.class));
    assertThrows(ApiProblem.class, () -> faults.review(actor(), key(), id,
        new FaultModels.Review(FaultModels.Decision.CONFIRM, "旧范围", 0L)));
    JsonNode detail = json.valueToTree(faults.detail(actor(), id));
    assertEquals(4, detail.at("/impactSnapshot/actualDeviceIds").size());
    assertEquals(4, detail.path("anomalyLinks").size());
    var candidate = detail.at("/correlationCandidates/0");
    assertEquals(4, candidate.path("relatedAnomalyIdsJson").size());
    assertEquals(3, candidate.path("evidencePathJson").size());
    assertEquals("ipc-3", candidate.at("/evidencePathJson/2/downstreamDeviceId").asText());
    assertEquals(4, candidate.at("/evidencePathJson/2/deltaSeconds").asInt());
    assertEquals(3, candidate.at("/evidencePathJson/2/version").asLong());
    assertEquals("DIRECT_UPLINK", candidate.path("rule").asText());
    assertEquals(120, candidate.path("windowSeconds").asLong());
    assertEquals("UNCONFIRMED", detail.path("rootCauseStatus").asText());
  }

  @Test
  void cluesDoNotChangeAuthorityAndRequireSeparateAnomalyScope() {
    networkFixture();
    loss("ipc-3", 4, 301);
    faults.correlate("PARK-A");
    String id = singleIncident();
    faults.review(actor(), key(), id, new FaultModels.Review(FaultModels.Decision.CONFIRM, "已核查", 0L));
    loss("ipc-4", 5, 0);
    faults.correlate("PARK-A");
    faults.correlate("PARK-A");
    assertEquals(1, version(id));
    assertEquals(3, store.db.queryForObject("SELECT COUNT(*) FROM incident_anomaly_link", Integer.class));
    assertEquals(2, store.db.queryForObject("SELECT COUNT(*) FROM incident_correlation_clue", Integer.class));
    JsonNode hidden = json.valueToTree(faults.detail(actor(), id));
    assertTrue(hidden.at("/correlationCandidates/0/lateClues").isEmpty());
    assertFalse(hidden.toString().contains("ipc-3"));
    assertFalse(hidden.toString().contains("ipc-4"));
    doReturn(Set.of("ipc-3")).when(devices).visibleDeviceIds(any(), eq("anomaly.read"));
    JsonNode visible = json.valueToTree(faults.detail(actor(), id));
    assertEquals(1, visible.at("/correlationCandidates/0/lateClues").size());
    assertEquals(NetworkCorrelation.DELAYED, visible.at("/correlationCandidates/0/lateClues/0/reason").asText());
    assertFalse(visible.toString().contains("ipc-4"));
  }

  @Test
  void topologyReadDoesNotHoldParkLockAndCannotRestoreARecoveredDownstream() {
    networkFixture();
    var once = new java.util.concurrent.atomic.AtomicBoolean();
    doAnswer(call -> {
      outside();
      if (once.compareAndSet(false, true))
        faults.observation(connection("ipc-2", "DeviceConnectionRestored", 2));
      return List.of(Map.of("upstreamSwitchId", "sw-1", "downstreamDeviceId", "ipc-1", "validFrom", BEGIN),
          Map.of("upstreamSwitchId", "sw-1", "downstreamDeviceId", "ipc-2", "validFrom", BEGIN));
    }).when(devices).networkRelations(eq("PARK-A"), any(), any());
    faults.correlate("PARK-A");
    assertTrue(once.get());
    assertEquals(0, store.db.queryForObject("SELECT COUNT(*) FROM incident", Integer.class));
  }

  private FaultService correlationService(CorrelationCoordinator.Mode mode) {
    return new FaultService(store, devices, null, gate, progress, orders, json,
        "stable-fault-test-fingerprint-key-over-32-chars", 120, 300, mode, 120, 300);
  }

  @Test
  void shadowPreservesLegacyResultAndRollbackCannotReviveRejectedEvidence() {
    networkFixture();
    var shadow = correlationService(CorrelationCoordinator.Mode.SHADOW);
    shadow.correlate("PARK-A");
    String id = singleIncident();
    loss("ipc-3", 7, 0);
    shadow.correlate("PARK-A");
    assertEquals(0, version(id));
    assertEquals(3, store.db.queryForObject("SELECT COUNT(*) FROM incident_anomaly_link", Integer.class));
    // Simulate a pre-upgrade record without a separate ingestion timestamp or window metadata.
    store.db.update("UPDATE anomaly_evidence SET ingested_at=NULL");
    faults.correlate("PARK-A");
    assertEquals(1, version(id));
    faults.review(actor(), key(), id, new FaultModels.Review(FaultModels.Decision.REJECT, "已排除", 1L));
    correlationService(CorrelationCoordinator.Mode.LEGACY).correlate("PARK-A");
    faults.correlate("PARK-A");
    assertEquals(id, singleIncident());
    assertEquals("REJECTED", gate.incident(id).get("status"));
    assertEquals(0, store.db.queryForObject(
        "SELECT COUNT(*) FROM incident_anomaly_link WHERE unlinked_at IS NULL", Integer.class));
  }

  @Test
  @org.junit.jupiter.api.condition.EnabledIfSystemProperty(named = "capyiot.replay.output", matches = ".+")
  void replayCorrelationCases() throws Exception {
    new CorrelationReplay(this).run(java.nio.file.Path.of(System.getProperty("capyiot.replay.output")));
  }

  @Test
  @org.junit.jupiter.api.condition.EnabledIfSystemProperty(named = "capyiot.diagnosis.output", matches = ".+")
  void replayDiagnosticCases() throws Exception {
    new DiagnosticReplay(this).run(java.nio.file.Path.of(System.getProperty("capyiot.diagnosis.output")));
  }

  @Test
  void correlationUsesHistoricalTopologyAndCandidateRemainsUnconfirmed() {
    Instant observed = Instant.parse("2026-11-20T00:00:00Z");
    when(devices.networkRelations(anyString(), any()))
        .thenAnswer(
            inv -> {
              assertEquals(observed, inv.getArgument(1));
              return List.of(
                  Map.of("upstreamSwitchId", "sw-1", "downstreamDeviceId", "ipc-1"),
                  Map.of("upstreamSwitchId", "sw-1", "downstreamDeviceId", "ipc-2"));
            });
    for (String id : List.of("sw-1", "ipc-1", "ipc-2")) {
      var event =
          (com.fasterxml.jackson.databind.node.ObjectNode)
              connection(id, "DeviceConnectionLost", 1);
      ((com.fasterxml.jackson.databind.node.ObjectNode) event.path("body"))
          .put("receivedAt", observed.toString());
      faults.observation(event);
    }
    faults.correlate("PARK-A");
    assertEquals(
        "UNCONFIRMED",
        store.db.queryForObject("SELECT root_cause_status FROM incident", String.class));
    assertEquals(
        "PENDING_REVIEW", store.db.queryForObject("SELECT status FROM incident", String.class));
    assertEquals(
        1, store.db.queryForObject("SELECT COUNT(*) FROM correlation_candidate", Integer.class));
    verify(devices).networkRelations("PARK-A", observed);
  }

  @Test
  void parkBatchHealthKeepsDevicesIndependentAndDoesNotTreatOldObservationsAsHealthy() {
    open();
    store.db.update("INSERT INTO fault_device_observation(device_id,last_good_observed_at) VALUES('healthy',CURRENT_TIMESTAMP(3)),('old',TIMESTAMPADD(SECOND,-300,CURRENT_TIMESTAMP(3)))");
    store.db.update("INSERT INTO anomaly(anomaly_id,park_id,subject_kind,subject_id,device_id,anomaly_type,resource_key,status,severity,first_observed_at,last_observed_at) VALUES('warning','PARK-A','DEVICE','warning','warning','CAMERA_DEVICE_ERROR','device','ACTIVE','WARNING',CURRENT_TIMESTAMP(3),CURRENT_TIMESTAMP(3))");
    clearInvocations(devices);
    assertEquals(Map.of("ipc-1", "FAULT", "healthy", "HEALTHY", "warning", "WARNING", "old", "UNKNOWN", "unseen", "UNKNOWN"),
        faults.deviceHealth(Set.of("ipc-1", "healthy", "warning", "old", "unseen")));
    assertTrue(faults.deviceHealth(Set.of()).isEmpty());
    verifyNoInteractions(devices);
    progress.poison(new ConsumerRecord<>("capyiot.domain.device.v1", 0, 99, "ipc-1", "invalid"), "INVALID_DOMAIN_ENVELOPE");
    assertEquals(Map.of("ipc-1", "UNKNOWN", "healthy", "UNKNOWN"), faults.deviceHealth(Set.of("ipc-1", "healthy")));
  }

  @Test
  void healthIsPureLocalAndDependencyOutageLeavesDetailExplicitlyPartial() {
    String id = open();
    clearInvocations(devices);
    assertEquals("FAULT", faults.deviceHealth(Set.of("ipc-1")).get("ipc-1"));
    verifyNoInteractions(devices);
    orders.unavailable = true;
    var detail = faults.detail(actor(), id);
    assertNull(detail.get("workOrders"));
    assertEquals("UNAVAILABLE", detail.get("workOrdersAvailability"));
  }

  @Test
  void crossParkEvidenceAndActorBindingFailClosed() {
    String id = open();
    var b = binding(id);
    var foreign =
        new WorkOrderApi.CommandBinding(
            b.operationId(),
            id,
            b.operation(),
            "different-user",
            b.idempotencyKey(),
            b.requestHash());
    assertThrows(ApiProblem.class, () -> gate.reserve(actor(), id, foreign));
    faults.observation(connection("foreign-ipc", "DeviceConnectionLost", 1));
    var anomalies =
        store.db.queryForList("SELECT anomaly_id FROM anomaly ORDER BY anomaly_id", String.class);
    assertThrows(
        ApiProblem.class,
        () ->
            faults.create(
                actor(),
                key(),
                new FaultModels.Create("跨园区", anomalies, FaultModels.Priority.P2, "禁止")));
  }

  @Test
  void internalRoutesNeedServiceIdentityAndRetiredBridgeIsAlwaysRejected() throws Exception {
    http.perform(
            post("/internal/v1/health/batch")
                .contentType("application/json")
                .content("{\"deviceIds\":[\"ipc-1\"]}"))
        .andExpect(status().isUnauthorized());
    http.perform(
            post("/internal/fault-bridge/uncertain")
                .header("X-Core-Service-Key", "test-key")
                .contentType("application/json")
                .content("{\"reservationId\":\"r\"}"))
        .andExpect(status().isForbidden());
  }

  @Test
  void ownedDatabaseCredentialCannotReadOtherSchemas() {
    assertThrows(
        org.springframework.dao.DataAccessException.class,
        () -> store.db.queryForList("SELECT * FROM mysql.user"));
  }

  @Test
  void concurrentSameKeyReserveHasOneResult() throws Exception {
    String id = open();
    var b = binding(id);
    var start = new CountDownLatch(1);
    try (var executor = Executors.newFixedThreadPool(2)) {
      var a =
          executor.submit(
              () -> {
                start.await();
                return gate.reserve(actor(), id, b).reservationId();
              });
      var c =
          executor.submit(
              () -> {
                start.await();
                return gate.reserve(actor(), id, b).reservationId();
              });
      start.countDown();
      assertEquals(a.get(10, TimeUnit.SECONDS), c.get(10, TimeUnit.SECONDS));
      assertEquals(
          1,
          store.db.queryForObject(
              "SELECT COUNT(*) FROM incident_work_order_reservation", Integer.class));
    }
  }

  private JsonNode cameraReport(long sequence, String stream) {
      var e=(com.fasterxml.jackson.databind.node.ObjectNode)connection("ipc-1","DeviceObservationAccepted",0);
      var body=(com.fasterxml.jackson.databind.node.ObjectNode)e.path("body");
      body.put("eventType","CAMERA_REPORT").put("streamKey",io.capyiot.contract.CameraReport.STREAM).put("sessionEpoch",1).put("sequence",sequence);
      body.putObject("payload").put("resourceType","DEVICE").put("resourceKey","device").put("collectorId","camera-local")
          .put("deviceAccess",stream.equals("NOT_CHECKED")?"AUTH_FAILED":"AVAILABLE").put("streamStatus",stream);
      return e;
  }

  @Test
  void latestCollectorResultOverridesPreviousGoodSampleWithoutCreatingTransientIncidents() {
    faults.observation(cameraReport(1, "AVAILABLE"));
    assertEquals("HEALTHY", faults.deviceHealth(Set.of("ipc-1")).get("ipc-1"));
    faults.observation(cameraReport(2, "NOT_CHECKED"));
    var denied = faults.conditions(Set.of("ipc-1")).get("ipc-1");
    assertEquals("UNKNOWN", denied.status());
    assertTrue(denied.reason().contains("访问鉴权失败"));
    faults.observation(cameraReport(3, "AUTH_FAILED"));
    assertTrue(faults.conditions(Set.of("ipc-1")).get("ipc-1").reason().contains("取流鉴权失败"));
    assertEquals(0, store.db.queryForObject("SELECT COUNT(*) FROM anomaly", Integer.class));
    faults.observation(cameraReport(4, "UNAVAILABLE"));
    assertEquals("FAULT", faults.deviceHealth(Set.of("ipc-1")).get("ipc-1"));
    faults.observation(cameraReport(5, "VERIFYING"));
    assertEquals("FAULT", faults.deviceHealth(Set.of("ipc-1")).get("ipc-1"));
    faults.observation(cameraReport(6, "AVAILABLE"));
    assertEquals("HEALTHY", faults.deviceHealth(Set.of("ipc-1")).get("ipc-1"));
    store.db.update("UPDATE fault_observation_cursor SET camera_sample_at=TIMESTAMPADD(SECOND,-40,CURRENT_TIMESTAMP(3))");
    assertEquals("UNKNOWN", faults.deviceHealth(Set.of("ipc-1")).get("ipc-1"));
  }

  @Test
  void repeatedMediaProbeFailuresOpenOneStreamIssueAndOnlyConfirmedVideoRecoversIt() {
    Instant start = Instant.now().minusSeconds(120);
    String[] signals = {"AUTH_FAILED", "AVAILABLE", "ERROR", "AUTH_FAILED",
                        "VERIFYING", "AUTH_FAILED", "ERROR", "VERIFYING", "AVAILABLE"};
    for (int i = 0; i < signals.length; i++) {
      JsonNode event = cameraReport(i + 1, signals[i]);
      String at = start.plusSeconds(10L * i).toString();
      ((com.fasterxml.jackson.databind.node.ObjectNode) event.path("body"))
          .put("occurredAt", at).put("receivedAt", at);
      faults.observation(event);
      faults.observation(event);
      if (i < 5) {
        assertEquals(0, store.db.queryForObject("SELECT COUNT(*) FROM anomaly", Integer.class));
      } else {
        assertEquals(i == 8 ? "RECOVERED" : "ACTIVE",
            store.db.queryForObject("SELECT status FROM anomaly", String.class));
        assertEquals("CAMERA_STREAM_UNAVAILABLE",
            store.db.queryForObject("SELECT anomaly_type FROM anomaly", String.class));
      }
    }
    assertEquals(2, store.db.queryForObject(
        "SELECT COUNT(*) FROM anomaly_evidence WHERE JSON_LENGTH(summary_json, '$.failedProbeTimes')=3",
        Integer.class));
  }

  @Test
  void cameraCollectorEvidenceDoesNotRecoverAStreamFaultOnAuthenticationOrUnknownResults() {
    var failed=cameraReport(1L,"UNAVAILABLE");faults.observation(failed);faults.observation(failed);
    assertEquals("CAMERA_STREAM_UNAVAILABLE",store.db.queryForObject("SELECT anomaly_type FROM anomaly",String.class));
    assertEquals(1,store.db.queryForObject("SELECT observation_count FROM anomaly",Integer.class));
    faults.observation(cameraReport(2L,"NOT_CHECKED"));
    assertEquals("ACTIVE",store.db.queryForObject("SELECT status FROM anomaly",String.class));
    assertEquals(0,store.db.queryForObject("SELECT COUNT(*) FROM fault_device_observation",Integer.class));
    faults.observation(cameraReport(3L,"AVAILABLE"));
    assertEquals("RECOVERED",store.db.queryForObject("SELECT status FROM anomaly",String.class));
    faults.observation(cameraReport(1L,"UNAVAILABLE"));
    assertEquals("RECOVERED",store.db.queryForObject("SELECT status FROM anomaly",String.class));
  }

  @Test
  void duplicatesAndStaleRecoveryDoNotReopenAnOlderInterval() {
    var lost = connection("ipc-1", "DeviceConnectionLost", 1);
    faults.observation(lost);
    faults.observation(lost);
    faults.observation(connection("ipc-1", "DeviceConnectionRestored", 0));
    assertEquals("ACTIVE", store.db.queryForObject("SELECT status FROM anomaly", String.class));
    faults.observation(connection("ipc-1", "DeviceConnectionRestored", 2));
    faults.observation(connection("ipc-1", "DeviceConnectionLost", 1));
    assertEquals("RECOVERED", store.db.queryForObject("SELECT status FROM anomaly", String.class));
    faults.observation(connection("ipc-1", "DeviceConnectionLost", 3));
    assertEquals(2, store.db.queryForObject("SELECT COUNT(*) FROM anomaly", Integer.class));
    assertEquals(
        1,
        store.db.queryForObject(
            "SELECT COUNT(*) FROM anomaly WHERE previous_anomaly_id IS NOT NULL", Integer.class));
  }

  @Test
  void newerConnectivityVersionRecoversDespiteOlderReceiptTimeAndRejectsReorderedLoss() {
    Instant timeout = Instant.now();
    var lost = connection("ipc-1", "DeviceConnectionLost", 10);
    ((com.fasterxml.jackson.databind.node.ObjectNode) lost.path("body"))
        .put("receivedAt", timeout.toString());
    faults.observation(lost);
    var restored = connection("ipc-1", "DeviceConnectionRestored", 11);
    ((com.fasterxml.jackson.databind.node.ObjectNode) restored.path("body"))
        .put("receivedAt", timeout.minusSeconds(30).toString());
    faults.observation(restored);
    assertEquals("RECOVERED", store.db.queryForObject("SELECT status FROM anomaly", String.class));
    assertEquals(
        0,
        store.db.queryForObject(
            "SELECT COUNT(*) FROM anomaly WHERE recovered_at<last_observed_at", Integer.class));
    faults.observation(connection("ipc-1", "DeviceConnectionLost", 9));
    assertEquals("RECOVERED", store.db.queryForObject("SELECT status FROM anomaly", String.class));
    faults.observation(connection("ipc-1", "DeviceConnectionLost", 12));
    assertEquals(
        1,
        store.db.queryForObject(
            "SELECT COUNT(*) FROM anomaly WHERE status='ACTIVE'", Integer.class));
  }

  @Test
  void statusRulesRetainDistinctVideoRecordingLinkAndPoeFacts() {
    for (String type : List.of("VIDEO_SIGNAL", "RECORDING_STATUS", "LINK_STATUS", "POE_STATUS")) {
      String id =
          type.equals("VIDEO_SIGNAL")
              ? "ipc-1"
              : type.equals("RECORDING_STATUS") ? "nvr-1" : "sw-1";
      String resource =
          type.equals("VIDEO_SIGNAL")
              ? "DEVICE"
              : type.equals("RECORDING_STATUS") ? "VIDEO_CHANNEL" : "SWITCH_PORT";
      String resourceKey =
          resource.equals("DEVICE")
              ? "device"
              : resource.equals("VIDEO_CHANNEL") ? "channel:1" : "port:1";
      var e =
          (com.fasterxml.jackson.databind.node.ObjectNode)
              connection(id, "DeviceObservationAccepted", 0);
      var body = (com.fasterxml.jackson.databind.node.ObjectNode) e.path("body");
      body.put("streamKey", "STATUS/" + resource + "/" + resourceKey + "/" + type)
          .put("sessionEpoch", 1)
          .put("sequence", 1)
          .put("eventType", "STATUS_OBSERVATION");
      body.putObject("payload")
          .put("resourceType", resource)
          .put("resourceKey", resourceKey)
          .put("quality", "GOOD")
          .put("observationType", type)
          .put(
              "value",
              switch (type) {
                case "VIDEO_SIGNAL" -> "LOST";
                case "RECORDING_STATUS" -> "NOT_RECORDING";
                case "LINK_STATUS" -> "DOWN";
                default -> "FAULT";
              });
      faults.observation(e);
    }
    assertEquals(
        Set.of(
            "CAMERA_NO_VIDEO",
            "NVR_RECORDING_STOPPED",
            "SWITCH_PORT_LINK_DOWN",
            "SWITCH_POE_FAULT"),
        Set.copyOf(store.db.queryForList("SELECT anomaly_type FROM anomaly", String.class)));
  }

  @Test
  void wrongResourceTypeCannotAdvanceProgressOrTriggerAnNvrRuleOnAnIpc() {
    var e =
        (com.fasterxml.jackson.databind.node.ObjectNode)
            connection("ipc-1", "DeviceObservationAccepted", 0);
    var body = (com.fasterxml.jackson.databind.node.ObjectNode) e.path("body");
    body.put("streamKey", "STATUS/VIDEO_CHANNEL/channel:1/RECORDING_STATUS")
        .put("sessionEpoch", 1)
        .put("sequence", 1)
        .put("eventType", "STATUS_OBSERVATION");
    body.putObject("payload")
        .put("resourceType", "VIDEO_CHANNEL")
        .put("resourceKey", "channel:1")
        .put("quality", "GOOD")
        .put("observationType", "RECORDING_STATUS")
        .put("value", "NOT_RECORDING");
    assertThrows(IllegalArgumentException.class, () -> faults.observation(e));
    assertEquals(
        0, store.db.queryForObject("SELECT COUNT(*) FROM fault_applied_position", Integer.class));
    assertEquals(0, store.db.queryForObject("SELECT COUNT(*) FROM anomaly", Integer.class));
  }

  @Test
  void historicalAlarmShapesDoNotExposeUnscopedParentIdentifiers() {
    store.db.update(
        "INSERT INTO"
            + " alarm(campus_id,device_id,device_name,building_id,alarm_type,severity,status,relation_kind,upstream_node_id,first_seen_at,incident_at,last_seen_at)"
            + " VALUES('PARK-A','ipc-1','摄像机','hidden-building','DEVICE_OFFLINE','HIGH','ACTIVE','DIRECT','hidden-upstream',CURRENT_TIMESTAMP(3),CURRENT_TIMESTAMP(3),CURRENT_TIMESTAMP(3))");
    var historical = new HistoricalAlarmController(store, devices, jwt -> actor());
    var req = new org.springframework.mock.web.MockHttpServletRequest();
    var token =
        org.springframework.security.oauth2.jwt.Jwt.withTokenValue("fixture")
            .header("alg", "RS256")
            .subject("supervisor")
            .build();
    String result = json.valueToTree(historical.list(token, 1, 20, req).data()).toString();
    assertFalse(result.contains("hidden-building"));
    assertFalse(result.contains("hidden-upstream"));
  }

  @Test
  void legacyReservationIsBoundOnlyToAnExactlyMatchingCommittedReceipt() {
    String id = open();
    var b = binding(id);
    var r = gate.reserve(actor(), id, b);
    store.db.update(
        "UPDATE incident_work_order_reservation SET operation_id=NULL WHERE reservation_id=?",
        r.reservationId());
    var old =
        new WorkOrderApi.CommandBinding(
            "legacy-proof",
            id,
            b.operation(),
            b.actorUserId(),
            b.idempotencyKey(),
            b.requestHash());
    var result =
        new WorkOrderApi.OperationResult(
            old.operationId(),
            WorkOrderApi.OperationState.COMMITTED,
            old,
            r.reservationId(),
            "42",
            0L,
            Instant.now());
    orders.legacy.put(r.reservationId(), result);
    orders.operations.put(old.operationId(), result);
    gate.reconcile(id);
    assertEquals(FaultApi.ReservationState.COMMITTED, gate.query(old.operationId()).state());
  }

  @Test
  void mismatchedLegacyProofLeavesTheOriginalReservationUnresolved() {
    String id = open();
    var b = binding(id);
    var r = gate.reserve(actor(), id, b);
    store.db.update(
        "UPDATE incident_work_order_reservation SET operation_id=NULL WHERE reservation_id=?",
        r.reservationId());
    var wrong =
        new WorkOrderApi.CommandBinding(
            "legacy-wrong",
            id,
            b.operation(),
            "different-user",
            b.idempotencyKey(),
            b.requestHash());
    orders.legacy.put(
        r.reservationId(),
        new WorkOrderApi.OperationResult(
            wrong.operationId(),
            WorkOrderApi.OperationState.COMMITTED,
            wrong,
            r.reservationId(),
            "42",
            0L,
            Instant.now()));
    gate.reconcile(id);
    var row = store.db.queryForMap("SELECT * FROM incident_work_order_reservation");
    assertNull(row.get("operation_id"));
    assertEquals("RECONCILIATION_REQUIRED", row.get("status"));
  }
}
