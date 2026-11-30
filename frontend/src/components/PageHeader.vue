<script setup lang="ts">
import { useRoute } from 'vue-router'
const route = useRoute()
</script>
<template>
  <header class="page-header">
    <div>
      <h1>{{ route.meta.title }}</h1>
    </div>
    <div class="page-actions"><slot /></div>
  </header>
</template>
