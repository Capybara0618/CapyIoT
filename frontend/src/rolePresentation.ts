export const roleNames: Record<string, string> = {
  SYS_ADMIN: '平台管理员',
  OPS_SUPERVISOR: '运维主管',
  OPS_OPERATOR: '运维人员',
  REPAIR_TECH: '维修人员',
  ACCEPTANCE_STAFF: '验收人员',
}
/** Management roles retain the park-wide desk; assignment roles start with their own tasks. */
export function taskRole(roles: string[]) {
  if (roles.some((role) => ['OPS_SUPERVISOR', 'OPS_OPERATOR'].includes(role))) return null
  if (roles.includes('REPAIR_TECH') && roles.includes('ACCEPTANCE_STAFF')) return null
  return roles.includes('REPAIR_TECH')
    ? 'REPAIR_TECH'
    : roles.includes('ACCEPTANCE_STAFF')
      ? 'ACCEPTANCE_STAFF'
      : null
}
