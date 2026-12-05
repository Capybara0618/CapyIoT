CREATE TABLE park_primary_device (
 park_id VARCHAR(64) PRIMARY KEY,
 device_id VARCHAR(64) NOT NULL UNIQUE,
 version BIGINT NOT NULL DEFAULT 1,
 updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
 CONSTRAINT fk_primary_park FOREIGN KEY (park_id) REFERENCES park(park_id),
 CONSTRAINT fk_primary_device FOREIGN KEY (device_id) REFERENCES device(id)
);
