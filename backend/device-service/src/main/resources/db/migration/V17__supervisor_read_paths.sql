CREATE INDEX ix_device_area_created ON device(area_id,created_at DESC,id DESC);
CREATE INDEX ix_event_schema_received ON device_event(schema_version,received_at DESC,id DESC);
CREATE INDEX ix_runtime_connectivity ON device_runtime_state(connectivity_status,device_id);
