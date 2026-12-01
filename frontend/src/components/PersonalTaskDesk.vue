<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ArrowUpRight, RefreshCw, ClipboardCheck, Wrench, Check } from 'lucide-vue-next'
import PageHeader from './PageHeader.vue'
import ReadState from './ReadState.vue'
import { me, query, type Order, type Page } from '../video'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
import { formatTime } from '../domain'
const props = defineProps<{ role: 'REPAIR_TECH' | 'ACCEPTANCE_STAFF' }>()
const repairer = computed(() => props.role === 'REPAIR_TECH')
const definitions = computed(() =>
  repairer.value
    ? [
        { status: 'ASSIGNED', title: '待接单', action: '查看并接单' },
        { status: 'ACCEPTED', title: '已接单', action: '开始处理' },
        { status: 'IN_PROGRESS', title: '维修中', action: '继续维修' },
        { status: 'RETURNED', title: '验收退回', action: '补充维修' },
      ]
    : [
        { status: 'VERIFYING', title: '待我验收', action: '核查并验收' },
        { status: 'CLOSED', title: '已完成', action: '查看结果' },
      ],
)
function queue(status: string) {
  return useScopedRead(
    (signal) =>
      scopedSnapshot<Page<Order>>(
        '/workorders?' +
          query({
            status,
            [repairer.value ? 'assignedRepairerId' : 'designatedAcceptorId']: me.value?.userId,
            size: 4,
          }),
        { signal },
      ),
    (value) => !value.items.length,
  )
}
const reads = {
  ASSIGNED: queue('ASSIGNED'),
  ACCEPTED: queue('ACCEPTED'),
  IN_PROGRESS: queue('IN_PROGRESS'),
  RETURNED: queue('RETURNED'),
  VERIFYING: queue('VERIFYING'),
  CLOSED: queue('CLOSED'),
}
const selected = ref(repairer.value ? 'ASSIGNED' : 'VERIFYING')
const active = computed(
  () => definitions.value.find((item) => item.status === selected.value) ?? definitions.value[0]!,
)
const read = computed(() => reads[active.value.status as keyof typeof reads])
const busy = ref(false)
let timer: ReturnType<typeof setTimeout> | undefined
let disposed = false
const link = (status: string, id?: string) => '/workorders?' + query({ status, id })
async function refresh() {
  if (busy.value) return
  busy.value = true
  try {
    await Promise.all(
      definitions.value.map((item) => reads[item.status as keyof typeof reads].refresh()),
    )
  } finally {
    busy.value = false
    clearTimeout(timer)
    if (!disposed && !document.hidden) timer = setTimeout(() => void refresh(), 15000)
  }
}
function visibility() {
  clearTimeout(timer)
  if (!document.hidden) void refresh()
}
onMounted(() => {
  document.addEventListener('visibilitychange', visibility)
  void refresh()
})
onBeforeUnmount(() => {
  disposed = true
  clearTimeout(timer)
  document.removeEventListener('visibilitychange', visibility)
})
</script>
<template>
  <div class="video-page personal-task-desk">
    <PageHeader :title="repairer ? '我的维修工作台' : '我的验收工作台'"
      ><button :disabled="busy" @click="refresh"><RefreshCw :size="15" />刷新</button></PageHeader
    >
    <section class="video-panel queue-panel">
      <div class="personal-desk-heading">
        <h2>
          <Wrench v-if="repairer" :size="19" /><ClipboardCheck v-else :size="19" />{{
            repairer ? '分派给我的维修' : '需要我独立验收'
          }}
        </h2>
        <RouterLink to="/workorders">查看全部<ArrowUpRight :size="14" /></RouterLink>
      </div>
      <div class="queue-tabs" role="group" aria-label="我的任务阶段">
        <button
          v-for="item in definitions"
          :key="item.status"
          :class="{ active: active.status === item.status }"
          :aria-pressed="active.status === item.status"
          @click="selected = item.status"
        >
          {{ item.title
          }}<span class="queue-tab-count">{{
            reads[item.status as keyof typeof reads].data.value?.total ?? '—'
          }}</span>
        </button>
      </div>
      <ReadState
        v-if="read.status.value !== 'empty'"
        :status="read.status.value"
        :error="read.error.value"
        @retry="refresh"
      />
      <div v-if="read.status.value === 'empty'" class="personal-desk-empty">
        <Check :size="24" />
        <p>暂无{{ active.title }}任务</p>
      </div>
      <ul v-if="read.data.value?.items.length" class="personal-desk-tasks">
        <li v-for="order in read.data.value.items" :key="order.workOrderId">
          <div>
            <strong>{{ order.title }}</strong
            ><span>{{
              order.deviceItems.find((item) => item.deviceRole === 'MAIN')?.deviceNameSnapshot ??
              order.deviceItems[0]?.deviceNameSnapshot
            }}</span
            ><small>{{ order.workOrderNo }} · {{ formatTime(order.createdAt) }}</small>
          </div>
          <span class="priority">{{ order.priority }}</span
          ><RouterLink :to="link(active.status, order.workOrderId)"
            >{{ active.action }}<ArrowUpRight :size="14"
          /></RouterLink>
        </li>
      </ul>
      <RouterLink class="personal-desk-all" :to="link(active.status)"
        >查看全部{{ active.title }}任务<ArrowUpRight :size="14"
      /></RouterLink>
    </section>
  </div>
</template>
