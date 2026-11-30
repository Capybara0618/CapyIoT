<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import PageHeader from '../components/PageHeader.vue'
import DetailDrawer from '../components/DetailDrawer.vue'
import ReadState from '../components/ReadState.vue'
import DevicePicker from '../components/DevicePicker.vue'
import ValueBadge from '../components/ValueBadge.vue'
import { core, label, loadMe, query, type Event, type Page } from '../video'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
import { usePageQuery } from '../composables/usePageQuery'
import { redactedPayload } from '../presentation'
import { formatTime } from '../domain'
const route = useRoute(),
  url = usePageQuery(),
  page = ref(url.page.value)
const filters = reactive({
  deviceId: String(route.query.deviceId ?? ''),
  eventType: String(route.query.eventType ?? ''),
  status: String(route.query.status ?? ''),
  from: String(route.query.from ?? ''),
  to: String(route.query.to ?? ''),
})
const selected = ref<Event | null>(null),
  error = ref(''),
  detailBusy = ref(false)
const list = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Event>>(
      '/events?' +
        query({
          ...filters,
          from: filters.from ? new Date(filters.from).toISOString() : undefined,
          to: filters.to ? new Date(filters.to).toISOString() : undefined,
          page: page.value,
        }),
      { signal },
    ),
  (r) => !r.items.length,
)
async function load(next = page.value) {
  page.value = next
  await url.update({ ...filters, page: next })
  await list.refresh()
}
let opening = 0
async function open(item: Event) {
  const current = ++opening
  detailBusy.value = true
  error.value = ''
  try {
    const value = await core<Event>('/events/' + encodeURIComponent(item.eventId))
    if (current === opening)
      selected.value = { ...value, deviceName: item.deviceName, assetCode: item.assetCode }
  } catch (e) {
    if (current === opening) error.value = (e as Error).message
  } finally {
    if (current === opening) detailBusy.value = false
  }
}
const resultText = (event: Event) =>
  event.processingStatus === 'IGNORED_STALE'
    ? '旧序号未覆盖设备当前状态'
    : event.processingStatus === 'APPLIED'
      ? '已应用到状态，不代表确认故障根因'
      : '按服务端处理结果核查'
onMounted(async () => {
  try {
    await loadMe()
    await load()
  } catch (e) {
    error.value = (e as Error).message
  }
})
</script>
<template>
  <div class="video-page">
    <PageHeader><button @click="load()">刷新</button></PageHeader>
    <p v-if="error" class="video-error" role="alert">{{ error }}</p>
    <section class="video-panel">
      <h2>核查设备发生了什么，以及平台如何处理</h2>
      <DevicePicker v-model="filters.deviceId" label="事件设备" :active-only="false" />
      <form class="video-toolbar labeled-filters" @submit.prevent="load(1)">
        <select v-model="filters.eventType" aria-label="事件类型">
          <option value="">全部业务事件</option>
          <option
            v-for="t in ['STATUS_OBSERVATION', 'DEVICE_FAULT', 'DEVICE_RECOVERED']"
            :key="t"
            :value="t"
          >
            {{ label(t) }}
          </option></select
        ><select v-model="filters.status" aria-label="处理结果">
          <option value="">全部处理结果</option>
          <option value="APPLIED">已应用</option>
          <option value="IGNORED_STALE">已忽略旧序号</option>
          <option value="DUPLICATE">重复事件</option></select
        ><label>接收起始<input v-model="filters.from" type="datetime-local" /></label
        ><label>接收截止<input v-model="filters.to" type="datetime-local" /></label
        ><button>查询</button>
      </form>
      <ReadState
        :status="list.status.value"
        :error="list.error.value"
        :updated-at="list.snapshot.value?.meta.receivedAt"
        @retry="load()"
      />
      <p class="video-muted">
        发生时间由设备提供，接收时间由平台记录。心跳用于连接判断，不作为长期业务事件保存。
      </p>
      <div class="video-table-wrap">
        <table class="video-table responsive-records">
          <thead>
            <tr>
              <th>事件</th>
              <th>设备</th>
              <th>设备发生时间</th>
              <th>平台接收时间</th>
              <th>处理</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="e in list.data.value?.items" :key="e.eventId">
              <td class="record-identity">
                <strong class="table-title">{{ label(e.eventType) }}</strong>
              </td>
              <td data-label="设备">
                {{ e.deviceName ?? e.deviceId }}<small>{{ e.assetCode }}</small>
              </td>
              <td data-label="设备发生时间">{{ formatTime(e.occurredAt) }}</td>
              <td data-label="平台接收时间">{{ formatTime(e.receivedAt) }}</td>
              <td data-label="处理"><ValueBadge :value="e.processingStatus" /></td>
              <td class="record-actions"><button class="link" @click="open(e)">详情</button></td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="detailBusy" role="status">正在读取事件详情…</p>
      <div class="video-pager">
        <span>共 {{ list.data.value?.total ?? '—' }} 项 · 第 {{ page }} 页</span
        ><button :disabled="page <= 1" @click="load(page - 1)">上一页</button
        ><button
          :disabled="!list.data.value || page * list.data.value.size >= list.data.value.total"
          @click="load(page + 1)"
        >
          下一页
        </button>
      </div>
    </section>
    <DetailDrawer v-if="selected" title="事件详情与证据" @close="selected = null"
      ><h3>{{ label(selected.eventType) }} · {{ selected.deviceName ?? selected.deviceId }}</h3>
      <p>发生时间：{{ formatTime(selected.occurredAt) }}</p>
      <p>平台接收：{{ formatTime(selected.receivedAt) }}</p>
      <p class="video-notice">{{ resultText(selected) }}</p>
      <div class="video-actions">
        <RouterLink :to="'/devices?id=' + selected.deviceId">查看设备</RouterLink
        ><RouterLink :to="'/alarms?deviceId=' + selected.deviceId">查询该设备异常与故障</RouterLink>
      </div>
      <p class="video-muted">关联入口是按设备查询，不表示已确认该事件属于某条故障。</p>
      <details>
        <summary>技术定位信息与原始载荷</summary>
        <dl>
          <dt>事件ID</dt>
          <dd>{{ selected.eventId }}</dd>
          <dt>追踪ID</dt>
          <dd>{{ selected.traceId }}</dd>
          <dt>状态流/会话代次/序号</dt>
          <dd>{{ selected.streamKey }} / {{ selected.sessionEpoch }} / {{ selected.sequence }}</dd>
        </dl>
        <pre>{{ JSON.stringify(redactedPayload(selected.payload), null, 2) }}</pre>
      </details></DetailDrawer
    >
  </div>
</template>
