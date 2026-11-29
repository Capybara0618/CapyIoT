<script setup lang="ts">
defineProps<{
  status: string
  error?: Error | null
  updatedAt?: string | null
  timeLabel?: string
}>()
defineEmits<{ retry: [] }>()
</script>
<template>
  <p v-if="status === 'loading'" class="read-state" role="status">正在读取…</p>
  <p v-else-if="status === 'refreshing'" class="read-state" role="status">
    后台更新中，保留上次结果
  </p>
  <p v-else-if="status === 'error' || status === 'stale'" class="read-state warning" role="status">
    {{ error?.message ?? '显示有时间限制的上次快照，请核对最新结果' }}
    <button type="button" class="link" @click="$emit('retry')">重试</button>
  </p>
  <p v-else-if="status === 'empty'" class="read-state">没有符合当前条件的记录。</p>
  <p v-if="updatedAt" class="video-muted read-time">
    {{ timeLabel ?? '读取返回时间' }}：{{ new Date(updatedAt).toLocaleString() }}
  </p>
</template>
