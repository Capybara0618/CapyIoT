<script setup lang="ts">
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import {
  ArrowUpRight,
  ClipboardList,
  Check,
  ShieldCheck,
  Server,
  RefreshCw,
  UsersRound,
  Activity,
  History,
} from 'lucide-vue-next'
import { useRoute } from 'vue-router'
import PageHeader from '../components/PageHeader.vue'
import PersonalTaskDesk from '../components/PersonalTaskDesk.vue'
import { taskRole } from '../rolePresentation'
import ReadState from '../components/ReadState.vue'
import WorkbenchTaskContext from '../components/WorkbenchTaskContext.vue'
import { allowed, loadMe, me, query, type Issue, type Order, type Page } from '../video'
import { formatTime } from '../domain'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'

type Summary = {
  total: number
  online: number
  offline: number
  unknown: number
  stale: number
  abnormal: number | null
  healthAvailability: string
  inService?: number
  registered?: number
  outOfService?: number
  healthUnknown?: number | null
}
const route = useRoute()
const canCreate = allowed('workorder.create')
const assignmentRole = computed(() => taskRole(me.value?.roleCodes ?? []))
const platformOnly = computed(
  () =>
    !!me.value?.roleCodes.includes('SYS_ADMIN') &&
    !me.value?.permissionCodes.includes('device.read'),
)
const supervisor = computed(() => me.value?.roleCodes.includes('OPS_SUPERVISOR'))
const overview = useScopedRead((signal) => scopedSnapshot<Summary>('/devices/summary', { signal }))
function queue<T>(path: string) {
  return useScopedRead(
    (signal) => scopedSnapshot<Page<T>>(path, { signal }),
    (r) => r.items.length === 0,
  )
}
const review = queue<Issue>('/issues?stage=TODO&size=4')
const dispatch = queue<Order>('/workorders?status=OPEN&size=4')
const acceptance = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Order>>(
      '/workorders?' +
        query({
          status: 'VERIFYING',
          designatedAcceptorId: me.value?.userId,
          size: 4,
        }),
      { signal },
    ),
  (r) => !r.items.length,
)
const closure = queue<Issue>('/issues?stage=WAITING_CONFIRM&size=4')
const groups = [
  {
    title: '待处理异常',
    status: 'PENDING_REVIEW',
    read: review,
    permission: 'incident.read',
    actionPermission: 'incident.review',
    path: '/alarms',
    api: '/issues',
    action: '查看并处理',
  },
  {
    title: '待派工',
    status: 'OPEN',
    read: dispatch,
    permission: 'workorder.read',
    actionPermission: 'workorder.assign',
    path: '/workorders',
    api: '/workorders',
    action: '安排维修',
  },
  {
    title: '待我验收',
    status: 'VERIFYING',
    read: acceptance,
    permission: 'workorder.read',
    actionPermission: 'workorder.acceptance.pass',
    path: '/workorders',
    api: '/workorders',
    action: '核查并验收',
  },
  {
    title: '待确认结果',
    status: 'PENDING_CLOSE',
    read: closure,
    permission: 'incident.read',
    actionPermission: 'incident.close',
    path: '/alarms',
    api: '/issues',
    action: '确认处理结果',
  },
]
const visibleGroups = computed(() =>
  groups.filter((g) => me.value?.permissionCodes.includes(g.permission)),
)
const selected = ref('PENDING_REVIEW')
const active = computed(
  () => visibleGroups.value.find((g) => g.status === selected.value) ?? visibleGroups.value[0],
)
const priority = ref('')
const filtered = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Issue | Order>>(
      `${active.value!.api}?${active.value!.api === '/issues' ? 'stage=' + (active.value!.status === 'PENDING_CLOSE' ? 'WAITING_CONFIRM' : 'TODO') : 'status=' + active.value!.status}&priority=${priority.value}&size=4${active.value!.status === 'VERIFYING' ? '&designatedAcceptorId=' + encodeURIComponent(me.value!.userId) : ''}`,
      { signal },
    ),
  (r) => r.items.length === 0,
)
const activeRead = computed(() => (priority.value ? filtered : active.value?.read))
const tasks = computed(() => activeRead.value?.data.value?.items.slice(0, 4) ?? [])
const refreshing = ref(false),
  refreshError = ref('')
let userSelected = false
const recordId = (item: Issue | Order) => ('workOrderId' in item ? item.workOrderId : item.issueKey)
const recordNo = (item: Issue | Order) => ('workOrderId' in item ? item.workOrderNo : '')
const recordTime = (item: Issue | Order) => ('workOrderId' in item ? item.createdAt : item.openedAt)
function shortTime(value: string) {
  const date = new Date(value)
  return Number.isFinite(date.getTime())
    ? new Intl.DateTimeFormat('zh-CN', {
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      }).format(date)
    : '时间待核对'
}
function taskPath(item?: Issue | Order) {
  const group = active.value!
  if (group.api === '/issues')
    return (
      '/alarms?stage=' +
      (group.status === 'PENDING_CLOSE' ? 'WAITING_CONFIRM' : 'TODO') +
      (priority.value ? '&priority=' + priority.value : '') +
      (item ? '&issueKey=' + encodeURIComponent(recordId(item)) : '')
    )
  return `${group.path}?status=${group.status}${priority.value ? '&priority=' + priority.value : ''}${item ? '&id=' + encodeURIComponent(recordId(item)) : ''}`
}
function selectGroup(status: string) {
  userSelected = true
  selected.value = status
}
watch(
  () => active.value?.status,
  (status) => {
    if (!status) return
    const tab = document.getElementById('task-tab-' + status)
    const list = tab?.parentElement
    if (!tab || !list || list.scrollWidth <= list.clientWidth) return
    const { left, right } = tab.getBoundingClientRect()
    const bounds = list.getBoundingClientRect()
    if (left < bounds.left) list.scrollLeft += left - bounds.left
    else if (right > bounds.right) list.scrollLeft += right - bounds.right
  },
  { flush: 'post' },
)
async function moveTab(event: KeyboardEvent, index: number) {
  if (!['ArrowRight', 'ArrowLeft', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  const count = visibleGroups.value.length
  const next =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? count - 1
        : (index + (event.key === 'ArrowRight' ? 1 : -1) + count) % count
  selectGroup(visibleGroups.value[next]!.status)
  await nextTick()
  document.getElementById('task-tab-' + selected.value)?.focus()
}
watch(
  () => [active.value?.status, priority.value],
  () => {
    filtered.clear()
    if (priority.value && active.value) void filtered.refresh()
  },
)
let disposed = false
let overviewTimer: ReturnType<typeof setTimeout> | undefined
function stopOverviewTimer() {
  clearTimeout(overviewTimer)
  overviewTimer = undefined
}
async function refreshOverview() {
  if (
    disposed ||
    document.hidden ||
    assignmentRole.value ||
    !me.value?.permissionCodes.includes('device.read') ||
    overview.loading.value
  )
    return
  stopOverviewTimer()
  await overview.refresh()
  if (disposed || document.hidden) return
  // Renew independently of the slower task queues. Only useScopedRead may expire the snapshot.
  const deadline = Date.parse(overview.snapshot.value?.meta.validUntil ?? '')
  const delay =
    !overview.error.value && Number.isFinite(deadline)
      ? Math.min(15000, Math.max(1000, deadline - Date.now() - 3000))
      : 15000
  overviewTimer = setTimeout(() => void refreshOverview(), delay)
}
async function refresh(initial = false, scheduled = false) {
  if (disposed) return
  if (refreshing.value) {
    if (!scheduled) void refreshOverview()
    return
  }
  refreshing.value = true
  clearTimeout(refreshTimer)
  refreshError.value = ''
  try {
    await loadMe()
    if (disposed || assignmentRole.value) return
    await Promise.allSettled([
      ...(!scheduled || overviewTimer === undefined ? [refreshOverview()] : []),
      ...visibleGroups.value.map((g) => g.read.refresh()),
      ...(priority.value && active.value ? [filtered.refresh()] : []),
    ])
    if (initial && !userSelected)
      selected.value =
        visibleGroups.value.find((g) => (g.read.data.value?.total ?? 0) > 0)?.status ??
        selected.value
  } catch (error) {
    refreshError.value = error instanceof Error ? error.message : '暂时无法刷新'
  } finally {
    refreshing.value = false
    if (!assignmentRole.value) schedule()
  }
}
function retryActive() {
  void activeRead.value?.refresh()
}
let refreshTimer: ReturnType<typeof setTimeout> | undefined
function schedule() {
  clearTimeout(refreshTimer)
  if (!disposed && !document.hidden)
    refreshTimer = setTimeout(() => void refresh(false, true), 15000)
}
function visibility() {
  if (document.hidden) {
    clearTimeout(refreshTimer)
    stopOverviewTimer()
  } else void refresh()
}
onMounted(() => {
  document.addEventListener('visibilitychange', visibility)
  void refresh(true)
})
onBeforeUnmount(() => {
  disposed = true
  clearTimeout(refreshTimer)
  stopOverviewTimer()
  document.removeEventListener('visibilitychange', visibility)
})
</script>

<template>
  <PersonalTaskDesk v-if="assignmentRole" />
  <div v-else-if="platformOnly" class="video-page platform-home">
    <PageHeader title="平台管理" />
    <div class="platform-home-cards">
      <RouterLink to="/administration"
        ><UsersRound :size="26" />
        <h2>账号与授权</h2>
        <p>管理平台账号、角色和数据范围</p></RouterLink
      ><RouterLink to="/observability"
        ><Activity :size="26" />
        <h2>系统运行</h2>
        <p>查看后端服务与消息链路状态</p></RouterLink
      ><RouterLink to="/operation-records"
        ><History :size="26" />
        <h2>操作记录</h2>
        <p>核查账号授权及平台操作</p></RouterLink
      >
    </div>
  </div>
  <div v-else class="video-page supervisor-workbench">
    <PageHeader
      ><button :disabled="refreshing" @click="refresh()">
        <RefreshCw :size="15" :class="{ 'wb-spinning': refreshing }" />刷新概览
      </button></PageHeader
    >
    <p v-if="route.query.notice === 'access-denied'" class="video-notice" role="status">
      原目标页面不在当前权限范围内，已返回工作台。
    </p>
    <p v-if="refreshError" class="video-error" role="alert">{{ refreshError }}</p>
    <section v-if="me?.roleCodes.includes('SYS_ADMIN')" class="video-panel">
      <h2>平台管理</h2>
      <p>查看园区业务需另行授予对应角色和数据范围。</p>
      <RouterLink to="/administration">管理用户与授权</RouterLink>
    </section>
    <div
      v-if="visibleGroups.length || me?.permissionCodes.includes('device.read')"
      class="wb-layout"
    >
      <section v-if="active" class="video-panel wb-tasks" aria-label="工作待办">
        <div class="wb-heading">
          <h2><ClipboardList :size="19" />{{ supervisor ? '需要我处理' : '业务事项' }}</h2>
          <RouterLink v-if="canCreate" to="/workorders?create=true" class="wb-create"
            >创建维修工单<ArrowUpRight :size="15"
          /></RouterLink>
        </div>
        <div class="wb-task-toolbar">
          <div class="wb-tabs" role="tablist" aria-label="任务类型">
            <button
              v-for="(group, index) in visibleGroups"
              :id="'task-tab-' + group.status"
              :key="group.status"
              role="tab"
              :aria-selected="active.status === group.status"
              :tabindex="active.status === group.status ? 0 : -1"
              aria-controls="workbench-task-panel"
              @click="selectGroup(group.status)"
              @keydown="moveTab($event, index)"
            >
              {{ group.title }}<span>{{ group.read.data.value?.total ?? '—' }}</span
              ><i
                v-if="['error', 'stale'].includes(group.read.status.value)"
                class="wb-read-warning"
                aria-label="需要更新"
                >!</i
              >
            </button>
          </div>
          <label
            ><span class="sr-only">待办优先级</span
            ><select v-model="priority" aria-label="待办优先级">
              <option value="">全部优先级</option>
              <option value="P1">P1 · 紧急</option>
              <option value="P2">P2 · 高</option>
              <option value="P3">P3 · 一般</option>
              <option value="P4">P4 · 低</option>
            </select></label
          >
        </div>
        <div
          id="workbench-task-panel"
          role="tabpanel"
          :aria-labelledby="'task-tab-' + active.status"
          tabindex="0"
        >
          <ReadState
            v-if="activeRead && activeRead.status.value !== 'empty'"
            :status="activeRead.status.value"
            :error="activeRead.error.value"
            @retry="retryActive"
          />
          <ul v-if="tasks.length" class="wb-task-list" :aria-busy="activeRead?.loading.value">
            <li v-for="item in tasks" :key="active.status + ':' + recordId(item)">
              <div class="wb-task-content">
                <div class="wb-task-title">
                  <span
                    class="wb-priority"
                    :class="{ urgent: item.priority === 'P1', high: item.priority === 'P2' }"
                    >{{ item.priority }}</span><RouterLink :to="taskPath(item)">
                    <template
                      v-if="
                        'issueKey' in item &&
                        item.devices[0]?.name &&
                        !item.title.includes(item.devices[0].name)
                      "
                      >{{ item.devices[0].name }} · </template
                    >{{ item.title }}</RouterLink
                  >
                </div>
                <WorkbenchTaskContext :item="item" />
                <div class="wb-task-meta">
                  <span>{{ recordNo(item) }}</span><time
                    :datetime="recordTime(item)"
                    :title="formatTime(recordTime(item))"
                    >登记于 {{ shortTime(recordTime(item)) }}</time
                  >
                </div>
              </div>
              <RouterLink class="wb-task-action" :to="taskPath(item)"
                >{{
                  me?.permissionCodes.includes(active.actionPermission)
                    ? active.action
                    : '查看详情'
                }}<ArrowUpRight :size="14"
              /></RouterLink>
            </li>
          </ul>
          <div v-else-if="activeRead?.status.value === 'empty'" class="wb-empty" role="status">
            <span class="wb-empty-icon"><Check :size="22" /></span>
            <p>{{ priority ? '没有符合优先级的待办' : '暂无' + active.title }}</p>
          </div>
          <RouterLink class="wb-all" :to="taskPath()"
            >查看全部{{ active.title }}<ArrowUpRight :size="15"
          /></RouterLink>
        </div>
      </section>
      <aside class="wb-aside">
        <section v-if="me?.permissionCodes.includes('device.read')" class="video-panel wb-overview">
          <div class="wb-heading">
            <h2><Server :size="18" />设备概况</h2>
            <RouterLink to="/devices">查看资产<ArrowUpRight :size="14" /></RouterLink>
          </div>
          <ReadState
            :status="overview.status.value"
            :error="overview.error.value"
            @retry="refreshOverview"
          />
          <template v-if="overview.data.value"
            ><div class="wb-device-total">
              <strong>{{ overview.data.value.total }}</strong><span title="不含已退役设备"
                >台设备</span
              >
            </div>
            <p
              v-if="overview.data.value.inService !== undefined"
              class="video-muted"
              style="margin: 0 0 4px"
              title="连接分布包含在役、待投用与停用资产，不含退役资产"
            >
              在役 {{ overview.data.value.inService }} · 待投用
              {{ overview.data.value.registered ?? 0 }} · 停用
              {{ overview.data.value.outOfService ?? 0 }}
            </p>
            <div
              v-if="overview.data.value.total"
              class="wb-connectivity-bar"
              role="img"
              :aria-label="`在线 ${overview.data.value.online} 台，离线 ${overview.data.value.offline} 台，未知 ${overview.data.value.unknown} 台`"
            >
              <span
                class="online"
                :style="{
                  width: (overview.data.value.online / overview.data.value.total) * 100 + '%',
                }"
              ></span
              ><span
                class="offline"
                :style="{
                  width: (overview.data.value.offline / overview.data.value.total) * 100 + '%',
                }"
              ></span
              ><span
                class="unknown"
                :style="{
                  width: (overview.data.value.unknown / overview.data.value.total) * 100 + '%',
                }"
              ></span>
            </div>
            <div class="wb-device-states">
              <RouterLink to="/devices?connectivityStatus=ONLINE"
                ><i class="state-indicator online"></i>在线<strong>{{
                  overview.data.value.online
                }}</strong></RouterLink
              ><RouterLink to="/devices?connectivityStatus=OFFLINE"
                ><i class="state-indicator offline"></i>离线<strong>{{
                  overview.data.value.offline
                }}</strong></RouterLink
              ><RouterLink to="/devices?connectivityStatus=UNKNOWN"
                ><i class="state-indicator"></i>未知<strong>{{
                  overview.data.value.unknown
                }}</strong></RouterLink
              >
            </div>
            <dl class="wb-health-states">
              <div>
                <dt>监测异常</dt>
                <dd>{{ overview.data.value.abnormal ?? '待核对' }}</dd>
              </div>
              <div>
                <dt>数据过期</dt>
                <dd>{{ overview.data.value.stale }}</dd>
              </div>
            </dl>
            <RouterLink class="wb-all" to="/devices?view=video"
              >查看园区实时视频<ArrowUpRight :size="14" /></RouterLink
          ></template>
        </section>
        <section
          v-if="me?.permissionCodes.includes('workorder.read')"
          class="video-panel wb-progress"
        >
          <div class="wb-heading">
            <h2><ShieldCheck :size="18" />维修进度</h2>
            <RouterLink to="/workorders">查看工单<ArrowUpRight :size="14" /></RouterLink>
          </div>
          <div class="wb-progress-label">
            <span>待我验收</span><strong>{{ acceptance.data.value?.total ?? '—' }}</strong>
          </div>
          <ReadState
            v-if="acceptance.status.value !== 'empty'"
            :status="acceptance.status.value"
            :error="acceptance.error.value"
            @retry="acceptance.refresh()"
          />
          <p v-else class="wb-progress-empty"><Check :size="16" />暂无待我验收工单</p>
          <ul v-if="acceptance.data.value?.items.length" class="wb-progress-list">
            <li v-for="order in acceptance.data.value.items.slice(0, 2)" :key="order.workOrderId">
              <RouterLink
                :to="'/workorders?status=VERIFYING&id=' + encodeURIComponent(order.workOrderId)"
                ><span>{{ order.title }}</span
                ><ArrowUpRight :size="14" /></RouterLink
              ><span class="wb-order-number">{{ order.workOrderNo }}</span>
            </li>
          </ul>
          <RouterLink
            v-if="(acceptance.data.value?.total ?? 0) > 2"
            class="wb-all"
            to="/workorders?status=VERIFYING"
            >查看全部待我验收工单<ArrowUpRight :size="14"
          /></RouterLink>
        </section>
      </aside>
    </div>
  </div>
</template>
<style src="../workbench.css"></style>
