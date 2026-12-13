<script setup lang="ts">
import { Cctv, Network } from 'lucide-vue-next'

// Positions refer to the illustration's native 1586 × 992 coordinates.
const hub = { x: 474, y: 257 }
const cameras = [
  { x: 132, y: 685, control: '112 315' },
  { x: 409, y: 808, control: '645 422' },
  { x: 887, y: 409, control: '736 145' },
]
const nodes = [...cameras, hub]
</script>

<template>
  <div class="campus-scene" aria-hidden="true">
    <div class="campus-map">
      <img
        src="../assets/campus-overview.webp"
        width="1586"
        height="992"
        fetchpriority="high"
        alt=""
      />
      <svg viewBox="0 0 1586 992" fill="none" stroke-linecap="round" class="connections">
        <g
          v-for="({ x, y, control }, index) in cameras"
          :key="x"
          :style="{ animationDelay: -index * 1.27 + 's' }"
        >
          <path
            v-for="style in ['link', 'trail', 'signal']"
            :key="style"
            :class="style"
            :d="`M${x} ${y} Q${control} ${hub.x} ${hub.y}`"
            :pathLength="style === 'signal' ? 100 : undefined"
          />
        </g>
        <g v-for="({ x, y }, i) in nodes" :key="'point' + x" :transform="`translate(${x} ${y})`">
          <circle class="heartbeat" r="14" :style="{ animationDelay: -i * 0.92 + 's' }" />
          <circle fill="#00b778" stroke="#fff" stroke-width="3" r="7" />
        </g>
      </svg>
      <div
        v-for="node in nodes"
        :key="node.x"
        class="map-pin"
        :class="{ hub: node === hub }"
        :style="{ left: (node.x / 1586) * 100 + '%', top: (node.y / 992) * 100 + '%' }"
      >
        <component :is="node === hub ? Network : Cctv" :stroke-width="1.8" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.campus-scene {
  position: absolute;
  inset: 0;
  overflow: hidden;
  z-index: -1;
  pointer-events: none;
  background: linear-gradient(145deg, #fcf9ed, #d4ede3 50%, #e6f6ef);
}
.campus-map {
  position: absolute;
  aspect-ratio: 1586/992;
  width: min(100%, calc((100% - var(--login-width) - var(--login-gutter) - 46px) * 1.78), 193svh);
  top: 50%;
  left: 0;
  transform: translateY(-50%);
  container-type: inline-size;
  mask-image:
    linear-gradient(transparent, #000 11%, #000 89%, transparent),
    linear-gradient(90deg, #000 75%, transparent);
  mask-composite: intersect;
}
.campus-map img,
.connections {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
.link {
  stroke: #04966f;
  stroke-width: 3;
}
.trail {
  stroke: #dffff2;
  stroke-width: 1.7;
  stroke-dasharray: 4 6;
}
.signal {
  stroke: #fff;
  stroke-width: 5;
  stroke-dasharray: 3 97;
  animation: transmit 4s ease-in-out infinite;
  animation-delay: inherit;
  filter: drop-shadow(0 0 3px #0fffaf);
}
.heartbeat {
  fill: #52ffc133;
  stroke: #fff;
  stroke-width: 2;
  transform-origin: center;
  transform-box: fill-box;
  animation: heartbeat 3.8s ease-out infinite;
}
@keyframes transmit {
  to {
    stroke-dashoffset: -100;
  }
}
@keyframes heartbeat {
  0% {
    transform: scale(0.5);
    opacity: 0;
  }
  15% {
    opacity: 1;
  }
  86%,
  100% {
    transform: scale(2.3);
    opacity: 0;
  }
}
.map-pin {
  position: absolute;
  width: clamp(26px, 3.15cqw, 64px);
  aspect-ratio: 1;
  transform: translate(-50%, calc(-100% - 1.32cqw));
  display: grid;
  place-items: center;
  border-radius: 32%;
  background: linear-gradient(135deg, #fff, #effff9e8);
  border: 1.5px solid white;
  color: #007555;
  box-shadow:
    0 6px 20px #123d333b,
    inset 0 -3px 5px #c6f9e9;
}
.map-pin svg {
  width: 58%;
  height: 58%;
}
.map-pin.hub {
  background: linear-gradient(145deg, #06b17c, #007456);
  color: white;
  box-shadow: 0 6px 20px #123d333b;
}
.map-pin:after {
  content: '';
  position: absolute;
  top: 100%;
  width: 2px;
  height: calc(1.32cqw + 1px);
  background: white;
}
@media (max-width: 1150px) and (min-width: 620px) {
  .campus-map {
    max-width: 164svh;
    top: 54%;
  }
}
@media (max-width: 850px) and (min-height: 541px), (max-width: 619px) {
  .campus-map {
    width: min(146vw, 910px);
    max-width: none;
    top: 0;
    transform: none;
    mask-image: linear-gradient(#000 66%, transparent 100%);
  }
}
</style>
