package io.capyiot.collector;

import java.time.Instant;

/** A pair of consecutive observations must still be within the report freshness window. */
final class CameraEvidence {
  private static final long MAX_SAMPLE_GAP_SECONDS = 30;
  private final EvidenceGate access = new EvidenceGate();
  private final EvidenceGate stream = new EvidenceGate();
  private Instant previous;
  private String identity;

  CameraProbe.Result accept(CameraProbe.Result sample, Instant checkedAt) {
    if (previous != null && !checkedAt.isAfter(previous)) {
      // Duplicates cannot advance either counter, even if a clock adjustment occurs.
      reset();
      return new CameraProbe.Result("VERIFYING", "NOT_CHECKED", null, null, null);
    }
    if (previous != null && checkedAt.isAfter(previous.plusSeconds(MAX_SAMPLE_GAP_SECONDS)))
      reset();
    previous = checkedAt;
    if (!"AVAILABLE".equals(sample.access())) {
      stream.reset();
      return new CameraProbe.Result(
          access.accept(sample.access()), "NOT_CHECKED", null, null, null);
    }
    // CameraProbe only returns AVAILABLE after verifying the configured camera's identity.
    if (sample.serial() == null || sample.serial().isBlank()) {
      reset();
      return new CameraProbe.Result("ERROR", "NOT_CHECKED", null, null, null);
    }
    if (!sample.serial().equals(identity)) reset();
    identity = sample.serial();
    var observedAccess = access.accept(sample.access());
    // Both results came from this probe. Count the media evidence immediately, but expose
    // it only when the same camera's access has also been confirmed.
    var observedStream = stream.accept(sample.stream());
    return new CameraProbe.Result(
        observedAccess,
        "AVAILABLE".equals(observedAccess) ? observedStream : "NOT_CHECKED",
        sample.model(),
        sample.firmware(),
        sample.serial());
  }

  private void reset() {
    access.reset();
    stream.reset();
    identity = null;
  }
}
