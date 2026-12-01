CREATE TABLE camera_connection (
 device_id VARCHAR(64) PRIMARY KEY,
 collector_id VARCHAR(64) NOT NULL,
 expected_serial VARCHAR(128) NOT NULL,
 enabled BOOLEAN NOT NULL DEFAULT FALSE,
 version BIGINT NOT NULL DEFAULT 0,
 updated_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
 CONSTRAINT fk_camera_connection_device FOREIGN KEY(device_id) REFERENCES device(id) ON DELETE CASCADE
);
CREATE TABLE camera_collection_state (
 device_id VARCHAR(64) PRIMARY KEY,
 collector_id VARCHAR(64) NOT NULL,
 device_access VARCHAR(24) NOT NULL,
 stream_status VARCHAR(24) NOT NULL,
 checked_at TIMESTAMP(3) NOT NULL,
 received_at TIMESTAMP(3) NOT NULL,
 model VARCHAR(100),
 firmware VARCHAR(100),
 serial_number VARCHAR(128),
 CONSTRAINT fk_camera_collection_device FOREIGN KEY(device_id) REFERENCES device(id) ON DELETE CASCADE
);
