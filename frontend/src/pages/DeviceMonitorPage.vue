<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Plus,
  Search,
  Crosshair,
  Settings2,
  RefreshCw,
  ChevronRight,
  Activity,
  Wrench,
  ArrowUpRight,
} from 'lucide-vue-next'
import PageHeader from '../components/PageHeader.vue'
import ReadState from '../components/ReadState.vue'
import MonitorAreaTree from '../components/MonitorAreaTree.vue'
import DeviceMonitorGraph from '../components/DeviceMonitorGraph.vue'
import DeviceMonitorVideo from '../components/DeviceMonitorVideo.vue'
import DeviceSourceBadge from '../components/DeviceSourceBadge.vue'
import DeviceMonitorInspector from '../components/DeviceMonitorInspector.vue'
import ValueBadge from '../components/ValueBadge.vue'
import { useScopedRead } from '../composables/useScopedRead'
import { usePageQuery } from '../composables/usePageQuery'
import { scopedSnapshot } from '../scopedReads'
import { currentParkId } from '../authorization'
import { taskRole } from '../rolePresentation'
import { allowed, loadMe, me, label, query, type Area, type Device } from '../video'
import { changedDevices, type MonitorSnapshot, type MonitorChange } from '../deviceMonitor'

type Summary = {
  total: number
  online: number
  offline: number
  unknown: number
  stale: number
  abnormal: number | null
}
const route = useRoute(),
  router = useRouter(),
  url = usePageQuery(),
  canManage = allowed('device.manage'),
  canRelations = allowed('topology.manage')
const taskDevices = computed(() => taskRole(me.value?.roleCodes ?? []) === 'REPAIR_TECH')
const viewMode = (value: unknown) => (value === 'list' || value === 'video' ? value : 'topology')
const mode = ref(viewMode(route.query.view)),
  kind = ref(
    ['NETWORK', 'POWER', 'VIDEO'].includes(String(route.query.kind))
      ? String(route.query.kind)
      : 'NETWORK',
  )
const filters = reactive({
  areaId: String(route.query.areaId ?? ''),
  keyword: String(route.query.keyword ?? ''),
  deviceType: String(route.query.deviceType ?? ''),
  connectivityStatus: String(route.query.connectivityStatus ?? ''),
})
const viewDeviceType = computed({
  get: () => (mode.value === 'video' ? 'IPC' : filters.deviceType),
  set: (value: string) => {
    filters.deviceType = value
  },
})
const draftKeyword = ref(filters.keyword),
  page = ref(url.page.value),
  selectedId = ref(String(route.query.id ?? route.query.deviceId ?? ''))
const contextId = ref(
    route.query.context === 'true' ? String(route.query.deviceId ?? selectedId.value) : '',
  ),
  auto = ref(true),
  revision = ref(0),
  changed = ref<string[]>([]),
  heartbeat = ref<string[]>([]),
  changes = ref<MonitorChange[]>([])
const graphRef = ref<InstanceType<typeof DeviceMonitorGraph> | null>(null)
const collapseAreas = ref(false),
  motion = ref(true),
  feedFailed = ref(false)
const overviewMode = computed(
  () =>
    mode.value === 'topology' &&
    !contextId.value &&
    !filters.areaId &&
    !filters.keyword &&
    !filters.deviceType &&
    !filters.connectivityStatus,
)
const areas = useScopedRead((signal) => scopedSnapshot<Area[]>('/areas', { signal }))
const summary = useScopedRead((signal) => scopedSnapshot<Summary>('/devices/summary', { signal }))
const monitor = useScopedRead(
  (signal) =>
    scopedSnapshot<MonitorSnapshot>(
      '/topology/monitor?' +
        query(
          overviewMode.value
            ? { overview: 'true' }
            : contextId.value
              ? { deviceId: contextId.value }
              : {
                  ...filters,
                  ...(mode.value === 'video' ? { deviceType: 'IPC' } : {}),
                  page: page.value,
                  size: mode.value === 'list' ? 20 : 40,
                },
        ),
      { signal },
    ),
  (r) => !r.nodes.length,
)
const noAssignedDevices = computed(
  () =>
    taskDevices.value &&
    ['ready', 'refreshing'].includes(summary.status.value) &&
    !summary.snapshot.value?.meta.stale &&
    summary.data.value?.total === 0 &&
    ['empty', 'refreshing'].includes(monitor.status.value) &&
    monitor.data.value?.nodes.length === 0 &&
    !monitor.snapshot.value?.meta.stale &&
    !selectedId.value &&
    !contextId.value,
)
async function resetFilters() {
  Object.assign(filters, { areaId: '', keyword: '', deviceType: '', connectivityStatus: '' })
  draftKeyword.value = ''
  await search()
}
const scopeKey = computed(() =>
  JSON.stringify([
    currentParkId.value,
    filters,
    contextId.value,
    page.value,
    mode.value,
    overviewMode.value,
  ]),
)
let previous: Device[] = [],
  previousKey = '',
  timer: ReturnType<typeof setTimeout> | undefined,
  flash: ReturnType<typeof setTimeout> | undefined,
  closed = false,
  failures = 0
const selectedArea = computed(
  () =>
    areas.data.value?.find((a) => a.areaId === filters.areaId)?.name ??
    (taskDevices.value ? '全部任务设备' : '全部授权区域'),
)
const lastSync = computed(() =>
  monitor.snapshot.value?.meta.receivedAt
    ? new Date(monitor.snapshot.value.meta.receivedAt).toLocaleTimeString('zh-CN', {
        hour12: false,
      })
    : '—',
)
const syncText = computed(() =>
  !auto.value
    ? '已暂停'
    : documentHidden.value
      ? '后台暂停'
      : monitor.error.value || monitor.status.value === 'stale'
        ? '更新中断'
        : monitor.loading.value
          ? '正在同步'
          : monitor.data.value
            ? '自动更新'
            : '等待同步',
)
const documentHidden = ref(document.hidden)
const motionActive = computed(
  () =>
    motion.value &&
    auto.value &&
    !documentHidden.value &&
    !feedFailed.value &&
    !monitor.error.value &&
    ['ready', 'refreshing'].includes(monitor.status.value),
)
watch(monitor.snapshot, (snapshot) => {
  if (!snapshot) {
    previous = []
    previousKey = ''
    return
  }
  feedFailed.value = snapshot.meta.stale
  const current = snapshot.data.nodes
  clearTimeout(flash)
  if (previousKey === scopeKey.value) {
    const found = changedDevices(previous, current, snapshot.meta.receivedAt)
    changed.value = [...new Set(found.map((c) => c.deviceId))]
    heartbeat.value = current
      .filter((d) => {
        const old = previous.find((o) => o.deviceId === d.deviceId)
        return (
          old?.lastHeartbeatReceivedAt &&
          d.lastHeartbeatReceivedAt &&
          Date.parse(d.lastHeartbeatReceivedAt) > Date.parse(old.lastHeartbeatReceivedAt)
        )
      })
      .map((d) => d.deviceId)
    changes.value = [...found, ...changes.value].slice(0, 6)
  } else {
    changes.value = []
    changed.value = []
    heartbeat.value = []
  }
  previous = current
  previousKey = scopeKey.value
  flash = setTimeout(() => {
    changed.value = []
    heartbeat.value = []
  }, 1600)
})
watch(monitor.error, (error) => {
  if (error) feedFailed.value = true
})
function schedule() {
  clearTimeout(timer)
  if (!closed && auto.value && !document.hidden)
    timer = setTimeout(() => void refresh(), Math.min(30000, 5000 * Math.max(1, failures + 1)))
}
async function refresh(reset = false) {
  clearTimeout(timer)
  if (monitor.loading.value && !reset) {
    schedule()
    return
  }
  try {
    await Promise.allSettled([monitor.refresh(reset), summary.refresh()])
    if (closed) return
    failures = monitor.error.value ? failures + 1 : 0
    if (monitor.data.value && !monitor.error.value) revision.value++
  } finally {
    schedule()
  }
}
async function syncQuery() {
  await url.update({
    ...filters,
    page: page.value,
    view: mode.value,
    kind: kind.value,
    id: selectedId.value,
    context: contextId.value ? 'true' : null,
    deviceId: contextId.value || null,
  })
}
async function search() {
  page.value = 1
  contextId.value = ''
  selectedId.value = ''
  filters.keyword = draftKeyword.value.trim()
  await syncQuery()
  void refresh(true)
}
function filterConnectivity(value: string) {
  filters.connectivityStatus = filters.connectivityStatus === value ? '' : value
  void search()
}
function changeKind(value: string) {
  kind.value = value
  void syncQuery()
}
async function areaSelect(id: string) {
  collapseAreas.value = false
  filters.areaId = id
  await search()
}
async function changeView(value: 'topology' | 'list' | 'video') {
  mode.value = value
  page.value = 1
  await syncQuery()
  void refresh(true)
}
async function nextPage(value: number) {
  page.value = value
  selectedId.value = ''
  await syncQuery()
  void refresh(true)
}
async function selectDevice(id: string) {
  selectedId.value = id
  await syncQuery()
}
async function previewDevice(id: string) {
  selectedId.value = id
  mode.value = 'video'
  page.value = 1
  await syncQuery()
  void refresh(true)
}
async function closeInspector() {
  selectedId.value = ''
  await syncQuery()
}
async function showContext(id: string) {
  contextId.value = id
  selectedId.value = id
  page.value = 1
  await syncQuery()
  void refresh(true)
}
async function clearContext() {
  contextId.value = ''
  page.value = 1
  await syncQuery()
  void refresh(true)
}
function toggleAuto() {
  auto.value = !auto.value
  if (auto.value) void refresh()
  else clearTimeout(timer)
}
function visibility() {
  documentHidden.value = document.hidden
  if (document.hidden) clearTimeout(timer)
  else if (auto.value) void refresh()
}
function manage(id?: string) {
  void router.push({ path: '/devices/manage', query: id ? { id } : { register: 'true' } })
}
watch(
  () => route.query,
  (queryValue) => {
    selectedId.value = String(queryValue.id ?? '')
    const nextMode = viewMode(queryValue.view)
    const nextContext =
      queryValue.context === 'true' ? String(queryValue.deviceId ?? queryValue.id ?? '') : ''
    const values = {
      areaId: String(queryValue.areaId ?? ''),
      keyword: String(queryValue.keyword ?? ''),
      deviceType: String(queryValue.deviceType ?? ''),
      connectivityStatus: String(queryValue.connectivityStatus ?? ''),
    }
    const nextPageValue = Math.max(1, Number.parseInt(String(queryValue.page ?? '1')) || 1)
    if (
      JSON.stringify([values, nextContext, nextMode, nextPageValue]) !==
      JSON.stringify([{ ...filters }, contextId.value, mode.value, page.value])
    ) {
      Object.assign(filters, values)
      draftKeyword.value = values.keyword
      contextId.value = nextContext
      mode.value = nextMode
      page.value = nextPageValue
      void refresh(true)
    }
    if (['NETWORK', 'POWER', 'VIDEO'].includes(String(queryValue.kind)))
      kind.value = String(queryValue.kind)
  },
)
onMounted(() => {
  document.addEventListener('visibilitychange', visibility)
  void loadMe()
    .then(() => {
      void areas.refresh()
      return refresh()
    })
    .catch(() => schedule())
})
onBeforeUnmount(() => {
  closed = true
  clearTimeout(timer)
  clearTimeout(flash)
  document.removeEventListener('visibilitychange', visibility)
})
</script>
<template>
  <div class="video-page device-monitor-page">
    <PageHeader :title="taskDevices ? '任务设备' : undefined"
      ><div class="monitor-sync" role="status">
        <i
          class="monitor-sync-dot"
          :class="{ live: auto && !documentHidden && !monitor.error.value && !!monitor.data.value }"
        ></i
        ><span>{{ syncText }}</span
        ><button
          role="switch"
          :aria-checked="auto"
          aria-label="自动更新设备状态"
          class="monitor-switch"
          @click="toggleAuto"
        >
          <span></span></button
        ><time v-if="monitor.data.value" :title="'页面最近同步时间'">{{ lastSync }}</time>
      </div>
      <button :disabled="monitor.loading.value" @click="refresh()">
        <RefreshCw :size="14" />刷新</button
      ><button v-if="canManage" class="primary" @click="manage()">
        <Plus :size="15" />登记设备
      </button></PageHeader
    >
    <section
      v-if="noAssignedDevices"
      class="video-panel task-devices-empty"
      aria-labelledby="task-devices-empty-title"
    >
      <span class="task-devices-empty-icon"><Wrench :size="28" /></span>
      <h2 id="task-devices-empty-title">暂无分派设备</h2>
      <p>接到维修任务后，可在这里查看设备状态、位置和相关异常。</p>
      <RouterLink class="task-devices-empty-link" to="/workorders"
        >查看我的维修<ArrowUpRight :size="16"
      /></RouterLink>
    </section>
    <section
      v-if="!noAssignedDevices"
      class="monitor-metrics"
      :aria-label="taskDevices ? '我的任务设备概况' : '当前园区设备概况'"
    >
      <div class="monitor-metric-total">
        <span>{{ taskDevices ? '任务设备' : '纳管设备' }}</span><strong>{{
          summary.data.value?.total ?? '—'
        }}</strong>
      </div>
      <button
        v-for="item in [
          { key: 'online', title: '在线', value: 'ONLINE' },
          { key: 'offline', title: '离线', value: 'OFFLINE' },
          { key: 'unknown', title: '未知', value: 'UNKNOWN' },
        ]"
        :key="item.key"
        :aria-pressed="filters.connectivityStatus === item.value"
        @click="filterConnectivity(item.value)"
      >
        <i class="monitor-status-dot" :class="item.key"></i>{{ item.title
        }}<strong>{{
          summary.data.value?.[item.key as 'online' | 'offline' | 'unknown'] ?? '—'
        }}</strong>
      </button>
      <div>
        <i class="monitor-status-dot warning"></i>健康异常<strong>{{
          summary.data.value?.abnormal ?? '待核对'
        }}</strong>
      </div>
      <span class="monitor-metric-scope">{{ taskDevices ? '我的维修任务' : '当前园区' }}</span>
    </section>
    <ReadState
      v-if="summary.error.value"
      :status="summary.status.value"
      :error="summary.error.value"
      @retry="summary.refresh()"
    />
    <div
      v-if="!noAssignedDevices"
      class="monitor-workspace"
      :class="{ 'has-inspector': !!selectedId && mode !== 'video' }"
    >
      <aside class="monitor-navigator">
        <form class="monitor-search" @submit.prevent="search">
          <label
            ><Search :size="15" /><input
              v-model="draftKeyword"
              aria-label="搜索设备"
              placeholder="名称或资产编号" /></label
          ><button type="submit" class="link" aria-label="查询设备">
            <ChevronRight :size="17" />
          </button>
        </form>
        <h2>区域</h2>
        <ReadState
          :status="areas.status.value"
          :error="areas.error.value"
          @retry="areas.refresh()"
        /><MonitorAreaTree
          :areas="areas.data.value ?? []"
          :all-label="taskDevices ? '全部任务设备' : undefined"
          :selected="filters.areaId"
          @select="areaSelect"
        />
        <h3>设备类型</h3>
        <select
          v-model="viewDeviceType"
          :disabled="mode === 'video'"
          aria-label="设备类型"
          @change="search"
        >
          <option value="">全部类型</option>
          <option value="IPC">摄像机</option>
          <option value="SWITCH">交换机</option>
          <option value="NVR">录像存储</option></select
        ><label class="monitor-status-select"
          >连接状态<select
            v-model="filters.connectivityStatus"
            aria-label="连接状态"
            @change="search"
          >
            <option value="">全部连接状态</option>
            <option value="ONLINE">在线</option>
            <option value="OFFLINE">离线</option>
            <option value="UNKNOWN">未知</option>
          </select></label
        >
        <div class="monitor-management">
          <RouterLink v-if="canManage" to="/devices/manage"
            ><Settings2 :size="14" />资产与区域维护</RouterLink
          ><RouterLink
            v-if="canRelations"
            :to="
              '/devices/relations' +
              (selectedId ? '?deviceId=' + encodeURIComponent(selectedId) : '')
            "
            ><Settings2 :size="14" />关系与点位维护</RouterLink
          >
        </div>
      </aside>
      <main class="monitor-center">
        <div class="monitor-toolbar">
          <div class="monitor-view-switch" role="group" aria-label="设备视图">
            <button :class="{ active: mode === 'topology' }" @click="changeView('topology')">
              拓扑</button
            ><button :class="{ active: mode === 'list' }" @click="changeView('list')">列表</button
            ><button :class="{ active: mode === 'video' }" @click="changeView('video')">
              实时视频
            </button>
          </div>
          <div
            v-if="mode === 'topology'"
            class="monitor-kind-switch"
            role="group"
            aria-label="关系类型"
          >
            <button
              v-for="k in ['NETWORK', 'POWER', 'VIDEO']"
              :key="k"
              :class="{ active: kind === k }"
              @click="changeKind(k)"
            >
              {{ { NETWORK: '网络', POWER: '供电', VIDEO: '视频' }[k] }}
            </button>
          </div>
          <button v-if="mode === 'topology'" class="monitor-locate" @click="graphRef?.locate()">
            <Crosshair :size="15" />定位异常
          </button>
          <div v-if="mode === 'topology'" class="monitor-display-options">
            <label><input v-model="collapseAreas" type="checkbox" />区域折叠</label
            ><button
              :aria-pressed="motion"
              class="link"
              title="在线状态动效，仅为运行状态示意，不代表实时流量；同步暂停或数据过期时停止。"
              @click="motion = !motion"
            >
              状态动效 {{ motion ? '开' : '关' }}
            </button>
          </div>
        </div>
        <div class="monitor-scope-line">
          <span
            >{{ contextId ? '设备关联视图' : selectedArea }} ·
            {{ monitor.data.value?.nodes.length ?? '—' }} 台</span
          ><button v-if="contextId" class="link" @click="clearContext">返回区域视图</button
          ><span v-else>{{
            mode === 'video'
              ? '按区域查看摄像机 · 真实设备支持实时预览'
              : overviewMode
                ? taskDevices
                  ? '任务设备 · 已登记关系'
                  : '授权园区总览 · 已登记关系'
                : '仅显示本页设备间的已登记关系'
          }}</span>
        </div>
        <p
          v-if="collapseAreas && (monitor.data.value?.nodes.length ?? 0) > 16"
          class="monitor-group-note"
        >
          当前视图已按安装区域折叠。取消勾选可查看设备拓扑。
        </p>
        <p v-if="monitor.data.value?.nodesTruncated" class="video-notice">
          已展示 {{ monitor.data.value.nodes.length }} /
          {{ monitor.data.value.total }} 台，请选择楼栋或楼层查看其余设备。
        </p>
        <div
          v-if="taskDevices && monitor.status.value === 'empty'"
          class="monitor-empty task-devices-filter-empty"
        >
          <p>暂无匹配的任务设备</p>
          <button
            v-if="
              filters.areaId || filters.keyword || filters.deviceType || filters.connectivityStatus
            "
            @click="resetFilters"
          >
            清除筛选
          </button>
        </div>
        <ReadState
          v-else
          :status="monitor.status.value"
          :error="monitor.error.value"
          @retry="refresh()"
        />
        <p v-if="monitor.data.value?.relationsTruncated" class="video-notice">
          关系范围不完整，请缩小区域或进入设备关系维护核查。
        </p>
        <DeviceMonitorVideo
          v-if="mode === 'video' && monitor.data.value"
          :devices="monitor.data.value.nodes"
          :selected-id="selectedId"
          :revision="revision"
          @select="selectDevice"
        />
        <DeviceMonitorGraph
          v-if="mode === 'topology' && monitor.data.value?.nodes.length"
          ref="graphRef"
          :devices="monitor.data.value.nodes"
          :relations="monitor.data.value.relations"
          :kind="kind"
          :selected-id="selectedId"
          :changed="changed"
          :heartbeat="heartbeat"
          :group-areas="collapseAreas"
          :motion="motionActive"
          :areas="areas.data.value ?? []"
          @select="selectDevice"
          @area="areaSelect"
        />
        <div
          v-else-if="mode === 'list' && monitor.data.value?.nodes.length"
          class="monitor-list-wrap"
        >
          <table class="video-table monitor-list">
            <thead>
              <tr>
                <th>设备 / 资产编号</th>
                <th>位置</th>
                <th>连接</th>
                <th>业务健康</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="d in monitor.data.value.nodes"
                :key="d.deviceId"
                :class="{ 'node-changed': changed.includes(d.deviceId) }"
              >
                <td>
                  <strong>{{ d.name }}</strong><small>{{ d.assetCode }}</small>
                  <DeviceSourceBadge :device="d" />
                </td>
                <td>{{ d.areaName }}</td>
                <td><ValueBadge :value="d.connectivityStatus" /></td>
                <td>
                  {{ d.healthAvailability === 'AVAILABLE' ? label(d.healthStatus) : '待核查' }}
                </td>
                <td>
                  <button class="link" @click="selectDevice(d.deviceId)">详情</button>
                  <button
                    v-if="d.deviceType === 'IPC'"
                    class="link"
                    @click="previewDevice(d.deviceId)"
                  >
                    实时视频
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="!monitor.data.value && monitor.status.value === 'idle'" class="monitor-empty">
          正在准备监控视图
        </div>
        <nav
          v-if="monitor.data.value && !contextId && !overviewMode"
          class="monitor-pager"
          aria-label="设备监控分页"
        >
          <span>共 {{ monitor.data.value.total }} 台 · 第 {{ page }} 页</span
          ><button :disabled="page <= 1 || monitor.loading.value" @click="nextPage(page - 1)">
            上一页</button
          ><button
            :disabled="
              page * monitor.data.value.size >= monitor.data.value.total || monitor.loading.value
            "
            @click="nextPage(page + 1)"
          >
            下一页
          </button>
        </nav>
      </main>
      <DeviceMonitorInspector
        v-if="selectedId && mode !== 'video'"
        :key="selectedId"
        :device-id="selectedId"
        :revision="revision"
        @close="closeInspector"
        @context="showContext"
        @manage="manage"
        @preview="previewDevice"
      />
    </div>
    <section v-if="changes.length" class="monitor-recent" aria-label="本页最近观测变化">
      <h2><Activity :size="15" />最近变化</h2>
      <span
        v-for="(change, index) in changes.slice(0, 2)"
        :key="change.deviceId + change.at + index"
        ><time>{{ new Date(change.at).toLocaleTimeString('zh-CN', { hour12: false }) }}</time
        >{{ change.name }}<span>{{ label(change.from) }} → {{ label(change.to) }}</span></span
      >
    </section>
  </div>
</template>
<style src="../device-monitor.css"></style>
