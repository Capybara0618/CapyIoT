<script setup lang="ts">
import { label } from '../video'
defineProps<{ value: string }>()
</script>
<template>
  <span
    class="value-badge"
    :class="{
      danger: ['FAULT', 'OFFLINE', 'ACTIVE'].includes(value),
      success: ['ONLINE', 'HEALTHY', 'CLOSED', 'RECOVERED', 'PASS'].includes(value),
      warning: ['OPEN', 'PENDING_REVIEW', 'PENDING_CLOSE', 'RETURNED', 'WARNING'].includes(value),
      progress: ['PROCESSING', 'ASSIGNED', 'ACCEPTED', 'IN_PROGRESS'].includes(value),
      verification: value === 'VERIFYING',
      neutral: [
        'UNKNOWN',
        'NO_DATA',
        'REGISTERED',
        'IN_SERVICE',
        'FRESH',
        'OUT_OF_SERVICE',
        'RETIRED',
        'CANCELLED',
        'REJECTED',
        'DISMISSED',
        'STALE',
      ].includes(value),
    }"
    >{{ label(value) }}</span
  >
</template>
