package io.capyiot.alarm.fault;

import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.function.LongSupplier;

/**
 * Positive cache strictly for the internal observation consumer. Device registration assigns
 * a unique ID, immutable park and device type. Never reuse asset status, area, permissions,
 * credentials, topology or runtime evidence here. Expiry is absolute, even for hot devices.
 */
final class ObservationIdentities {
  private record Identity(String park, String type, long loaded) {}

  private final LinkedHashMap<String, Identity> identities = new LinkedHashMap<>(32, .75f, true);
  private final DeviceQueryPort authority;
  private final LongSupplier clock;
  private final int capacity;
  private final long lifetime;

  ObservationIdentities(DeviceQueryPort authority, LongSupplier clock, int capacity, Duration ttl) {
    if (capacity < 1 || ttl.isNegative()) throw new IllegalArgumentException("Invalid identity limits");
    this.authority = authority;
    this.clock = clock;
    this.capacity = capacity;
    lifetime = ttl.toNanos();
  }

  String type(String device, String park) {
    long now = clock.getAsLong();
    synchronized (identities) {
      var value = identities.get(device);
      if (value != null && now - value.loaded < lifetime) {
        if (!value.park.equals(park)) throw ApiProblem.invalid("观察园区不一致");
        return value.type;
      }
    }
    // Never serialize other partitions behind an HTTP lookup. Misses must fail closed.
    var ref = authority.device(device);
    if (!device.equals(ref.deviceId()) || !park.equals(ref.parkId()) || ref.deviceType() == null)
      throw ApiProblem.invalid("观察设备身份不一致");
    if (lifetime > 0) {
      synchronized (identities) {
        identities.put(device, new Identity(park, ref.deviceType(), now));
        if (identities.size() > capacity) identities.pollFirstEntry();
      }
    }
    return ref.deviceType();
  }
}
