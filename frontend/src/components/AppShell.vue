<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { MapPin, Bell, RefreshCw, Menu } from 'lucide-vue-next'
import BrandMark from './BrandMark.vue'
import DetailDrawer from './DetailDrawer.vue'
import AccountMenu from './AccountMenu.vue'
import { taskRole } from '../rolePresentation'
import { pages, navigationPending } from '../router'
import { request, type Health } from '../api'
import { authorizedParks, currentParkId, selectPark, loadMe, me } from '../authorization'

const route = useRoute()
const router = useRouter()
const health = ref<Health | null>(null)
const checking = ref(false)
const error = ref('')
const navigationOpen = ref(false)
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
const assignmentRole = computed(() => taskRole(me.value?.roleCodes ?? []))
const platformOnly = computed(
  () =>
    !!me.value?.roleCodes.includes('SYS_ADMIN') &&
    !me.value?.permissionCodes.includes('device.read'),
)
function canSee(path: string) {
  return path === '/observability'
    ? !!me.value?.roleCodes.includes('SYS_ADMIN')
    : !pagePermissions[path] || !!me.value?.permissionCodes.includes(pagePermissions[path]!)
}
const primaryPaths = computed(() =>
  platformOnly.value
    ? ['/dashboard', '/administration', '/observability']
    : assignmentRole.value
      ? ['/dashboard', '/workorders', '/devices', '/assistant']
      : ['/dashboard', '/devices', '/alarms', '/workorders', '/assistant'],
)
const visiblePages = computed(() =>
  primaryPaths.value.flatMap((path) => {
    const page = pages.find((p) => p.path === path)
    if (!page || !canSee(path)) return []
    return [
      {
        ...page,
        title:
          platformOnly.value && path === '/dashboard'
            ? '平台工作台'
            : assignmentRole.value && path === '/workorders'
              ? '我的维修'
              : assignmentRole.value && path === '/devices'
                ? '任务设备'
                : page.title,
      },
    ]
  }),
)
const auxiliaryPages = computed(() =>
  pages.filter(
    (p) =>
      ['/operation-records', '/administration', '/observability'].includes(p.path) &&
      canSee(p.path) &&
      !visiblePages.value.some((item) => item.path === p.path),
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
        <BrandMark />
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
      <img src="../assets/campus-dawn.webp" width="1024" height="1536" alt="" class="sidebar-art" />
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
            me
              ? platformOnly
                ? '平台管理'
                : currentParkId
                  ? '园区'
                  : '无园区范围'
              : '正在核验范围'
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
              <RefreshCw :size="17" :class="{ spinning: checking }" />
            </button>
          </div>
          <RouterLink
            v-if="canSee('/alarms')"
            class="icon-button header-alarms"
            to="/alarms"
            aria-label="查看异常"
            title="查看异常"
          >
            <Bell :size="18" />
          </RouterLink>
          <AccountMenu :links="auxiliaryPages" />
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
