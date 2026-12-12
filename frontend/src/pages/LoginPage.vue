<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Layers3,
  ArrowRight,
  LoaderCircle,
  Eye,
  EyeOff,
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
    <div class="login-layout">
      <section class="login-intro">
        <div class="login-brand"><Layers3 :size="31" :stroke-width="1.8" />CapyIoT</div>
        <h1>园区智能物联运维平台</h1>
        <p>查看设备与视频状态，跟进异常、派修和验收。</p>
        <img src="/campus.svg" alt="" width="760" height="420" />
      </section>
      <section class="login-card" aria-labelledby="login-title">
        <h2 id="login-title">登录 CapyIoT</h2>
        <p class="login-guide">请使用园区分配的账号登录</p>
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
      </section>
    </div>
  </main>
</template>
