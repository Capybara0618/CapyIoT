<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Layers3,
  ArrowRight,
  LoaderCircle,
  Eye,
  EyeOff,
  Cctv,
  Network,
  ClipboardCheck,
  UserRound,
  LockKeyhole,
} from 'lucide-vue-next'
import { login } from '../session'
import { loadMe } from '../authorization'
import '../login.css'

const route = useRoute()
const router = useRouter()
const username = ref('')
const password = ref('')
const visible = ref(false)
const pending = ref(false)
const error = ref('')

async function submit() {
  if (pending.value) return
  pending.value = true
  error.value = ''
  try {
    await login(username.value.trim(), password.value)
    password.value = ''
    await loadMe()
    const destination = String(route.query.redirect ?? '/dashboard')
    await router.replace(/^\/(?![/\\])/.test(destination) ? destination : '/dashboard')
  } catch (cause) {
    password.value = ''
    error.value = (cause as Error).message
  } finally {
    pending.value = false
  }
}
</script>

<template>
  <main class="login-page">
    <div class="login-atmosphere" aria-hidden="true">
      <span class="login-light login-light-blue"></span>
      <span class="login-light login-light-sky"></span>
      <span class="login-light login-light-pearl"></span>
    </div>
    <header class="login-header">
      <div class="login-brand">
        <span class="login-brand-mark"><Layers3 :size="25" :stroke-width="1.6" /></span>
        <span>CapyIoT</span>
      </div>
      <span class="login-header-caption">智慧园区 · 设备运维</span>
    </header>
    <div class="login-layout">
      <section class="login-intro">
        <div class="login-intro-copy">
          <p class="login-eyebrow"><span></span>让园区运维，清晰有序</p>
          <h1>连接每一处设备，<br />从容响应每一次变化。</h1>
          <p class="intro-description">从感知到处置，让每一步协作都有据可循。</p>
        </div>
        <div class="login-glass-scene" aria-hidden="true">
          <div class="glass-halo"></div>
          <div class="glass-orbit glass-orbit-outer"></div>
          <div class="glass-orbit glass-orbit-inner"></div>
          <div class="glass-pane glass-pane-back"></div>
          <div class="glass-pane glass-pane-middle"></div>
          <div class="glass-pane glass-pane-front">
            <span class="glass-pane-heading">CAPYIOT<span>CONNECTED OPERATIONS</span></span>
            <Layers3 class="glass-emblem" :size="100" :stroke-width="0.9" />
            <span class="glass-pane-caption">每一处连接，皆有回应。<ArrowRight :size="17" /></span>
          </div>
          <span class="glass-node glass-node-device"><Cctv :size="19" />感知</span>
          <span class="glass-node glass-node-network"><Network :size="19" />连接</span>
          <span class="glass-node glass-node-work"><ClipboardCheck :size="19" />协同</span>
          <span class="glass-scene-caption"
            >设备接入<span></span>状态感知<span></span>协同处置</span
          >
        </div>
      </section>
      <section class="login-card" aria-labelledby="login-title">
        <span class="login-welcome">欢迎回来</span>
        <h2 id="login-title">登录 CapyIoT</h2>
        <p class="login-card-description">登录你的账号，开启有序的一天。</p>
        <p v-if="route.query.reason === 'expired'" class="video-notice" role="status">
          会话已失效，请重新登录。成功后将重新核验权限并返回原任务。
        </p>
        <form :aria-busy="pending" @submit.prevent="submit">
          <label for="username">账号</label>
          <div class="login-input-field">
            <UserRound :size="18" class="login-field-icon" aria-hidden="true" />
            <input
              id="username"
              v-model="username"
              name="username"
              autocomplete="username"
              maxlength="64"
              placeholder="请输入账号"
              required
              :disabled="pending"
            />
          </div>
          <label for="password">密码</label>
          <div class="login-input-field password-field">
            <LockKeyhole :size="18" class="login-field-icon" aria-hidden="true" />
            <input
              id="password"
              v-model="password"
              name="password"
              :type="visible ? 'text' : 'password'"
              autocomplete="current-password"
              maxlength="256"
              placeholder="请输入密码"
              required
              :disabled="pending"
            /><button
              type="button"
              class="icon-button"
              :aria-label="visible ? '隐藏密码' : '显示密码'"
              :aria-pressed="visible"
              aria-controls="password"
              :disabled="pending"
              @click="visible = !visible"
            >
              <component :is="visible ? EyeOff : Eye" :size="18" />
            </button>
          </div>
          <p v-if="error" class="form-error" role="alert">{{ error }}</p>
          <button class="primary-button login-submit" type="submit" :disabled="pending">
            <LoaderCircle v-if="pending" :size="18" class="spinning" /><span>{{
              pending ? '正在登录' : '进入工作台'
            }}</span
            ><ArrowRight v-if="!pending" :size="18" />
          </button>
        </form>
        <p class="login-help">
          <LockKeyhole :size="14" aria-hidden="true" />仅限授权人员访问，账号由管理员提供。
        </p>
      </section>
    </div>
    <footer class="login-footer">
      <span>CapyIoT · 智慧园区运维</span><span>感知 · 连接 · 协同</span>
    </footer>
  </main>
</template>
