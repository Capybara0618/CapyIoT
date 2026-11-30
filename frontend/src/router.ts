import { createRouter, createWebHistory } from 'vue-router'
import { ref } from 'vue'
import {
  LayoutDashboard,
  HardDrive,
  Network,
  Radio,
  BellRing,
  ClipboardList,
  FlaskConical,
  Activity,
  ShieldCheck,
  MessagesSquare,
  History,
} from 'lucide-vue-next'
import { clearSession, session } from './session'
import LoginPage from './pages/LoginPage.vue'
import { requireIdentity } from './authorization'

const featurePages = {
  '/operation-records': () => import('./pages/OperationRecordsPage.vue'),
  '/assistant': () => import('./pages/AgentChatPage.vue'),
  '/devices': () => import('./pages/DeviceMonitorPage.vue'),
  '/events': () => import('./pages/VideoEventsPage.vue'),
  '/dashboard': () => import('./pages/VideoDashboardPage.vue'),
  '/topology': () => import('./pages/VideoTopologyPage.vue'),
  '/alarms': () => import('./pages/VideoIncidentsPage.vue'),
  '/workorders': () => import('./pages/VideoWorkOrdersPage.vue'),
  '/scenarios': () => import('./pages/VideoConnectionPage.vue'),
  '/observability': () => import('./pages/ObservabilityPage.vue'),
  '/administration': () => import('./pages/AdministrationPage.vue'),
}

export const pages = [
  {
    path: '/operation-records',
    title: '操作记录',
    icon: History,
    description: '查看当前授权范围内的业务操作记录',
  },
  {
    path: '/assistant',
    title: 'AI 运维助手',
    icon: MessagesSquare,
    description: '查询业务证据，核查故障线索，审阅维修工单草稿',
  },
  {
    path: '/administration',
    title: '账号与授权',
    icon: ShieldCheck,
    description: '平台账号、角色与数据范围管理',
  },
  {
    path: '/dashboard',
    title: '运维工作台',
    icon: LayoutDashboard,
    description: '视频设备、故障研判与维修任务概览',
  },
  {
    path: '/devices',
    title: '设备监控',
    icon: HardDrive,
    description: '设备资产与运行状态管理',
  },
  {
    path: '/topology',
    title: '设备拓扑',
    icon: Network,
    description: '网络依赖与设备影响范围',
  },
  {
    path: '/events',
    title: '设备事件',
    icon: Radio,
    description: '设备事件与处理链路查询',
  },
  {
    path: '/alarms',
    title: '异常与故障',
    icon: BellRing,
    description: '设备异常、故障研判与证据核查',
  },
  {
    path: '/workorders',
    title: '维修工单',
    icon: ClipboardList,
    description: '从故障处置到恢复验证',
  },
  {
    path: '/scenarios',
    title: '设备接入说明',
    icon: FlaskConical,
    description: '虚拟设备接入和运维流程',
  },
  {
    path: '/observability',
    title: '系统可观测中心',
    icon: Activity,
    description: '服务运行与消息链路观测',
  },
] as const

export const router = createRouter({
  history: createWebHistory(),
  scrollBehavior(to, from, saved) {
    return saved ?? (to.path === from.path ? false : (positions.get(to.fullPath) ?? { top: 0 }))
  },
  routes: [
    { path: '/', redirect: '/dashboard' },
    { path: '/login', component: LoginPage, meta: { title: '登录' } },
    {
      path: '/devices/manage',
      component: () => import('./pages/VideoAssetsPage.vue'),
      meta: { title: '设备资产维护' },
    },
    {
      path: '/devices/relations',
      component: () => import('./pages/VideoTopologyPage.vue'),
      meta: { title: '设备关系维护' },
    },
    {
      path: '/topology',
      redirect: (to) =>
        to.query.asOf
          ? { path: '/devices/relations', query: to.query }
          : {
              path: '/devices',
              query: {
                ...to.query,
                id: to.query.deviceId,
                deviceId: undefined,
                context: to.query.deviceId ? 'true' : undefined,
              },
            },
    },
    {
      path: '/agent-drafts/:draftId?',
      component: () => import('./pages/AgentDraftPage.vue'),
      meta: { title: '工单草稿审阅', description: '核查设备范围和证据，确认后创建正式维修工单' },
    },
    ...pages
      .filter((page) => page.path !== '/topology')
      .map((page) => ({
        path: page.path === '/assistant' ? '/assistant/:conversationId?' : page.path,
        component: featurePages[page.path],
        meta: page,
      })),
    { path: '/:pathMatch(.*)*', redirect: '/dashboard' },
  ],
})

const positions = new Map<string, { left: number; top: number }>()
export const navigationPending = ref(false)
let pendingPath = ''
router.beforeEach((to) => {
  pendingPath = to.fullPath
  navigationPending.value = true
})
router.afterEach((to) => {
  if (to.fullPath === pendingPath) navigationPending.value = false
})
router.onError(() => {
  navigationPending.value = false
})
window.addEventListener('capyiot:session-changed', () => positions.clear())
router.beforeEach(async (to, from) => {
  positions.set(from.fullPath, { left: window.scrollX, top: window.scrollY })
  if (positions.size > 100) positions.delete(positions.keys().next().value!)
  if (session.value && !(Date.parse(session.value.expiresAt) > Date.now())) clearSession()
  if (!session.value && to.path !== '/login')
    return { path: '/login', query: { redirect: to.fullPath } }
  if (session.value && to.path === '/login') return '/dashboard'
  if (session.value && to.path !== '/login') {
    try {
      const identity = await requireIdentity()
      const required: Record<string, string> = {
        '/devices': 'device.read',
        '/topology': 'topology.read',
        '/events': 'event.read',
        '/alarms': 'incident.read',
        '/workorders': 'workorder.read',
        '/assistant': 'agent.use',
        '/agent-drafts': 'agent.draft.confirm',
        '/scenarios': 'device.read',
        '/operation-records': 'platform.audit.read',
        '/administration': 'platform.user.read',
      }
      const key = '/' + to.path.split('/')[1],
        permission = required[key]
      if (
        (permission && !identity.permissionCodes.includes(permission)) ||
        (key === '/observability' && !identity.roleCodes.includes('SYS_ADMIN'))
      )
        return { path: '/dashboard', query: { notice: 'access-denied' } }
    } catch {
      if (!session.value)
        return { path: '/login', query: { redirect: to.fullPath, reason: 'expired' } }
      return false
    }
  }
  document.documentElement.dataset.theme = 'light'
  document.title = `${String(to.meta.title)} · CapyIoT`
})

window.addEventListener('capyiot:unauthorized', () => {
  clearSession()
  if (router.currentRoute.value.path === '/login') return
  void router.replace({
    path: '/login',
    query: { redirect: router.currentRoute.value.fullPath, reason: 'expired' },
  })
})
