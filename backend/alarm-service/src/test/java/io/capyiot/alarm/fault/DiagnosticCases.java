package io.capyiot.alarm.fault;

import java.util.List;

/**
 * Frozen operator scenarios. The focus is a symptom reported by the caller, never
 * the answer. Gold is the first target worth checking, not a physical root cause.
 * '-' means defer device attribution. A recovered focus requires no new dispatch.
 * Partitions contain only active symptoms. A manual case joins all active records.
 */
final class DiagnosticCases {
  record Case(String site, String wiring, String arrivals, String focus,
              String groups, String priority, String kind) {}

  static List<Case> all() {
    return List.of(
        new Case("north-entry", "sabc", "s:4 c:19 b:18", "c", "sbc", "s", "UPSTREAM"),
        new Case("lab", "tacd", "a:7 d:16 et:3", "a", "tad", "t", "UPSTREAM"),
        new Case("annex", "ubce", "e:38 hu:48 b:42 c:41", "b", "ubce", "u", "UPSTREAM"),
        new Case("yard", "sacd", "d:30 c:45 a:18;s:2:90", "d", "sacd", "s", "UPSTREAM"),
        new Case("archive", "sbd taf", "a:11 f:18 b:4 s:1 d:9", "d", "sbd a f", "s", "UPSTREAM"),
        new Case("east-gates", "tcef", "t:13 c:17 e:19;f:28:49", "f", "tcef", "t", "UPSTREAM"),
        new Case("square", "ube", "u:42 b:28 e:16 e:16", "b", "ube", "u", "UPSTREAM"),
        new Case("teaching", "sbe tac", "s:2 a:5 b:12 t:7 e:22 c:18", "a", "sbe tac", "t", "UPSTREAM"),
        new Case("west-gates", "sad uef", "s:34 a:42 d:32 eu:50 e:46 f:57", "d", "sad uef", "s", "UPSTREAM"),
        new Case("faculty", "tac@-8:60 uc@60:90", "t:1 a:2 c:22 b:79", "a", "tac b", "t", "UPSTREAM"),

        new Case("offices", "tsu sb ud", "et:9 s:8 u:12 b:17 d:20", "d", "tsubd", "t", "UPSTREAM"),
        new Case("carport", "usa scf", "a:12 s:9 f:22 c:23 eu:1", "f", "usacf", "u", "UPSTREAM"),
        new Case("bridge", "stu ta uef", "es:7 t:8 u:9 a:17 f:15;e:16:55", "e", "stuaef", "s", "UPSTREAM"),
        new Case("terminal", "utb tde sf", "f:33 s:34 t:8 b:14 eu:5 e:19 d:22", "e", "utbde s f", "u", "UPSTREAM"),
        new Case("stairs", "tsc sab", "a:18 s:12 c:27;b:13 et:4:44", "a", "tscab", "t", "UPSTREAM"),
        new Case("river", "ust sbd tce", "u:1 t:4 s:7 b:11 c:13 d:15 e:17", "d", "u sbd tce", "s", "UPSTREAM"),
        new Case("stalls", "stu tde ucf", "es:3 et:7 u:10 d:11 e:14 c:18 f:19", "e", "s tde ucf", "t", "UPSTREAM"),
        new Case("depot", "tsu sae ubd", "et:500 s:2 a:4 e:8 u:6 b:9 d:15", "b", "t sae ubd", "u", "UPSTREAM"),
        new Case("kitchen", "sb tcd", "s:4 b:8 d:9 t:1 c:7", "b", "s b tcd", "b", "DEVICE"),
        new Case("clinic", "sub ud", "es:1 b:7 u:3 d:16:390", "b", "s b u d", "b", "DEVICE"),

        new Case("store", "ta", "a:27", "a", "a", "a", "DEVICE"),
        new Case("utility", "-", "c:9", "c", "c", "c", "DEVICE"),
        new Case("canteen", "sbde", "d:4 e:8 b:15", "d", "d e b", "d", "DEVICE"),
        new Case("atrium", "uef", "eu:18", "u", "u", "u", "DEVICE"),
        new Case("hall", "tbc", "ht:7 va:9", "t", "t a", "t", "DEVICE"),
        new Case("gym", "saf@-5:20 ubf@20:80", "s:14 a:16 f:31", "f", "s a f", "f", "DEVICE"),
        new Case("reading-room", "tab uc", "c:119 t:38 a:43 b:41", "c", "tab c", "c", "DEVICE"),
        new Case("dock", "sbc", "s:2 c:17 b:289", "b", "s c b", "b", "DEVICE"),
        new Case("clinic-wing", "sbd tcf", "s:20 b:21 c:22 f:25 d:28", "f", "sbd c f", "f", "DEVICE"),
        new Case("junction", "tc sc td", "t:6 c:8 d:16", "c", "t c d", "c", "DEVICE"),

        new Case("lift", "tc", "vc:7", "c", "c", "c", "STREAM"),
        new Case("back-gate", "sa", "va:7 va:12 va:19", "a", "a", "a", "STREAM"),
        new Case("indoor", "ub", "yb:1 yb:5 yb:10", "b", "b", "b", "STREAM"),
        new Case("loading", "sd", "yd:6 yd:9 yd:11 yd:20", "d", "d", "d", "STREAM"),
        new Case("escalator", "tef", "ve:15 vf:19", "f", "e f", "f", "STREAM"),
        new Case("parking", "sace", "s:4 a:5 c:10 ve:12", "e", "sac e", "e", "STREAM"),
        new Case("back-court", "tac", "va:11 c:13 t:8", "a", "a c t", "a", "STREAM"),
        new Case("exhibit", "uad", "va:19 qa:39", "a", "a", "a", "STREAM"),
        new Case("entrance", "sac", "s:2 a:6 c:8 rn:10", "n", "sac n", "n", "RECORDING"),
        new Case("vault", "-", "rm:6 rn:7", "m", "m n", "m", "RECORDING"),

        new Case("canteen-video", "sd", "vd:1", "d", "d", "d", "STREAM"),
        new Case("rack", "tm", "rm:4 rm:10", "m", "m", "m", "RECORDING"),
        new Case("dvr", "un", "rn:10 d:7", "n", "n d", "n", "RECORDING"),
        new Case("footbridge", "ta", "a:3 +a:8", "a", "-", "-", "RECOVERED"),
        new Case("shelter", "ubd", "b:2 +b:8 d:15", "b", "d", "-", "RECOVERED"),
        new Case("workshop", "sc", "c:12 +c:30;%c:48", "c", "c", "c", "DEVICE"),
        new Case("labs-north", "sab", "a:4:399", "a", "a", "-", "INSUFFICIENT"),
        new Case("labs-west", "tc", "vc:9:520", "c", "c", "-", "INSUFFICIENT"),
        new Case("water", "uad", "d:23:330 eu:3 a:8", "d", "u a d", "-", "INSUFFICIENT"),
        new Case("treasury", "sm", "rm:1:900", "m", "m", "-", "INSUFFICIENT"),

        new Case("dispatch", "tab", "et:11:400 a:8 b:10", "t", "t a b", "-", "INSUFFICIENT"),
        new Case("lab-clock", "sc", "c:600:1", "c", "c", "-", "INSUFFICIENT"),
        new Case("photo", "ub", "vb:15:420", "b", "b", "-", "INSUFFICIENT"),
        new Case("tower", "ts", "hs:3:899", "s", "s", "-", "INSUFFICIENT"),
        new Case("manual-parallel", "sc td", "c:4 d:9 manual", "d", "cd", "-", "INSUFFICIENT"),
        new Case("manual-video", "tef", "ve:5 vf:7 manual", "e", "ef", "-", "INSUFFICIENT"),
        new Case("manual-mixed", "uab", "va:6 b:5 manual", "a", "ab", "-", "INSUFFICIENT"),
        new Case("manual-storage", "sn", "rn:4 s:7 manual", "n", "ns", "-", "INSUFFICIENT"),
        new Case("manual-trunk", "sac", "a:3 c:9 manual", "a", "ac", "-", "INSUFFICIENT"),
        new Case("manual-old", "ub td", "d:4 b:499 manual", "b", "bd", "-", "INSUFFICIENT"));
  }
}
