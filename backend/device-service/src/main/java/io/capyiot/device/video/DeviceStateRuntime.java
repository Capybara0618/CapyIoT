package io.capyiot.device.video;

import com.fasterxml.jackson.databind.ObjectMapper;
import io.capyiot.contract.*;
import java.time.Instant;
import java.util.Map;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
@ConditionalOnProperty(name="capyiot.device-runtime.enabled",havingValue="true")
class DeviceStateRuntime {
    private final DeviceStateService states;private final ObjectMapper json;private final KafkaTemplate<String,String> kafka;
    private final long heartbeatSeconds,freshnessSeconds;
    private final io.micrometer.core.instrument.MeterRegistry meters;
    DeviceStateRuntime(DeviceStateService states,ObjectMapper json,KafkaTemplate<String,String> kafka,
        @Value("${capyiot.device-runtime.heartbeat-timeout-seconds:45}") long heartbeat,@Value("${capyiot.device-runtime.freshness-timeout-seconds:120}") long freshness,io.micrometer.core.instrument.MeterRegistry meters){this.states=states;this.json=json;this.kafka=kafka;heartbeatSeconds=heartbeat;freshnessSeconds=freshness;this.meters=meters;}
    // Each partition stays on its consumer thread until the transaction finishes.
    // Cross-topic writes to the same device meet at DeviceStateService's row lock.
    @KafkaListener(topics = {VideoDeviceMessage.HEARTBEAT_TOPIC, VideoDeviceMessage.STATUS_TOPIC,
            VideoDeviceMessage.EVENT_TOPIC}, groupId = "core-device-state-v1",
            concurrency = "${capyiot.device-runtime.consumer-concurrency:4}")
    void consume(ConsumerRecord<String,String> record) throws Exception {
        try {
            var event = record.value() == null ? null : json.readValue(record.value(), VideoDeviceEvent.class);
            if (event == null || record.key() == null || !record.key().equals(event.deviceId()))
                throw ApiProblem.invalid("缺少设备事件或 Kafka key 不一致");
            String result=states.accept(event,record.partition(),record.offset());
            meters.counter("capyiot.device.events","eventType",event.eventType(),"result",result).increment();
        }catch(ApiProblem|com.fasterxml.jackson.core.JsonProcessingException|IllegalArgumentException invalid){
            var rejection = Map.of("source", "device-service", "reason", "INVALID_OR_REVOKED_EVENT",
                    "topic", record.topic(), "partition", record.partition(), "offset", record.offset());
            kafka.send("capyiot.device.rejected.v1", record.key(), json.writeValueAsString(rejection))
                    .get(15, java.util.concurrent.TimeUnit.SECONDS);
        }
    }
    @Scheduled(fixedDelayString="${capyiot.device-runtime.sweep-ms:5000}") void sweep(){states.expire(Instant.now(),heartbeatSeconds,freshnessSeconds);}
}
