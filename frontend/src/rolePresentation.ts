export const roleNames: Record<string, string> = {
  SYS_ADMIN: '平台管理员',
  OPS_SUPERVISOR: '运维主管',
  REPAIR_TECH: '维修人员',
}
/** Supervisors use the park desk; repair-only accounts start with assigned work. */
export function taskRole(roles: string[]) {
  if (roles.includes('OPS_SUPERVISOR')) return null
  return roles.includes('REPAIR_TECH') ? 'REPAIR_TECH' : null
}
