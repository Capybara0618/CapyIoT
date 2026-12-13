<script setup lang="ts">
import { computed, ref } from 'vue'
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
import LoginCampus from '../components/LoginCampus.vue'
import '../login.css'

const route = useRoute()
const router = useRouter()
const username = ref('')
const password = ref('')
const visible = ref(false)
const paused = ref(false)
const pending = ref(false)
const error = ref('')
const focus = ref<'account' | 'password' | null>(null)
const markState = computed(() => {
  if (paused.value) return 'idle'
  if (pending.value) return 'pending'
  if (focus.value) return focus.value
  return error.value ? 'failed' : 'idle'
})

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
    <LoginCampus />
    <div class="login-layout">
      <header class="login-brand">
        <BrandMark :state="markState" />
        <div>
          <h1 id="login-title"><span class="sr-only">登录 </span>CapyIoT</h1>
          <p>园区智能物联运维平台</p>
        </div>
      </header>
      <section class="login-card" aria-labelledby="login-title">
        <h2>欢迎回来</h2>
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
              @focus="focus = 'account'"
              @blur="focus = null"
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
              @focus="focus = 'password'"
              @blur="focus = null"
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
    </div>
    <button
      class="motion-toggle"
      type="button"
      :aria-label="paused ? '播放动画' : '暂停动画'"
      :title="paused ? '播放动画' : '暂停动画'"
      @click="paused = !paused"
    >
      <component :is="paused ? Play : Pause" :size="18" aria-hidden="true" />
    </button>
  </main>
</template>
