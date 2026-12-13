<script setup lang="ts">
import mark from '../assets/mark.svg'
withDefaults(defineProps<{ state?: 'idle' | 'account' | 'password' | 'pending' | 'failed' }>(), {
  state: 'idle',
})
</script>

<template>
  <svg class="capy-mark" viewBox="0 0 1250 1250" :data-state="state" aria-hidden="true">
    <image :href="mark" width="1250" height="1250" />
    <g class="lens">
      <circle cx="566" cy="555" r="112" fill="white" />
      <g class="pupil">
        <circle cx="566" cy="555" r="79" fill="#004d36" />
        <circle cx="600" cy="526" r="19" fill="white" />
      </g>
    </g>
    <g class="eyelid">
      <circle cx="566" cy="555" r="155" fill="#004d36" />
      <path
        d="M460 555Q566 659 672 555"
        stroke="#91fbd1"
        stroke-width="36"
        stroke-linecap="round"
        fill="none"
      />
    </g>
    <circle
      v-if="state === 'pending'"
      class="aperture"
      cx="566"
      cy="555"
      r="137"
      stroke="#aaffda"
      stroke-width="34"
      stroke-linecap="round"
      stroke-dasharray="310 550"
      fill="none"
    />
  </svg>
</template>
<style scoped>
.capy-mark {
  display: block;
  width: 48px;
  height: auto;
}
.pupil,
.eyelid,
.aperture {
  transform-origin: 566px 555px;
}
.pupil {
  transition: transform 0.25s var(--ease-out);
}
.eyelid {
  opacity: 0;
  transition: opacity 0.12s;
}
[data-state='idle'] .eyelid {
  animation: blink 7s ease-in-out infinite;
}
[data-state='account'] .pupil {
  transform: translate(21px, 18px) scale(0.9);
}
[data-state='password'] .eyelid {
  opacity: 1;
}
.aperture {
  animation: focus-ring 1.1s linear infinite;
}
[data-state='failed'] {
  animation: shake 0.38s ease-out;
}
@keyframes blink {
  0%,
  71%,
  76%,
  100% {
    opacity: 0;
  }
  73%,
  74% {
    opacity: 1;
  }
}
@keyframes focus-ring {
  to {
    transform: rotate(360deg);
  }
}
@keyframes shake {
  25%,
  75% {
    transform: translateX(-3px);
  }
  50% {
    transform: translateX(3px);
  }
}
</style>
