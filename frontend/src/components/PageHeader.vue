<script setup lang="ts">
import { useRoute } from 'vue-router'
const route = useRoute()
defineProps<{ title?: string }>()
</script>
<template>
  <header class="page-header">
    <div>
      <h1>{{ title ?? route.meta.title }}</h1>
    </div>
    <div class="page-actions"><slot /></div>
  </header>
</template>
