<script setup lang="ts">
import { ref, onBeforeUnmount, watch } from 'vue'
import { useRoute } from 'vue-router'
import AppShell from './components/AppShell.vue'
import { onReadInvalidated } from './readContext'
import { loadMe } from './authorization'

const route = useRoute()
const viewGeneration = ref(0),
  forbidden = ref(false),
  retrying = ref(false)
const unsubscribe = onReadInvalidated((reason) => {
  if (reason === 'write') return
  ++viewGeneration.value
  forbidden.value = reason === 'authorization'
})
watch(
  () => route.fullPath,
  () => {
    forbidden.value = false
  },
)
async function retryAccess() {
  retrying.value = true
  try {
    await loadMe()
    forbidden.value = false
  } catch {
    forbidden.value = true
  } finally {
    retrying.value = false
  }
}
onBeforeUnmount(unsubscribe)
</script>

<template>
  <RouterView v-if="route.path === '/login'" />
  <AppShell v-else>
    <section v-if="forbidden" class="video-panel" role="alert">
      <h1>当前内容不可访问</h1>
      <p>权限或数据范围可能已变化，之前显示的内容已清除。</p>
      <button :disabled="retrying" @click="retryAccess">重新核对权限</button>
      <RouterLink to="/dashboard">返回工作台</RouterLink>
    </section>
    <RouterView v-else :key="viewGeneration" v-slot="{ Component, route: pageRoute }">
      <Transition name="page-arrive" mode="out-in" appear>
        <component
          :is="Component"
          :key="String(pageRoute.matched.at(-1)?.path ?? pageRoute.path) + ':' + viewGeneration"
        />
      </Transition>
    </RouterView>
  </AppShell>
</template>
