package io.capyiot.ingestion;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.capyiot.contract.internal.DeviceApi;
import io.capyiot.contract.internal.ServiceId;
import io.capyiot.service.ServiceFailure;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Instant;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import org.eclipse.paho.client.mqttv3.*;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.support.SendResult;

class VideoIngressTest {
    @Test void obsoleteAndMalformedMessagesNeverReachBusinessTopics() throws Exception {
        var json=new ObjectMapper().findAndRegisterModules();var devices=mock(DeviceAuthorityClient.class);
        @SuppressWarnings("unchecked") var kafka=(KafkaTemplate<String,String>)mock(KafkaTemplate.class);
        when(kafka.send(anyString(),anyString(),anyString())).thenReturn(CompletableFuture.completedFuture(null));
        try(var clients=mockConstruction(MqttAsyncClient.class)) {
            var ingress=new VideoIngress(kafka,json,new SimpleMeterRegistry(),"ssl://localhost:8883","capyiot-ingestion-test","unused-ca.pem",devices);
            try {
                for(String payload:new String[]{"{\"sessionToken\":\"private-token\"}","not-json","x".repeat(16385)}) {
                    var message=new MqttMessage(payload.getBytes(java.nio.charset.StandardCharsets.UTF_8));message.setQos(1);
                    ingress.publish("capyiot/CAMPUS-A/devices/ipc-1/events",message);
                }
                var bodies=ArgumentCaptor.forClass(String.class);
                verify(kafka,times(3)).send(eq("capyiot.device.rejected.v1"),anyString(),bodies.capture());
                bodies.getAllValues().forEach(body->assertThat(body).contains("payloadSha256").doesNotContain("private-token"));
                verifyNoInteractions(devices);
            } finally { ingress.stop(); }
        }
    }
    @Test void acknowledgmentWaitsForKafkaAndFailedDeliveryRemainsUnacknowledged()throws Exception{
        exercise(false);exercise(true);
    }
    private void exercise(boolean fail)throws Exception{
        var json=new ObjectMapper().findAndRegisterModules();
        var devices=mock(DeviceAuthorityClient.class);
        when(devices.session("ipc-1","boot-1")).thenReturn(new DeviceApi.SessionContext("ipc-1","CAMPUS-A","IPC","SIMULATOR","boot-1",1,1,Instant.now().plusSeconds(900),null));
        @SuppressWarnings("unchecked") var kafka=(KafkaTemplate<String,String>)mock(KafkaTemplate.class);
        var pending=new CompletableFuture<SendResult<String,String>>();when(kafka.send(anyString(),anyString(),anyString())).thenReturn(pending);
        try(var clients=mockConstruction(MqttAsyncClient.class,(client,context)->when(client.isConnected()).thenReturn(true))){
            var ingress=new VideoIngress(kafka,json,new SimpleMeterRegistry(),"ssl://localhost:8883","capyiot-ingestion-test","unused-ca.pem",devices);
            try{
                var client=clients.constructed().getFirst();var capture=ArgumentCaptor.forClass(MqttCallback.class);verify(client).setCallback(capture.capture());
                var wire=json.createObjectNode().put("eventId",UUID.randomUUID().toString()).put("schemaVersion",1).put("deviceId","ipc-1").put("sessionId","boot-1").put("eventType","HEARTBEAT").put("streamKey","HEARTBEAT").put("sequence",1).put("occurredAt",Instant.now().toString());wire.putObject("payload").put("bootId","boot-1");
                var message=new MqttMessage(json.writeValueAsBytes(wire));message.setQos(1);
                capture.getValue().messageArrived("capyiot/v1/devices/ipc-1/sessions/boot-1/events",message);
                verify(client,never()).messageArrivedComplete(anyInt(),anyInt());
                var body=ArgumentCaptor.forClass(String.class);verify(kafka,timeout(3000)).send(eq("capyiot.device.heartbeat.v1"),eq("ipc-1"),body.capture());
                var normalized=json.readTree(body.getValue());assertThat(normalized.path("source").asText()).isEqualTo("SIMULATOR");assertThat(normalized.path("sessionEpoch").asLong()).isEqualTo(1);
                assertThat(body.getValue()).doesNotContain("sessionToken","test-only-service-key");
                if(fail){pending.completeExceptionally(new IllegalStateException("Kafka unavailable"));verify(client,never()).messageArrivedComplete(anyInt(),anyInt());}
                else{pending.complete(null);verify(client,timeout(3000)).messageArrivedComplete(anyInt(),eq(1));}
            }finally{pending.cancel(false);ingress.stop();}
        }
    }
    @Test void unavailableDeviceAuthorityDoesNotRejectOrAcknowledgeTheMessage() throws Exception {
        var json=new ObjectMapper().findAndRegisterModules();var devices=mock(DeviceAuthorityClient.class);
        var meters=new SimpleMeterRegistry();
        when(devices.session("ipc-1","boot-1")).thenThrow(ServiceFailure.unavailable("DEVICE_AUTHORITY_UNAVAILABLE",ServiceId.DEVICE,true));
        @SuppressWarnings("unchecked") var kafka=(KafkaTemplate<String,String>)mock(KafkaTemplate.class);
        try(var clients=mockConstruction(MqttAsyncClient.class,(client,context)->when(client.isConnected()).thenReturn(true))){
            var ingress=new VideoIngress(kafka,json,meters,"ssl://localhost:8883","capyiot-ingestion-test","unused-ca.pem",devices);
            try {
                var client=clients.constructed().getFirst();var capture=ArgumentCaptor.forClass(MqttCallback.class);verify(client).setCallback(capture.capture());
                var message=new MqttMessage("{}".getBytes(java.nio.charset.StandardCharsets.UTF_8));message.setQos(1);
                capture.getValue().messageArrived("capyiot/v1/devices/ipc-1/sessions/boot-1/events",message);
                org.awaitility.Awaitility.await().atMost(java.time.Duration.ofSeconds(5))
                    .until(() -> meters.get("capyiot.mqtt.delivery.failures").counter().count() == 1);
                verify(devices).session("ipc-1","boot-1");
                verifyNoInteractions(kafka);verify(client,never()).messageArrivedComplete(anyInt(),anyInt());
            }finally{ingress.stop();}
        }
    }
    @Test void rejectedSessionIsRecordedWithoutCredentialMaterial() throws Exception {
        var json=new ObjectMapper().findAndRegisterModules();var devices=mock(DeviceAuthorityClient.class);
        when(devices.session("ipc-1","boot-1")).thenThrow(ServiceFailure.denied(401,"DEVICE_AUTHENTICATION_FAILED"));
        @SuppressWarnings("unchecked") var kafka=(KafkaTemplate<String,String>)mock(KafkaTemplate.class);
        when(kafka.send(anyString(),anyString(),anyString())).thenReturn(CompletableFuture.completedFuture(null));
        try(var clients=mockConstruction(MqttAsyncClient.class)){
            var ingress=new VideoIngress(kafka,json,new SimpleMeterRegistry(),"ssl://localhost:8883","capyiot-ingestion-test","unused-ca.pem",devices);
            try {
                var message=new MqttMessage("{\"secret\":\"must-not-escape\"}".getBytes(java.nio.charset.StandardCharsets.UTF_8));message.setQos(1);
                ingress.publish("capyiot/v1/devices/ipc-1/sessions/boot-1/events",message);
                var body=ArgumentCaptor.forClass(String.class);verify(kafka).send(eq("capyiot.device.rejected.v1"),anyString(),body.capture());
                assertThat(body.getValue()).contains("payloadSha256").doesNotContain("must-not-escape");
            }finally{ingress.stop();}
        }
    }

    @Test void queuedDeliveryRechecksAuthorityAfterRevocation() throws Exception {
        var meters = new SimpleMeterRegistry();
        var json = new ObjectMapper().findAndRegisterModules();
        var devices = mock(DeviceAuthorityClient.class);
        when(devices.session("ipc-1","boot-1"))
            .thenReturn(new DeviceApi.SessionContext("ipc-1","CAMPUS-A","IPC","SIMULATOR","boot-1",
                1,1,Instant.now().plusSeconds(900),null))
            .thenThrow(ServiceFailure.denied(401,"DEVICE_AUTHENTICATION_FAILED"));
        @SuppressWarnings("unchecked") var kafka=(KafkaTemplate<String,String>)mock(KafkaTemplate.class);
        var pending = new CompletableFuture<SendResult<String,String>>();
        when(kafka.send(eq("capyiot.device.heartbeat.v1"),anyString(),anyString())).thenReturn(pending);
        when(kafka.send(eq("capyiot.device.rejected.v1"),anyString(),anyString()))
            .thenReturn(CompletableFuture.completedFuture(null));
        try(var clients=mockConstruction(MqttAsyncClient.class,(client,c)->when(client.isConnected()).thenReturn(true))) {
            var ingress=new VideoIngress(kafka,json,meters,"ssl://localhost:8883","ingress","unused",devices);
            try {
                var client=clients.constructed().getFirst();
                var capture=ArgumentCaptor.forClass(MqttCallback.class);
                verify(client).setCallback(capture.capture());
                for (int i=1; i<=2; i++) {
                    var wire = json.createObjectNode().put("eventId",UUID.randomUUID().toString())
                        .put("schemaVersion",1).put("deviceId","ipc-1").put("sessionId","boot-1")
                        .put("eventType","HEARTBEAT").put("streamKey","HEARTBEAT")
                        .put("sequence",i).put("occurredAt",Instant.now().toString());
                    wire.putObject("payload").put("bootId","boot-1");
                    var message = new MqttMessage(json.writeValueAsBytes(wire));
                    message.setQos(1);
                    capture.getValue().messageArrived("capyiot/v1/devices/ipc-1/sessions/boot-1/events",message);
                }
                verify(kafka,timeout(5000)).send(eq("capyiot.device.heartbeat.v1"),anyString(),anyString());
                verify(devices,times(1)).session("ipc-1","boot-1");
                pending.complete(null);
                verify(client,timeout(5000).times(2)).messageArrivedComplete(anyInt(),eq(1));
                verify(devices,times(2)).session("ipc-1","boot-1");
                verify(kafka,times(1)).send(eq("capyiot.device.heartbeat.v1"),anyString(),anyString());
                verify(kafka,times(1)).send(eq("capyiot.device.rejected.v1"),anyString(),anyString());
                assertThat(meters.get("capyiot.mqtt.authority").timer().count()).isEqualTo(2);
                assertThat(meters.get("capyiot.mqtt.kafka").timer().count()).isEqualTo(2);
            } finally {
                pending.cancel(false);
                ingress.stop();
            }
        }
    }
}
