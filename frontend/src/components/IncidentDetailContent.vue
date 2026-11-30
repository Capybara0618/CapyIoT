<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { type Incident, label } from '../video'
import { formatTime } from '../domain'
import ValueBadge from './ValueBadge.vue'
import DeviceReference from './DeviceReference.vue'
import IncidentEvidenceGroups from './IncidentEvidenceGroups.vue'
const props = defineProps<{ incident: Incident; editing: boolean }>()
defineEmits<{ inspect: [anomalyId: string] }>()
const tab = ref('overview'),
  linkPage = ref(1),
  linksOpen = ref(false)
const tabs = [
  { key: 'overview', title: '故障概览' },
  { key: 'evidence', title: '异常与证据' },
  { key: 'progress', title: '维修进度' },
]
const devices = computed(() => [
  ...new Set(props.incident.anomalyLinks?.map((l) => l.deviceId) ?? []),
])
const progressIncomplete = computed(
  () =>
    props.incident.workOrders === null ||
    (props.incident.workOrdersAvailability &&
      props.incident.workOrdersAvailability !== 'AVAILABLE'),
)
async function moveTab(event: KeyboardEvent, index: number) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  const next =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? 2
        : (index + (event.key === 'ArrowRight' ? 1 : -1) + 3) % 3
  tab.value = tabs[next]!.key
  await nextTick()
  document.getElementById('incident-tab-' + tab.value)?.focus()
}
</script>
<template>
  <div class="incident-detail-content">
    <div class="incident-status">
      <ValueBadge :value="incident.status" /><strong>{{ incident.priority }}</strong
      ><span>{{ incident.rootCauseStatus === 'CONFIRMED' ? '根因已确认' : '根因待确认' }}</span>
    </div>
    <p class="incident-number">{{ incident.incidentNo }}</p>
    <dl class="incident-summary">
      <div>
        <dt>首次发现</dt>
        <dd>{{ formatTime(incident.openedAt) }}</dd>
      </div>
      <div>
        <dt>关联设备</dt>
        <dd>{{ devices.length }} 台</dd>
      </div>
    </dl>
    <div class="incident-candidate">
      <span>候选设备</span
      ><DeviceReference
        v-if="incident.candidateRootDeviceId"
        :device-id="incident.candidateRootDeviceId"
      /><span v-else>尚未指定</span>
    </div>
    <p v-if="incident.confirmedRootCauseText" class="incident-conclusion">
      {{ incident.confirmedRootCauseText }}
    </p>
    <slot name="actions" />
    <div v-if="editing" class="incident-editing"><slot name="form" /></div>
    <template v-else>
      <div class="incident-detail-tabs" role="tablist" aria-label="故障详情内容">
        <button
          v-for="(item, index) in tabs"
          :id="'incident-tab-' + item.key"
          :key="item.key"
          type="button"
          role="tab"
          :aria-selected="tab === item.key"
          :tabindex="tab === item.key ? 0 : -1"
          aria-controls="incident-detail-panel"
          @click="tab = item.key"
          @keydown="moveTab($event, index)"
        >
          {{ item.title }}
        </button>
      </div>
      <section
        id="incident-detail-panel"
        role="tabpanel"
        :aria-labelledby="'incident-tab-' + tab"
        tabindex="0"
      >
        <template v-if="tab === 'overview'">
          <div class="incident-section-heading">
            <h3>关联设备</h3>
            <button
              v-if="devices.length"
              class="link"
              @click="
                tab = 'evidence'
                linksOpen = true
              "
            >
              查看全部
            </button>
          </div>
          <ul v-if="devices.length" class="incident-device-list">
            <li v-for="id in devices.slice(0, 3)" :key="id"><DeviceReference :device-id="id" /></li>
          </ul>
          <p v-else class="video-muted">暂无关联设备。</p>
          <p class="incident-evidence-entry">
            {{ incident.evidenceReferences?.length ?? 0 }} 条观测证据<button
              v-if="incident.evidenceReferences?.length"
              class="link"
              @click="tab = 'evidence'"
            >
              查看证据
            </button>
          </p>
          <details class="incident-technical">
            <summary>技术定位信息</summary>
            <dl>
              <div>
                <dt>故障 ID</dt>
                <dd>{{ incident.incidentId }}</dd>
              </div>
              <div>
                <dt>候选设备 ID</dt>
                <dd>{{ incident.candidateRootDeviceId ?? '暂无' }}</dd>
              </div>
              <div>
                <dt>数据版本</dt>
                <dd>{{ incident.version }}</dd>
              </div>
              <div>
                <dt>根因状态</dt>
                <dd>{{ label(incident.rootCauseStatus) }}</dd>
              </div>
            </dl>
          </details>
        </template>
        <template v-else-if="tab === 'evidence'">
          <details
            class="incident-linked-anomalies"
            :open="linksOpen"
            @toggle="linksOpen = ($event.target as HTMLDetailsElement).open"
          >
            <summary>关联异常 · {{ incident.anomalyLinks?.length ?? 0 }} 项</summary>
            <template v-if="linksOpen"
              ><ul class="incident-device-list">
                <li
                  v-for="link in incident.anomalyLinks?.slice((linkPage - 1) * 6, linkPage * 6)"
                  :key="link.anomalyId"
                >
                  <DeviceReference :device-id="link.deviceId" /><button
                    class="link"
                    @click="$emit('inspect', link.anomalyId)"
                  >
                    核查异常
                  </button>
                </li>
              </ul>
              <nav
                v-if="(incident.anomalyLinks?.length ?? 0) > 6"
                class="video-pager"
                aria-label="关联异常分页"
              >
                <button :disabled="linkPage <= 1" @click="linkPage--">上一页异常</button
                ><button
                  :disabled="linkPage * 6 >= (incident.anomalyLinks?.length ?? 0)"
                  @click="linkPage++"
                >
                  下一页异常
                </button>
              </nav></template
            >
          </details>
          <IncidentEvidenceGroups
            :evidence="incident.evidenceReferences ?? []"
            :links="incident.anomalyLinks"
          />
        </template>
        <template v-else>
          <p v-if="progressIncomplete" class="video-notice" role="status">
            维修进度暂未完整取得，请稍后重新打开核对。
          </p>
          <p v-if="incident.workOrdersCheckedAt" class="incident-progress-time">
            核查时间 {{ formatTime(incident.workOrdersCheckedAt) }}
          </p>
          <ul v-if="incident.workOrders?.length" class="incident-device-list">
            <li v-for="order in incident.workOrders" :key="order.workOrderId">
              <RouterLink :to="'/workorders?id=' + order.workOrderId">{{
                order.workOrderNo
              }}</RouterLink
              ><ValueBadge :value="order.status" />
            </li>
          </ul>
          <p v-else-if="!progressIncomplete" class="video-muted">尚无关联维修工单。</p>
          <p v-if="incident.pendingWorkOrderOperations?.length" class="video-notice">
            {{ incident.pendingWorkOrderOperations.length }} 笔建单操作待核对。
          </p>
        </template>
      </section>
    </template>
  </div>
</template>
<style src="../incident-detail.css"></style>
