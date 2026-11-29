package io.capyiot.device.video;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.*;
import java.util.*;
import java.util.concurrent.Semaphore;
import java.util.function.Supplier;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.stereotype.Component;
import io.micrometer.core.instrument.MeterRegistry;

/** Rebuildable snapshots only. Authorization and command facts never come from this cache. */
@Component
final class ScopedReadCache {
  private static final String PREFIX="capyiot:reads:v1:";
  private static final DefaultRedisScript<Long> RELEASE=new DefaultRedisScript<>("if redis.call('get',KEYS[1])==ARGV[1] then return redis.call('del',KEYS[1]) else return 0 end",Long.class);
  record Snapshot(Object data,Instant generatedAt,Instant validUntil,boolean stale) {}
  private final StringRedisTemplate redis;private final ObjectMapper json;private final boolean enabled;private final MeterRegistry meters;
  private final Semaphore origins=new Semaphore(4);private final Object[] locks=new Object[64];
  ScopedReadCache(StringRedisTemplate redis,ObjectMapper json,MeterRegistry meters,@Value("${capyiot.read-cache.enabled:false}") boolean enabled){this.redis=redis;this.json=json;this.enabled=enabled;this.meters=meters;Arrays.setAll(locks,i->new Object());}
  Snapshot read(AuthorizationContext actor,String park,String query,Duration fresh,Duration hard,Supplier<?> load){
    actor.require("device.read");
    if(park!=null&&actor.require("device.read").stream().noneMatch(g->park.equals(g.parkId())))throw ApiProblem.forbidden();
    if(!enabled)return origin(load,hard);
    String revision;String key;
    try{revision=Objects.toString(redis.opsForValue().get(PREFIX+"generation"),"0");key=PREFIX+digest(json.writeValueAsString(List.of(actor.userId(),actor.authorizationVersion(),actor.grants(),Objects.toString(park,"*"),query,revision)));}
    catch(Exception unavailable){meters.counter("capyiot.read.cache","result","unavailable").increment();return origin(load,hard);}
    synchronized(locks[(key.hashCode()&Integer.MAX_VALUE)%locks.length]){
      Snapshot previous=null;
      try{
        String value=redis.opsForValue().get(key);
        if(value!=null){var node=json.readTree(value);Instant generated=Instant.parse(node.path("generatedAt").asText());Instant until=generated.plus(hard);if(Instant.now().isBefore(until)){previous=new Snapshot(json.convertValue(node.get("data"),Object.class),generated,until,Instant.now().isAfter(generated.plus(fresh)));if(!previous.stale()){meters.counter("capyiot.read.cache","result","hit").increment();return previous;}}}
      }catch(Exception unavailable){return origin(load,hard);}
      String owner=UUID.randomUUID().toString();boolean acquired;
      try{acquired=Boolean.TRUE.equals(redis.opsForValue().setIfAbsent(key+":lock",owner,Duration.ofSeconds(15)));}
      catch(Exception unavailable){return origin(load,hard);}
      if(!acquired){
        if(previous!=null&&Instant.now().isBefore(previous.validUntil()))return previous;
        throw new ApiProblem(503,"READ_REFRESH_BUSY","数据正在更新，请稍后重试");
      }
      try{
        meters.counter("capyiot.read.cache","result","miss").increment();
        Snapshot current=origin(load,hard);
        try{if(revision.equals(Objects.toString(redis.opsForValue().get(PREFIX+"generation"),"0")))redis.opsForValue().set(key,json.writeValueAsString(Map.of("generatedAt",current.generatedAt(),"data",current.data())),hard);}
        catch(Exception unavailable){meters.counter("capyiot.read.cache","result","write_unavailable").increment();}
        return current;
      }catch(ApiProblem|io.capyiot.service.ServiceFailure unavailable){if(previous!=null&&Instant.now().isBefore(previous.validUntil()))return previous;throw unavailable;}
      finally{try{redis.execute(RELEASE,List.of(key+":lock"),owner);}catch(Exception ignored){/* lease expires */}}
    }
  }
  private Snapshot origin(Supplier<?> load,Duration hard){
    if(!origins.tryAcquire())throw new ApiProblem(503,"READ_ORIGIN_BUSY","读取繁忙，请稍后重试");
    try{Object data=load.get();Instant now=Instant.now();return new Snapshot(data,now,now.plus(hard),false);}finally{origins.release();}
  }
  void invalidate(){if(enabled)try{redis.opsForValue().set(PREFIX+"generation",UUID.randomUUID().toString());}catch(Exception ignored){/* snapshots retain their hard maximum age */}}
  private static String digest(String text){try{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));}catch(Exception impossible){throw new IllegalStateException(impossible);}}
}
