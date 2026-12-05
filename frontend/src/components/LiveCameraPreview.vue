<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { Cctv, Maximize2, Pause, Play, RotateCw } from 'lucide-vue-next'
import type Hls from 'hls.js'
import { ApiError, request } from '../api'
import { onReadInvalidated, sessionVersion } from '../readContext'
import type { Device } from '../video'

const props = defineProps<{ device: Device }>()
const video = ref<HTMLVideoElement>(),
  dialog = ref<HTMLElement>()
const status = ref<'loading' | 'playing' | 'paused' | 'error'>('paused')
const message = ref('点击播放查看实时画面')
let player: Hls | undefined,
  abort: AbortController | undefined,
  generation = 0
let watchdog: ReturnType<typeof setInterval> | undefined
let lastAdvance = 0,
  lastTime = -1

function release() {
  ++generation
  abort?.abort()
  abort = undefined
  if (watchdog) clearInterval(watchdog)
  watchdog = undefined
  player?.destroy()
  player = undefined
  if (video.value) {
    video.value.pause()
    video.value.removeAttribute('src')
    video.value.load()
  }
}
function stop(text = '已暂停，点击播放重新连接') {
  release()
  status.value = 'paused'
  message.value = text
}
function fail(text: string) {
  release()
  status.value = 'error'
  message.value = text
}
async function start() {
  release()
  status.value = 'loading'
  message.value = '正在连接实时画面'
  const run = generation,
    account = sessionVersion()
  abort = new AbortController()
  try {
    const data = await request<{ streamPath: string; recording: boolean }>(
      '/devices/' + encodeURIComponent(props.device.deviceId) + '/live-preview',
      { signal: abort.signal, cache: 'no-store' },
    )
    const expected = '/live/' + encodeURIComponent(props.device.deviceId) + '/index.m3u8'
    if (data.streamPath !== expected || data.recording !== false) throw new Error('Invalid stream')
    const { default: HlsPlayer } = await import('hls.js')
    if (run !== generation || account !== sessionVersion() || document.hidden) return
    if (!video.value || !HlsPlayer.isSupported()) {
      fail('当前浏览器无法播放，请使用新版 Chrome 或 Edge')
      return
    }
    lastAdvance = performance.now()
    lastTime = -1
    player = new HlsPlayer({
      enableWorker: true,
      backBufferLength: 0,
      maxBufferLength: 6,
      maxMaxBufferLength: 12,
      liveSyncDurationCount: 2,
      liveMaxLatencyDurationCount: 5,
      manifestLoadingTimeOut: 10000,
      manifestLoadingMaxRetry: 1,
      levelLoadingTimeOut: 10000,
      levelLoadingMaxRetry: 1,
      fragLoadingTimeOut: 10000,
      fragLoadingMaxRetry: 1,
      xhrSetup(xhr, url) {
        const target = new URL(url, location.href)
        if (
          account !== sessionVersion() ||
          target.origin !== location.origin ||
          !target.pathname.startsWith('/live/' + props.device.deviceId + '/')
        ) {
          xhr.abort()
          throw new Error('Untrusted media request')
        }
        const token = sessionStorage.getItem('capyiot.token')
        if (!token) {
          xhr.abort()
          fail('登录已失效，请重新登录')
          return
        }
        xhr.setRequestHeader('Authorization', 'Bearer ' + token)
      },
    })
    player.on(HlsPlayer.Events.ERROR, (_event, error) => {
      if (run !== generation) return
      if (error.fatal)
        fail(
          error.response?.code === 401 || error.response?.code === 403
            ? '播放授权已失效，或设备预览已停用'
            : '视频连接中断，请重连。设备状态以独立检测结果为准',
        )
    })
    player.on(HlsPlayer.Events.MANIFEST_PARSED, () => {
      if (run === generation)
        void video.value?.play().catch(() => stop('浏览器暂停了播放，请点击播放'))
    })
    player.attachMedia(video.value)
    player.loadSource(data.streamPath)
    watchdog = setInterval(() => {
      const current = video.value?.currentTime ?? -1
      if (current > lastTime + 0.01) {
        lastTime = current
        lastAdvance = performance.now()
      }
      if (performance.now() - lastAdvance > (status.value === 'loading' ? 20000 : 8000))
        fail('未收到新的画面，请重连。设备状态以独立检测结果为准')
    }, 1000)
  } catch (error) {
    if (run !== generation) return
    fail(error instanceof ApiError ? error.message : '暂时无法打开实时画面，请稍后重试')
  }
}
function hidden() {
  if (document.hidden) stop('页面已转入后台，返回后点击播放')
}
function waiting() {
  if (status.value === 'playing') {
    status.value = 'loading'
    message.value = '画面缓冲中'
  }
}
const unsubscribe = onReadInvalidated((reason) => {
  if (reason !== 'write') stop('登录或查看范围已变化，请重新选择设备')
})
document.addEventListener('visibilitychange', hidden)
watch(
  [
    () => props.device.deviceId,
    () => props.device.assetStatus,
    () => props.device.managedSource,
    () => props.device.cameraConnection?.enabled,
  ],
  () => {
    stop()
  },
)
onBeforeUnmount(() => {
  release()
  unsubscribe()
  document.removeEventListener('visibilitychange', hidden)
})
</script>

<template>
  <section ref="dialog" class="live-dialog" role="region" :aria-label="device.name + '实时预览'">
    <header>
      <div>
        <h2 id="live-title">{{ device.name }}</h2>
        <span>实时预览 · 不保存录像</span>
      </div>
    </header>
    <div class="live-stage">
      <video
        ref="video"
        muted
        playsinline
        disablepictureinpicture
        aria-label="摄像头实时画面"
        @playing="status = 'playing'"
        @waiting="waiting"
        @stalled="waiting"
        @ended="fail('视频流已结束，请重连')"
      />
      <div v-if="status !== 'playing'" class="live-cover" role="status">
        <Cctv :size="36" />
        <p>{{ message }}</p>
        <button v-if="status !== 'loading'" type="button" @click="start">
          <Play :size="16" />{{ status === 'error' ? '重新连接' : '播放' }}
        </button>
      </div>
      <span v-else class="live-tag"><i></i>直播中</span>
    </div>
    <footer>
      <span>{{
        status === 'playing'
          ? '画面有传输延迟，设备健康以独立检测为准'
          : '暂停或关闭预览不影响后台设备检测'
      }}</span>
      <div>
        <button
          type="button"
          :aria-label="
            status === 'playing' || status === 'loading' ? '暂停实时预览' : '播放实时预览'
          "
          @click="status === 'playing' || status === 'loading' ? stop() : start()"
        >
          <Pause v-if="status === 'playing' || status === 'loading'" :size="18" /><Play
            v-else
            :size="18"
          /></button
        ><button type="button" aria-label="重连实时预览" @click="start">
          <RotateCw :size="18" /></button
        ><button type="button" aria-label="全屏预览" @click="dialog?.requestFullscreen?.()">
          <Maximize2 :size="18" />
        </button>
      </div>
    </footer>
  </section>
</template>

<style scoped>
.live-dialog {
  width: 100%;
  border: 1px solid var(--border);
  border-radius: 12px;
  overflow: hidden;
  background: var(--panel);
  outline: none;
}
.live-dialog header,
.live-dialog footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  padding: 14px 18px;
}
.live-dialog h2 {
  margin: 0 0 4px;
  font-size: 19px;
}
.live-dialog header span,
.live-dialog footer > span {
  font-size: 13px;
  color: var(--text-muted);
}
.live-dialog button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 9px;
  background: var(--panel);
  color: var(--text);
  cursor: pointer;
}
.live-dialog button:hover {
  background: var(--accent-soft);
  color: var(--accent);
}
.live-dialog button:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 3px;
}
.live-stage {
  position: relative;
  aspect-ratio: 16/9;
  background: #111b2a;
}
.live-stage video {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}
.live-cover {
  position: absolute;
  inset: 0;
  background: #172335;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  color: #d9e4f4;
  gap: 12px;
  padding: 24px;
  text-align: center;
}
.live-cover p {
  margin: 0;
}
.live-tag {
  position: absolute;
  top: 16px;
  left: 16px;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 10px;
  border-radius: 20px;
  background: rgb(16 32 40 / 70%);
  color: #fff;
  font-size: 12px;
}
.live-tag i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #72d5a5;
}
.live-dialog footer > div {
  display: flex;
  gap: 8px;
}
.live-dialog:fullscreen {
  width: 100vw;
  height: 100vh;
  border: 0;
  border-radius: 0;
  display: flex;
  flex-direction: column;
}
.live-dialog:fullscreen .live-stage {
  flex: 1;
  min-height: 0;
  aspect-ratio: auto;
}
</style>
