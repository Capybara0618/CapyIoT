package io.capyiot.simulator;

import static org.junit.jupiter.api.Assertions.*;
import org.junit.jupiter.api.Test;

class SimulatorArgumentsTest {
    @org.junit.jupiter.api.Test
    void retiredProtocolFailsBeforeOpeningAnyConnection() {
        assertThrows(IllegalArgumentException.class,
            () -> DeviceSimulator.main(new String[]{"--protocol", "legacy"}));
    }
    @Test void targetedFaultArgumentsReachVideoSimulator() {
        var options = DeviceSimulator.options(new String[]{"--scenario", "switch-outage", "--fault-switch", "SCENE-GATE-SW", "--fault-seconds", "60"});
        assertEquals("SCENE-GATE-SW", options.get("fault-switch"));
        assertEquals("switch-outage", options.get("scenario"));
        assertEquals("60", options.get("fault-seconds"));
    }
    @Test void emptyArgumentsPreserveSteadyDefaults() {
        assertTrue(DeviceSimulator.options(new String[]{}).isEmpty());
    }
    @Test void unknownArgumentsFailBeforeConnecting() {
        assertThrows(IllegalArgumentException.class, () -> DeviceSimulator.options(new String[]{"--fault-switches", "x"}));
    }
    @Test void incompleteArgumentFailsBeforeConnecting() {
        assertThrows(IllegalArgumentException.class, () -> DeviceSimulator.options(new String[]{"--fault-switch"}));
    }
}
