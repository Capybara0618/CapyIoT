package io.capyiot.collector;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** RTSP over TCP, one video track, bounded RTP observation. No decode, recording or PTZ. */
final class RtspProbe {
  private final CameraConfig config;
  private final String password;
  private Socket socket;
  private InputStream input;
  private OutputStream output;
  private long deadline;
  private int sequence;
  private String challenge, session;
  private final DigestAuth.Exchange digest = new DigestAuth.Exchange();
  private String phase = "CONNECT";
  private int status;

  String phase() { return phase; }
  int status() { return status; }

  private record Response(int status, Map<String, String> headers, byte[] body) {}

  RtspProbe(CameraConfig config, String password) {
    this.config = config;
    this.password = password;
  }

  String receiveVideo() throws IOException {
    deadline = System.nanoTime() + 8_000_000_000L;
    try (var connection = new Socket()) {
      socket = connection;
      socket.connect(new InetSocketAddress(config.host(), config.rtspPort()), 2000);
      input = socket.getInputStream();
      output = socket.getOutputStream();
      var describe = request("DESCRIBE", config.rtspUri(), "Accept: application/sdp\r\n");
      if (describe.status == 401 || describe.status == 403) return "AUTH_FAILED";
      if (describe.status != 200) return "ERROR";
      String sdp = new String(describe.body, StandardCharsets.UTF_8);
      String control = null;
      boolean video = false;
      Set<Integer> payloads = new HashSet<>();
      for (String line : sdp.split("\\r?\\n")) {
        if (line.startsWith("m=")) {
          if (video) break;
          video = line.startsWith("m=video ");
          if (video) {
            String[] parts = line.split(" +");
            for (int i = 3; i < parts.length; i++)
              try {
                payloads.add(Integer.parseInt(parts[i]));
              } catch (NumberFormatException invalid) {
                throw new IOException("INVALID_SDP");
              }
          }
        }
        if (video && line.startsWith("a=control:")) control = line.substring(10).trim();
      }
      if (control == null || control.equals("*") || payloads.isEmpty()) return "ERROR";
      String base = describe.headers.getOrDefault("content-base", config.rtspUri() + "/");
      String target =
          control.startsWith("rtsp://")
              ? control
              : URI.create(base.endsWith("/") ? base : base + "/").resolve(control).toString();
      var uri = URI.create(target);
      if (!"rtsp".equals(uri.getScheme())
          || !config.host().equals(uri.getHost())
          || (uri.getPort() == -1 ? 554 : uri.getPort()) != config.rtspPort()
          || uri.getUserInfo() != null
          || uri.getFragment() != null) throw new IOException("CROSS_DEVICE_CONTROL_REJECTED");
      var setup = request("SETUP", target, "Transport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n");
      if (setup.status == 401 || setup.status == 403) return "AUTH_FAILED";
      String transport =
          setup.headers.getOrDefault("transport", "").replace(" ", "").toLowerCase(Locale.ROOT);
      if (setup.status != 200
          || !transport.startsWith("rtp/avp/tcp;")
          || !Arrays.asList(transport.split(";")).contains("interleaved=0-1")) return "ERROR";
      session = setup.headers.getOrDefault("session", "").split(";", 2)[0];
      if (!session.matches("[A-Za-z0-9._-]{1,128}")) return "ERROR";
      try {
        return readStream(payloads);
      } finally {
        // Release the server session even on malformed media or PLAY denial.
        // RTP can still be interleaved here. Do not parse a binary frame as an RTSP response.
        try {
          send("TEARDOWN", config.rtspUri(), "");
        } catch (IOException | IllegalArgumentException ignored) {
          // The TCP close is the fallback; cleanup cannot change the observed result.
        }
      }
    } catch (IllegalArgumentException invalid) {
      throw new IOException("INVALID_RTSP_RESPONSE");
    }
  }

  private String readStream(Set<Integer> payloads) throws IOException {
    var play = request("PLAY", config.rtspUri(), "Range: npt=0.000-\r\n");
    if (play.status == 401 || play.status == 403) return "AUTH_FAILED";
    if (play.status != 200) return "ERROR";
    phase = "RTP";
    var progress = new VideoProgress();
    while (System.nanoTime() < deadline) {
      try {
        if (read(1)[0] != '$') throw new IOException("INVALID_INTERLEAVED_DATA");
      } catch (EOFException ended) {
        return "UNAVAILABLE";
      }
      byte[] header = read(3);
      int channel = header[0] & 255, size = ((header[1] & 255) << 8) | (header[2] & 255);
      if (size == 0 || size > 32768) throw new IOException("INVALID_RTP_SIZE");
      byte[] packet = read(size);
      if (channel == 0 && validVideoPacket(packet, payloads) && progress.advanced(packet))
        return "AVAILABLE";
      if (channel > 1) throw new IOException("UNEXPECTED_INTERLEAVED_CHANNEL");
    }
    return "UNAVAILABLE";
  }

  /**
   * Two distinct packets in forward order for one video source. An RTP frame can span multiple
   * packets with the same timestamp, so this is not a decode or frame-rate test.
   */
  static final class VideoProgress {
    private int previous = -1;
    private int ssrc;

    boolean advanced(byte[] packet) {
      int source = java.nio.ByteBuffer.wrap(packet).getInt(8);
      int current = ((packet[2] & 255) << 8) | (packet[3] & 255);
      if (previous == -1 || source != ssrc) {
        ssrc = source;
        previous = current;
        return false;
      }
      int delta = (current - previous) & 0xffff;
      return delta > 0 && delta < 0x8000;
    }
  }

  static boolean validVideoPacket(byte[] packet, Set<Integer> payloads) {
    if (packet.length < 13 || (packet[0] & 0xc0) != 0x80 || !payloads.contains(packet[1] & 0x7f))
      return false;
    int header = 12 + 4 * (packet[0] & 15);
    if ((packet[0] & 0x10) != 0) {
      if (packet.length < header + 4) return false;
      header += 4 + 4 * (((packet[header + 2] & 255) << 8) | (packet[header + 3] & 255));
    }
    int padding = (packet[0] & 0x20) != 0 ? packet[packet.length - 1] & 255 : 0;
    return header < packet.length - padding && ((packet[0] & 0x20) == 0 || padding > 0);
  }

  private int send(String method, String uri, String extra) throws IOException {
    int cseq = ++sequence;
    String headers =
        method
            + " "
            + uri
            + " RTSP/1.0\r\nCSeq: "
            + cseq
            + "\r\nUser-Agent: CapyIoT-Collector/1\r\n"
            + extra;
    if (session != null) headers += "Session: " + session + "\r\n";
    if (challenge != null) {
      headers +=
          "Authorization: "
              + digest.authorization(challenge, method, uri, config.username(), password)
              + "\r\n";
    }
    output.write((headers + "\r\n").getBytes(StandardCharsets.UTF_8));
    output.flush();
    return cseq;
  }

  private Response request(String method, String uri, String extra) throws IOException {
    for (int attempt = 0; attempt < 2; attempt++) {
      phase = method;
      status = 0;
      int cseq;
      try {
        cseq = send(method, uri, extra);
      } catch (IllegalArgumentException unsupported) {
        phase = "CHALLENGE";
        return new Response(401, Map.of(), new byte[0]);
      }
      String status = line();
      String[] parts = status.split(" ", 3);
      if (parts.length < 2 || !parts[0].equals("RTSP/1.0"))
        throw new IOException("INVALID_RTSP_RESPONSE");
      var fields = new HashMap<String, String>();
      int total = status.length();
      while (true) {
        String item = line();
        total += item.length();
        if (total > 16384) throw new IOException("RTSP_HEADERS_TOO_LARGE");
        if (item.isEmpty()) break;
        int colon = item.indexOf(':');
        if (colon < 1) throw new IOException("INVALID_RTSP_HEADER");
        if (fields.put(
                item.substring(0, colon).toLowerCase(Locale.ROOT), item.substring(colon + 1).trim())
            != null) throw new IOException("DUPLICATE_RTSP_HEADER");
      }
      if (!Integer.toString(cseq).equals(fields.get("cseq")))
        throw new IOException("RTSP_SEQUENCE_MISMATCH");
      int length = Integer.parseInt(fields.getOrDefault("content-length", "0"));
      if (length < 0 || length > 65536) throw new IOException("RTSP_BODY_TOO_LARGE");
      var response = new Response(Integer.parseInt(parts[1]), fields, read(length));
      this.status = response.status;
      if (response.status != 401 || attempt == 1) return response;
      challenge = fields.get("www-authenticate");
      if (challenge == null) return response;
    }
    throw new IOException("RTSP_AUTH_FAILED");
  }

  private String line() throws IOException {
    var bytes = new ByteArrayOutputStream();
    while (bytes.size() < 8192) {
      byte b = read(1)[0];
      if (b == '\n') return bytes.toString(StandardCharsets.UTF_8).replaceFirst("\\r$", "");
      bytes.write(b);
    }
    throw new IOException("RTSP_LINE_TOO_LARGE");
  }

  private byte[] read(int length) throws IOException {
    byte[] value = new byte[length];
    int offset = 0;
    while (offset < length) {
      long left = deadline - System.nanoTime();
      if (left <= 0) throw new SocketTimeoutException("RTSP_PROBE_TIMEOUT");
      socket.setSoTimeout((int) Math.max(1, Math.min(2000, left / 1_000_000)));
      int count = input.read(value, offset, length - offset);
      if (count < 0) throw new EOFException("RTSP_CLOSED");
      offset += count;
    }
    return value;
  }
}
