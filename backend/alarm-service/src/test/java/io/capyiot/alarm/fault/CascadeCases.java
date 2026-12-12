package io.capyiot.alarm.fault;

import io.capyiot.alarm.fault.DiagnosticCases.Case;
import java.util.List;

/**
 * Frozen separately from the development and earlier holdout cases. Each row describes
 * a synthetic incident exercise, final active partitions and a single operator's target.
 * A local error with a second affected branch supports investigation up to three hops
 * away. A disconnected path, second local fault or timing conflict breaks that inference.
 * Never merge an isolated recorder or video failure on the strength of timing alone.
 */
final class CascadeCases {
  static List<Case> all() {
    return List.of(
        new Case("east-riser", "sta tu ubc", "es:4 a:9 t:10 u:18 b:21 c:23",
            "c", "staubc", "s", "UPSTREAM"),
        new Case("south-riser", "utb ts sc", "c:33 s:22 b:8 t:19 eu:6",
            "c", "utbsc", "u", "UPSTREAM"),
        new Case("west-riser", "tua ubc us sd", "et:11 u:12 s:13 d:14 a:26 b:19 c:21",
            "d", "tuasdbc", "t", "UPSTREAM"),
        new Case("late-local-error", "tsd su uab", "s:9 d:18 u:11 a:12 b:14 et:7:213",
            "a", "tsduab", "t", "UPSTREAM"),
        new Case("inner-walkway", "sub ut tace", "es:5 b:7 u:4 t:6 c:10 e:15 a:11",
            "b", "subtace", "s", "UPSTREAM"),
        new Case("reverse-arrival", "ust sa tb", "b:18 a:17 t:13 s:12 eu:8",
            "b", "ustab", "u", "UPSTREAM"),
        new Case("camera-and-recorder", "sta tu ubc um", "es:9 t:12 a:15 u:14 b:16 c:18 rm:22",
            "m", "staubc m", "m", "RECORDING"),
        new Case("separate-stream", "tsb su uacd", "et:5 b:7 s:10 u:12 a:17 c:16 vd:19",
            "d", "tsbuac d", "d", "STREAM"),
        new Case("two-local-errors", "sta tu ubc", "es:2 t:4 a:9 eu:11 b:10 c:12",
            "c", "s t a ubc", "u", "UPSTREAM"),
        new Case("no-trunk-observation", "sta tu ubc", "es:9 t:13 a:12 b:14 c:15",
            "a", "s t a b c", "a", "DEVICE"),
        new Case("insufficient-branches", "st tu ubc", "es:6 t:9 u:10 b:11 c:12",
            "b", "s t ubc", "u", "UPSTREAM"),
        new Case("ambiguous-root", "stb tu uad", "s:2 t:3 b:6 u:5 a:9 d:8",
            "a", "s t b uad", "u", "UPSTREAM"),
        new Case("middle-repatch", "sta tu@-4:15 su@15:90 ubc", "es:2 t:5 a:7 u:9 b:18 c:21",
            "b", "s t a ubc", "u", "UPSTREAM"),
        new Case("later-repatch", "sta tu@-4:40 su@40:90 ubc", "es:2 t:5 a:7 u:9 b:18 c:21",
            "c", "staubc", "s", "UPSTREAM"),
        new Case("duplicate-uplink", "sta tu tu@3:26 ubc", "es:2 t:5 a:7 u:9 b:18 c:21",
            "c", "s t a ubc", "u", "UPSTREAM"),
        new Case("ring", "sta tu us ubc", "es:1 t:4 a:6 u:8 b:10 c:15",
            "c", "s t a ubc", "u", "UPSTREAM"),
        new Case("stale-relay", "sta tu ubc", "es:3 t:4:410 a:8 u:9 b:12 c:16",
            "c", "s t a ubc", "u", "UPSTREAM"),
        new Case("stale-trigger", "sta tu ubc", "es:2:500 t:4 a:7 u:11 b:15 c:18",
            "s", "s t a ubc", "-", "INSUFFICIENT"),
        new Case("window-chain", "sta tu ubc", "es:1 a:6 t:46 u:94 b:132 c:156",
            "c", "s t a ubc", "u", "UPSTREAM"),
        new Case("restored-trunk", "sta tu ubc", "es:1 t:6 +t:10 a:7 u:9 b:18 c:21",
            "t", "s a ubc", "-", "RECOVERED"),
        new Case("independent-desk", "sta tu ubc", "es:2 t:4 a:7 u:11 b:15 c:18 f:29",
            "f", "staubc f", "f", "DEVICE"),
        new Case("operator-bundle", "sta tu ubc", "es:2 t:4 a:8 u:12 b:15 c:21 manual",
            "a", "staubc", "-", "INSUFFICIENT"),
        new Case("trailing-branch", "sta tu ubc", "es:2 t:4 a:7 u:11 b:15;c:18:201",
            "c", "staubc", "s", "UPSTREAM"),
        new Case("clock-ahead", "sabc", "es:510:10 a:511 b:512 c:514",
            "s", "s a b c", "-", "INSUFFICIENT"));
  }
}
