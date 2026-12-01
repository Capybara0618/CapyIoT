package io.capyiot.platform;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;

import io.capyiot.contract.internal.DeviceApi;
import io.capyiot.contract.internal.PlatformApi;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.support.TransactionTemplate;

class PersonnelEligibilityTest {
  @Test
  void currentPersonnelFactsNeverRequireADeviceOrWorkOrderCallback() {
    var db = mock(JdbcTemplate.class);
    var assets = mock(AssetScopeClient.class);
    var service =
        new PlatformService(
            db, mock(TransactionTemplate.class), assets, mock(PlatformEvents.class));
    var actor =
        new AuthorizationContext(
            "u",
            "u",
            "u",
            1,
            "s",
            List.of(
                new AuthorizationContext.Grant(
                    "g", "OPS_SUPERVISOR", "PARK", "PARK-A", List.of(), null)));
    var device =
        new DeviceApi.Resource(
            "IPC-1",
            "PARK-A",
            "AREA-1",
            "IPC-1",
            "IPC",
            "Camera",
            "IN_SERVICE",
            List.of("AREA-1"),
            0);
    // Empty local personnel facts are an authoritative empty candidate page, not a downstream
    // fallback.
    var result =
        service.eligibility(
            actor,
            new PlatformApi.EligibilityRequest(
                List.of(), PlatformApi.PersonnelRole.REPAIR_TECH, List.of(device)));
    assertThat(result.candidates()).isEmpty();
    assertThat(result.nextCursor()).isNull();
    verifyNoInteractions(assets);
  }

  @Test
  void supervisorMustCoverEveryDeviceAndOldAcceptorIsNeverEligible() {
    var db = mock(JdbcTemplate.class);
    var assets = mock(AssetScopeClient.class);
    var service =
        new PlatformService(
            db, mock(TransactionTemplate.class), assets, mock(PlatformEvents.class));
    when(db.queryForObject(anyString(), eq(Boolean.class), eq("sup"))).thenReturn(true);
    when(db.queryForList(contains("FROM user_access_grant WHERE"), eq("sup")))
        .thenReturn(
            List.of(
                Map.of(
                    "grant_id",
                    "g",
                    "role_code",
                    "OPS_SUPERVISOR",
                    "scope_type",
                    "AREA_SUBTREE",
                    "park_id",
                    "PARK-A")));
    when(db.queryForList(contains("SELECT root_area_id"), eq(String.class), eq("g")))
        .thenReturn(List.of("AREA-1"));
    var one =
        new DeviceApi.Resource(
            "d1",
            "PARK-A",
            "AREA-1",
            "a1",
            "IPC",
            "one",
            "IN_SERVICE",
            List.of("ROOT", "AREA-1"),
            0);
    var two =
        new DeviceApi.Resource(
            "d2",
            "PARK-A",
            "AREA-2",
            "a2",
            "IPC",
            "two",
            "IN_SERVICE",
            List.of("ROOT", "AREA-2"),
            0);
    service.requireRoleForDevices("sup", "OPS_SUPERVISOR", List.of(one));
    assertThatThrownBy(
            () -> service.requireRoleForDevices("sup", "OPS_SUPERVISOR", List.of(one, two)))
        .isInstanceOf(ApiProblem.class);
    assertThatThrownBy(() -> service.requireRoleForDevices("sup", "ACCEPTANCE_STAFF", List.of(one)))
        .isInstanceOf(ApiProblem.class);
    verifyNoInteractions(assets);
  }
}
