ALTER TABLE incident DROP CHECK incident_chk_1;
ALTER TABLE incident ADD CONSTRAINT ck_incident_status CHECK(status IN('PENDING_REVIEW','OPEN','PROCESSING','PENDING_CLOSE','CLOSED','REJECTED','NO_DISPATCH'));
ALTER TABLE incident ADD no_dispatch_reason VARCHAR(1000), ADD no_dispatch_by VARCHAR(64), ADD no_dispatch_at DATETIME(3);
-- Protocol evidence closes the gap between source confirmation and workflow binding.
-- This is not a new user-facing business entity.
CREATE TABLE issue_work_order_preparation (
 operation_id VARCHAR(64) PRIMARY KEY, incident_id VARCHAR(64) NOT NULL,
 issue_key VARCHAR(140) NOT NULL, source_version BIGINT UNSIGNED NOT NULL,
 actor_user_id VARCHAR(64) NOT NULL, created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
 FOREIGN KEY(incident_id) REFERENCES incident(incident_id), INDEX ix_issue_preparation(incident_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX ix_issue_stage_order ON incident(status,priority,opened_at,incident_id);
