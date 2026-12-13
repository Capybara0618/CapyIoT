<template>
  <div class="tide" aria-hidden="true">
    <svg viewBox="0 0 1600 1000" preserveAspectRatio="none" fill="none">
      <defs>
        <linearGradient id="mist" x1="0" x2=".95" y1=".2" y2=".8">
          <stop stop-color="#ffffff" />
          <stop offset=".25" stop-color="#c3f8cb" />
          <stop offset=".56" stop-color="#fafef3" />
          <stop offset=".83" stop-color="#56d9be" />
          <stop offset="1" stop-color="#007d71" />
        </linearGradient>
        <linearGradient id="silk" x1=".03" y1=".55" x2=".86" y2=".2">
          <stop stop-color="#038979" />
          <stop offset=".09" stop-color="#34d6ac" />
          <stop offset=".23" stop-color="#ddffda" />
          <stop offset=".57" stop-color="#ffffff" />
          <stop offset=".78" stop-color="#75e9cb" />
          <stop offset=".92" stop-color="#0abd99" />
          <stop offset="1" stop-color="#abffe1" />
        </linearGradient>
        <linearGradient id="jade" x1=".18" y1=".45" x2=".73" y2=".87">
          <stop stop-color="#f8fff5" />
          <stop offset=".07" stop-color="#b7f6cd" />
          <stop offset=".21" stop-color="#60e5af" />
          <stop offset=".38" stop-color="#10b792" />
          <stop offset=".57" stop-color="#afffe4" />
          <stop offset=".85" stop-color="#eafff8" />
          <stop offset="1" stop-color="#99eed6" />
        </linearGradient>
        <linearGradient id="sheen" x1=".2" y1="0" x2=".35" y2="1">
          <stop stop-color="white" />
          <stop offset=".22" stop-color="white" stop-opacity=".14" />
          <stop offset=".65" stop-color="#0fb995" stop-opacity=".18" />
          <stop offset="1" stop-color="#fff" stop-opacity=".9" />
        </linearGradient>
      </defs>
      <g class="crest">
        <path
          d="M-400 820 C350 1470 792 254 1240 245 S1770 13 2070 -520 V1520 H-400Z"
          fill="url(#mist)"
        />
        <path
          d="M-400 820 C350 1470 792 254 1240 245 S1770 13 2070 -520"
          stroke="white"
          stroke-width="3"
        />
        <path
          d="M-400 911 C410 1310 832 362 1230 275 S1800 132 2070 -520"
          stroke="#fff"
          stroke-opacity=".55"
        />
      </g>
      <g class="current">
        <path
          d="M-360 148 C269 244 260 1062 945 730 S1252 25 2050 81 L2050 365 C1355 26 1434 800 901 825 S120 434 -360 668Z"
          fill="url(#silk)"
          stroke="white"
          stroke-width="2"
        />
        <path
          d="M-360 148 C269 244 260 1062 945 730 S1252 25 2050 81 L2050 114 C1372 35 1347 412 930 746 S105 247 -360 194Z"
          fill="url(#sheen)"
        />
        <path
          d="M-360 119 C278 227 263 1059 945 725 S1234 2 2050 58"
          stroke="#fff"
          stroke-opacity=".72"
        />
        <path
          d="M-360 655 C60 197 355 1026 984 738 S1383 60 2050 365"
          stroke="#ecfff5"
          stroke-width="1.5"
        />
      </g>
      <g class="swell">
        <path
          d="M-390 440 C180 215 238 754 662 814 S1450 488 1990 886 V1550 H-390Z"
          fill="url(#jade)"
        />
        <path
          d="M-390 440 C180 215 238 754 662 814 S1450 488 1990 886 C1408 700 902 1160 417 997 S150 430 -390 501Z"
          fill="url(#sheen)"
          stroke="white"
          stroke-width="2"
        />
        <path
          d="M-390 490 C235 125 188 838 688 835 S1460 429 1990 962"
          stroke="white"
          stroke-opacity=".7"
        />
        <path
          d="M-390 1072 C233 500 261 1271 1080 900 S1530 1114 2010 410 V1500 H-390Z"
          fill="url(#sheen)"
          stroke="#ffffffac"
          stroke-width="2"
        />
      </g>
    </svg>
  </div>
</template>

<style scoped>
.tide {
  position: absolute;
  inset: 0;
  overflow: hidden;
  pointer-events: none;
  background:
    radial-gradient(ellipse at 46% 30%, #fffffa 3%, transparent 52%),
    radial-gradient(ellipse at 15% 20%, #eaffcd 0%, transparent 40%),
    linear-gradient(118deg, #b3f4db 4%, #edfff5 40%, #a4efd9 75%, #4fdab2);
}
.tide svg {
  display: block;
  width: max(100%, 98svh);
  height: 100%;
  position: absolute;
  left: 50%;
  transform: translateX(-50%);
}
.tide g {
  transform-origin: center;
}
.crest {
  animation: crest 16s ease-in-out infinite alternate;
}
.current {
  animation: current 11s ease-in-out infinite alternate;
}
.swell {
  animation: swell 13s ease-in-out infinite alternate;
}
@keyframes crest {
  from {
    transform: translate(-6%, -8%) rotate(-6deg);
  }
  to {
    transform: translate(9%, 6%) rotate(8deg);
  }
}
@keyframes current {
  0% {
    transform: translate(0%, 1%) rotate(1deg);
  }
  50% {
    transform: translate(-8%, -7%) rotate(-6deg);
  }
  100% {
    transform: translate(5%, 0%) rotate(9deg);
  }
}
@keyframes swell {
  0% {
    transform: translate(-5%, -3%) rotate(3deg);
  }
  55% {
    transform: translate(4%, -10%) rotate(8deg);
  }
  100% {
    transform: translate(10%, 0%) rotate(-7deg);
  }
}
</style>
