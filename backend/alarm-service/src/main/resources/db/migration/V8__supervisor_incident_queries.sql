CREATE INDEX ix_incident_park_status_opened ON incident(park_id,status,opened_at,incident_id);
CREATE INDEX ix_anomaly_park_status_observed ON anomaly(park_id,status,last_observed_at,anomaly_id);
