-- The collector's last sample remains meaningful even when it did not open a fault.
ALTER TABLE fault_observation_cursor
    ADD COLUMN camera_sample_at DATETIME(3) NULL,
    ADD COLUMN camera_access VARCHAR(32) NULL,
    ADD COLUMN camera_stream VARCHAR(32) NULL;
