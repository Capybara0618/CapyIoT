package io.capyiot.device.video;

import static org.junit.jupiter.api.Assertions.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.*;
import org.springframework.data.redis.connection.lettuce.LettuceConnectionFactory;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.junit.jupiter.*;

@Testcontainers
class ScopedReadCacheTest {
  @Container static final GenericContainer<?> REDIS=new GenericContainer<>("redis:7.4.8-alpine").withExposedPorts(6379);
  LettuceConnectionFactory connection;ScopedReadCache cache;
  @BeforeEach void setup(){connection=new LettuceConnectionFactory(REDIS.getHost(),REDIS.getMappedPort(6379));connection.afterPropertiesSet();connection.start();var redis=new StringRedisTemplate(connection);try(var c=redis.getConnectionFactory().getConnection()){c.serverCommands().flushDb();}cache=new ScopedReadCache(redis,new ObjectMapper().registerModule(new JavaTimeModule()).disable(com.fasterxml.jackson.databind.SerializationFeature.WRITE_DATES_AS_TIMESTAMPS),new SimpleMeterRegistry(),true);}
  @AfterEach void close(){connection.destroy();}
  AuthorizationContext actor(String user,long version){return new AuthorizationContext(user,user,user,version,"session",List.of(new AuthorizationContext.Grant("grant","OPS_SUPERVISOR","PARK","CAMPUS-A",List.of(),null)));}
  @Test void cacheIsolatedByIdentityAndAuthorizationAndInvalidatedAfterWrite(){
    var calls=new AtomicInteger();var loader=(java.util.function.Supplier<Object>)()->Map.of("total",calls.incrementAndGet());
    cache.read(actor("a",1),"CAMPUS-A","summary",Duration.ofSeconds(5),Duration.ofSeconds(15),loader);
    cache.read(actor("a",1),"CAMPUS-A","summary",Duration.ofSeconds(5),Duration.ofSeconds(15),loader);
    assertEquals(1,calls.get());
    cache.read(actor("b",1),"CAMPUS-A","summary",Duration.ofSeconds(5),Duration.ofSeconds(15),loader);
    cache.read(actor("a",2),"CAMPUS-A","summary",Duration.ofSeconds(5),Duration.ofSeconds(15),loader);
    assertEquals(3,calls.get());cache.invalidate();
    cache.read(actor("a",1),"CAMPUS-A","summary",Duration.ofSeconds(5),Duration.ofSeconds(15),loader);assertEquals(4,calls.get());
    assertThrows(ApiProblem.class,()->cache.read(actor("a",1),"OTHER","summary",Duration.ofSeconds(5),Duration.ofSeconds(15),loader));
  }
  @Test void staleFallbackKeepsOriginalTimeAndNeverTurnsFailureIntoZero(){
    var first=cache.read(actor("a",1),"CAMPUS-A","areas",Duration.ZERO,Duration.ofSeconds(15),()->List.of(Map.of("name","东门")));
    var fallback=cache.read(actor("a",1),"CAMPUS-A","areas",Duration.ZERO,Duration.ofSeconds(15),()->{throw new ApiProblem(503,"DEPENDENCY_DOWN","unavailable");});
    assertTrue(fallback.stale());assertEquals(first.generatedAt(),fallback.generatedAt());assertEquals(first.validUntil(),fallback.validUntil());assertEquals(first.data(),fallback.data());
  }
  @Test void redisOutOfMemoryStillUsesBoundedDatabaseReads(){
    var redis=new StringRedisTemplate(connection);
    try(var c=connection.getConnection()){c.serverCommands().setConfig("maxmemory","1");}
    try {
      var result=cache.read(actor("oom",1),"CAMPUS-A","summary",Duration.ofSeconds(5),Duration.ofSeconds(15),()->Map.of("total",7));
      assertEquals(Map.of("total",7),result.data());assertFalse(result.stale());
    } finally {try(var c=connection.getConnection()){c.serverCommands().setConfig("maxmemory","0");}}
  }

}
