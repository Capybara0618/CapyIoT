package io.capyiot.device.video;

import com.fasterxml.jackson.databind.ObjectMapper;
import io.capyiot.contract.*;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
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
            concurrency = "${capyiot.device-runtime.consumer-concurrency:4}", batch = "true")
    void poll(List<ConsumerRecord<String,String>> records) throws Exception {
        // A poll is an upper bound, never wait to fill it. Keep camera reports,
        // transitions and heartbeats on their original single-event path.
        int start = 0;
        while (start < records.size()) {
            var first = records.get(start);
            int end = start + 1;
            if (VideoDeviceMessage.STATUS_TOPIC.equals(first.topic())) {
                while (end < records.size() && end - start < 12
                        && first.partition() == records.get(end).partition()
                        && first.topic().equals(records.get(end).topic())) end++;
            }
            var group = records.subList(start, end);
            if (group.size() == 1 || !commitStatuses(group)) {
                for (var record : group) consume(record);
            }
            start = end;
        }
    }

    private boolean commitStatuses(List<ConsumerRecord<String,String>> records) {
        var items = new ArrayList<DeviceStateService.Observation>(records.size());
        List<String> results;
        try {
            for (var r : records) {
                var event = decode(r);
                items.add(new DeviceStateService.Observation(event, r.partition(), r.offset()));
            }
            results = states.acceptObservations(items);
        } catch (ApiProblem | com.fasterxml.jackson.core.JsonProcessingException | IllegalArgumentException
                | org.springframework.dao.ConcurrencyFailureException isolated) {
            // A revoked session or lock conflict rolls back the entire group. Isolate
            // bad records in offset order. Other store errors still fail the poll.
            return false;
        }
        for (int i = 0; i < items.size(); i++)
            meters.counter("capyiot.device.events", "eventType", items.get(i).event().eventType(),
                    "result", results.get(i)).increment();
        return true;
    }

    private VideoDeviceEvent decode(ConsumerRecord<String,String> record)
            throws com.fasterxml.jackson.core.JsonProcessingException {
        var event = record.value() == null ? null : json.readValue(record.value(), VideoDeviceEvent.class);
        if (event == null || record.key() == null || !record.key().equals(event.deviceId()))
            throw ApiProblem.invalid("缺少设备事件或 Kafka key 不一致");
        return event;
    }

    void consume(ConsumerRecord<String,String> record) throws Exception {
        try {
            var event = decode(record);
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
