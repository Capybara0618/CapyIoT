package io.capyiot.device.video;

import com.fasterxml.jackson.databind.ObjectMapper;
import io.capyiot.contract.*;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.*;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Service;

@Service
@ConditionalOnProperty(name="capyiot.assets.enabled",havingValue="true")
public class DeviceStateService {
    private final AssetStore store;
    private final DeviceSessions sessions;
    private final ObjectMapper json;
    private final LocalEvents events;
    private final Instant monitoringSince = Instant.now();
    record Observation(VideoDeviceEvent event, int partition, long offset) {}

    List<String> acceptObservations(List<Observation> items) {
        if (items.isEmpty() || items.size() > 12) throw new IllegalArgumentException("Invalid group size");
        var group = new org.springframework.transaction.support.TransactionTemplate(store.tx.getTransactionManager());
        // Each device is locked just before its session/receipt lookup. Do not reuse
        // a snapshot taken for an earlier device which might predate a revocation.
        group.setIsolationLevel(org.springframework.transaction.TransactionDefinition.ISOLATION_READ_COMMITTED);
        return group.execute(tx -> {
            var results = new ArrayList<String>(items.size());
            for (var item : items) {
                if (!"STATUS_OBSERVATION".equals(item.event().eventType()))
                    throw new IllegalArgumentException("Only status observations may share a commit");
                results.add(accept(item.event(), item.partition(), item.offset()));
            }
            return results;
        });
    }
    public DeviceStateService(AssetStore store,DeviceSessions sessions,ObjectMapper json){this.store=store;this.sessions=sessions;this.json=json;events=new LocalEvents(store,json,"device");}
    public String accept(VideoDeviceEvent e,int partition,long offset) {
        // Validate keys before using them in the indexed lookup. Authentication, ordering and
        // the real-time freshness check remain inside the transaction after lock acquisition.
        String topic="capyiot/v1/devices/"+e.deviceId()+"/sessions/"+e.sessionId()+"/events";
        var wire=new VideoDeviceMessage(e.eventId(),e.schemaVersion(),e.deviceId(),e.sessionId(),e.eventType(),e.streamKey(),e.sequence(),e.occurredAt(),e.payload());
        VideoDeviceMessage.validate(json.valueToTree(wire),topic,e.deviceType(),e.receivedAt());
        String hash=hash(wire);
        return store.tx.execute(status->{
            var state=lockState(e.deviceId());
            var prior=sessions.observation(e);
            var context=prior.session();
            if(e.sessionEpoch()!=context.sessionEpoch()||e.credentialVersion()!=context.credentialVersion()||!e.parkId().equals(context.parkId())||!e.deviceType().equals(context.deviceType())||!e.source().equals(context.source()))throw ApiProblem.invalid("事件会话上下文已失效");
            boolean physical="HIKVISION".equals(context.source());
            if(physical!=e.eventType().equals(CameraReport.TYPE))throw ApiProblem.invalid("接入来源与上报协议不一致");
            if(physical) {
                if(!e.payload().path("collectorId").asText().equals(prior.collectorId()))throw ApiProblem.invalid("采集器未绑定或已停用");
                if(!CameraReport.fresh(e.occurredAt(),Instant.now()))throw ApiProblem.invalid("采集结果已过期或设备时钟无效");
                if("AVAILABLE".equals(e.payload().path("deviceAccess").asText())&&!e.payload().path("serialNumber").asText().equals(prior.expectedSerial()))throw ApiProblem.invalid("摄像机序列号与绑定不一致");
            }
            if(e.payload().has("monitoringPointId")&&!Objects.equals(context.monitoringPointId(),e.payload().path("monitoringPointId").asText()))throw ApiProblem.invalid("观察点位与当前 IPC 绑定不一致");
            if(prior.receiptHash()!=null){
                if(!hash.equals(prior.receiptHash()))throw new ApiProblem(409,"EVENT_ID_CONFLICT","同一事件 ID 内容不同");
                return "DUPLICATE";
            }
            // Registration normally creates the runtime row. Only older incomplete assets need this repair.
            if(state.get("device_id")==null) {
                store.db.update("INSERT INTO device_runtime_state(device_id) VALUES(?)",e.deviceId());
                state=lockState(e.deviceId());
            }
            boolean stale=prior.sequence()!=null && prior.sequence()>=e.sequence();
            if(physical && prior.checkedAt()!=null)
                stale|=!e.occurredAt().isAfter(prior.checkedAt());
            String result=stale?"IGNORED_STALE":"APPLIED";
            store.db.update("INSERT INTO device_event_receipt(source,event_id,envelope_hash,device_id,processing_status,received_at) VALUES(?,?,?,?,?,?)",e.source(),e.eventId(),hash,e.deviceId(),result,ts(e.receivedAt()));
            if(!e.eventType().equals("HEARTBEAT"))store.db.update("""
                INSERT INTO device_event(event_id,campus_id,device_id,event_type,session_epoch,seq,occurred_at,received_at,trace_id,source,processing_status,payload_json,envelope_hash,kafka_partition,kafka_offset,schema_version,stream_key,sequence_no)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,e.eventId(),e.parkId(),e.deviceId(),e.eventType(),e.sessionEpoch(),e.sequence(),ts(e.occurredAt()),ts(e.receivedAt()),e.traceId(),e.source(),result,serialize(e.payload()),hash,partition,offset,Integer.toString(e.schemaVersion()),e.streamKey(),e.sequence());
            if(stale)return result;
            store.db.update("INSERT INTO device_stream_cursor(device_id,session_epoch,stream_key,last_sequence,last_event_id,last_envelope_hash,received_at) VALUES(?,?,?,?,?,?,?) ON DUPLICATE KEY UPDATE last_sequence=VALUES(last_sequence),last_event_id=VALUES(last_event_id),last_envelope_hash=VALUES(last_envelope_hash),received_at=VALUES(received_at)",e.deviceId(),e.sessionEpoch(),e.streamKey(),e.sequence(),e.eventId(),hash,ts(e.receivedAt()));
            if(physical)return acceptCamera(e,state,prior);
            long version=((Number)state.get("version")).longValue();boolean changed=false;
            if(e.eventType().equals("HEARTBEAT")) {
                var previous=DbTime.instant(state.get("last_heartbeat_received_at"));
                if(previous==null||e.receivedAt().isAfter(previous)) {
                    String connectivity=state.get("connectivity_status").toString();
                    boolean canRestore=true;
                    if(connectivity.equals("OFFLINE")) {
                        var expired=store.db.queryForList("SELECT received_at FROM device_status_history WHERE device_id=? AND state_dimension='CONNECTIVITY' AND new_value='OFFLINE' ORDER BY history_id DESC LIMIT 1",e.deviceId());
                        // An accepted Kafka backlog heartbeat is not evidence of receipt after the timeout.
                        canRestore=expired.isEmpty()||e.receivedAt().isAfter(DbTime.instant(expired.getFirst().get("received_at")));
                    }
                    if(!connectivity.equals("ONLINE")&&canRestore){
                        version++;transition(e,"CONNECTIVITY",state.get("connectivity_status").toString(),"ONLINE",version);changed=true;
                        events.append("DeviceConnectionRestored",e.deviceId(),e.parkId(),null,Map.of("eventId",e.eventId(),"stateVersion",version,"receivedAt",e.receivedAt()));
                        connectivity="ONLINE";
                    }
                    store.db.update("UPDATE device_runtime_state SET connectivity_status=?,last_heartbeat_received_at=?,heartbeat_generation=heartbeat_generation+1,session_epoch=?,version=?,updated_at=GREATEST(updated_at,?) WHERE device_id=?",connectivity,ts(e.receivedAt()),e.sessionEpoch(),version,ts(e.receivedAt()),e.deviceId());
                }
            } else {
                var previous=DbTime.instant(state.get("last_business_data_received_at"));
                boolean fresh=previous==null||e.receivedAt().isAfter(previous);
                String freshness=state.get("data_freshness").toString();
                if(fresh && !freshness.equals("FRESH")) {
                    version++;transition(e,"DATA_FRESHNESS",freshness,"FRESH",version);
                    freshness="FRESH";changed=true;
                }
                // The stream cursor above orders mode samples. Another stream can have a
                // later receipt time (or share the same millisecond) without superseding mode.
                String mode=state.get("operating_mode").toString();
                if(e.eventType().equals("STATUS_OBSERVATION")
                    && e.payload().path("observationType").asText().equals("OPERATING_MODE")
                    && e.payload().path("quality").asText().equals("GOOD")) {
                    String value=e.payload().path("value").asText();
                    if(!mode.equals(value)){
                        version++;transition(e,"OPERATING_MODE",mode,value,version);
                        mode=value;changed=true;
                    }
                }
                if(fresh || changed) {
                    store.db.update("""
                        UPDATE device_runtime_state SET operating_mode=?,data_freshness=?,
                          last_business_data_received_at=?,session_epoch=?,version=?,
                          updated_at=GREATEST(updated_at,?) WHERE device_id=?
                        """,mode,freshness,ts(fresh?e.receivedAt():previous),e.sessionEpoch(),
                        version,ts(e.receivedAt()),e.deviceId());
                }
                events.append("DeviceObservationAccepted",e.deviceId(),e.parkId(),null,Map.of("eventId",e.eventId(),"eventType",e.eventType(),"payload",e.payload(),"streamKey",e.streamKey(),"sequence",e.sequence(),"sessionEpoch",e.sessionEpoch(),"occurredAt",e.occurredAt(),"receivedAt",e.receivedAt(),"stateVersion",version));
            }
            if(changed)events.append("DeviceRuntimeStateChanged",e.deviceId(),e.parkId(),null,Map.of("eventId",e.eventId(),"stateVersion",version,"streamKey",e.streamKey(),"sessionEpoch",e.sessionEpoch(),"sequence",e.sequence(),"receivedAt",e.receivedAt(),"connectivityStatus",e.eventType().equals("HEARTBEAT")?"ONLINE":state.get("connectivity_status")));
            return result;
        });
    }
    private Map<String,Object> lockState(String device) {
        // Establish the per-device write fence before the first consistent read. MySQL locks
        // both the asset and its runtime row, in the same order as expiry and reconfiguration.
        var rows=store.db.queryForList("""
            SELECT s.device_id,s.version,s.session_epoch,s.connectivity_status,s.data_freshness,s.operating_mode,
                   s.last_heartbeat_received_at,s.last_business_data_received_at
            FROM device d LEFT JOIN device_runtime_state s ON s.device_id=d.id
            WHERE d.id=? FOR UPDATE
            """,device);
        if(rows.isEmpty())throw ApiProblem.missing();
        return rows.getFirst();
    }

    private String acceptCamera(VideoDeviceEvent e, Map<String,Object> state, DeviceSessions.ObservationContext prior) {
        var p=e.payload();
        String access=p.path("deviceAccess").asText();
        String stream=p.path("streamStatus").asText();
        String connection=switch(access){case "AVAILABLE"->"ONLINE";case "UNREACHABLE"->"OFFLINE";default->"UNKNOWN";};
        boolean changed=!connection.equals(state.get("connectivity_status"))
            || !"FRESH".equals(state.get("data_freshness")) || !"UNKNOWN".equals(state.get("operating_mode"))
            || ((Number)state.get("session_epoch")).longValue()!=e.sessionEpoch()
            || !access.equals(prior.deviceAccess()) || !stream.equals(prior.streamStatus());
        long version=((Number)state.get("version")).longValue()+1;
        if(!connection.equals(state.get("connectivity_status"))) {
            transition(e,"CONNECTIVITY",state.get("connectivity_status").toString(),connection,version);
            // Keep the original ordering field. The ingestion timestamp is separate so a delayed
            // physical sample cannot masquerade as an immediate observation during correlation.
            if(!connection.equals("UNKNOWN"))events.append(connection.equals("ONLINE")?"DeviceConnectionRestored":"DeviceConnectionLost",e.deviceId(),e.parkId(),null,Map.of("eventId",e.eventId(),"stateVersion",version,"receivedAt",e.occurredAt(),"occurredAt",e.occurredAt(),"ingestedAt",e.receivedAt()));
        }
        advanceCamera(e, prior, connection, access, stream, version);
        // Every accepted sample advances the alarm cursor, even when two consecutive failures
        // look alike. Only the extra state-change notification is conditional.
        events.append("DeviceObservationAccepted",e.deviceId(),e.parkId(),null,Map.of("eventId",e.eventId(),"eventType",e.eventType(),"payload",p,"streamKey",e.streamKey(),"sequence",e.sequence(),"sessionEpoch",e.sessionEpoch(),"occurredAt",e.occurredAt(),"receivedAt",e.occurredAt(),"ingestedAt",e.receivedAt(),"stateVersion",version));
        if(changed)events.append("DeviceRuntimeStateChanged",e.deviceId(),e.parkId(),null,Map.of("eventId",e.eventId(),"stateVersion",version,"connectivityStatus",connection,"receivedAt",e.occurredAt()));
        return "APPLIED";
    }

    private void advanceCamera(VideoDeviceEvent e, DeviceSessions.ObservationContext prior,
                               String connection, String access, String stream, long version) {
        var p=e.payload();
        var checked=ts(e.occurredAt());
        var received=ts(e.receivedAt());
        // Provision once under the same device lock. Subsequent samples need a single write
        // for both projections. Keep the previous successful heartbeat when access fails.
        if(prior.checkedAt()==null) {
            store.db.update("""
                INSERT INTO camera_collection_state(device_id,collector_id,device_access,stream_status,
                  checked_at,received_at,model,firmware,serial_number) VALUES(?,?,?,?,?,?,?,?,?)
                """,e.deviceId(),prior.collectorId(),access,stream,checked,received,
                p.path("model").asText(null),p.path("firmware").asText(null),p.path("serialNumber").asText(null));
            store.db.update("""
                UPDATE device_runtime_state SET connectivity_status=?,operating_mode='UNKNOWN',data_freshness='FRESH',
                  last_business_data_received_at=?,last_heartbeat_received_at=COALESCE(?,last_heartbeat_received_at),
                  session_epoch=?,version=?,updated_at=? WHERE device_id=?
                """,connection,checked,"ONLINE".equals(connection)?checked:null,e.sessionEpoch(),version,received,e.deviceId());
            return;
        }
        int updated=store.db.update("""
            UPDATE device_runtime_state s JOIN camera_collection_state o ON o.device_id=s.device_id
            SET s.connectivity_status=?,s.operating_mode='UNKNOWN',s.data_freshness='FRESH',
                s.last_business_data_received_at=?,s.last_heartbeat_received_at=COALESCE(?,s.last_heartbeat_received_at),
                s.session_epoch=?,s.version=?,s.updated_at=?,o.collector_id=?,o.device_access=?,o.stream_status=?,
                o.checked_at=?,o.received_at=?,o.model=?,o.firmware=?,o.serial_number=?
            WHERE s.device_id=?
            """,connection,checked,"ONLINE".equals(connection)?checked:null,e.sessionEpoch(),version,received,
            prior.collectorId(),access,stream,checked,received,p.path("model").asText(null),
            p.path("firmware").asText(null),p.path("serialNumber").asText(null),e.deviceId());
        if(updated==0)throw new IllegalStateException("Camera projection disappeared while locked");
    }
    private void transition(VideoDeviceEvent e,String dimension,String old,String next,long version) {
        store.db.update("INSERT INTO device_status_history(device_id,state_dimension,old_value,new_value,source_event_id,occurred_at,received_at,stream_key,stream_sequence,state_version) VALUES(?,?,?,?,?,?,?,?,?,?)",e.deviceId(),dimension,old,next,e.eventId(),ts(e.occurredAt()),ts(e.receivedAt()),e.streamKey(),e.sequence(),version);
    }
    public int expire(Instant now,long heartbeatSeconds,long freshnessSeconds) {
        if(heartbeatSeconds<1||freshnessSeconds<1)throw new IllegalArgumentException("Invalid state timeout");
        int changed=0;
        // Read only possibly expired rows; lock and recheck each candidate below against concurrent reports.
        for(var item:store.db.queryForList("""
            SELECT s.device_id FROM device_runtime_state s JOIN device d ON d.id=s.device_id
            WHERE d.asset_status='IN_SERVICE' AND (
              (d.managed_source='HIKVISION' AND s.data_freshness<>'STALE' AND s.last_business_data_received_at<?)
              OR (d.managed_source<>'HIKVISION' AND (
                (s.connectivity_status='ONLINE' AND s.last_heartbeat_received_at<?)
                OR (s.data_freshness='FRESH' AND s.last_business_data_received_at<?))))
            ORDER BY s.device_id
            """,ts(now.minusSeconds(60)),ts(now.minusSeconds(heartbeatSeconds)),ts(now.minusSeconds(freshnessSeconds)))) {
            boolean result=Boolean.TRUE.equals(store.tx.execute(status->{
                String id=item.get("device_id").toString();var d=store.db.queryForMap("SELECT campus_id,managed_source,asset_status FROM device WHERE id=? FOR UPDATE",id);
                if(!"IN_SERVICE".equals(d.get("asset_status")))return false;
                var s=store.db.queryForMap("SELECT * FROM device_runtime_state WHERE device_id=? FOR UPDATE",id);long version=((Number)s.get("version")).longValue();long original=version;
                Instant hb=DbTime.instant(s.get("last_heartbeat_received_at")),business=DbTime.instant(s.get("last_business_data_received_at"));
                if("HIKVISION".equals(d.get("managed_source"))) {
                    if(business!=null&&business.plusSeconds(60).isBefore(now)&&!s.get("data_freshness").equals("STALE")) {
                        version++;serverTransition(id,"CONNECTIVITY",s.get("connectivity_status").toString(),"UNKNOWN",now,version);
                        store.db.update("UPDATE device_runtime_state SET connectivity_status='UNKNOWN',data_freshness='STALE',version=?,updated_at=? WHERE device_id=?",version,ts(now),id);
                        return true;
                    }
                    return false;
                }
                if(hb!=null&&hb.plusSeconds(heartbeatSeconds).isBefore(now)&&s.get("connectivity_status").equals("ONLINE")) {
                    // A platform restart leaves old timestamps, not proof of a new device failure.
                    // Resume timeout alarms only after a heartbeat received during this process.
                    String next = hb.isBefore(monitoringSince) ? "UNKNOWN" : "OFFLINE";
                    version++;serverTransition(id,"CONNECTIVITY","ONLINE",next,now,version);
                    store.db.update("UPDATE device_runtime_state SET connectivity_status=? WHERE device_id=?",next,id);
                    if(next.equals("OFFLINE"))events.append("DeviceConnectionLost",id,d.get("campus_id").toString(),null,Map.of("stateVersion",version,"heartbeatGeneration",s.get("heartbeat_generation"),"lastHeartbeatReceivedAt",hb,"receivedAt",now));
                }
                if(business!=null&&business.plusSeconds(freshnessSeconds).isBefore(now)&&s.get("data_freshness").equals("FRESH")) {
                    version++;serverTransition(id,"DATA_FRESHNESS","FRESH","STALE",now,version);
                    store.db.update("UPDATE device_runtime_state SET data_freshness='STALE' WHERE device_id=?",id);
                }
                if(version!=original)store.db.update("UPDATE device_runtime_state SET version=?,updated_at=GREATEST(updated_at,?) WHERE device_id=?",version,ts(now),id);
                return version!=original;
            }));if(result)changed++;
        }
        return changed;
    }
    private void serverTransition(String id,String dimension,String old,String next,Instant at,long version){store.db.update("INSERT INTO device_status_history(device_id,state_dimension,old_value,new_value,occurred_at,received_at,state_version) VALUES(?,?,?,?,?,?,?)",id,dimension,old,next,ts(at),ts(at),version);}
    private String hash(Object value){try{return HexFormat.of().formatHex(java.security.MessageDigest.getInstance("SHA-256").digest(CanonicalJson.sorted(json.valueToTree(value)).toString().getBytes(java.nio.charset.StandardCharsets.UTF_8)));}catch(Exception e){throw new IllegalStateException(e);}}
    private String serialize(Object value){try{return json.writeValueAsString(value);}catch(Exception e){throw new IllegalStateException(e);}}
    private static java.time.LocalDateTime ts(Instant time){return DbTime.sql(time);}
}
