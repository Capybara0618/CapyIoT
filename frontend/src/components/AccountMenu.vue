<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  useId,
  watch,
  type Component,
} from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ChevronDown, LogOut, UserRound, ArrowUpRight } from 'lucide-vue-next'
import DetailDrawer from './DetailDrawer.vue'
import { logout, session } from '../session'
import { loadMe, me } from '../authorization'
import { roleNames } from '../rolePresentation'
defineProps<{ links: { path: string; title: string; icon: Component }[] }>()
const route = useRoute(),
  router = useRouter(),
  id = useId()
const root = ref<HTMLElement>(),
  trigger = ref<HTMLButtonElement>(),
  popup = ref<HTMLElement>()
const open = ref(false),
  profile = ref(false),
  busy = ref(false),
  profileError = ref('')
const name = computed(() => me.value?.displayName ?? session.value?.user.displayName ?? '当前用户')
const login = computed(() => me.value?.loginName ?? session.value?.user.loginName ?? '')
const roles = computed(() =>
  (me.value?.roleCodes ?? []).map((role) => roleNames[role] ?? role).join(' · '),
)
function close(restore = false) {
  open.value = false
  if (restore) trigger.value?.focus()
}
async function toggle() {
  open.value = !open.value
  if (open.value) {
    await nextTick()
    popup.value?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
  }
}
function outside(event: Event) {
  if (!root.value?.contains(event.target as Node)) close()
}
function keyboard(event: KeyboardEvent) {
  if (event.key === 'Escape' && open.value) {
    event.preventDefault()
    event.stopPropagation()
    close(true)
    return
  }
  if (!open.value || !['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  const items = [
    ...(popup.value?.querySelectorAll<HTMLElement>('[role="menuitem"]:not([disabled])') ?? []),
  ]
  const current = items.indexOf(document.activeElement as HTMLElement)
  const index =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? items.length - 1
        : (current + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
  items[index]?.focus()
}
async function showProfile() {
  close(true)
  profile.value = true
  profileError.value = ''
  try {
    await loadMe()
  } catch {
    profileError.value = '账号信息暂不可用，请稍后重试。'
  }
}
async function signOut() {
  if (busy.value) return
  busy.value = true
  try {
    await logout()
  } catch {
    /* Local credentials are cleared even if the server is unavailable. */
  } finally {
    close()
    profile.value = false
    await router.replace('/login')
    busy.value = false
  }
}
watch(
  () => route.fullPath,
  () => close(),
)
watch(
  () => session.value?.user.userId,
  () => {
    close()
    profile.value = false
  },
)
onMounted(() => {
  document.addEventListener('pointerdown', outside)
  document.addEventListener('focusin', outside)
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', outside)
  document.removeEventListener('focusin', outside)
})
</script>
<template>
  <div ref="root" class="user-menu" @keydown="keyboard">
    <button
      ref="trigger"
      class="account-trigger"
      aria-label="账号菜单"
      aria-haspopup="menu"
      :aria-expanded="open"
      :aria-controls="id"
      @click="toggle"
    >
      <span class="avatar">{{ login.slice(0, 1).toUpperCase() }}</span
      ><span class="account-trigger-name">{{ name }}</span
      ><ChevronDown :size="14" :class="{ rotated: open }" />
    </button>
    <div
      v-if="open"
      :id="id"
      ref="popup"
      class="user-popover account-popover"
      role="menu"
      aria-label="账号菜单"
    >
      <div class="account-identity">
        <span class="avatar">{{ login.slice(0, 1).toUpperCase() }}</span>
        <div>
          <strong>{{ name }}</strong
          ><span>{{ login }}</span>
        </div>
      </div>
      <div class="account-menu-group">
        <button role="menuitem" @click="showProfile">
          <UserRound :size="16" /><span>账号信息</span></button
        ><RouterLink v-for="link in links" :key="link.path" :to="link.path" role="menuitem"
          ><component :is="link.icon" :size="16" /><span>{{ link.title }}</span
          ><ArrowUpRight :size="13" class="account-menu-arrow"
        /></RouterLink>
      </div>
      <div class="account-menu-group account-menu-exit">
        <button role="menuitem" :disabled="busy" @click="signOut">
          <LogOut :size="16" /><span>{{ busy ? '正在退出…' : '退出登录' }}</span>
        </button>
      </div>
    </div>
  </div>
  <DetailDrawer v-if="profile" title="账号信息" @close="profile = false">
    <p v-if="profileError" class="video-error" role="alert">
      {{ profileError }}<button class="link" @click="showProfile">重试</button>
    </p>
    <template v-else
      ><div class="account-profile-heading">
        <span class="avatar">{{ login.slice(0, 1).toUpperCase() }}</span>
        <div>
          <h3>{{ name }}</h3>
          <p>{{ login }}</p>
        </div>
      </div>
      <dl class="account-profile-fields">
        <dt>角色</dt>
        <dd>{{ roles || '待核查' }}</dd>
        <dt>数据范围</dt>
        <dd>
          {{ me?.scopeSummaries.length ? '' : '暂无授权范围' }}
          <p v-for="scope in me?.scopeSummaries" :key="scope.grantId">
            {{ roleNames[scope.roleCode] ?? scope.roleCode }} ·
            {{
              scope.scopeType === 'NONE'
                ? '平台管理'
                : scope.scopeType === 'PARK'
                  ? '整个园区'
                  : scope.scopeType === 'AREA_SUBTREE'
                    ? '指定区域及下级'
                    : '本人分派任务'
            }}<span v-if="scope.parkId"> · {{ scope.parkId }}</span>
          </p>
        </dd>
      </dl></template
    >
  </DetailDrawer>
</template>
