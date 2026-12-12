package io.capyiot.alarm.fault;

import io.capyiot.alarm.fault.CorrelationReplay.Scenario;
import java.util.List;

/**
 * Frozen before the cascade change, independent of the 12 development / 48 regression cases.
 * Labels describe the scope to investigate together, never a confirmed physical cause.
 * One active anomaly per alias. A root with local switch trouble and multiple affected
 * branches is a shared lead. Reachability loss alone cannot distinguish upstream causes.
 * A separate switch alarm, missing relay symptom, path change, or previous decision
 * keeps the corresponding investigation independent. Do not derive labels from a rule.
 */
final class CorrelationHoldout {
  static List<Scenario> scenarios() {
    return List.of(
        new Scenario("trunk", "two-access-switches", "stu tab ucd",
            "es:2 t:3 u:4 a:5 b:6 c:7 d:8", "stuabcd"),
        new Scenario("trunk", "direct-and-nested", "sta tbc",
            "es:7 t:8 b:9 c:11 a:10", "stabc"),
        new Scenario("trunk", "one-camera-per-access-switch", "stu ta ub",
            "es t u a b", "stuab"),
        new Scenario("trunk", "unrelated-wing", "sta tbc ud",
            "es t a b c u d", "stabc u d"),
        new Scenario("late", "upstream-last", "stu tab uc",
            "a:5 u:4;t:2 b:6 c:7 es:1:55", "a u;stuabc"),
        new Scenario("late", "extra-leaves-after-merge", "stu tabe ucdf",
            "es t u a b c d;e:4:60 f:5:70;retry", "stuabcd;stuabcdef;stuabcdef"),
        new Scenario("late", "stale-local-error", "stu tab ucd",
            "es:0:301 t u a b c d", "s tab ucd"),
        new Scenario("late", "expired-leaf", "stu tab ucd",
            "es t u a b:4:305 c d", "stuacd b"),
        new Scenario("independent", "shared-loss-no-local-error", "stu tab ucd",
            "s t u a b c d", "s tab ucd"),
        new Scenario("independent", "no-relay-loss", "stu tab ucd",
            "es a b c d", "s a b c d"),
        new Scenario("independent", "access-switch-local-error", "stu tab ucd",
            "es et u a b c d", "s tab ucd"),
        new Scenario("independent", "only-one-failing-branch", "stu tab ucd",
            "es t a b", "s tab"),
        new Scenario("independent", "late-access-switch", "stu tab ucd",
            "es:0 t:2 a:4 b:5 u:150 c:152 d:153", "s tab ucd"),
        new Scenario("rewire", "relay-repatched-mid-outage", "st@-10:4 ut@4:99 sa tbc",
            "es t:1 a:2 b:4 c:8", "s a tbc"),
        new Scenario("rewire", "repatched-after-symptoms", "st@-10:20 ut@20:90 sa tbc",
            "es t:1 a:2 b:4 c:8 d:45", "stabc d"),
        new Scenario("rewire", "overlapping-trunks", "st ut sa tbc",
            "es t a b c", "s a tbc"),
        new Scenario("recovery", "loss-superseded-before-arrival", "stu tab ucd",
            "es +t:6 t:2 u:3 a:1 b:2 c:3 d:4", "s ucd a b"),
        new Scenario("recovery", "leaf-recovered-before-others", "sta tbc",
            "t:2 b:3 +b:4;es:1 a:4 c:6", "t;stac"),
        new Scenario("human", "confirmed-boundary", "sta tbcd",
            "es t a b c;confirm d:5", "stabc;stabc d"),
        new Scenario("human", "dispatched-before-append", "sta tbcd",
            "es t a b c;dispatch d:4", "stabc;stabc d"),
        new Scenario("human", "rejected-branch-and-independent-outage", "sab tcd",
            "s a b;reject t:3 c:4 d:6", "sab;s a b tcd"));
  }
}
