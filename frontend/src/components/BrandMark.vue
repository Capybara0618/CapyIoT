<script setup lang="ts">
import { useId } from 'vue'

const id = useId()
const orbit = 'M 80 24 A 37 37 0 1 0 80 76'
</script>

<template>
  <svg class="capy-mark" viewBox="0 0 100 100" fill="none" aria-hidden="true">
    <defs>
      <linearGradient :id="id + '-jade'" x1=".85" y1="0" x2=".25" y2="1">
        <stop stop-color="#20dcb3" />
        <stop offset=".4" stop-color="#00b581" />
        <stop offset=".8" stop-color="#008562" />
        <stop offset="1" stop-color="#005a51" />
      </linearGradient>
      <linearGradient :id="id + '-edge'" x1="0" y1="0" x2=".8" y2="1">
        <stop stop-color="#d0fff0" />
        <stop offset=".55" stop-color="#66f6c4" />
        <stop offset="1" stop-color="#04ac90" />
      </linearGradient>
    </defs>
    <path :d="orbit" stroke-linecap="round" stroke-width="19" :stroke="'url(#' + id + '-jade)'" />
    <path
      d="M 13 73 A 46.5 46.5 0 0 1 86.7 17.25 Q 91 22 88.2 28 C 63 -2 16 15 13 53 Q 12 64 13 73Z"
      :fill="'url(#' + id + '-edge)'"
      opacity=".75"
    />
    <path
      d="M 7 55 C 13 84 52 96 73.2 69.3 A 9.5 9.5 0 0 1 86.7 82.75 A 46.5 46.5 0 0 1 7 55Z"
      :fill="'url(#' + id + '-edge)'"
    />
    <path
      class="signal"
      :d="orbit"
      pathLength="100"
      stroke="#f0fff8"
      stroke-linecap="round"
      stroke-width="6"
      stroke-dasharray="1 110"
    />
    <path
      class="spark"
      d="M 56 30 Q 58 24 60 30 C 63 43 66 45 79 48 Q 85 50 79 52 C 66 55 63 57 60 70 Q 58 76 56 70 C 53 57 50 55 37 52 Q 31 50 37 48 C 50 45 53 43 56 30Z"
      :fill="'url(#' + id + '-jade)'"
    />
  </svg>
</template>

<style scoped>
.capy-mark {
  display: block;
  width: 44px;
  height: auto;
  filter: drop-shadow(0 3px 5px #00725620);
}
.signal {
  opacity: 0;
  animation: signal 5.4s ease-in-out infinite;
}
.spark {
  transform-origin: 58px 50px;
  animation: glint 5.4s ease-in-out infinite;
}
@keyframes signal {
  0% {
    stroke-dashoffset: 0;
    opacity: 0;
  }
  6%,
  30% {
    opacity: 1;
  }
  38%,
  100% {
    stroke-dashoffset: -99;
    opacity: 0;
  }
}
@keyframes glint {
  0%,
  30% {
    transform: scale(1);
  }
  39% {
    transform: scale(0.82) rotate(26deg);
  }
  50%,
  100% {
    transform: scale(1) rotate(90deg);
  }
}
</style>
