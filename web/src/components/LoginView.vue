<script setup>
import { ref } from "vue";

defineProps({ unauthorized: Boolean });
const emit = defineEmits(["submit"]);
const username = ref("");
const password = ref("");

function submit() {
  emit("submit", { username: username.value, password: password.value });
}
</script>

<template>
  <section class="card">
    <h2>登录统一入口</h2>
    <p v-if="unauthorized" class="banner error">
      会话已失效或未认证（401 拦截），请重新登录；未认证用户不能访问消息与发送接口。
    </p>
    <p class="muted">会话空闲超时后会被服务端拦截，前端只提示，不绕过认证。</p>
    <div class="row"><input v-model="username" placeholder="账号" aria-label="账号" /></div>
    <div class="row"><input v-model="password" type="password" placeholder="密码" aria-label="密码" /></div>
    <button class="primary" @click="submit">登录</button>
  </section>
</template>
