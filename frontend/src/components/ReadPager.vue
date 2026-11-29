<script setup lang="ts">
defineProps<{ page: number; total: number; size?: number; loading?: boolean }>()
defineEmits<{ change: [page: number] }>()
</script>
<template>
  <nav class="video-pager" aria-label="详情记录分页">
    <span>共 {{ total }} 项 · 第 {{ page }} 页</span>
    <button :disabled="loading || page <= 1" @click="$emit('change', page - 1)">上一页记录</button>
    <button :disabled="loading || page * (size ?? 20) >= total" @click="$emit('change', page + 1)">
      下一页记录
    </button>
  </nav>
</template>
