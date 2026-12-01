<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import PageHeader from '../components/PageHeader.vue'
import ReadState from '../components/ReadState.vue'
import DetailDrawer from '../components/DetailDrawer.vue'
import { loadMe, query, type Page } from '../video'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
import { usePageQuery } from '../composables/usePageQuery'
import { formatTime } from '../domain'
interface Audit {
  auditId: number
  actorUserId: string
  actorName: string
  actionCode: string
  resourceType: string
  resourceId: string
  parkId: string | null
  result: string
  source: string
  reason: string | null
  createdAt: string
}
const route = useRoute(),
  url = usePageQuery(),
  page = ref(url.page.value),
  selected = ref<Audit | null>(null)
const filters = reactive({
  actorUserId: String(route.query.actorUserId ?? ''),
  resourceId: String(route.query.resourceId ?? ''),
  from: String(route.query.from ?? ''),
  to: String(route.query.to ?? ''),
})
const read = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Audit>>(
      '/audit-records?' +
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
const actors = computed(() => [
  ...new Map(
    read.data.value?.items.filter((r) => r.actorUserId).map((r) => [r.actorUserId, r.actorName]) ??
      [],
  ).entries(),
])
const actions: Record<string, string> = {
  IssueNoDispatch: '无需派修',
  IssueReopened: '重新处理异常',
  IncidentClosed: '关闭故障',
  IncidentReviewed: '故障研判',
  IncidentCreated: '创建故障',
  IncidentPriorityChanged: '调整优先级',
  IncidentRootCauseConfirmed: '确认根因',
  WorkOrderCreated: '创建工单',
  WorkOrderAssigned: '指派工单',
  WorkOrderReassigned: '改派工单',
  WorkOrderAcceptorChanged: '交接验收主管',
  'platform.role.consolidate': '角色收敛迁移',
  WorkOrderCancelled: '取消工单',
  WorkOrderReopened: '重开工单',
  DeviceRegistered: '登记设备',
  DeviceCameraConnectionConfigured: '配置真实摄像头接入',
  DeviceUpdated: '修改资产',
  AnomalyDismissed: '排除异常',
}
const actionName = (r: Audit) => actions[r.actionCode] ?? r.actionCode
const resultName = (r: Audit) =>
  ({ SUCCESS: '成功', REJECTED: '被拒绝', FAILED: '失败' })[r.result] ?? r.result
const objectPath = (r: Audit) =>
  r.resourceType.toUpperCase() === 'INCIDENT'
    ? '/alarms?issueKey=incident:' + encodeURIComponent(r.resourceId)
    : ['WORK_ORDER', 'WORKORDER'].includes(r.resourceType.toUpperCase())
      ? '/workorders?id=' + encodeURIComponent(r.resourceId)
      : r.resourceType.toUpperCase() === 'DEVICE'
        ? '/devices?id=' + encodeURIComponent(r.resourceId)
        : null
async function load(next = page.value) {
  page.value = next
  await url.update({ ...filters, page: next })
  await read.refresh()
}
onMounted(async () => {
  try {
    await loadMe()
    await load()
  } catch {
    /* Access errors are handled by the authorization boundary. */
  }
})
</script>
<template>
  <div class="video-page">
    <PageHeader />
    <section class="video-panel">
      <h2>操作记录 · 只读</h2>
      <form class="video-toolbar labeled-filters" @submit.prevent="load(1)">
        <label
          >操作人ID<input
            v-model="filters.actorUserId"
            list="visible-audit-actors"
            placeholder="精确ID，可选择当前记录中的操作人" /></label
        ><datalist id="visible-audit-actors">
          <option v-for="[id, name] in actors" :key="id" :value="id">{{ name }}</option></datalist
        ><label
          >关联对象ID<input
            v-model="filters.resourceId"
            placeholder="精确内部对象ID，非业务编号全文检索" /></label
        ><label>起始时间<input v-model="filters.from" type="datetime-local" /></label
        ><label>截止时间<input v-model="filters.to" type="datetime-local" /></label
        ><button>查询</button>
      </form>
      <ReadState :status="read.status.value" :error="read.error.value" @retry="load()" />
      <div v-show="!read.loading.value || !!read.data.value" class="video-table-wrap data-reveal">
        <table class="video-table">
          <thead>
            <tr>
              <th>时间</th>
              <th>操作人</th>
              <th>业务操作</th>
              <th>关联对象</th>
              <th>结果</th>
              <th>详情</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in read.data.value?.items" :key="r.auditId">
              <td>{{ formatTime(r.createdAt) }}</td>
              <td>{{ r.actorName ?? r.actorUserId ?? '服务' }}</td>
              <td>{{ actionName(r) }}</td>
              <td class="break-word">{{ r.resourceId }}</td>
              <td>{{ resultName(r) }}</td>
              <td><button class="link" @click="selected = r">查看</button></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="video-pager">
        <span>共 {{ read.data.value?.total ?? '—' }} 项 · 第 {{ page }} 页</span
        ><button :disabled="page <= 1" @click="load(page - 1)">上一页</button
        ><button
          :disabled="!read.data.value || page * 20 >= read.data.value.total"
          @click="load(page + 1)"
        >
          下一页
        </button>
      </div>
    </section>
    <DetailDrawer v-if="selected" title="操作记录详情（只读）" @close="selected = null"
      ><dl>
        <dt>操作人</dt>
        <dd>{{ selected.actorName ?? selected.actorUserId }}</dd>
        <dt>业务动作</dt>
        <dd>{{ actionName(selected) }}</dd>
        <dt>对象ID</dt>
        <dd>{{ selected.resourceId }}</dd>
        <dt>结果</dt>
        <dd>{{ resultName(selected) }}</dd>
        <dt>来源</dt>
        <dd>{{ selected.source }}</dd>
        <dt>原因</dt>
        <dd>{{ selected.reason ?? '未记录原因' }}</dd>
        <dt>时间</dt>
        <dd>{{ formatTime(selected.createdAt) }}</dd>
      </dl>
      <RouterLink v-if="objectPath(selected)" :to="objectPath(selected)!"
        >查看关联业务对象（将重新核验权限）</RouterLink
      ></DetailDrawer
    >
  </div>
</template>
