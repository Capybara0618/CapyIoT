package io.capyiot.device.video;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.fasterxml.jackson.databind.ObjectMapper;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.util.concurrent.CompletableFuture;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.NullSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.mockito.ArgumentCaptor;
import org.springframework.kafka.core.KafkaTemplate;

class DeviceStateRuntimeTest {
  @ParameterizedTest
  @NullSource
  @ValueSource(strings = {"null", "not-json"})
  void invalidValuesAreRejectedWithTheFullSourcePosition(String value) throws Exception {
    var states = mock(DeviceStateService.class);
    var json = new ObjectMapper();
    @SuppressWarnings("unchecked")
    KafkaTemplate<String, String> kafka = mock(KafkaTemplate.class);
    var runtime = new DeviceStateRuntime(states, json, kafka, 45, 120, new SimpleMeterRegistry());
    var record = new ConsumerRecord<>("capyiot.device.status.v1", 3, 41L, "ipc", value);
    when(kafka.send(anyString(), eq("ipc"), anyString()))
        .thenReturn(CompletableFuture.completedFuture(null));
    runtime.consume(record);
    var body = ArgumentCaptor.forClass(String.class);
    verify(kafka).send(eq("capyiot.device.rejected.v1"), eq("ipc"), body.capture());
    var rejected = json.readTree(body.getValue());
    assertEquals(record.topic(), rejected.path("topic").asText());
    assertEquals(record.partition(), rejected.path("partition").asInt());
    assertEquals(record.offset(), rejected.path("offset").asLong());
    verifyNoInteractions(states);
  }
}
