-- Preserve old grants as revoked history. Never widen an assignment-only acceptor to park access.
CREATE TEMPORARY TABLE role_v5_users AS
 SELECT DISTINCT user_id FROM user_access_grant
 WHERE status='ACTIVE' AND role_code IN ('OPS_OPERATOR','ACCEPTANCE_STAFF');

INSERT INTO audit_record(actor_type,actor_id,actor_user_id,action_code,resource_type,resource_id,result,source,reason,details_json)
 SELECT 'SERVICE','role-migration-v5',user_id,'platform.role.consolidate','GRANT',grant_id,'SUCCESS','MIGRATION',
 '三角色重构：保留旧授权；运维人员按原范围转为主管，旧验收权限撤销并待任务交接',
 JSON_OBJECT('previousRole',role_code,'scopeType',scope_type,'parkId',park_id)
 FROM user_access_grant WHERE status='ACTIVE' AND role_code IN ('OPS_OPERATOR','ACCEPTANCE_STAFF');

INSERT INTO user_access_grant(grant_id,user_id,role_code,scope_type,park_id,assignment_relation,scope_key_hash,granted_by)
 SELECT CONCAT('role-v5-',MD5(g.grant_id)),g.user_id,'OPS_SUPERVISOR',g.scope_type,g.park_id,NULL,g.scope_key_hash,'role-migration-v5'
 FROM user_access_grant g WHERE g.status='ACTIVE' AND g.role_code='OPS_OPERATOR'
 AND NOT EXISTS(SELECT 1 FROM user_access_grant existing WHERE existing.user_id=g.user_id
   AND existing.role_code='OPS_SUPERVISOR' AND existing.status='ACTIVE' AND existing.scope_key_hash=g.scope_key_hash);

INSERT INTO user_access_grant_area(grant_id,root_area_id)
 SELECT replacement.grant_id,a.root_area_id FROM user_access_grant original
 JOIN user_access_grant_area a ON a.grant_id=original.grant_id
 JOIN user_access_grant replacement ON replacement.grant_id=CONCAT('role-v5-',MD5(original.grant_id))
 WHERE original.status='ACTIVE' AND original.role_code='OPS_OPERATOR';

UPDATE user_access_grant SET status='REVOKED',revoked_by='role-migration-v5',revoked_at=CURRENT_TIMESTAMP(3),
 revoked_reason='三角色重构；旧验收工单需交接给授权主管',version=version+1
 WHERE status='ACTIVE' AND role_code IN ('OPS_OPERATOR','ACCEPTANCE_STAFF');
UPDATE app_user u JOIN role_v5_users m ON m.user_id=u.user_id
 SET u.authorization_version=u.authorization_version+1,u.version=u.version+1,u.updated_at=CURRENT_TIMESTAMP(3);
-- Existing supervisor permissions also changed, so no old live identity remains valid.
UPDATE login_session SET status='REVOKED',revoked_at=CURRENT_TIMESTAMP(3),revoked_reason='THREE_ROLE_MIGRATION'
 WHERE status='ACTIVE';
DROP TEMPORARY TABLE role_v5_users;
ALTER TABLE user_access_grant ADD CONSTRAINT ck_three_active_roles
 CHECK (status<>'ACTIVE' OR role_code IN ('SYS_ADMIN','OPS_SUPERVISOR','REPAIR_TECH'));
