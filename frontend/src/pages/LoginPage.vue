<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Pause,
  Play,
  ArrowRight,
  LoaderCircle,
  Eye,
  EyeOff,
  UserRound,
  LockKeyhole,
} from 'lucide-vue-next'
import { login } from '../session'
import { loadMe } from '../authorization'
import BrandMark from '../components/BrandMark.vue'
import LoginTide from '../components/LoginTide.vue'
import '../login.css'

const route = useRoute()
const router = useRouter()
const username = ref('')
const password = ref('')
const visible = ref(false)
const paused = ref(false)
const glassPreference = 'capyiot.login.glass'
const glassEnabled = ref(false)
try {
  glassEnabled.value = localStorage.getItem(glassPreference) === 'on'
} catch {
  // 浏览器禁用站点存储时仍可临时切换。
}

function toggleGlass() {
  glassEnabled.value = !glassEnabled.value
  try {
    if (glassEnabled.value) localStorage.setItem(glassPreference, 'on')
    else localStorage.removeItem(glassPreference)
  } catch {
    // 本页保留当前选择。
  }
}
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
  <main class="login-page" :class="{ 'motion-paused': paused }">
    <LoginTide />
    <section
      class="login-card"
      :class="{ 'glass-enabled': glassEnabled }"
      aria-labelledby="login-title"
    >
      <header>
        <BrandMark />
        <h1 id="login-title"><span class="sr-only">登录 </span>CapyIoT</h1>
        <p>园区智能物联运维平台</p>
      </header>
      <p v-if="route.query.reason === 'expired'" class="video-notice" role="status">
        会话已失效，请重新登录。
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
    </section>
    <div class="login-effects">
      <button
        type="button"
        class="glass-toggle"
        role="switch"
        :aria-checked="glassEnabled"
        @click="toggleGlass"
      >
        磨砂玻璃<span aria-hidden="true"></span>
      </button>
      <button
        class="motion-toggle"
        type="button"
        :aria-label="paused ? '播放动画' : '暂停动画'"
        :title="paused ? '播放动画' : '暂停动画'"
        @click="paused = !paused"
      >
        <component :is="paused ? Play : Pause" :size="18" aria-hidden="true" />
      </button>
    </div>
  </main>
</template>
