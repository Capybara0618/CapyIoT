package io.capyiot.collector;

import static org.assertj.core.api.Assertions.*;

import java.time.Instant;
import org.junit.jupiter.api.Test;

final class ProbeCadenceTest {
  private static CameraProbe.Result result(String access, String stream) {
    return new CameraProbe.Result(access, stream, null, null,
        access.equals("AVAILABLE") ? "fixture" : null);
  }
  private static final CameraProbe.Result OK = result("AVAILABLE", "AVAILABLE");
  private static final CameraProbe.Result LOST = result("UNREACHABLE", "NOT_CHECKED");
  private static final CameraProbe.Result PENDING = result("VERIFYING", "NOT_CHECKED");
  private static final CameraProbe.Result AUTH = result("AVAILABLE", "AUTH_FAILED");

  @Test void quickChecksAreBoundedPerCameraAcrossFlappingAndRollingBoundaries() {
    var cadence = new ProbeCadence(10);
    for (int i = 0; i < 3; i++)
      assertThat(cadence.after(LOST, PENDING, 0, 4000L * i)).isEqualTo(4);
    assertThat(cadence.after(OK, PENDING, 0, 12_000)).isEqualTo(10);
    long first = cadence.after(LOST, PENDING, 0, 24_000);
    long second = cadence.after(LOST, PENDING, 0, 40_000);
    assertThat(first).isBetween(11L, 15L);
    assertThat(second).isBetween(11L, 15L).isNotEqualTo(first);
    assertThat(cadence.after(LOST, PENDING, 0, 59_999)).isGreaterThan(10);
    assertThat(cadence.after(LOST, PENDING, 0, 60_000)).isEqualTo(4);
    assertThat(cadence.after(LOST, LOST, 0, 64_000)).isEqualTo(10);
  }

  @Test void slowOrFailedDeliveryDoesNotCauseAnImmediateRetry() {
    var cadence = new ProbeCadence(5);
    assertThat(cadence.after(LOST, PENDING, 8000, 0)).isEqualTo(5);
    assertThat(cadence.incomplete(LOST)).isEqualTo(5);
    assertThat(cadence.after(OK, PENDING, 100, 13_000)).isEqualTo(5);
  }

  @Test void aBusyCameraDoesNotAccumulateAdditionalDeferral() {
    var cadence = new ProbeCadence(6);
    for (int i = 0; i < 3; i++)
      assertThat(cadence.after(LOST, PENDING, 2000, 5000L * i)).isLessThan(6);
    assertThat(cadence.after(LOST, PENDING, 2000, 15_000)).isEqualTo(6);
    assertThat(cadence.after(LOST, PENDING, 5100, 25_000)).isEqualTo(6);
  }

  @Test void aBrokerOutageCannotOverrideAuthenticationBackoff() {
    var cadence = new ProbeCadence(10);
    assertThat(cadence.incomplete(AUTH)).isEqualTo(10);
    assertThat(cadence.incomplete(AUTH)).isEqualTo(15);
    assertThat(cadence.incomplete(null)).isEqualTo(15);
    assertThat(cadence.incomplete(OK)).isEqualTo(10);
    assertThat(cadence.after(AUTH, AUTH, 100, 60_000)).isEqualTo(10);
  }

  @Test void rejectionBackoffIsBoundedAndDoesNotBecomeAFastCredentialRetry() {
    var cadence = new ProbeCadence(5);
    assertThat(cadence.after(AUTH, AUTH, 250, 0)).isEqualTo(5);
    assertThat(cadence.after(AUTH, AUTH, 250, 5250)).isEqualTo(10);
    assertThat(cadence.after(AUTH, AUTH, 250, 15_500)).isEqualTo(15);
    assertThat(cadence.after(AUTH, AUTH, 250, 30_750)).isEqualTo(15);
    assertThat(cadence.after(OK, PENDING, 250, 46_000)).isEqualTo(5);
    assertThat(cadence.after(AUTH, AUTH, 250, 51_250)).isEqualTo(5);
  }

  @Test void aStalledProbeCannotCompleteAnEarlierConfirmation() {
    var evidence = new CameraEvidence();
    evidence.accept(OK, Instant.EPOCH);
    evidence.reset();
    assertThat(evidence.accept(OK, Instant.EPOCH.plusSeconds(24)).access()).isEqualTo("VERIFYING");
  }
}
