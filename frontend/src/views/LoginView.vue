<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api'

const router = useRouter()
const form = reactive({ username: 'admin', password: '' })
const loading = ref(false)
const error = ref('')

async function login() {
  loading.value = true
  error.value = ''
  try {
    const response = await api.post('/auth/login', form)
    localStorage.setItem('accessToken', response.data.data.accessToken)
    localStorage.setItem('roles', JSON.stringify(response.data.data.roles || []))
    await router.push('/')
  } catch (reason: any) {
    error.value = reason.response?.status === 429 ? '登录尝试过于频繁，请稍后再试' : '用户名或密码错误'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <main class="login-page">
    <section class="login-panel">
      <div class="brand-mark">T</div>
      <p class="eyebrow">AI PERSONAL TRADING OS</p>
      <h1>TraderOS <span>V5.0</span></h1>
      <p class="subtitle">让每一次交易，都经过计划与风险检查。</p>
      <el-form @submit.prevent="login">
        <el-input v-model="form.username" size="large" placeholder="用户名" />
        <el-input v-model="form.password" type="password" size="large" placeholder="密码" show-password @keyup.enter="login" />
        <p v-if="error" class="error">{{ error }}</p>
        <el-button type="primary" size="large" :loading="loading" @click="login">进入交易系统</el-button>
      </el-form>
      <p class="disclaimer">辅助决策信息，不构成投资建议</p>
    </section>
  </main>
</template>
