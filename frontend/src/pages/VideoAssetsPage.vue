<script setup lang="ts">
import { computed, nextTick, onMounted, onBeforeUnmount, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import PageHeader from '../components/PageHeader.vue'
import ValueBadge from '../components/ValueBadge.vue'
import ReadState from '../components/ReadState.vue'
import ReadPager from '../components/ReadPager.vue'
import DetailDrawer from '../components/DetailDrawer.vue'
import CameraObservation from '../components/CameraObservation.vue'
import {
  allowed,
  command,
  core,
  label,
  loadMe,
  query,
  type Area,
  type Device,
  type Incident,
  type Order,
  type Page,
} from '../video'
import { currentParkId } from '../authorization'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
import { usePageQuery } from '../composables/usePageQuery'
import { formatTime } from '../domain'
import { Search, RefreshCw, Plus, SlidersHorizontal, HardDrive } from 'lucide-vue-next'
const route = useRoute(),
  url = usePageQuery(),
  canManage = allowed('device.manage')
const filters = reactive({
  keyword: String(route.query.keyword ?? ''),
  deviceType: String(route.query.deviceType ?? ''),
  areaId: String(route.query.areaId ?? ''),
  connectivityStatus: String(route.query.connectivityStatus ?? ''),
})
const page = ref(url.page.value),
  areas = ref<Area[]>([]),
  selected = ref<Device | null>(null),
  registration = ref(false),
  areaPanel = ref(false)
const error = ref(''),
  busy = ref(false),
  secret = ref(''),
  secretId = ref(''),
  tab = ref('overview'),
  editing = ref(false)
const create = reactive({
  assetCode: '',
  name: '',
  deviceType: 'IPC',
  areaId: '',
  poeInput: true,
  poeOutput: false,
  manufacturer: '',
  model: '',
  serialNumber: '',
  managementIp: '',
})
const connectionEditing = ref(false)
const connection = reactive({ collectorId: 'camera-local', expectedSerial: '', enabled: false })
const edit = reactive({ name: '', assetStatus: '' }),
  rotationReason = ref(''),
  rotation = ref(false)
const area = reactive({
  areaId: '',
  areaCode: '',
  name: '',
  areaType: 'BUILDING',
  parentAreaId: '',
  version: 0,
})
const list = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Device>>('/devices?' + query({ ...filters, page: page.value, size: 20 }), {
      signal,
    }),
  (r) => !r.items.length,
)
const tabPages = reactive({ history: 1, faults: 1, maintenance: 1 })
const history = useScopedRead(
  (signal) =>
    scopedSnapshot<
      Page<{ stateDimension: string; oldValue: string; newValue: string; receivedAt: string }>
    >(
      '/devices/' +
        selected.value!.deviceId +
        '/status-history?' +
        query({ size: 20, page: tabPages.history }),
      { signal },
    ),
  (r) => !r.items.length,
)
const faults = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Incident>>(
      '/incidents?' +
        query({ deviceId: selected.value!.deviceId, size: 20, page: tabPages.faults }),
      { signal },
    ),
  (r) => !r.items.length,
)
const maintenance = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Order>>(
      '/devices/' +
        selected.value!.deviceId +
        '/maintenance-history?' +
        query({ size: 20, page: tabPages.maintenance }),
      { signal },
    ),
  (r) => !r.items.length,
)
const rows = list.data
const dirty = computed(
  () =>
    editing.value &&
    !!selected.value &&
    (edit.name !== selected.value.name || edit.assetStatus !== selected.value.assetStatus),
)
async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await action()
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    busy.value = false
  }
}
async function reload(next = page.value) {
  page.value = next
  await url.update({ ...filters, page: next })
  await list.refresh()
}
const openingId = ref<string | null>(null)
let opening = 0
async function open(id: string) {
  const generation = ++opening
  openingId.value = id
  try {
    const d = await core<Device>('/devices/' + encodeURIComponent(id))
    if (generation !== opening) return
    selected.value = d
    connectionEditing.value = false
    Object.assign(connection, {
      collectorId: d.cameraConnection?.collectorId ?? 'camera-local',
      expectedSerial: d.cameraConnection?.expectedSerial ?? d.serialNumber ?? '',
      enabled: d.cameraConnection?.enabled ?? false,
    })
    Object.assign(tabPages, { history: 1, faults: 1, maintenance: 1 })
    Object.assign(edit, { name: d.name, assetStatus: d.assetStatus })
    editing.value = false
    rotation.value = false
    tab.value = 'overview'
    history.clear()
    faults.clear()
    maintenance.clear()
    await url.update({ id })
  } finally {
    if (generation === opening) openingId.value = null
  }
}
function close() {
  ++opening
  openingId.value = null
  selected.value = null
  rotationReason.value = ''
  void url.update({ id: null })
}
async function readTabPage(value: 'history' | 'faults' | 'maintenance', page: number) {
  tabPages[value] = page
  await readTab(value)
}
async function readTab(value: string) {
  tab.value = value
  if (value === 'history') await history.refresh(true)
  if (value === 'faults') await faults.refresh(true)
  if (value === 'maintenance') await maintenance.refresh(true)
}
async function register() {
  await run(async () => {
    const r = await command<{ device: Device; deviceSecret?: string }>('/devices', {
      assetCode: create.assetCode,
      name: create.name,
      deviceType: create.deviceType,
      areaId: create.areaId,
      manufacturer: create.manufacturer || null,
      model: create.model || null,
      serialNumber: create.serialNumber || null,
      managementIp: create.managementIp || null,
      capabilities: {
        poeInput: create.deviceType === 'IPC' && create.poeInput,
        poeOutput: create.deviceType === 'SWITCH' && create.poeOutput,
      },
    })
    const returnedSecret = r.deviceSecret ?? ''
    secretId.value = r.device.deviceId
    registration.value = false
    try {
      await reload(1)
      await open(r.device.deviceId)
    } finally {
      await nextTick()
      secret.value = returnedSecret
    }
  })
}
async function save() {
  if (!selected.value) return
  const d = selected.value
  await run(async () => {
    await command('/devices/' + d.deviceId, { ...edit, expectedVersion: d.version }, 'PATCH')
    await open(d.deviceId)
    await list.refresh()
  })
}
async function saveConnection() {
  if (!selected.value) return
  const d = selected.value
  await run(async () => {
    await command(
      '/devices/' + encodeURIComponent(d.deviceId) + '/camera-connection',
      { ...connection, expectedVersion: d.version },
      'PUT',
    )
    await open(d.deviceId)
    await list.refresh()
  })
}
async function rotate() {
  if (!selected.value) return
  const d = selected.value
  await run(async () => {
    const r = await command<{ deviceSecret?: string }>(
      '/devices/' + d.deviceId + '/credential/rotate',
      { expectedVersion: d.version, reason: rotationReason.value },
    )
    secret.value = r.deviceSecret ?? ''
    secretId.value = d.deviceId
    rotation.value = false
    rotationReason.value = ''
    await open(d.deviceId)
  })
}
async function saveArea() {
  await run(async () => {
    if (area.areaId)
      await command(
        '/areas/' + area.areaId,
        { name: area.name, expectedVersion: area.version },
        'PATCH',
      )
    else
      await command('/areas', {
        parkId: currentParkId.value,
        areaCode: area.areaCode,
        name: area.name,
        areaType: area.areaType,
        parentAreaId: area.parentAreaId || null,
      })
    areas.value = (await core<Area[]>('/areas')).filter((a) => a.status !== 'INACTIVE')
    Object.assign(area, { areaId: '', areaCode: '', name: '', version: 0 })
  })
}
onMounted(
  () =>
    void run(async () => {
      await loadMe()
      const results = await Promise.allSettled([
        core<Area[]>('/areas').then(
          (v) => (areas.value = v.filter((a) => a.status !== 'INACTIVE')),
        ),
        list.refresh(),
      ])
      if (route.query.id) await open(String(route.query.id))
      if (route.query.register === 'true' && canManage.value) registration.value = true
      if (selected.value && route.query.tab === 'history') await readTab('history')
      const failed = results.find((r) => r.status === 'rejected')
      if (failed?.status === 'rejected') throw failed.reason
    }),
)
onBeforeUnmount(() => {
  ++opening
  secret.value = ''
  rotationReason.value = ''
})
</script>
<template>
  <div class="video-page asset-page">
    <PageHeader
      ><RouterLink to="/devices">返回设备监控</RouterLink
      ><button :disabled="list.loading.value" @click="list.refresh()">
        <RefreshCw :size="15" :class="{ spinning: list.loading.value }" />刷新</button
      ><button v-if="canManage" @click="areaPanel = true">
        <SlidersHorizontal :size="15" />区域维护</button
      ><button v-if="canManage" class="primary" @click="registration = true">
        <Plus :size="16" />登记设备</button
      ><RouterLink to="/scenarios">设备接入说明</RouterLink></PageHeader
    >
    <p v-if="error" class="video-error" role="alert">{{ error }}</p>
    <section class="video-panel asset-list-panel">
      <div class="panel-heading">
        <h2>
          设备目录 <span class="inline-count">{{ rows?.total ?? '—' }} 台</span>
        </h2>
      </div>
      <form class="video-toolbar asset-filters" @submit.prevent="reload(1)">
        <div class="search-field">
          <Search :size="16" aria-hidden="true" /><input
            v-model="filters.keyword"
            aria-label="搜索设备"
            placeholder="搜索名称或资产编号"
          />
        </div>
        <select v-model="filters.deviceType" aria-label="设备类型">
          <option value="">全部类型</option>
          <option v-for="kind in ['IPC', 'NVR', 'SWITCH']" :key="kind" :value="kind">
            {{ label(kind) }}
          </option>
        </select>
        <select v-model="filters.areaId" aria-label="安装区域筛选">
          <option value="">全部区域</option>
          <option v-for="a in areas" :key="a.areaId" :value="a.areaId">{{ a.name }}</option>
        </select>
        <select v-model="filters.connectivityStatus" aria-label="连接状态">
          <option value="">全部连接状态</option>
          <option v-for="s in ['ONLINE', 'OFFLINE', 'UNKNOWN']" :key="s" :value="s">
            {{ label(s) }}
          </option></select
        ><button>查询</button>
      </form>
      <ReadState
        :status="list.status.value"
        :error="list.error.value"
        :updated-at="list.snapshot.value?.meta.receivedAt"
        @retry="list.refresh()"
      />
      <div v-show="!list.loading.value || !!rows" class="video-table-wrap data-reveal">
        <table class="video-table responsive-records asset-table">
          <thead>
            <tr>
              <th>设备 / 资产编号</th>
              <th>类型 / 位置</th>
              <th>资产</th>
              <th>连接</th>
              <th>业务健康</th>
              <th>数据新鲜度</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in rows?.items" :key="d.deviceId">
              <td data-label="设备" class="record-identity">
                <span class="device-title"
                  ><HardDrive :size="18" /><strong>{{ d.name }}</strong></span
                ><small>{{ d.assetCode }}</small>
              </td>
              <td data-label="类型 / 位置" class="record-secondary">
                {{ label(d.deviceType) }}<small>{{ d.areaName }}</small>
              </td>
              <td data-label="资产" class="record-secondary">
                <ValueBadge :value="d.assetStatus" />
              </td>
              <td data-label="连接"><ValueBadge :value="d.connectivityStatus" /></td>
              <td data-label="业务健康">
                {{
                  d.healthAvailability === 'AVAILABLE'
                    ? label(d.healthStatus)
                    : '评估不可用，待核查'
                }}
              </td>
              <td data-label="数据新鲜度" class="record-secondary">
                <ValueBadge :value="d.dataFreshness" />
              </td>
              <td class="record-actions">
                <button
                  class="link"
                  :aria-busy="openingId === d.deviceId"
                  @click="open(d.deviceId).catch((e) => (error = e.message))"
                >
                  <span
                    v-if="openingId === d.deviceId"
                    class="action-pending"
                    aria-hidden="true"
                  ></span
                  >详情
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="video-pager">
        <span>共 {{ rows?.total ?? '—' }} 台 · 第 {{ page }} 页</span
        ><button :disabled="page <= 1" @click="reload(page - 1)">上一页</button
        ><button :disabled="!rows || page * rows.size >= rows.total" @click="reload(page + 1)">
          下一页
        </button>
      </div>
    </section>
    <DetailDrawer
      v-if="selected"
      :title="selected.name + ' · ' + selected.assetCode"
      :dirty="dirty || (rotation && !!rotationReason)"
      :busy="busy"
      @close="close"
    >
      <p class="video-muted">
        {{ selected.areaName }} · {{ currentParkId }} · 最近心跳
        {{ formatTime(selected.lastHeartbeatReceivedAt) }} · 最近业务观测
        {{ formatTime(selected.lastBusinessDataReceivedAt) }}
      </p>
      <div class="video-toolbar">
        <ValueBadge :value="selected.assetStatus" /><ValueBadge
          :value="selected.connectivityStatus"
        /><ValueBadge :value="selected.dataFreshness" /><span>{{
          selected.healthAvailability === 'AVAILABLE'
            ? label(selected.healthStatus)
            : '健康评估不可用，不能判为正常'
        }}</span>
      </div>
      <div class="video-actions video-tabs">
        <button
          v-for="t in [
            { id: 'overview', name: '概况' },
            { id: 'history', name: '状态变化' },
            { id: 'faults', name: '关联故障' },
            { id: 'maintenance', name: '维修历史' },
          ]"
          :key="t.id"
          :class="{ primary: tab === t.id }"
          @click="readTab(t.id)"
        >
          {{ t.name }}
        </button>
      </div>
      <section v-if="tab === 'overview'">
        <CameraObservation :device="selected" />
        <div class="video-actions">
          <RouterLink :to="'/topology?deviceId=' + selected.deviceId">查看拓扑</RouterLink
          ><RouterLink :to="'/events?deviceId=' + selected.deviceId">查看事件</RouterLink
          ><RouterLink :to="'/assistant?deviceId=' + selected.deviceId">AI辅助核查</RouterLink>
        </div>
        <div v-if="canManage && selected.assetStatus !== 'RETIRED'" class="video-actions">
          <button @click="editing = !editing">编辑资产与投用状态</button
          ><button @click="rotation = !rotation">更换设备密钥</button>
          <button
            v-if="selected.deviceType === 'IPC'"
            @click="connectionEditing = !connectionEditing"
          >
            真实摄像头接入
          </button>
        </div>
        <form v-if="connectionEditing" class="video-form" @submit.prevent="saveConnection">
          <label
            >采集器编号<input
              v-model="connection.collectorId"
              required
              pattern="[A-Za-z0-9_-]{1,64}"
              maxlength="64"
          /></label>
          <label
            >实机序列号<input
              v-model="connection.expectedSerial"
              :required="connection.enabled"
              maxlength="128"
          /></label>
          <label><input v-model="connection.enabled" type="checkbox" />启用真实采集</label>
          <p class="video-notice">摄像头地址和密码在采集器本地配置；启用前核对实机序列号。</p>
          <button class="primary" :disabled="busy">保存接入配置</button>
        </form>
        <form v-if="editing" class="video-form" @submit.prevent="save">
          <label>设备名称<input v-model="edit.name" required maxlength="100" /></label
          ><label
            >资产状态<select v-model="edit.assetStatus">
              <option
                v-for="s in ['REGISTERED', 'IN_SERVICE', 'OUT_OF_SERVICE', 'RETIRED']"
                :key="s"
                :value="s"
                :disabled="s === 'REGISTERED' && selected.assetStatus !== 'REGISTERED'"
              >
                {{ label(s) }}
              </option>
            </select></label
          >
          <p v-if="['OUT_OF_SERVICE', 'RETIRED'].includes(edit.assetStatus)" class="video-notice">
            停用或退役将撤销旧连接；退役不可重新启用，并结束有效关系。
          </p>
          <button class="primary" :disabled="busy">保存资产</button>
        </form>
        <form v-if="rotation" class="video-form" @submit.prevent="rotate">
          <p class="video-notice">更换密钥后旧连接将被撤销。新密钥仅本次显示，请准备安全保存。</p>
          <label
            >更换原因<textarea v-model="rotationReason" required maxlength="1000"></textarea></label
          ><button :disabled="busy">确认更换设备密钥</button>
        </form>
      </section>
      <section v-if="tab === 'history'">
        <ReadState
          :status="history.status.value"
          :error="history.error.value"
          @retry="history.refresh()"
        />
        <div v-for="(h, i) in history.data.value?.items" :key="i" class="video-timeline">
          {{ h.stateDimension }}：{{ label(h.oldValue) }} → {{ label(h.newValue)
          }}<small>{{ formatTime(h.receivedAt) }}</small>
        </div>
        <ReadPager
          :page="tabPages.history"
          :total="history.data.value?.total ?? 0"
          :loading="history.loading.value"
          @change="readTabPage('history', $event)"
        />
      </section>
      <section v-if="tab === 'faults'">
        <ReadState
          :status="faults.status.value"
          :error="faults.error.value"
          @retry="faults.refresh()"
        />
        <p v-for="f in faults.data.value?.items" :key="f.incidentId">
          <RouterLink :to="'/alarms?id=' + f.incidentId"
            >{{ f.incidentNo }} · {{ f.title }}</RouterLink
          >
          {{ label(f.status) }}
        </p>
        <ReadPager
          :page="tabPages.faults"
          :total="faults.data.value?.total ?? 0"
          :loading="faults.loading.value"
          @change="readTabPage('faults', $event)"
        />
      </section>
      <section v-if="tab === 'maintenance'">
        <ReadState
          :status="maintenance.status.value"
          :error="maintenance.error.value"
          @retry="maintenance.refresh()"
        />
        <p v-for="o in maintenance.data.value?.items" :key="o.workOrderId">
          <RouterLink :to="'/workorders?id=' + o.workOrderId"
            >{{ o.workOrderNo }} · {{ o.title }}</RouterLink
          >
          {{ label(o.status) }}
        </p>
        <ReadPager
          :page="tabPages.maintenance"
          :total="maintenance.data.value?.total ?? 0"
          :loading="maintenance.loading.value"
          @change="readTabPage('maintenance', $event)"
        />
      </section>
    </DetailDrawer>
    <DetailDrawer
      v-if="registration"
      title="登记设备"
      :dirty="!!create.assetCode"
      @close="registration = false"
      ><p v-if="error" class="video-error" role="alert">{{ error }}</p>
      <p class="video-notice">登记后需配置设备并实际上报，才会显示连接状态。</p>
      <form class="video-form" @submit.prevent="register">
        <label
          >资产编号<input
            v-model="create.assetCode"
            required
            pattern="[A-Za-z0-9_-]{1,64}" /></label
        ><label>设备名称<input v-model="create.name" required maxlength="100" /></label
        ><label
          >类型<select v-model="create.deviceType">
            <option v-for="t in ['IPC', 'NVR', 'SWITCH']" :key="t">{{ t }}</option>
          </select></label
        ><label
          >安装区域<select v-model="create.areaId" required>
            <option value="">请选择</option>
            <option v-for="a in areas" :key="a.areaId" :value="a.areaId">{{ a.name }}</option>
          </select></label
        >
        <details>
          <summary>设备资料（可稍后填写）</summary>
          <label>厂家<input v-model="create.manufacturer" maxlength="100" /></label>
          <label>型号<input v-model="create.model" maxlength="100" /></label>
          <label>序列号<input v-model="create.serialNumber" maxlength="128" /></label>
          <label>管理地址<input v-model="create.managementIp" maxlength="64" /></label>
        </details>
        <label v-if="create.deviceType === 'IPC'"
          ><input v-model="create.poeInput" type="checkbox" />支持PoE输入</label
        ><label v-if="create.deviceType === 'SWITCH'"
          ><input v-model="create.poeOutput" type="checkbox" />支持PoE输出</label
        >
        <div class="form-actions">
          <button class="primary" :disabled="busy">
            {{ busy ? '正在登记' : '注册并获取密钥' }}
          </button>
        </div>
      </form></DetailDrawer
    >
    <DetailDrawer v-if="secret" title="请立即保存设备密钥" @close="secret = ''"
      ><p class="video-notice">
        设备 {{ secretId }}。仅本次显示，不写浏览器存储；关闭后无法查回，遗失请明确轮换。
      </p>
      <p class="secret">{{ secret }}</p>
      <button @click="secret = ''">已保存，隐藏密钥</button></DetailDrawer
    >
    <DetailDrawer v-if="areaPanel" title="区域维护" @close="areaPanel = false"
      ><p>当前授权园区 {{ currentParkId }}。新楼栋仅园区维护角色可创建。</p>
      <ul>
        <li v-for="a in areas" :key="a.areaId">
          {{ a.name }} · {{ a.areaCode }}
          <button class="link" @click="Object.assign(area, { ...a, version: a.version })">
            修改名称
          </button>
        </li>
      </ul>
      <form class="video-form" @submit.prevent="saveArea">
        <label>名称<input v-model="area.name" required maxlength="100" /></label
        ><template v-if="!area.areaId"
          ><label
            >区域编号<input v-model="area.areaCode" required pattern="[A-Za-z0-9_-]{1,64}" /></label
          ><label
            >层级<select v-model="area.areaType">
              <option v-for="v in ['BUILDING', 'FLOOR', 'AREA']" :key="v">{{ v }}</option>
            </select></label
          ><label v-if="area.areaType !== 'BUILDING'"
            >父区域<select v-model="area.parentAreaId" required>
              <option value="">请选择</option>
              <option v-for="a in areas" :key="a.areaId" :value="a.areaId">{{ a.name }}</option>
            </select></label
          ></template
        ><button :disabled="busy">保存区域</button
        ><button
          type="button"
          @click="
            () => {
              area.areaId = ''
              area.name = ''
            }
          "
        >
          新增区域
        </button>
      </form></DetailDrawer
    >
  </div>
</template>
