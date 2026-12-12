package io.capyiot.collector;

/** Consecutive evidence in one dimension. A contrary result starts a new run. */
final class EvidenceGate {
  private String candidate;
  private int count;

  String accept(String value) {
    int threshold =
        switch (value) {
          case "AVAILABLE" -> 2;
          case "UNAVAILABLE", "UNREACHABLE" -> 3;
          default -> 0;
        };
    if (threshold == 0) {
      reset();
      return value;
    }
    count = value.equals(candidate) ? Math.min(threshold, count + 1) : 1;
    candidate = value;
    return count == threshold ? value : "VERIFYING";
  }

  void reset() {
    count = 0;
    candidate = null;
  }
}
