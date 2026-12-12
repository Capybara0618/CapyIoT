ALTER TABLE fault_observation_cursor
    ADD COLUMN media_older_failure_at DATETIME(3) NULL,
    ADD COLUMN media_last_failure_at DATETIME(3) NULL;
