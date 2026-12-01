package io.capyiot.collector;

import static org.assertj.core.api.Assertions.*;
import java.util.Set;
import org.junit.jupiter.api.Test;

class ProbeRulesTest {
  @Test void digestDoesNotExposePasswordAndSupportsOnlyExplicitAlgorithms() {
    String header=DigestAuth.authorization("Digest realm=\"camera\",nonce=\"abc\",qop=\"auth,auth-int\",algorithm=SHA-256","GET","/ISAPI/System/deviceInfo","admin","fixture-password");
    assertThat(header).contains("qop=auth","algorithm=SHA-256").doesNotContain("fixture-password");
    assertThatThrownBy(()->DigestAuth.authorization("Basic realm=\"camera\"","GET","/","admin","fixture-password")).isInstanceOf(IllegalArgumentException.class);
    assertThatThrownBy(()->DigestAuth.authorization("Digest realm=\"camera\",nonce=\"a\",algorithm=MD4","GET","/","admin","fixture-password")).isInstanceOf(IllegalArgumentException.class);
  }
  @Test void repeatedFailuresAndRecoveriesAreRequiredAndErrorsRemainUnknown() {
    var gate=new EvidenceGate();
    assertThat(gate.accept("AVAILABLE")).isEqualTo("VERIFYING");assertThat(gate.accept("AVAILABLE")).isEqualTo("AVAILABLE");
    assertThat(gate.accept("UNREACHABLE")).isEqualTo("VERIFYING");assertThat(gate.accept("UNREACHABLE")).isEqualTo("VERIFYING");assertThat(gate.accept("UNREACHABLE")).isEqualTo("UNREACHABLE");
    assertThat(gate.accept("AUTH_FAILED")).isEqualTo("AUTH_FAILED");assertThat(gate.accept("AVAILABLE")).isEqualTo("VERIFYING");
  }
  @Test void aSuccessfulRtspHandshakeAloneIsNotVideoEvidence() {
    assertThat(RtspProbe.validVideoPacket(new byte[12],Set.of(96))).isFalse();
    var packet=new byte[13];packet[0]=(byte)0x80;packet[1]=96;packet[12]=1;
    assertThat(RtspProbe.validVideoPacket(packet,Set.of(96))).isTrue();
    assertThat(RtspProbe.validVideoPacket(packet,Set.of(97))).isFalse();
    packet[0]=(byte)0x90;
    assertThat(RtspProbe.validVideoPacket(packet,Set.of(96))).isFalse();
  }
}
