<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import PageHeader from '../components/PageHeader.vue'
import { command, core, loadMe, allowed } from '../video'
import DetailDrawer from '../components/DetailDrawer.vue'
import { roleNames } from '../rolePresentation'
import { Plus, Search, RefreshCw, History, UserRound } from 'lucide-vue-next'
interface Grant {
  grantId: string
  roleCode: string
  scopeType: string
  parkId: string | null
  rootAreaIds: string[]
  assignmentRelation: string | null
}
interface User {
  userId: string
  loginName: string
  displayName: string
  status: string
  version: number
  grants?: Grant[]
}
const users = ref<User[]>([]),
  selected = ref<User | null>(null),
  creating = ref(false),
  search = ref('')
const error = ref(''),
  busy = ref(false),
  loaded = ref(false)
const create = reactive({ loginName: '', displayName: '', password: '' }),
  grant = reactive({ roleCode: 'OPS_OPERATOR', scopeType: 'PARK', parkId: 'CAMPUS-A', roots: '' })
const matches = computed(() =>
  users.value.filter((user) =>
    (user.loginName + ' ' + user.displayName)
      .toLowerCase()
      .includes(search.value.trim().toLowerCase()),
  ),
)
const grantDirty = computed(
  () =>
    grant.roleCode !== 'OPS_OPERATOR' ||
    grant.scopeType !== 'PARK' ||
    grant.parkId !== 'CAMPUS-A' ||
    !!grant.roots,
)
const scopeName = (type: string) =>
  ({
    NONE: '平台管理',
    PARK: '整个园区',
    AREA_SUBTREE: '指定区域及下级',
    ASSIGNED_TO_ME: '本人分派任务',
  })[type] ?? type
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
  loaded.value = false
  try {
    users.value = await core<User[]>('/users')
    loaded.value = true
  } catch (cause) {
    users.value = []
    throw cause
  }
}
function closeCreate() {
  creating.value = false
  Object.assign(create, { loginName: '', displayName: '', password: '' })
  error.value = ''
}
function closeSelected() {
  selected.value = null
  Object.assign(grant, {
    roleCode: 'OPS_OPERATOR',
    scopeType: 'PARK',
    parkId: 'CAMPUS-A',
    roots: '',
  })
  error.value = ''
}
async function open(id: string) {
  selected.value = await core<User>('/users/' + id)
}
async function createUser() {
  await run(async () => {
    await command('/users', create)
    Object.assign(create, { loginName: '', displayName: '', password: '' })
    creating.value = false
    await load()
  })
}
async function toggleUser() {
  const u = selected.value
  if (!u) return
  await run(async () => {
    await command(
      '/users/' + u.userId,
      { status: u.status === 'ACTIVE' ? 'DISABLED' : 'ACTIVE', expectedVersion: u.version },
      'PATCH',
    )
    await open(u.userId)
    await load()
  })
}
async function addGrant() {
  const user = selected.value
  if (!user) return
  const admin = grant.roleCode === 'SYS_ADMIN',
    assigned = ['REPAIR_TECH', 'ACCEPTANCE_STAFF'].includes(grant.roleCode)
  await run(async () => {
    await command('/users/' + user.userId + '/grants', {
      roleCode: grant.roleCode,
      scopeType: admin ? 'NONE' : assigned ? 'ASSIGNED_TO_ME' : grant.scopeType,
      parkId: admin ? null : grant.parkId,
      rootAreaIds:
        !admin && !assigned && grant.scopeType === 'AREA_SUBTREE'
          ? grant.roots
              .split(',')
              .map((r) => r.trim())
              .filter(Boolean)
          : [],
      assignmentRelation: assigned
        ? grant.roleCode === 'REPAIR_TECH'
          ? 'REPAIRER'
          : 'ACCEPTOR'
        : null,
    })
    Object.assign(grant, {
      roleCode: 'OPS_OPERATOR',
      scopeType: 'PARK',
      parkId: 'CAMPUS-A',
      roots: '',
    })
    await open(user.userId)
    await load()
  })
}
async function revoke(g: Grant) {
  const reason = window.prompt('请说明撤销授权的原因。相关旧登录会话会立即失效。')
  if (!reason || !selected.value) return
  const id = selected.value.userId
  await run(async () => {
    await command('/grants/' + g.grantId + '/revoke', { reason })
    await open(id)
    await load()
  })
}
onMounted(() =>
  run(async () => {
    await loadMe()
    await load()
  }),
)
</script>
<template>
  <div class="video-page administration-page">
    <PageHeader
      ><RouterLink class="admin-audit-link" to="/operation-records"
        ><History :size="15" />操作记录</RouterLink
      ><button
        v-if="allowed('platform.user.manage').value"
        class="primary"
        :disabled="busy"
        @click="creating = true"
      >
        <Plus :size="16" />新增账号
      </button></PageHeader
    >
    <p v-if="error && !selected && !creating" class="video-error" role="alert">
      {{ error }}<button class="link" @click="run(load)">重试</button>
    </p>
    <section class="video-panel queue-panel">
      <div class="admin-account-toolbar">
        <label class="admin-account-search"
          ><Search :size="16" /><input
            v-model="search"
            aria-label="搜索账号或姓名"
            placeholder="搜索账号或姓名" /></label
        ><span>{{
          loaded ? matches.length + ' 个账号' : busy ? '正在读取账号' : '列表暂不可用'
        }}</span
        ><button
          class="queue-icon-button"
          aria-label="刷新账号"
          :disabled="busy"
          @click="run(load)"
        >
          <RefreshCw :size="16" />
        </button>
      </div>
      <div class="video-table-wrap">
        <table class="video-table queue-table">
          <thead>
            <tr>
              <th>账号</th>
              <th>姓名</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="user in matches" :key="user.userId">
              <td>
                <span class="admin-user-name"><UserRound :size="17" />{{ user.loginName }}</span>
              </td>
              <td>{{ user.displayName }}</td>
              <td>
                <span :class="['admin-user-status', { enabled: user.status === 'ACTIVE' }]">{{
                  user.status === 'ACTIVE'
                    ? '正常'
                    : user.status === 'DISABLED'
                      ? '已停用'
                      : '已锁定'
                }}</span>
              </td>
              <td>
                <button class="link" :disabled="busy" @click="run(() => open(user.userId))">
                  管理授权
                </button>
              </td>
            </tr>
            <tr v-if="loaded && !matches.length">
              <td colspan="4" class="queue-empty">暂无匹配账号</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <DetailDrawer
      v-if="selected"
      :title="selected.displayName + ' · 账号与授权'"
      :dirty="grantDirty"
      :busy="busy"
      @close="closeSelected"
    >
      <p v-if="error" class="video-error" role="alert">{{ error }}</p>
      <div class="admin-user-heading">
        <div>
          <strong>{{ selected.loginName }}</strong>
          <p>{{ selected.status === 'ACTIVE' ? '账号正常' : '账号已停用或锁定' }}</p>
        </div>
        <button
          v-if="allowed('platform.user.manage').value"
          :class="{ danger: selected.status === 'ACTIVE' }"
          :disabled="busy"
          @click="toggleUser"
        >
          {{ selected.status === 'ACTIVE' ? '停用账号' : '启用账号' }}
        </button>
      </div>
      <h3 class="admin-section-heading">当前授权</h3>
      <p v-if="!selected.grants?.length" class="video-muted">尚未分配角色与数据范围</p>
      <ul class="admin-grant-list">
        <li v-for="g in selected.grants" :key="g.grantId">
          <div>
            <strong>{{ roleNames[g.roleCode] ?? g.roleCode }}</strong>
            <p>
              {{ scopeName(g.scopeType) }}<span v-if="g.parkId"> · {{ g.parkId }}</span>
            </p>
            <p v-if="g.rootAreaIds.length" class="video-muted">
              区域：{{ g.rootAreaIds.join('、') }}
            </p>
          </div>
          <button
            v-if="allowed('platform.grant.revoke').value"
            class="link danger"
            :disabled="busy"
            @click="revoke(g)"
          >
            撤销
          </button>
        </li>
      </ul>
      <details v-if="allowed('platform.grant.assign').value" class="admin-add-grant">
        <summary>添加角色与数据范围</summary>
        <form class="video-form" @submit.prevent="addGrant">
          <label
            >角色<select v-model="grant.roleCode">
              <option v-for="(name, code) in roleNames" :key="code" :value="code">
                {{ name }}
              </option>
            </select></label
          ><template v-if="grant.roleCode !== 'SYS_ADMIN'"
            ><label>园区编号<input v-model="grant.parkId" required /></label
            ><template v-if="!['REPAIR_TECH', 'ACCEPTANCE_STAFF'].includes(grant.roleCode)"
              ><label
                >范围<select v-model="grant.scopeType">
                  <option value="PARK">整个园区</option>
                  <option value="AREA_SUBTREE">指定区域及下级</option>
                </select></label
              ><label v-if="grant.scopeType === 'AREA_SUBTREE'"
                >区域编号，以逗号分隔<input v-model="grant.roots" required /></label></template
          ></template>
          <p class="video-muted">授权变化会使该用户的旧登录失效。维修和验收仅获得本人任务范围。</p>
          <button class="primary" :disabled="busy">新增授权</button>
        </form>
      </details>
    </DetailDrawer>
    <DetailDrawer
      v-if="creating"
      title="新增账号"
      :dirty="!!(create.loginName || create.displayName || create.password)"
      :busy="busy"
      @close="closeCreate"
      ><form class="video-form" @submit.prevent="createUser">
        <p v-if="error" class="video-error" role="alert">{{ error }}</p>
        <label
          >登录名<input
            v-model="create.loginName"
            required
            pattern="[A-Za-z0-9_.@-]{1,64}"
            autocomplete="off" /></label
        ><label>显示姓名<input v-model="create.displayName" required maxlength="100" /></label
        ><label
          >初始密码<input
            v-model="create.password"
            type="password"
            required
            minlength="6"
            maxlength="256"
            autocomplete="new-password" /></label
        ><button class="primary" :disabled="busy">创建账号</button>
      </form></DetailDrawer
    >
  </div>
</template>
