<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Layers3, MapPin, Bell, ChevronDown, LogOut, RefreshCw, Menu } from 'lucide-vue-next'
import DetailDrawer from './DetailDrawer.vue'
import { pages, navigationPending } from '../router'
import { logout, session } from '../session'
import { request, type Health } from '../api'
import { authorizedParks, currentParkId, selectPark, loadMe, me } from '../authorization'

const route = useRoute()
const router = useRouter()
const health = ref<Health | null>(null)
const checking = ref(false)
const error = ref('')
const navigationOpen = ref(false)
const role = computed(() => session.value?.user.displayName ?? '当前用户')
const supervisorPaths = ['/dashboard', '/devices', '/alarms', '/workorders', '/assistant']
const pagePermissions: Record<string, string> = {
  '/devices': 'device.read',
  '/alarms': 'incident.read',
  '/workorders': 'workorder.read',
  '/assistant': 'agent.use',
  '/events': 'event.read',
  '/scenarios': 'device.read',
  '/operation-records': 'platform.audit.read',
  '/administration': 'platform.user.read',
}
const supervisor = computed(() => me.value?.roleCodes.includes('OPS_SUPERVISOR'))
function canSee(path: string) {
  return path === '/observability'
    ? !!me.value?.roleCodes.includes('SYS_ADMIN')
    : !pagePermissions[path] || !!me.value?.permissionCodes.includes(pagePermissions[path]!)
}
const auxiliaryPages = computed(() =>
  pages.filter(
    (p) =>
      ['/operation-records', '/administration', '/observability'].includes(p.path) &&
      canSee(p.path),
  ),
)
const visiblePages = computed(() =>
  pages
    .filter((page) => {
      if (page.path === '/topology') return false
      if (!canSee(page.path)) return false
      if (supervisor.value) return supervisorPaths.includes(page.path)
      if (page.path === '/operation-records')
        return me.value?.permissionCodes.includes('platform.audit.read') ?? false
      const admin = session.value?.user.roleCodes.includes('SYS_ADMIN')
      const business = session.value?.user.roleCodes.some((role) => role !== 'SYS_ADMIN')
      return ['/administration', '/observability'].includes(page.path)
        ? admin
        : page.path === '/dashboard' || business
    })
    .sort(
      (a, b) =>
        [
          '/dashboard',
          '/devices',
          '/alarms',
          '/workorders',
          '/topology',
          '/assistant',
          '/events',
          '/scenarios',
          '/operation-records',
          '/administration',
          '/observability',
        ].indexOf(a.path) -
        [
          '/dashboard',
          '/devices',
          '/alarms',
          '/workorders',
          '/topology',
          '/assistant',
          '/events',
          '/scenarios',
          '/operation-records',
          '/administration',
          '/observability',
        ].indexOf(b.path),
    ),
)
async function changePark(event: Event) {
  const id = (event.target as HTMLSelectElement).value
  await router.replace({ path: route.path, query: {} })
  selectPark(id)
}

async function checkHealth() {
  checking.value = true
  error.value = ''
  try {
    health.value = await request<Health>('/health')
  } catch (cause) {
    health.value = null
    error.value = (cause as Error).message
  } finally {
    checking.value = false
  }
}

async function signOut() {
  await logout()
  await router.replace('/login')
}

onMounted(() => {
  void checkHealth()
  void loadMe().catch(() => {})
})
</script>

<template>
  <div class="app-shell">
    <div
      v-if="navigationPending"
      class="navigation-progress"
      role="progressbar"
      aria-label="正在打开页面"
    >
      <span></span>
    </div>
    <a class="skip-link" href="#main-content">跳到主要内容</a>
    <aside class="sidebar" aria-label="主导航">
      <RouterLink class="brand" to="/dashboard" aria-label="CapyIoT 首页">
        <Layers3 :size="29" :stroke-width="1.7" />
        <span>CapyIoT</span>
      </RouterLink>
      <nav>
        <RouterLink
          v-for="page in visiblePages"
          :key="page.path"
          :to="page.path"
          :title="page.title"
          :class="{
            active:
              route.path === page.path ||
              (page.path === '/assistant' && route.path.startsWith('/assistant/')),
          }"
        >
          <component :is="page.icon" :size="19" :stroke-width="1.7" />
          <span>{{ page.title }}</span>
        </RouterLink>
      </nav>
    </aside>
    <div class="workspace">
      <header class="topbar">
        <button
          class="icon-button mobile-nav-trigger"
          aria-label="打开主导航"
          :aria-expanded="navigationOpen"
          @click="navigationOpen = true"
        >
          <Menu :size="20" />
        </button>
        <div class="campus">
          <MapPin :size="16" /><span>{{
            me ? (currentParkId ? '园区' : '无园区范围') : '正在核验范围'
          }}</span
          ><span v-if="currentParkId" class="campus-code">{{ currentParkId }}</span>
          <select
            v-if="authorizedParks.length > 1"
            :value="currentParkId"
            aria-label="切换授权园区"
            @change="changePark"
          >
            <option v-for="park in authorizedParks" :key="park" :value="park">{{ park }}</option>
          </select>
        </div>
        <div class="topbar-actions">
          <div class="health-indicator" role="status" :title="error || health?.checkedAt">
            <span class="status-dot" :class="{ success: health, failed: error }"></span>
            <span class="sr-only">{{
              checking ? '正在检查入口' : health ? '入口可达' : '入口暂不可达'
            }}</span>
            <button
              class="icon-button"
              aria-label="重新检查服务连接"
              :disabled="checking"
              @click="checkHealth"
            >
              <RefreshCw :size="14" :class="{ spinning: checking }" />
            </button>
          </div>
          <RouterLink
            class="icon-button header-alarms"
            to="/alarms"
            aria-label="查看异常"
            title="查看异常"
          >
            <Bell :size="18" />
          </RouterLink>
          <details class="user-menu">
            <summary>
              <span class="avatar">{{
                session?.user.loginName.slice(0, 1).toUpperCase()
              }}</span><span>{{ role }}</span
              ><ChevronDown :size="14" />
            </summary>
            <div class="user-popover">
              <span>{{ session?.user.loginName }}</span><RouterLink
                v-for="page in auxiliaryPages"
                :key="page.path"
                :to="page.path"
                >{{ page.title }}</RouterLink
              ><button @click="signOut"><LogOut :size="16" />退出登录</button>
            </div>
          </details>
        </div>
      </header>
      <main id="main-content" class="page-content" tabindex="-1"><slot /></main>
    </div>
    <DetailDrawer v-if="navigationOpen" title="导航" @close="navigationOpen = false">
      <nav class="mobile-navigation" aria-label="移动主导航">
        <RouterLink
          v-for="page in visiblePages"
          :key="page.path"
          :to="page.path"
          @click="navigationOpen = false"
          ><component :is="page.icon" :size="19" /><span>{{ page.title }}</span></RouterLink
        >
      </nav>
    </DetailDrawer>
  </div>
</template>
