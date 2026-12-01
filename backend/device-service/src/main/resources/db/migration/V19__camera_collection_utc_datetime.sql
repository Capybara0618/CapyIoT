-- Application timestamps use UTC LocalDateTime, matching device_runtime_state.
-- Preserve migration history rather than rewriting the already published V18.
ALTER TABLE camera_connection MODIFY updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3);
ALTER TABLE camera_collection_state
 MODIFY checked_at DATETIME(3) NOT NULL,
 MODIFY received_at DATETIME(3) NOT NULL;
