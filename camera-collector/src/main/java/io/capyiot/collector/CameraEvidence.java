package io.capyiot.collector;

import java.time.Instant;

/** Per-camera decision boundary. Replay supplies the probe result and its original sampling time. */
final class CameraEvidence {
  private final EvidenceGate access = new EvidenceGate();
  private final EvidenceGate stream = new EvidenceGate();

  CameraProbe.Result accept(CameraProbe.Result sample, Instant checkedAt) {
    String observedAccess = access.accept(sample.access());
    String observedStream = observedAccess.equals("AVAILABLE") ? stream.accept(sample.stream()) : "NOT_CHECKED";
    if (!observedAccess.equals("AVAILABLE")) stream.accept("NOT_CHECKED");
    return new CameraProbe.Result(observedAccess, observedStream, sample.model(), sample.firmware(), sample.serial());
  }
}
