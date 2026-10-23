<template>
  <div class="dev-trial-box">
    <div class="dev-trial-badge">M1 离线开发试用通道</div>
    <p class="dev-trial-hint">免真实账户 · 纯合成数据演示（仅限本地回环）</p>
    <button
      type="button"
      data-testid="enter-dev-trial-btn"
      class="btn btn-secondary btn-block"
      @click="onEnterDevTrial"
    >
      进入合成演示工作台 (/dashboard)
    </button>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

async function onEnterDevTrial() {
  const { enableDevSyntheticTrial, SYNTHETIC_USER } = await import(
    '@/services/devSyntheticAdapter'
  )
  enableDevSyntheticTrial()
  auth.enterDevSyntheticTrial(SYNTHETIC_USER)
  void router.push('/dashboard')
}

onMounted(() => {
  if (route.query.trial === 'synthetic') {
    void onEnterDevTrial()
  }
})
</script>

<style scoped>
.dev-trial-box {
  margin-top: 18px;
  padding: 14px;
  background: #fffbeb;
  border: 1px dashed #f59e0b;
  border-radius: 8px;
  text-align: center;
}

.dev-trial-badge {
  font-size: 11px;
  font-weight: 700;
  color: #92400e;
  text-transform: uppercase;
}

.dev-trial-hint {
  font-size: 12px;
  color: #b45309;
  margin: 4px 0 10px;
}
</style>
