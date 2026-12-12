package io.capyiot.alarm.fault;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import java.time.Duration;
import java.util.concurrent.atomic.AtomicLong;
import org.junit.jupiter.api.Test;

class ObservationIdentitiesTest {
  private final AtomicLong clock = new AtomicLong();
  private final DeviceQueryPort devices = mock(DeviceQueryPort.class);
  private final ObservationIdentities identities =
      new ObservationIdentities(devices, clock::get, 1, Duration.ofNanos(10));

  private DeviceQueryPort.DeviceRef ref(String id) {
    return new DeviceQueryPort.DeviceRef(id, "p", "a", id, "IPC", id, "IN_SERVICE");
  }

  @Test
  void hotHitsStillCheckParkAndNeverExtendLifetime() {
    when(devices.device("a")).thenReturn(ref("a")).thenThrow(new IllegalStateException());
    assertEquals("IPC", identities.type("a", "p"));
    clock.set(9);
    assertThrows(ApiProblem.class, () -> identities.type("a", "q"));
    assertEquals("IPC", identities.type("a", "p"));
    clock.set(10);
    assertThrows(IllegalStateException.class, () -> identities.type("a", "p"));
    verify(devices, times(2)).device("a");
  }

  @Test
  void mismatchesAreNeverCachedAndEvictionRequiresFreshProof() {
    when(devices.device("a")).thenReturn(ref("b"), ref("a"));
    when(devices.device("b")).thenReturn(ref("b"));
    assertThrows(ApiProblem.class, () -> identities.type("a", "p"));
    identities.type("a", "p");
    identities.type("b", "p");
    identities.type("a", "p");
    verify(devices, times(3)).device("a");
  }
}
