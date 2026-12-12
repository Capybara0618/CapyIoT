-- Old candidates keep their original proof. The numeric score is a historic rule weight.
ALTER TABLE correlation_candidate
  ADD COLUMN window_seconds BIGINT NULL,
  ADD INDEX ix_candidate_incident(incident_id);
CREATE INDEX ix_anomaly_correlation ON anomaly(park_id,status,anomaly_type,first_observed_at);
-- Existing received_at participates in recovery ordering. Keep it intact on upgrade.
ALTER TABLE anomaly_evidence
  ADD COLUMN ingested_at DATETIME(3) NULL,
  ADD INDEX ix_anomaly_first_receipt(anomaly_id,evidence_type,ingested_at,received_at);

-- A clue cannot change ownership, scope, work order bindings, or incident state.
CREATE TABLE incident_correlation_clue (
  incident_id VARCHAR(64) NOT NULL,
  anomaly_id VARCHAR(64) NOT NULL,
  reason VARCHAR(255) NOT NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY(incident_id,anomaly_id),
  FOREIGN KEY(incident_id) REFERENCES incident(incident_id) ON DELETE CASCADE,
  FOREIGN KEY(anomaly_id) REFERENCES anomaly(anomaly_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
