<script setup lang="ts">
import { computed, onMounted } from 'vue'
import {
  ArrowUpRight,
  ClipboardList,
  ShieldCheck,
  Activity,
  CircleHelp,
  Server,
  Radio,
  RefreshCw,
} from 'lucide-vue-next'
import { useRoute } from 'vue-router'
import PageHeader from '../components/PageHeader.vue'
import ValueBadge from '../components/ValueBadge.vue'
import ReadState from '../components/ReadState.vue'
import { loadMe, me, type Incident, type Order, type Page } from '../video'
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
}
const route = useRoute()
const overview = useScopedRead((signal) => scopedSnapshot<Summary>('/devices/summary', { signal }))
function queue<T>(path: string) {
  return useScopedRead(
    (signal) => scopedSnapshot<Page<T>>(path, { signal }),
    (r) => r.items.length === 0,
  )
}
const review = queue<Incident>('/incidents?status=PENDING_REVIEW&size=8')
const dispatch = queue<Order>('/workorders?status=OPEN&size=8')
const acceptance = queue<Order>('/workorders?status=VERIFYING&size=8')
const closure = queue<Incident>('/incidents?status=PENDING_CLOSE&size=8')
const groups = [
  {
    title: '待研判故障',
    status: 'PENDING_REVIEW',
    icon: Activity,
    read: review,
    permission: 'incident.read',
    path: '/alarms',
    action: '查看并研判',
  },
  {
    title: '待派工',
    status: 'OPEN',
    icon: ClipboardList,
    read: dispatch,
    permission: 'workorder.read',
    path: '/workorders',
    action: '安排维修',
  },
  {
    title: '待独立验收',
    status: 'VERIFYING',
    icon: ShieldCheck,
    read: acceptance,
    permission: 'workorder.read',
    path: '/workorders',
    action: '查看进度',
  },
  {
    title: '待核查关闭',
    status: 'PENDING_CLOSE',
    icon: CircleHelp,
    read: closure,
    permission: 'incident.read',
    path: '/alarms',
    action: '核查关闭条件',
  },
]
const visibleGroups = computed(() =>
  groups.filter((g) => me.value?.permissionCodes.includes(g.permission)),
)
const queuePath = (group: (typeof groups)[number]) => group.path + '?status=' + group.status
async function refresh() {
  await loadMe()
  await Promise.allSettled([
    ...(me.value?.permissionCodes.includes('device.read') ? [overview.refresh()] : []),
    ...groups
      .filter((g) => me.value?.permissionCodes.includes(g.permission))
      .map((g) => g.read.refresh()),
  ])
}
const recordId = (item: Incident | Order) =>
  'workOrderId' in item ? item.workOrderId : item.incidentId
onMounted(() => void refresh().catch(() => {}))
</script>
<template>
  <div class="video-page supervisor-workbench">
    <PageHeader
      ><button @click="refresh"><RefreshCw :size="15" />刷新概览</button></PageHeader
    >
    <p v-if="route.query.notice === 'access-denied'" class="video-notice" role="status">
      原目标页面不在当前权限范围内，已返回工作台。
    </p>
    <div class="workbench-intro">
      <div>
        <span class="section-eyebrow">今日工作 · 当前授权范围</span>
        <p>{{ me?.displayName }}，先处理需要你决策的事情。</p>
      </div>
      <span class="video-muted">维修与独立验收由相应人员执行。</span>
    </div>
    <section v-if="me?.roleCodes.includes('SYS_ADMIN')" class="video-panel">
      <h2>平台管理</h2>
      <p>查看园区业务需另行授予对应角色和数据范围。</p>
      <RouterLink to="/administration">管理用户与授权</RouterLink>
    </section>
    <div v-if="visibleGroups.length" class="workbench-counters">
      <RouterLink
        v-for="group in visibleGroups"
        :key="group.title"
        :to="queuePath(group)"
        class="workbench-counter"
      >
        <span class="counter-icon"><component :is="group.icon" :size="19" /></span>
        <span
          ><span class="counter-label">{{ group.title }}</span
          ><strong>{{ group.read.data.value?.total ?? '—' }}</strong></span
        ><ArrowUpRight :size="16" class="counter-arrow" />
      </RouterLink>
    </div>
    <div class="workbench-layout">
      <div class="workbench-queues">
        <section
          v-for="group in visibleGroups"
          :key="group.title"
          class="video-panel queue-panel"
          :class="{ 'queue-compact': group.read.status.value === 'empty' }"
        >
          <div class="panel-heading">
            <h2>
              <component :is="group.icon" :size="18" />{{ group.title
              }}<span class="queue-count" aria-hidden="true">{{
                group.read.data.value?.total ?? '—'
              }}</span>
            </h2>
            <button class="link" @click="group.read.refresh()">更新此区域</button>
          </div>
          <ReadState
            :status="group.read.status.value"
            :error="group.read.error.value"
            :updated-at="
              group.read.snapshot.value?.meta.generatedAt ??
              group.read.snapshot.value?.meta.receivedAt
            "
            @retry="group.read.refresh()"
          />
          <ul v-if="group.read.data.value?.items.length" class="queue-list">
            <li v-for="item in group.read.data.value.items" :key="String(recordId(item))">
              <div>
                <RouterLink class="queue-title" :to="queuePath(group) + '&id=' + recordId(item)">{{
                  item.title
                }}</RouterLink>
                <div class="queue-meta">
                  <ValueBadge :value="item.status" /><span
                    class="priority"
                    :class="{ urgent: item.priority === 'P1' }"
                    >{{ item.priority }}</span
                  >
                </div>
              </div>
              <RouterLink class="queue-action" :to="queuePath(group) + '&id=' + recordId(item)"
                >{{ group.action }}<ArrowUpRight :size="14"
              /></RouterLink>
            </li>
          </ul>
          <RouterLink class="queue-all" :to="queuePath(group)"
            >查看全部{{ group.title }}<ArrowUpRight :size="14"
          /></RouterLink>
        </section>
      </div>
      <aside v-if="me?.permissionCodes.includes('device.read')" class="workbench-aside">
        <section class="video-panel overview-panel">
          <div class="panel-heading">
            <h2><Server :size="18" />设备概况</h2>
            <RouterLink to="/devices">查看资产</RouterLink>
          </div>
          <ReadState
            :status="overview.status.value"
            time-label="快照生成时间"
            :error="overview.error.value"
            :updated-at="
              overview.snapshot.value?.meta.generatedAt ?? overview.snapshot.value?.meta.receivedAt
            "
            @retry="overview.refresh()"
          />
          <template v-if="overview.data.value"
            ><div class="overview-total">
              <span>纳管设备</span><strong>{{ overview.data.value.total }}<small>台</small></strong>
            </div>
            <dl class="overview-states">
              <div>
                <dt><i class="state-indicator online"></i>在线</dt>
                <dd>{{ overview.data.value.online }}</dd>
              </div>
              <div>
                <dt><i class="state-indicator offline"></i>离线</dt>
                <dd>{{ overview.data.value.offline }}</dd>
              </div>
              <div>
                <dt><i class="state-indicator"></i>未知</dt>
                <dd>{{ overview.data.value.unknown }}</dd>
              </div>
              <div>
                <dt>数据陈旧</dt>
                <dd>{{ overview.data.value.stale }}</dd>
              </div>
              <div>
                <dt>健康异常</dt>
                <dd>{{ overview.data.value.abnormal ?? '待核对' }}</dd>
              </div>
            </dl>
          </template>
          <p class="video-muted overview-note">
            在线不代表录像业务正常。设备观测时间与页面快照时间分别核查。
          </p>
        </section>
        <section class="workbench-guide">
          <Radio :size="18" />
          <h3>处置有据可循</h3>
          <p>先核查观测，再研判故障。完成维修并独立验收后，核查关闭条件。</p>
          <RouterLink to="/scenarios">查看设备接入说明<ArrowUpRight :size="14" /></RouterLink>
        </section>
      </aside>
    </div>
  </div>
</template>
