-- Telemetry receipts may advance version every second. Human decisions are invalidated
-- by lifecycle changes, not repeated observations of the same active condition.
ALTER TABLE anomaly ADD decision_version BIGINT UNSIGNED NOT NULL DEFAULT 0;
UPDATE anomaly SET decision_version=version;
