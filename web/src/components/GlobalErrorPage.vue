<script setup>
// PROD-19 全局错误页：Vue 渲染/事件异常、window.error、unhandledrejection 的统一兜底。
// 提示经 errors.js 收敛为第一条根因；不自动重试、不上传任何数据。
defineProps({
  error: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["retry", "dismiss"]);
</script>

<template>
  <main class="error-page" role="alert" aria-live="assertive">
    <section class="error-card">
      <span class="error-mark" aria-hidden="true">!</span>
      <p class="error-kicker">统一消息管理 · 全局错误页</p>
      <h1>页面遇到了一点问题</h1>
      <p class="error-lead">已经拦下这次异常，页面没有白屏；本地显示偏好与未发送草稿仍保存在本机。</p>
      <dl class="error-meta">
        <div><dt>错误</dt><dd class="mono">{{ error.name || "Error" }}</dd></div>
        <div><dt>来源</dt><dd class="mono">{{ error.source || "runtime" }}</dd></div>
        <div><dt>时间</dt><dd class="mono">{{ error.at || "—" }}</dd></div>
      </dl>
      <pre v-if="error.message" class="error-detail">{{ error.message }}</pre>
      <div class="error-actions">
        <button type="button" class="primary" @click="emit('retry')">重新加载页面</button>
        <button type="button" class="ghost" @click="emit('dismiss')">返回值班台</button>
      </div>
      <p class="muted small">若反复出现，请记录上面的错误信息并联系管理员；本页不会自动重试或上传数据。</p>
    </section>
  </main>
</template>
