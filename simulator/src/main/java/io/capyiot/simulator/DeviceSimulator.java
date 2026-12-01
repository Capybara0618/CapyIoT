package io.capyiot.simulator;

import java.util.*;

public class DeviceSimulator {
    public static void main(String[] args) throws Exception {
        var options = options(args);
        if (!options.getOrDefault("protocol", "v1").equals("v1"))
            throw new IllegalArgumentException("Only the v1 device protocol is supported");
        VideoDeviceSimulator.run(options);
    }

    static Map<String, String> options(String[] args) {
        if (args.length % 2 != 0) throw new IllegalArgumentException("Arguments use --name value pairs");
        var allowed = Set.of("api-url", "mqtt-url", "devices", "start-seq", "interval-ms", "rounds",
                "duplicate-first", "scenario", "prefix", "protocol", "ca-file", "fault-seconds", "fault-switch");
        var options = new HashMap<String, String>();
        for (int i = 0; i < args.length; i += 2) {
            if (!args[i].startsWith("--") || !allowed.contains(args[i].substring(2))) throw new IllegalArgumentException("Unknown simulator argument");
            options.put(args[i].substring(2), args[i + 1]);
        }
        return options;
    }

}
