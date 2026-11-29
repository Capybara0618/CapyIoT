<script setup lang="ts">
import { onMounted } from 'vue'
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
    read: review,
    permission: 'incident.read',
    path: '/alarms',
    action: '查看并研判',
  },
  {
    title: '待派工',
    read: dispatch,
    permission: 'workorder.read',
    path: '/workorders',
    action: '安排维修',
  },
  {
    title: '待独立验收',
    read: acceptance,
    permission: 'workorder.read',
    path: '/workorders',
    action: '查看进度',
  },
  {
    title: '待核查关闭',
    read: closure,
    permission: 'incident.read',
    path: '/alarms',
    action: '核查关闭条件',
  },
]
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
    <PageHeader><button @click="refresh">刷新概览</button></PageHeader>
    <p v-if="route.query.notice === 'access-denied'" class="video-notice" role="status">
      原目标页面不在当前权限范围内，已返回工作台。
    </p>
    <p class="video-muted">
      {{ me?.displayName }}，先处理需要你决策的事情。维修与独立验收由相应人员执行。
    </p>
    <section v-if="me?.roleCodes.includes('SYS_ADMIN')" class="video-panel">
      <h2>平台管理</h2>
      <p>查看园区业务需另行授予对应角色和数据范围。</p>
      <RouterLink to="/administration">管理用户与授权</RouterLink>
    </section>
    <div class="video-metrics">
      <section
        v-for="group in groups.filter((g) => me?.permissionCodes.includes(g.permission))"
        :key="group.title"
        class="video-metric"
      >
        <span>{{ group.title }}</span><strong>{{ group.read.data.value?.total ?? '—' }}</strong>
        <span class="video-muted">{{
          group.title === '待独立验收'
            ? '主管跟踪，验收人执行'
            : group.title === '待核查关闭'
              ? '候选任务，仍须核查权威条件'
              : '当前授权范围'
        }}</span>
      </section>
    </div>
    <div class="video-grid">
      <section
        v-for="group in groups.filter((g) => me?.permissionCodes.includes(g.permission))"
        :key="group.title"
        class="video-panel"
      >
        <div class="video-actions">
          <h2>{{ group.title }}</h2>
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
        <div
          v-for="item in group.read.data.value?.items"
          :key="String(recordId(item))"
          class="video-timeline"
        >
          <RouterLink :to="group.path + '?id=' + recordId(item)">{{ item.title }}</RouterLink>
          <div class="video-actions">
            <ValueBadge :value="item.status" /><span class="priority">{{ item.priority }}</span
            ><RouterLink :to="group.path + '?id=' + recordId(item)">{{ group.action }}</RouterLink>
          </div>
        </div>
        <RouterLink :to="group.path">查看全部{{ group.title }}</RouterLink>
      </section>
    </div>
    <section v-if="me?.permissionCodes.includes('device.read')" class="video-panel">
      <h2>设备概况</h2>
      <ReadState
        :status="overview.status.value"
        time-label="快照生成时间"
        :error="overview.error.value"
        :updated-at="
          overview.snapshot.value?.meta.generatedAt ?? overview.snapshot.value?.meta.receivedAt
        "
        @retry="overview.refresh()"
      />
      <div v-if="overview.data.value" class="video-toolbar">
        <span>纳管 {{ overview.data.value.total }}</span
        ><span>在线 {{ overview.data.value.online }}</span
        ><span>离线 {{ overview.data.value.offline }}</span
        ><span>未知 {{ overview.data.value.unknown }}</span
        ><span>数据陈旧 {{ overview.data.value.stale }}</span
        ><span>健康异常 {{ overview.data.value.abnormal ?? '待核对' }}</span>
      </div>
      <p class="video-muted">在线不代表录像业务正常。设备观测时间与页面快照时间分别核查。</p>
    </section>
  </div>
</template>
