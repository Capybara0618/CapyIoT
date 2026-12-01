<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import PageHeader from '../components/PageHeader.vue'
import ReadState from '../components/ReadState.vue'
import IssueDrawer from '../components/IssueDrawer.vue'
import TimeRangeFilter from '../components/TimeRangeFilter.vue'
import { Layers, MapPin, ChevronDown, RefreshCw, X } from 'lucide-vue-next'
import { loadMe, query, issueConditions, issueStages, type Issue, type Page, core } from '../video'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
import { usePageQuery } from '../composables/usePageQuery'
import { formatTime } from '../domain'
const route = useRoute(),
  url = usePageQuery(),
  page = ref(url.page.value)
const legacyStatus = String(route.query.status ?? '')
const filters = reactive({
  stage: String(
    route.query.stage ??
      (['CLOSED', 'REJECTED', 'NO_DISPATCH'].includes(legacyStatus)
        ? 'ENDED'
        : legacyStatus === 'PENDING_REVIEW'
          ? 'TODO'
          : 'ACTIVE'),
  ),
  priority: String(route.query.priority ?? ''),
  areaId: String(route.query.areaId ?? ''),
  deviceId: String(route.query.deviceId ?? ''),
  from: String(route.query.from ?? ''),
  to: String(route.query.to ?? ''),
})
const selectedKey = ref(
    String(route.query.issueKey ?? (route.query.id ? 'incident:' + route.query.id : '')),
  ),
  areas = ref<{ areaId: string; name: string }[]>([]),
  updated = ref('')
const read = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Issue>>(
      '/issues?' +
        query({
          ...filters,
          from: filters.from ? new Date(filters.from).toISOString() : undefined,
          to: filters.to ? new Date(filters.to).toISOString() : undefined,
          page: page.value,
          size: 20,
        }),
      { signal },
    ),
  (r) => !r.items.length,
)
const location = (issue: Issue) =>
  [...new Set(issue.devices.map((d) => d.areaPath || '位置待补充'))].join('、')
const nextLabels: Record<string, string> = {
  ARRANGE_REPAIR: '查看并处理',
  VIEW_WORKORDERS: '跟进维修',
  CONFIRM_END: '确认处理结果',
  RETRY_PROGRESS: '核对进度',
  HISTORY: '查看记录',
}
let timer: ReturnType<typeof setTimeout> | undefined
async function refresh(reset = false) {
  if (read.loading.value && !reset) return
  await read.refresh(reset)
  if (!read.error.value) updated.value = new Date().toLocaleTimeString()
  schedule()
}
function schedule() {
  clearTimeout(timer)
  if (!document.hidden && !selectedKey.value) timer = setTimeout(() => void refresh(), 15000)
}
function visibility() {
  if (!document.hidden && !selectedKey.value) void refresh()
  else clearTimeout(timer)
}
async function apply(next = 1) {
  page.value = next
  await url.update({ ...filters, page: next, status: null })
  await refresh(true)
}
function setRange(range: { from: string; to: string }) {
  Object.assign(filters, range)
  void apply()
}
function clearDevice() {
  filters.deviceId = ''
  void apply()
}
function setStage(stage: string) {
  filters.stage = stage
  void apply()
}
async function open(key: string) {
  selectedKey.value = key
  clearTimeout(timer)
  await url.update({ issueKey: key, id: null })
}
async function close() {
  selectedKey.value = ''
  await url.update({ issueKey: null, id: null })
  void refresh()
}
async function changed(key: string) {
  await open(key)
  await refresh()
}
watch(
  () => [route.query.issueKey, route.query.id],
  (key) => {
    const next =
      typeof key[0] === 'string' ? key[0] : typeof key[1] === 'string' ? 'incident:' + key[1] : ''
    if (next !== selectedKey.value) {
      selectedKey.value = next
      if (next) clearTimeout(timer)
      else schedule()
    }
  },
)
const total = computed(() => read.data.value?.total ?? 0)
onMounted(async () => {
  await loadMe()
  void core<{ areaId: string; name: string }[]>('/areas')
    .then((r) => (areas.value = r))
    .catch(() => {})
  document.addEventListener('visibilitychange', visibility)
  await refresh()
})
onBeforeUnmount(() => {
  clearTimeout(timer)
  document.removeEventListener('visibilitychange', visibility)
})
</script>
<template>
  <div class="video-page issue-page">
    <PageHeader />
    <section class="video-panel queue-panel">
      <div class="queue-tabs" role="group" aria-label="处理阶段">
        <button
          v-for="(name, key) in issueStages"
          :key="key"
          :class="{ active: filters.stage === key }"
          :aria-pressed="filters.stage === key"
          @click="setStage(String(key))"
        >
          {{ name
          }}<span v-if="filters.stage === key && read.data.value" class="queue-tab-count">{{
            total
          }}</span>
        </button>
      </div>
      <div class="queue-toolbar" role="group" aria-label="异常筛选">
        <label class="queue-select">
          <Layers :size="16" aria-hidden="true" />
          <select
            v-model="filters.priority"
            :class="{ selected: filters.priority }"
            aria-label="优先级"
            @change="apply()"
          >
            <option value="">全部优先级</option>
            <option v-for="p in ['P1', 'P2', 'P3', 'P4']" :key="p">{{ p }}</option></select
          ><ChevronDown :size="14" aria-hidden="true" />
        </label>
        <label class="queue-select area">
          <MapPin :size="16" aria-hidden="true" />
          <select
            v-model="filters.areaId"
            :class="{ selected: filters.areaId }"
            aria-label="区域"
            @change="apply()"
          >
            <option value="">全部区域</option>
            <option v-for="area in areas" :key="area.areaId" :value="area.areaId">
              {{ area.name }}
            </option></select
          ><ChevronDown :size="14" aria-hidden="true" />
        </label>
        <TimeRangeFilter :from="filters.from" :to="filters.to" @change="setRange" />
        <span v-if="filters.deviceId" class="queue-scope-chip"
          >当前设备<button aria-label="取消设备筛选" @click="clearDevice"><X :size="13" /></button
        ></span>
        <div class="queue-toolbar-meta">
          <time v-if="updated">更新于 {{ updated }}</time>
          <button
            class="queue-icon-button"
            aria-label="刷新异常"
            title="刷新"
            :disabled="read.loading.value"
            @click="refresh()"
          >
            <RefreshCw :size="17" />
          </button>
        </div>
      </div>
      <ReadState :status="read.status.value" :error="read.error.value" @retry="refresh()" />
      <div v-if="read.data.value?.items.length" class="video-table-wrap">
        <table class="video-table issue-table queue-table">
          <thead>
            <tr>
              <th>现象与位置</th>
              <th>设备现状</th>
              <th>处理进度</th>
              <th>优先级</th>
              <th>发现时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="issue in read.data.value.items" :key="issue.issueKey">
              <td>
                <strong class="queue-title">{{ issue.title }}</strong>
                <span class="queue-subtitle">{{ location(issue) }}</span>
                <span class="queue-subtitle"
                  >{{ issue.devices[0]?.name
                  }}<template v-if="issue.affectedCount > 1">
                    等 {{ issue.affectedCount }} 台</template
                  ></span
                >
              </td>
              <td>
                <span :class="['issue-condition', issue.currentCondition.toLowerCase()]">{{
                  issueConditions[issue.currentCondition]
                }}</span>
              </td>
              <td>
                <span class="issue-stage" :data-stage="issue.stage">{{
                  issueStages[issue.stage]
                }}</span>
              </td>
              <td>
                <span class="priority" :class="{ urgent: issue.priority === 'P1' }">{{
                  issue.priority
                }}</span>
              </td>
              <td>{{ formatTime(issue.openedAt) }}</td>
              <td>
                <button class="link" @click="open(issue.issueKey)">
                  {{ nextLabels[issue.nextAction] ?? '查看详情' }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav class="video-pager" aria-label="异常分页">
        <span>共 {{ total }} 项</span
        ><button :disabled="page <= 1 || read.loading.value" @click="apply(page - 1)">上一页</button
        ><span>{{ page }}</span
        ><button :disabled="page * 20 >= total || read.loading.value" @click="apply(page + 1)">
          下一页
        </button>
      </nav>
    </section>
    <IssueDrawer
      v-if="selectedKey"
      :key="selectedKey"
      :issue-key="selectedKey"
      @close="close"
      @changed="changed"
    />
  </div>
</template>
<style>
.issue-row-meta {
  display: block;
  color: var(--muted, #718096);
  font-size: 13px;
  margin-top: 8px;
}
.issue-location {
  display: block;
  max-width: 320px;
  line-height: 1.6;
}
.issue-status-line {
  display: flex;
  align-items: center;
  gap: 18px;
  margin: 12px 0 20px;
}
.issue-stage {
  display: inline-flex;
  padding: 5px 10px;
  border-radius: 7px;
  background: #fff2df;
  color: #986514;
  white-space: nowrap;
}
.issue-stage[data-stage='IN_PROGRESS'] {
  background: #edf1fb;
  color: #4565c3;
}
.issue-stage[data-stage='WAITING_CONFIRM'] {
  background: #e9f5ee;
  color: #327755;
}
.issue-stage[data-stage='ENDED'] {
  background: #f0f2f5;
  color: #718096;
}
.issue-condition {
  white-space: nowrap;
  color: #986514;
}
.issue-condition.healthy {
  color: #327755;
}
.issue-condition.unknown {
  color: #718096;
}
.issue-impact {
  font-size: 15px;
  line-height: 1.8;
  color: var(--muted, #718096);
}
.issue-detail-section {
  padding: 22px 0;
  border-top: 1px solid var(--border, #e0e6ef);
}
.issue-detail-section h3 {
  font-size: 16px;
  margin: 0 0 16px;
}
.issue-detail-section summary {
  cursor: pointer;
  font-weight: 600;
}
.issue-device-list,
.issue-history {
  list-style: none;
  padding: 0;
  margin: 12px 0 0;
}
.issue-device-list li {
  display: flex;
  justify-content: space-between;
  gap: 20px;
  padding: 12px 0;
}
.issue-device-list li span,
.issue-history span {
  font-size: 13px;
  color: var(--muted, #718096);
}
.issue-history li {
  padding: 16px 0;
}
.issue-history p {
  line-height: 1.7;
}
.issue-main-actions {
  margin: 24px 0;
}
.issue-action-form {
  padding: 20px 0;
}
.issue-ack {
  display: flex !important;
  align-items: flex-start;
  gap: 10px;
  line-height: 1.7;
}
.issue-ack input {
  width: auto !important;
  margin-top: 6px;
}
.issue-technical {
  color: var(--muted, #718096);
  overflow-wrap: anywhere;
}
.issue-updated {
  font-size: 13px;
  color: var(--muted, #718096);
}
</style>
