package io.capyiot.collector;

import com.fasterxml.jackson.databind.*;
import java.nio.file.*;
import java.time.*;
import java.util.*;
import java.util.concurrent.*;

public final class CameraCollector {
  private static final ObjectMapper JSON=new ObjectMapper().enable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
      .enable(com.fasterxml.jackson.core.JsonParser.Feature.STRICT_DUPLICATE_DETECTION);
  public static void main(String[] args) {
    try { run(args); }
    catch(Exception failure){System.err.println("采集器未启动：请核对本地配置、凭据文件与证书。错误详情不会输出凭据。");System.exit(1);}
  }
  static void run(String[] args)throws Exception {
    if(args.length<1||args.length>2||args.length==2&&!args[1].equals("--once")&&!args[1].equals("--probe"))throw new IllegalArgumentException("CONFIG_PATH_REQUIRED");
    var root=JSON.readTree(Files.readString(Path.of(args[0])));
    if(!root.isObject()||root.size()!=6||!root.has("collectorId")||!root.has("apiUrl")||!root.has("mqttUrl")||!root.has("caFile")||!root.has("intervalSeconds")||!root.has("cameras"))throw new IllegalArgumentException("INVALID_CONFIG");
    String collector=root.path("collectorId").asText();
    int interval=root.path("intervalSeconds").asInt();
    if(!collector.matches("[A-Za-z0-9_-]{1,64}")||interval<5||interval>10||!root.path("cameras").isArray()||root.path("cameras").size()<1||root.path("cameras").size()>4)throw new IllegalArgumentException("INVALID_CONFIG");
    boolean probe=args.length==2&&args[1].equals("--probe"),once=args.length==2;
    var workers=Executors.newScheduledThreadPool(root.path("cameras").size());
    var failures=new java.util.concurrent.atomic.AtomicInteger();
    var publishers=new ArrayList<PlatformPublisher>();var ids=new HashSet<String>();
    try {
      for(var node:root.path("cameras")) {
        var config=JSON.treeToValue(node,CameraConfig.class);if(!ids.add(config.deviceId()))throw new IllegalArgumentException("DUPLICATE_DEVICE");
        var camera=new CameraProbe();String password=PlatformPublisher.secret(config.passwordFile());
        PlatformPublisher publisher=probe?null:new PlatformPublisher(config,collector,root.path("apiUrl").asText(),root.path("mqttUrl").asText(),root.path("caFile").asText());
        if(publisher!=null)publishers.add(publisher);
        var access=new EvidenceGate();var stream=new EvidenceGate();
        Runnable task=()->{
          try {
            var sample=camera.inspect(config,password);var checkedAt=Instant.now();
            if(probe) {
              System.out.println(JSON.createObjectNode().put("deviceId",config.deviceId()).put("deviceAccess",sample.access()).put("streamStatus",sample.stream())
                  .put("model",sample.model()).put("firmware",sample.firmware()).put("serialNumber",sample.serial()));return;
            }
            String observedAccess=access.accept(sample.access());
            String observedStream=observedAccess.equals("AVAILABLE")?stream.accept(sample.stream()):"NOT_CHECKED";
            if(!observedAccess.equals("AVAILABLE"))stream.accept("NOT_CHECKED");
            publisher.report(new CameraProbe.Result(observedAccess,observedStream,sample.model(),sample.firmware(),sample.serial()),checkedAt);
          } catch(Exception failure) { failures.incrementAndGet();System.err.println("采集或平台上报未完成；保留状态待核查，不输出网络响应或凭据。"); }
        };
        if(once)task.run();else workers.scheduleWithFixedDelay(task,0,interval,TimeUnit.SECONDS);
      }
      if(once&&failures.get()>0)throw new java.io.IOException("COLLECTION_INCOMPLETE");
      if(!once) {
        var done=new CountDownLatch(1);
        Runtime.getRuntime().addShutdownHook(new Thread(()->{workers.shutdownNow();done.countDown();}));
        done.await();
      }
    } finally {workers.shutdownNow();workers.awaitTermination(10,TimeUnit.SECONDS);publishers.forEach(PlatformPublisher::close);}
  }
}
