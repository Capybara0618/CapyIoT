<script setup lang="ts">
import { computed, nextTick, onMounted, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Network,
  List,
  Video,
  Server,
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
import DeviceMonitorInspector from '../components/DeviceMonitorInspector.vue'
import ValueBadge from '../components/ValueBadge.vue'
import { useScopedRead } from '../composables/useScopedRead'
import { usePageQuery } from '../composables/usePageQuery'
import { scopedSnapshot } from '../scopedReads'
import { currentParkId } from '../authorization'
import { taskRole } from '../rolePresentation'
import { allowed, loadMe, me, label, query, type Area, type Device } from '../video'
import { cameraSignal, useCameraClock } from '../composables/useCameraSignal'
import { changedDevices, type MonitorSnapshot, type MonitorChange } from '../deviceMonitor'

type Summary = {
  total: number
  online: number
  offline: number
  unknown: number
  stale: number
  abnormal: number | null
  healthUnknown?: number | null
}
const route = useRoute(),
  router = useRouter(),
  url = usePageQuery(),
  canManage = allowed('device.manage'),
  canRelations = allowed('topology.manage')
const taskDevices = computed(() => taskRole(me.value?.roleCodes ?? []) === 'REPAIR_TECH')
const filtersOpen = ref(false)
const workspace = ref<HTMLElement>()
let lastSelection: HTMLElement | undefined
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
const inspectorRef = ref<InstanceType<typeof DeviceMonitorInspector> | null>(null)
// List snapshots can omit camera observations. Overlay only the selected device's
// authorized reading, without replacing its connectivity or a newer sample.
const visibleDevices = computed(() => {
  const nodes = monitor.data.value?.nodes ?? []
  const detail = inspectorRef.value?.inspection
  if (
    !detail ||
    detail.deviceId !== selectedId.value ||
    detail.managedSource !== 'HIKVISION' ||
    !detail.cameraObservation
  )
    return nodes
  const sample = detail.cameraObservation
  return nodes.map((d) => {
    if (
      d.deviceId !== detail.deviceId ||
      (d.cameraObservation &&
        Date.parse(d.cameraObservation.checkedAt) >= Date.parse(sample.checkedAt))
    )
      return d
    return {
      ...d,
      managedSource: detail.managedSource,
      cameraObservation: sample,
      cameraConnection: detail.cameraConnection,
    }
  })
})
const clock = useCameraClock(() => visibleDevices.value)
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
  const narrow = mode.value !== 'video' && window.matchMedia('(max-width: 1100px)').matches
  if (narrow)
    lastSelection =
      document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  selectedId.value = id
  await syncQuery()
  if (narrow && selectedId.value === id) {
    await nextTick()
    const inspector = workspace.value?.querySelector<HTMLElement>('.monitor-inspector')
    inspector?.scrollIntoView({ block: 'start' })
    inspector?.querySelector<HTMLButtonElement>('header button')?.focus({ preventScroll: true })
  }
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
  await nextTick()
  if (window.matchMedia('(max-width: 1100px)').matches) {
    if (lastSelection?.isConnected && lastSelection !== document.body) lastSelection.focus()
    else workspace.value?.querySelector<HTMLButtonElement>('.monitor-view-switch .active')?.focus()
  }
  lastSelection = undefined
}
async function showContext(id: string) {
  contextId.value = id
  mode.value = 'topology'
  selectedId.value = window.matchMedia('(max-width:760px)').matches ? '' : id
  if (!selectedId.value) filtersOpen.value = false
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
          <span></span>
        </button>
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
      <div class="monitor-metric-total" title="不含已退役设备">
        <Server :size="20" /><span>{{ taskDevices ? '任务设备' : '设备总数' }}</span
        ><strong>{{ summary.data.value?.total ?? '—' }}</strong>
      </div>
      <button
        v-for="item in [
          { key: 'online', title: '在线', value: 'ONLINE' },
          { key: 'offline', title: '离线', value: 'OFFLINE' },
          { key: 'unknown', title: '连接未知', value: 'UNKNOWN' },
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
        <i class="monitor-status-dot warning"></i>监测异常<strong>{{
          summary.data.value?.abnormal ?? '待核对'
        }}</strong>
      </div>
      <div v-if="summary.data.value?.healthUnknown != null">
        <i class="monitor-status-dot"></i>健康待核实<strong>{{
          summary.data.value.healthUnknown
        }}</strong>
      </div>
      <span v-if="taskDevices" class="monitor-metric-scope">我的维修任务</span>
    </section>
    <ReadState
      v-if="summary.error.value || summary.status.value === 'stale'"
      :status="summary.status.value"
      :error="summary.error.value"
      @retry="summary.refresh()"
    />
    <div
      v-if="!noAssignedDevices"
      ref="workspace"
      class="monitor-workspace"
      :class="{ 'has-inspector': !!selectedId && mode !== 'video', 'is-video': mode === 'video' }"
    >
      <button
        class="monitor-filter-toggle"
        aria-controls="monitor-filters"
        :aria-expanded="filtersOpen"
        @click="filtersOpen = !filtersOpen"
      >
        <Search :size="15" />{{ filtersOpen ? '收起筛选' : '搜索与筛选' }}
      </button>
      <aside id="monitor-filters" class="monitor-navigator">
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
          :areas="(areas.data.value ?? []).filter((a) => a.status !== 'INACTIVE')"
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
      <section class="monitor-center" aria-label="监控视图">
        <div class="monitor-toolbar">
          <div class="monitor-view-switch" role="group" aria-label="设备视图">
            <button
              :aria-pressed="mode === 'topology'"
              :class="{ active: mode === 'topology' }"
              @click="changeView('topology')"
            >
              <Network :size="17" />拓扑</button
            ><button
              :aria-pressed="mode === 'list'"
              :class="{ active: mode === 'list' }"
              @click="changeView('list')"
            >
              <List :size="17" />列表</button
            ><button
              :aria-pressed="mode === 'video'"
              :class="{ active: mode === 'video' }"
              @click="changeView('video')"
            >
              <Video :size="17" />实时视频
            </button>
          </div>
        </div>
        <div v-if="mode === 'topology'" class="monitor-graph-tools">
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
              :aria-pressed="kind === k"
              @click="changeKind(k)"
            >
              {{ { NETWORK: '网络', POWER: '供电', VIDEO: '视频' }[k] }}
            </button>
          </div>
          <button v-if="mode === 'topology'" class="monitor-locate" @click="graphRef?.locate()">
            <Crosshair :size="15" />定位异常
          </button>
          <div v-if="mode === 'topology'" class="monitor-display-options">
            <label v-if="(monitor.data.value?.nodes.length ?? 0) > 16"
              ><input v-model="collapseAreas" type="checkbox" />区域折叠</label
            ><button
              :aria-pressed="motion"
              class="link"
              title="在线状态动效在同步暂停或数据过期时停止。"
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
          ><button v-if="contextId" class="link" @click="clearContext">返回区域视图</button>
        </div>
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
          :devices="visibleDevices"
          :relations="monitor.data.value.relations"
          :kind="kind"
          :now="clock"
          :selected-id="selectedId"
          :changed="changed"
          :heartbeat="heartbeat"
          :group-areas="collapseAreas"
          :motion="motionActive"
          :areas="(areas.data.value ?? []).filter((a) => a.status !== 'INACTIVE')"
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
                <th>运行状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="d in visibleDevices"
                :key="d.deviceId"
                :class="{ 'node-changed': changed.includes(d.deviceId) }"
              >
                <td>
                  <strong>{{ d.name }}</strong><small>{{ d.assetCode }}</small>
                </td>
                <td>{{ d.areaName }}</td>
                <td><ValueBadge :value="d.connectivityStatus" /></td>
                <td>
                  {{
                    d.healthAvailability === 'AVAILABLE' && d.healthStatus === 'FAULT'
                      ? label(d.healthStatus)
                      : (cameraSignal(d, clock)?.text ??
                        (d.healthAvailability === 'AVAILABLE' ? label(d.healthStatus) : '待核查'))
                  }}
                </td>
                <td>
                  <button class="link" @click="selectDevice(d.deviceId)">详情</button>
                  <button
                    v-if="d.deviceType === 'IPC' && d.managedSource === 'HIKVISION'"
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
      </section>
      <DeviceMonitorInspector
        v-if="selectedId && mode !== 'video'"
        :key="selectedId"
        ref="inspectorRef"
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
<style scoped>
.video-page .monitor-filter-toggle {
  display: none;
}
.monitor-metrics > div,
.video-page .monitor-metrics > button {
  padding-inline: clamp(8px, 1.2vw, 22px);
  gap: 8px;
}
.monitor-metrics > div:first-child {
  padding-left: 0;
}
.monitor-metrics > div:last-of-type {
  border-right: 0;
}
@media (max-width: 1100px) {
  .monitor-metrics {
    padding: 10px 12px;
    row-gap: 8px;
  }
  .monitor-metrics strong {
    font-size: 20px;
  }
}
@media (max-width: 760px) {
  .monitor-metrics {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .monitor-metrics > div,
  .video-page .monitor-metrics > button {
    padding: 0;
    border-right: 0;
    flex-direction: column;
    gap: 0;
    font-size: var(--type-list);
  }
  .monitor-metrics .monitor-status-dot {
    display: none;
  }
  .monitor-workspace,
  .monitor-workspace.has-inspector {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: auto;
    height: auto;
    min-height: 0;
  }
  .monitor-workspace.has-inspector .monitor-center {
    min-height: 0;
  }
  .monitor-graph-tools {
    margin-top: 10px;
    gap: 8px;
  }
  .monitor-graph-tools .monitor-display-options {
    flex-direction: row;
    gap: 18px;
    margin-left: 0;
  }
  .monitor-toolbar .monitor-view-switch {
    width: 100%;
  }
  .monitor-view-switch > button {
    flex: 1;
    white-space: nowrap;
  }
  .monitor-workspace .monitor-list-wrap {
    max-height: 60svh;
  }
  .video-page .monitor-filter-toggle {
    display: flex;
    margin: 12px 12px 0;
  }
  .monitor-filter-toggle[aria-expanded='false'] + .monitor-navigator {
    display: none;
  }
  .monitor-workspace .monitor-navigator {
    border-right: 0;
    border-bottom: 1px solid var(--border);
  }
  .monitor-workspace .monitor-pager {
    flex-wrap: wrap;
  }
}
</style>
