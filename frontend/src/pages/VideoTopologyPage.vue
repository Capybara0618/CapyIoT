<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import DevicePicker from '../components/DevicePicker.vue'
import DetailDrawer from '../components/DetailDrawer.vue'
import ReadState from '../components/ReadState.vue'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
import { usePageQuery } from '../composables/usePageQuery'
import PageHeader from '../components/PageHeader.vue'
import VideoTopologyGraph from '../components/VideoTopologyGraph.vue'
import {
  allowed,
  command,
  core,
  label,
  loadMe,
  query,
  type Area,
  type Binding,
  type Device,
  type Point,
  type Relation,
  type Topology,
} from '../video'
import { formatTime } from '../domain'
const maintenanceOpen = ref(false)
const url = usePageQuery()
const route = useRoute(),
  manage = allowed('topology.manage')
const areas = ref<Area[]>([]),
  points = ref<Point[]>([]),
  bindings = ref<Binding[]>([])
const graph = ref<Topology | null>(null),
  target = ref(String(route.query.deviceId ?? '')),
  asOf = ref(''),
  depth = ref(2)
const relationFilter = ref(''),
  ending = ref<{ path: string; version: number; name: string } | null>(null),
  endingReason = ref(''),
  editingPoint = ref<Point | null>(null),
  pointName = ref('')
const visibleGraph = computed(() =>
  graph.value
    ? {
        ...graph.value,
        relations: graph.value.relations.filter(
          (r) => !relationFilter.value || r.relationType === relationFilter.value,
        ),
      }
    : null,
)
const graphRead = useScopedRead((signal) =>
  scopedSnapshot<Topology>(
    '/topology/context?' +
      query({
        deviceId: target.value,
        depth: depth.value,
        asOf: asOf.value ? new Date(asOf.value).toISOString() : undefined,
      }),
    { signal },
  ),
)
const error = ref(''),
  busy = ref(false)
const relation = reactive({
  kind: 'NETWORK',
  source: '',
  target: '',
  port: '',
  channel: 1,
  reason: '',
})
const point = reactive({ pointCode: '', name: '', areaId: '' }),
  bind = reactive({ pointId: '', deviceId: '', reason: '' })
watch(
  () => relation.kind,
  () => {
    relation.source = ''
    relation.target = ''
  },
)
async function run(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await task()
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    busy.value = false
  }
}
async function load() {
  areas.value = await core<Area[]>('/areas')
  points.value = await core<Point[]>('/monitoring-points')
}
async function inspect() {
  if (!target.value) return
  await url.update({ deviceId: target.value, asOf: asOf.value, depth: depth.value })
  await graphRead.refresh()
  if (graphRead.data.value) graph.value = graphRead.data.value
}
async function link() {
  await run(async () => {
    const body =
      relation.kind === 'NETWORK'
        ? {
            upstreamSwitchId: relation.source,
            downstreamDeviceId: relation.target,
            upstreamPortRef: relation.port || null,
            reason: relation.reason,
          }
        : relation.kind === 'POWER'
          ? {
              poeSwitchId: relation.source,
              ipcDeviceId: relation.target,
              poePort: relation.port,
              reason: relation.reason,
            }
          : {
              nvrDeviceId: relation.source,
              ipcDeviceId: relation.target,
              channelNo: relation.channel,
              reason: relation.reason,
            }
    await command(
      relation.kind === 'NETWORK'
        ? '/network-dependencies'
        : relation.kind === 'POWER'
          ? '/power-dependencies'
          : '/video-channel-associations',
      body,
    )
    target.value = relation.source
    asOf.value = ''
    await inspect()
  })
}
function end(edge: Relation) {
  const kind =
    edge.relationType === 'NETWORK'
      ? 'network-dependencies'
      : edge.relationType === 'POWER'
        ? 'power-dependencies'
        : 'video-channel-associations'
  ending.value = {
    path: '/' + kind + '/' + edge.relationId + '/end',
    version: edge.version,
    name: label(edge.relationType),
  }
  endingReason.value = ''
}
async function confirmEnd() {
  if (!ending.value) return
  const item = ending.value
  await run(async () => {
    await command(item.path, { expectedVersion: item.version, reason: endingReason.value })
    ending.value = null
    await inspect()
    await readBindings()
  })
}
async function createPoint() {
  await run(async () => {
    await command('/monitoring-points', point)
    await load()
  })
}
async function bindPoint() {
  const p = points.value.find((p) => p.monitoringPointId === bind.pointId)
  if (!p) return
  await run(async () => {
    const device = await core<Device>('/devices/' + bind.deviceId)
    await command('/monitoring-points/' + bind.pointId + '/bindings', {
      ipcDeviceId: bind.deviceId,
      reason: bind.reason,
      expectedPointVersion: p.version,
      expectedDeviceVersion: device.version,
    })
    await load()
    await readBindings()
  })
}
async function readBindings() {
  if (bind.pointId)
    bindings.value = await core<Binding[]>('/monitoring-points/' + bind.pointId + '/bindings')
}
function unbind(b: Binding) {
  ending.value = {
    path: '/monitoring-point-bindings/' + b.bindingId + '/end',
    version: b.version,
    name: '点位绑定',
  }
  endingReason.value = ''
}
async function savePoint() {
  if (!editingPoint.value) return
  const p = editingPoint.value
  await run(async () => {
    await command(
      '/monitoring-points/' + p.monitoringPointId,
      { name: pointName.value, expectedVersion: p.version },
      'PATCH',
    )
    editingPoint.value = null
    await load()
  })
}
const deviceName = (id: string) => graph.value?.nodes.find((d) => d.deviceId === id)?.name ?? id
onMounted(() =>
  run(async () => {
    await loadMe()
    await load()
    if (route.query.asOf) asOf.value = String(route.query.asOf)
    await inspect()
  }),
)
</script>
<template>
  <div class="video-page">
    <PageHeader
      ><RouterLink to="/devices">返回设备监控</RouterLink
      ><button
        v-if="manage && !asOf"
        :aria-expanded="maintenanceOpen"
        @click="maintenanceOpen = !maintenanceOpen"
      >
        {{ maintenanceOpen ? '收起关系与点位维护' : '关系与点位维护' }}
      </button></PageHeader
    >
    <p v-if="error" class="video-error" role="alert">{{ error }}</p>
    <ReadState :status="graphRead.status.value" :error="graphRead.error.value" @retry="inspect" />
    <p v-if="!target" class="video-notice">
      请选择中心设备。设备可搜索分页，不局限首100台；图仅展示当前授权范围。
    </p>
    <section class="video-panel">
      <form class="video-toolbar" @submit.prevent="run(inspect)">
        <DevicePicker v-model="target" label="中心设备" /><label
          >历史时刻<input v-model="asOf" type="datetime-local" /></label
        ><label
          >关系深度<select v-model="depth">
            <option v-for="n in 3" :key="n" :value="n">{{ n }} 层</option>
          </select></label
        ><button :disabled="busy">查看</button>
      </form>
      <p v-if="graph?.completeness === 'INCOMPLETE'" class="video-notice">
        当前只展示授权范围内的关系，不能据此判断全部影响范围。
      </p>
      <p v-if="graph" class="video-muted">
        关系时刻：{{ formatTime(graph.asOf) }}；节点状态为当前状态。最多展示 100 个可见节点。
      </p>
      <label
        >当前图内关系筛选<select v-model="relationFilter">
          <option value="">全部关系</option>
          <option v-for="k in ['NETWORK', 'POWER', 'VIDEO']" :key="k" :value="k">
            {{ label(k) }}
          </option>
        </select></label
      >
      <div v-if="!visibleGraph?.nodes.length" class="topology-placeholder">
        <span class="section-eyebrow">设备关系工作区</span>
        <h2>从一台设备开始查看连接</h2>
        <p>在上方指定设备后，可查看网络、PoE供电和录像关系。关系线索不代表已确认根因。</p>
      </div>
      <VideoTopologyGraph
        v-if="visibleGraph?.nodes.length"
        :topology="visibleGraph!"
        @select="
          (id) => {
            target = id
            run(inspect)
          }
        "
      />
      <div v-if="graph" class="video-table-wrap">
        <table class="video-table">
          <thead>
            <tr>
              <th>关系</th>
              <th>上游 / 来源</th>
              <th>下游 / 目标</th>
              <th>端口或通道</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in visibleGraph?.relations" :key="r.relationId">
              <td>{{ label(r.relationType) }}</td>
              <td>{{ deviceName(r.sourceDeviceId) }}</td>
              <td>{{ deviceName(r.targetDeviceId) }}</td>
              <td>{{ r.upstreamPortRef ?? r.poePort ?? r.channelNo ?? '—' }}</td>
              <td>
                <button v-if="manage && !asOf" class="link danger" :disabled="busy" @click="end(r)">
                  结束关系
                </button>
              </td>
            </tr>
            <tr v-if="!graph.relations.length">
              <td colspan="5" class="video-muted">
                没有可见的有效关系。网络、PoE 供电和录像关系分别维护。
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <div v-if="manage && !asOf && maintenanceOpen" class="video-grid">
      <section class="video-panel">
        <h2>新增关系</h2>
        <form class="video-form" @submit.prevent="link">
          <label
            >关系类型<select v-model="relation.kind">
              <option v-for="k in ['NETWORK', 'POWER', 'VIDEO']" :key="k" :value="k">
                {{ label(k) }}
              </option>
            </select></label
          ><label
            >上游设备<DevicePicker
              v-model="relation.source"
              label="上游设备"
              :device-type="relation.kind === 'VIDEO' ? 'NVR' : 'SWITCH'" /></label
          ><label
            >目标设备<DevicePicker
              v-model="relation.target"
              label="目标设备"
              :device-type="relation.kind === 'NETWORK' ? '' : 'IPC'" /></label
          ><label v-if="relation.kind !== 'VIDEO'"
            >上游端口<input
              v-model="relation.port"
              :required="relation.kind === 'POWER'"
              maxlength="64" /></label
          ><label v-else
            >录像通道号<input
              v-model.number="relation.channel"
              type="number"
              min="1"
              required /></label
          ><label
            >变更原因<textarea
              v-model="relation.reason"
              required
              maxlength="1000"
            ></textarea></label
          ><button class="primary" :disabled="busy">新增关系</button>
        </form>
      </section>
      <section class="video-panel">
        <h2>监控点位</h2>
        <p v-for="p in points" :key="p.monitoringPointId">
          {{ p.name }} · {{ p.pointCode }}
          <button
            class="link"
            @click="
              () => {
                editingPoint = p
                pointName = p.name
              }
            "
          >
            修改名称
          </button>
        </p>
        <details>
          <summary>新增点位</summary>
          <form class="video-form" @submit.prevent="createPoint">
            <label
              >点位编号<input
                v-model="point.pointCode"
                required
                pattern="[A-Za-z0-9_-]{1,64}" /></label
            ><label>名称<input v-model="point.name" required maxlength="100" /></label
            ><label
              >区域<select v-model="point.areaId" required>
                <option value="">请选择</option>
                <option v-for="a in areas" :key="a.areaId" :value="a.areaId">{{ a.name }}</option>
              </select></label
            ><button :disabled="busy">保存点位</button>
          </form>
        </details>
        <form class="video-form" @submit.prevent="bindPoint">
          <label
            >选择点位<select v-model="bind.pointId" required @change="run(readBindings)">
              <option value="">请选择</option>
              <option v-for="p in points" :key="p.monitoringPointId" :value="p.monitoringPointId">
                {{ p.name }} · {{ p.pointCode }}
              </option>
            </select></label
          ><label
            >绑定摄像机<DevicePicker
              v-model="bind.deviceId"
              label="绑定摄像机"
              device-type="IPC" /></label
          ><label
            >绑定或更换原因<textarea
              v-model="bind.reason"
              required
              maxlength="1000"
            ></textarea></label
          ><button :disabled="busy">保存绑定</button>
        </form>
        <div v-for="b in bindings" :key="b.bindingId" class="video-timeline">
          <p>{{ deviceName(b.ipcDeviceId) }} · {{ b.validTo ? '历史绑定' : '当前绑定' }}</p>
          <span class="video-muted"
            >{{ formatTime(b.validFrom) }} — {{ b.validTo ? formatTime(b.validTo) : '至今' }}</span
          ><button v-if="!b.validTo" class="link danger" :disabled="busy" @click="unbind(b)">
            解除
          </button>
        </div>
      </section>
    </div>
    <DetailDrawer
      v-if="ending"
      :title="'结束' + ending.name"
      :dirty="!!endingReason"
      @close="ending = null"
      ><p>历史记录会保留。结束关系不表示设备已恢复，请核对实际连接。</p>
      <form class="video-form" @submit.prevent="confirmEnd">
        <label
          >结束原因<textarea v-model="endingReason" required maxlength="1000"></textarea>
        </label>
        <p v-if="error" class="video-error">{{ error }}</p>
        <button :disabled="busy">确认结束</button>
      </form></DetailDrawer
    >
    <DetailDrawer v-if="editingPoint" title="修改监控点位名称" @close="editingPoint = null"
      ><form class="video-form" @submit.prevent="savePoint">
        <label>名称<input v-model="pointName" required maxlength="100" /></label>
        <p v-if="error" class="video-error">{{ error }}</p>
        <button :disabled="busy">保存点位</button>
      </form></DetailDrawer
    >
  </div>
</template>
