package io.capyiot.collector;

import static org.assertj.core.api.Assertions.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.*;
import java.util.concurrent.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class RtspProbeTest {
  @TempDir Path temp;
  @Test void authenticatesSetsUpVideoTrackAndRequiresActualInterleavedRtp()throws Exception {
    assertThat(replay(temp, 1, 2)).isEqualTo("AVAILABLE");
  }
  @Test void digestCountTracksTheChallengeRatherThanTheMethod() {
    var session = new DigestAuth.Exchange();
    String challenge = "Digest realm=\"camera\",nonce=\"first\",qop=\"auth\"";
    String first = session.authorization(challenge,"DESCRIBE","/url","user","secret");
    String next = session.authorization(challenge,"SETUP","/track","user","secret");
    assertThat(first).contains("nc=00000001");
    assertThat(next).contains("nc=00000002").endsWith(first.substring(first.indexOf("cnonce=")));
    assertThat(session.authorization(challenge.replace("first","new"),"PLAY","/url","user","secret"))
        .contains("nc=00000001").doesNotEndWith(first.substring(first.indexOf("cnonce=")));
  }
  @Test void tearsDownAnEstablishedSessionWithoutWaitingForMoreMedia() throws Exception {
    assertThat(replaySession(temp, true, 42, 43)).isEqualTo("AVAILABLE");
  }
  static String replay(Path temp, int... sequences)throws Exception {
    return replaySession(temp, false, sequences);
  }
  static String replaySession(Path temp, boolean checkRelease, int... sequences)throws Exception {
    var finished = new CountDownLatch(1);
    try(var server=new ServerSocket(0,1,InetAddress.getByName("127.0.0.1"));var workers=Executors.newSingleThreadExecutor()) {
      server.setSoTimeout(3000);
      var fixture=workers.submit(()->{
        try(var socket=server.accept()) {
          socket.setSoTimeout(3000);
          var input=new BufferedReader(new InputStreamReader(socket.getInputStream(),StandardCharsets.UTF_8));
          var output=socket.getOutputStream();boolean authenticated=false;
          for(int step=0;step<4;step++) {
            String first=input.readLine();if(first==null)throw new IOException("Missing RTSP request");
            var headers=new HashMap<String,String>();String line;
            while(!(line=input.readLine()).isEmpty()){int colon=line.indexOf(':');headers.put(line.substring(0,colon).toLowerCase(Locale.ROOT),line.substring(colon+1).trim());}
            String extra="",body="";int status=200;
            if(!authenticated){status=401;extra="WWW-Authenticate: Digest realm=\"camera\",nonce=\"fixture-nonce\"\r\n";authenticated=true;}
            else if(first.startsWith("DESCRIBE ")) {
              assertThat(headers.get("authorization")).startsWith("Digest ").doesNotContain("fixture-password");
              extra="Content-Type: application/sdp\r\nContent-Base: rtsp://127.0.0.1:"+server.getLocalPort()+"/Streaming/Channels/101/\r\n";
              body="v=0\r\nm=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\na=control:trackID=1\r\n";
            } else if(first.startsWith("SETUP ")) {
              assertThat(first).contains("trackID=1");extra="Session: fixture-session\r\nTransport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n";
            } else if(first.startsWith("PLAY "))assertThat(headers.get("session")).isEqualTo("fixture-session");
            output.write(("RTSP/1.0 "+status+" Response\r\nCSeq: "+headers.get("cseq")+"\r\n"+extra+"Content-Length: "+body.getBytes(StandardCharsets.UTF_8).length+"\r\n\r\n"+body).getBytes(StandardCharsets.UTF_8));
            if(first.startsWith("PLAY ")) {
              var data = new ByteArrayOutputStream();
              for (int sequence : sequences) {
                byte[] packet = new byte[17];
                packet[0] = '$';
                packet[3] = 13;
                packet[4] = (byte) 0x80;
                packet[5] = 96;
                packet[6] = (byte) (sequence >>> 8);
                packet[7] = (byte) sequence;
                packet[16] = 1;
                data.write(packet);
              }
              output.write(data.toByteArray());
            }
            output.flush();
          }
          if (checkRelease) {
            assertThat(input.readLine()).startsWith("TEARDOWN ");
            var seen = new ArrayList<String>();
            String header;
            while (!(header = input.readLine()).isEmpty()) seen.add(header);
            assertThat(seen).contains("Session: fixture-session", "CSeq: 5");
          }
          finished.await(4, TimeUnit.SECONDS);
        }return null;
      });
      var config=new CameraConfig("fixture","127.0.0.1",80,server.getLocalPort(),"http","admin",temp.resolve("camera").toString(),temp.resolve("platform").toString(),"SERIAL","/Streaming/Channels/101");
      String result;
      try {
        result = new RtspProbe(config,"fixture-password").receiveVideo();
      } catch (SocketTimeoutException timeout) {
        result = "UNAVAILABLE";
      } finally {
        finished.countDown();
      }
      fixture.get(3,TimeUnit.SECONDS);
      return result;
    }
  }
}
