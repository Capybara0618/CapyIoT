package io.capyiot.gateway;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.annotation.Order;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.redis.core.ReactiveStringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import java.time.Duration;
import java.util.List;
import java.util.HexFormat;
import org.springframework.web.server.*;
import reactor.core.publisher.Mono;

/** Only the trusted TLS edge may forward a public device-session request. */
@Component
@Order(-40)
class DeviceSessionEntry implements WebFilter {
  private record Window(long minute, int count) {}

  private final byte[] proxyKey;
  private final ReactiveStringRedisTemplate redis;
  private final boolean distributed;
  private final java.time.Clock clock;
  private static final DefaultRedisScript<Long> LIMIT = new DefaultRedisScript<>(
      "local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],90) end; return n",Long.class);
  private final ConcurrentHashMap<String, Window> windows = new ConcurrentHashMap<>();

  DeviceSessionEntry(String key) { this(key,null,false); }

  @Autowired
  DeviceSessionEntry(@Value("${capyiot.auth.session-proxy-key}") String key,
      ObjectProvider<ReactiveStringRedisTemplate> provider,
      @Value("${capyiot.session-rate-limit.distributed:false}") boolean distributed) {
    this(key,provider,distributed,java.time.Clock.systemUTC());
  }

  DeviceSessionEntry(String key,ObjectProvider<ReactiveStringRedisTemplate> provider,boolean distributed,java.time.Clock clock) {
    this.clock=clock;
    this.redis=provider==null?null:provider.getIfAvailable();this.distributed=distributed;
    proxyKey = key.getBytes(StandardCharsets.UTF_8);
    if (proxyKey.length < 32)
      throw new IllegalArgumentException("Session proxy key must have at least 32 bytes");
  }

  public Mono<Void> filter(ServerWebExchange exchange, WebFilterChain chain) {
    if (!exchange.getRequest().getPath().value().equals("/api/v1/device-sessions"))
      return chain.filter(exchange);
    var headers = exchange.getRequest().getHeaders();
    String provided = headers.getFirst("X-Session-Proxy-Key");
    if (!"https".equals(headers.getFirst("X-Forwarded-Proto"))
        || provided == null
        || !MessageDigest.isEqual(proxyKey, provided.getBytes(StandardCharsets.UTF_8)))
      return ApiErrors.write(
          exchange, HttpStatus.UPGRADE_REQUIRED, "DEVICE_HTTPS_REQUIRED", "设备会话必须通过受信 HTTPS 入口获取");
    long minute = clock.instant().getEpochSecond() / 60;
    if (windows.size() > 10_000) windows.entrySet().removeIf(e -> e.getValue().minute() < minute);
    String address = headers.getFirst("X-Real-IP");
    if (address == null) address = "unknown";
    if(distributed) {
      if(redis==null)return ApiErrors.write(exchange,HttpStatus.SERVICE_UNAVAILABLE,"DEVICE_AUTH_LIMIT_UNAVAILABLE","会话配额暂不可核实，请稍后再试");
      final String key="capyiot:session-limit:v1:"+minute+":"+digest(address);
      return redis.execute(LIMIT,List.of(key)).next().timeout(Duration.ofMillis(500)).defaultIfEmpty(-1L)
          .onErrorReturn(-1L).flatMap(count->{
            if(count<0)return ApiErrors.write(exchange,HttpStatus.SERVICE_UNAVAILABLE,"DEVICE_AUTH_LIMIT_UNAVAILABLE","会话配额暂不可核实，请稍后再试");
            if(count>120)return ApiErrors.write(exchange,HttpStatus.TOO_MANY_REQUESTS,"DEVICE_AUTH_RATE_LIMITED","设备会话请求过于频繁，请稍后再试");
            return forward(exchange,chain);
          });
    }
    if (windows.size() > 10_000 && !windows.containsKey(address))
      return ApiErrors.write(
          exchange, HttpStatus.TOO_MANY_REQUESTS, "DEVICE_AUTH_RATE_LIMITED", "设备会话请求过于频繁，请稍后再试");
    var window =
        windows.compute(
            address,
            (ip, previous) ->
                new Window(
                    minute,
                    previous != null && previous.minute() == minute ? previous.count() + 1 : 1));
    if (window.count() > 120)
      return ApiErrors.write(
          exchange, HttpStatus.TOO_MANY_REQUESTS, "DEVICE_AUTH_RATE_LIMITED", "设备会话请求过于频繁，请稍后再试");
    return forward(exchange,chain);
  }

  private String digest(String address) {
    try{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(address.getBytes(StandardCharsets.UTF_8)));}
    catch(java.security.NoSuchAlgorithmException impossible){throw new IllegalStateException(impossible);}
  }

  private Mono<Void> forward(ServerWebExchange exchange,WebFilterChain chain) {
    return chain.filter(
        exchange
            .mutate()
            .request(
                exchange
                    .getRequest()
                    .mutate()
                    .headers(h -> h.remove("X-Session-Proxy-Key"))
                    .build())
            .build());
  }
}
