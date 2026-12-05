package io.capyiot.device.video;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.support.TransactionTemplate;

class LivePreviewTest {
  final AssetService assets=mock(AssetService.class);
  final JdbcTemplate jdbc=mock(JdbcTemplate.class);
  final AuthorizationContext actor=mock(AuthorizationContext.class);
  final LivePreviewController preview=new LivePreviewController(assets,new AssetStore(jdbc,mock(TransactionTemplate.class)),mock(DeviceIdentity.class),"real-camera");

  @Test void invisibleDevicesNeverReachMediaConfiguration() {
    when(assets.requireVisibleDevices(actor,"device.read",List.of("real-camera"))).thenThrow(ApiProblem.missing());
    assertThrows(ApiProblem.class,()->preview.authorize(actor,"real-camera"));
    verifyNoInteractions(jdbc);
  }
  @Test void simulationAndUnconfiguredPathsCannotBePlayed() {
    assertThrows(ApiProblem.class,()->preview.authorize(actor,"simulation"));
    verifyNoInteractions(jdbc);
  }
  @Test void permissionIsRecheckedAndDisabledOrRetiredDevicesStopPlayback() {
    var row=new HashMap<String,Object>(Map.of("device_type","IPC","managed_source","HIKVISION","asset_status","IN_SERVICE","enabled",true));
    when(jdbc.queryForList(anyString(),eq("real-camera"))).thenReturn(List.of(row));
    var result=preview.authorize(actor,"real-camera");
    assertEquals("/live/real-camera/index.m3u8",result.get("streamPath"));
    assertEquals(false,result.get("recording"));
    row.put("enabled",false);
    assertThrows(ApiProblem.class,()->preview.authorize(actor,"real-camera"));
    row.put("enabled",true);row.put("asset_status","RETIRED");
    assertThrows(ApiProblem.class,()->preview.authorize(actor,"real-camera"));
    verify(assets,times(3)).requireVisibleDevices(actor,"device.read",List.of("real-camera"));
  }
}
