<script setup lang="ts">
import { computed } from 'vue'
import { BaseEdge, getBezierPath, type EdgeProps } from '@xyflow/vue'
const props = defineProps<EdgeProps>()
const path = computed(
  () =>
    getBezierPath({
      sourceX: props.sourceX,
      sourceY: props.sourceY,
      targetX: props.targetX,
      targetY: props.targetY,
      sourcePosition: props.sourcePosition,
      targetPosition: props.targetPosition,
      curvature: 0.3,
    })[0],
)
</script>
<template>
  <g
    class="monitor-relation"
    :class="['relation-' + data?.tone, { 'relation-focused': data?.focused }]"
  >
    <BaseEdge :id="id" :path="path" class="monitor-relation-base" />
    <path
      v-if="data?.flowing"
      :d="path"
      class="monitor-relation-flow"
      fill="none"
      aria-hidden="true"
    />
  </g>
</template>
