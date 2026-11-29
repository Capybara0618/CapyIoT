package io.capyiot.gateway;

import static org.junit.jupiter.api.Assertions.*;
import java.util.Map;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.support.StaticListableBeanFactory;
import org.springframework.data.redis.connection.lettuce.LettuceConnectionFactory;
import org.springframework.data.redis.core.ReactiveStringRedisTemplate;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;
import org.springframework.http.HttpStatus;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.junit.jupiter.*;
import reactor.core.publisher.Mono;

@Testcontainers
class DistributedDeviceSessionLimitTest {
  @Container static final GenericContainer<?> REDIS=new GenericContainer<>("redis:7.4.8-alpine").withExposedPorts(6379);
  static final String KEY="test-trusted-proxy-key-longer-than-32-characters";
  LettuceConnectionFactory connection;ReactiveStringRedisTemplate redis;
  @BeforeEach void setup(){connection=new LettuceConnectionFactory(REDIS.getHost(),REDIS.getMappedPort(6379));connection.afterPropertiesSet();connection.start();redis=new ReactiveStringRedisTemplate(connection);}
  @AfterEach void close(){connection.destroy();}
  DeviceSessionEntry gateway(){return new DeviceSessionEntry(KEY,new StaticListableBeanFactory(Map.of("redis",redis)).getBeanProvider(ReactiveStringRedisTemplate.class),true,java.time.Clock.fixed(java.time.Instant.parse("2026-11-29T12:00:00Z"),java.time.ZoneOffset.UTC));}
  MockServerWebExchange request(String address){return MockServerWebExchange.from(MockServerHttpRequest.post("/api/v1/device-sessions").header("X-Forwarded-Proto","https").header("X-Session-Proxy-Key",KEY).header("X-Real-IP",address));}
  @Test void twoGatewayInstancesShareOneBudget(){
    var a=gateway();var b=gateway();var accepted=new AtomicInteger();String ip="test-"+java.util.UUID.randomUUID();
    for(int i=0;i<120;i++){var exchange=request(ip);(i%2==0?a:b).filter(exchange,e->{accepted.incrementAndGet();return Mono.empty();}).block(Duration.ofSeconds(5));assertNull(exchange.getResponse().getStatusCode());}
    var excess=request(ip);b.filter(excess,e->{accepted.incrementAndGet();return Mono.empty();}).block(Duration.ofSeconds(5));
    assertEquals(HttpStatus.TOO_MANY_REQUESTS,excess.getResponse().getStatusCode());assertEquals(120,accepted.get());
  }
  @Test void concurrentRequestsRemainAtomicAndNextMinuteGetsANewWindow(){
    var a=gateway();var b=gateway();String ip="burst-"+java.util.UUID.randomUUID();var admitted=new AtomicInteger();var denied=new AtomicInteger();
    reactor.core.publisher.Flux.range(0,121).flatMap(i->{var e=request(ip);return (i%2==0?a:b).filter(e,x->{admitted.incrementAndGet();return Mono.empty();}).doOnSuccess(x->{if(HttpStatus.TOO_MANY_REQUESTS.equals(e.getResponse().getStatusCode()))denied.incrementAndGet();});},16).blockLast(Duration.ofSeconds(10));
    assertEquals(120,admitted.get());assertEquals(1,denied.get());
    var next=new DeviceSessionEntry(KEY,new StaticListableBeanFactory(Map.of("redis",redis)).getBeanProvider(ReactiveStringRedisTemplate.class),true,java.time.Clock.fixed(java.time.Instant.parse("2026-11-29T12:01:00Z"),java.time.ZoneOffset.UTC));
    var fresh=request(ip);next.filter(fresh,x->{admitted.incrementAndGet();return Mono.empty();}).block();assertNull(fresh.getResponse().getStatusCode());assertEquals(121,admitted.get());
  }
  @Test void unavailableSharedCounterNeverFallsBackToLocalPermit(){
    var unavailable=new DeviceSessionEntry(KEY,null,true);var exchange=request("isolated");var accepted=new AtomicInteger();
    unavailable.filter(exchange,e->{accepted.incrementAndGet();return Mono.empty();}).block();assertEquals(HttpStatus.SERVICE_UNAVAILABLE,exchange.getResponse().getStatusCode());assertEquals(0,accepted.get());
  }
}
