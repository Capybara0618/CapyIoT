<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronDown, ChevronRight, Building2, Layers, MapPin } from 'lucide-vue-next'
import type { Area } from '../video'
const props = defineProps<{ areas: Area[]; selected: string; allLabel?: string }>()
defineEmits<{ select: [id: string] }>()
const collapsed = ref(new Set<string>())
const rows = computed(() => {
  const result: { area: Area; depth: number; children: boolean }[] = [],
    seen = new Set<string>(),
    known = new Set(props.areas.map((a) => a.areaId))
  const visit = (id: string | null, depth: number) => {
    for (const a of props.areas.filter((a) =>
      id === null ? !a.parentAreaId || !known.has(a.parentAreaId) : a.parentAreaId === id,
    )) {
      if (seen.has(a.areaId)) continue
      seen.add(a.areaId)
      const children = props.areas.some((c) => c.parentAreaId === a.areaId)
      result.push({ area: a, depth, children })
      if (!collapsed.value.has(a.areaId)) visit(a.areaId, depth + 1)
    }
  }
  visit(null, 0)
  return result
})
function toggle(id: string) {
  const next = new Set(collapsed.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  collapsed.value = next
}
watch(
  () => props.selected,
  () => {
    const next = new Set(collapsed.value),
      seen = new Set<string>()
    let a = props.areas.find((a) => a.areaId === props.selected)
    while (a?.parentAreaId && !seen.has(a.parentAreaId)) {
      seen.add(a.parentAreaId)
      next.delete(a.parentAreaId)
      a = props.areas.find((p) => p.areaId === a!.parentAreaId)
    }
    collapsed.value = next
  },
)
</script>
<template>
  <nav class="monitor-area-tree" aria-label="楼栋楼层与区域">
    <button
      class="monitor-area-all"
      :aria-current="!selected ? 'true' : undefined"
      @click="$emit('select', '')"
    >
      <Building2 :size="16" />{{ allLabel ?? '全部授权区域' }}
    </button>
    <div
      v-for="row in rows"
      :key="row.area.areaId"
      class="monitor-area-row"
      :style="{ paddingLeft: row.depth * 14 + 'px' }"
    >
      <button
        v-if="row.children"
        class="monitor-area-toggle"
        :aria-label="(collapsed.has(row.area.areaId) ? '展开' : '折叠') + row.area.name"
        :aria-expanded="!collapsed.has(row.area.areaId)"
        @click="toggle(row.area.areaId)"
      >
        <component
          :is="collapsed.has(row.area.areaId) ? ChevronRight : ChevronDown"
          :size="13"
        /></button
      ><span v-else class="monitor-area-spacer"></span
      ><button
        :aria-current="selected === row.area.areaId ? 'true' : undefined"
        @click="$emit('select', row.area.areaId)"
      >
        <component
          :is="
            row.area.areaType === 'BUILDING'
              ? Building2
              : row.area.areaType === 'FLOOR'
                ? Layers
                : MapPin
          "
          :size="15"
        /><span>{{ row.area.name }}</span>
      </button>
    </div>
  </nav>
</template>
