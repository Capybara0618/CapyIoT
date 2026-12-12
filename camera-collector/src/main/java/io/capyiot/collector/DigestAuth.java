package io.capyiot.collector;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.regex.Pattern;

/** Bounded HTTP/RTSP Digest authentication. Credentials never enter a URL or a log. */
final class DigestAuth {
  private DigestAuth() {}
  static String authorization(String challenge,String method,String uri,String user,String password) {
    return new Exchange().authorization(challenge,method,uri,user,password);
  }

  /** One client exchange, never shared across devices or probe attempts. */
  static final class Exchange {
    private String previousNonce;
    private String previousRealm;
    private String cnonce;
    private int requests;

    String authorization(String challenge,String method,String uri,String user,String password) {
      if(challenge==null||!challenge.regionMatches(true,0,"Digest ",0,7))throw new IllegalArgumentException("DIGEST_REQUIRED");
      var params=new HashMap<String,String>();
      var matcher=Pattern.compile("([A-Za-z0-9_-]+)\\s*=\\s*(?:\"([^\"]*)\"|([^,\\s]+))").matcher(challenge.substring(7));
      while(matcher.find())params.put(matcher.group(1).toLowerCase(Locale.ROOT),matcher.group(2)!=null?matcher.group(2):matcher.group(3));
      String realm=params.get("realm"),nonce=params.get("nonce"),algorithm=params.getOrDefault("algorithm","MD5");
      if(realm==null||nonce==null||!Set.of("MD5","SHA-256","MD5-sess","SHA-256-sess").contains(algorithm))throw new IllegalArgumentException("DIGEST_UNSUPPORTED");
      String base=algorithm.replace("-sess","");
      String qop=params.get("qop");
      if(!nonce.equals(previousNonce)||!realm.equals(previousRealm)) {
        previousNonce=nonce;
        previousRealm=realm;
        cnonce=UUID.randomUUID().toString().replace("-","");
        requests=0;
      }
      String nc=String.format(Locale.ROOT,"%08x",++requests);
      if(qop!=null&&!Arrays.stream(qop.split(",")).map(String::trim).anyMatch("auth"::equals))throw new IllegalArgumentException("DIGEST_QOP_UNSUPPORTED");
      String ha1=hash(base,user+":"+realm+":"+password);
      if(algorithm.endsWith("-sess"))ha1=hash(base,ha1+":"+nonce+":"+cnonce);
      String response=hash(base,ha1+":"+nonce+":"+(qop==null?"":nc+":"+cnonce+":auth:")+hash(base,method+":"+uri));
      String result="Digest username="+quote(user)+", realm="+quote(realm)+", nonce="+quote(nonce)+", uri="+quote(uri)+", response="+quote(response)+", algorithm="+algorithm;
      if(qop!=null)result+=", qop=auth, nc="+nc+", cnonce="+quote(cnonce);
      else if(algorithm.endsWith("-sess"))result+=", cnonce="+quote(cnonce);
      if(params.containsKey("opaque"))result+=", opaque="+quote(params.get("opaque"));
      return result;
    }
  }
  private static String quote(String value) {
    if(value.chars().anyMatch(Character::isISOControl))throw new IllegalArgumentException("INVALID_AUTH_FIELD");
    return "\""+value.replace("\\","\\\\").replace("\"","\\\"")+"\"";
  }
  private static String hash(String algorithm,String text) {
    try{return HexFormat.of().formatHex(MessageDigest.getInstance(algorithm).digest(text.getBytes(StandardCharsets.UTF_8)));}
    catch(java.security.NoSuchAlgorithmException e){throw new IllegalArgumentException("DIGEST_UNSUPPORTED");}
  }
}
