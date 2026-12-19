<script setup>
import { ref } from "vue";
import UiIcon from "./UiIcon.vue";

defineProps({ unauthorized: Boolean });
const emit = defineEmits(["submit"]);
const username = ref("");
const password = ref("");

function submit() {
  emit("submit", { username: username.value, password: password.value });
}
</script>

<template>
  <section class="card login-card">
    <h2>登录统一入口</h2>
    <p v-if="unauthorized" class="banner error">会话已失效，请重新登录。</p>
    <label class="login-field">
      <span>账号</span>
      <input v-model="username" placeholder="请输入账号" aria-label="账号" autocomplete="username" />
    </label>
    <label class="login-field">
      <span>密码</span>
      <input v-model="password" type="password" placeholder="请输入密码" aria-label="密码" autocomplete="current-password" @keyup.enter="submit" />
    </label>
    <button type="button" class="primary login-submit" @click="submit"><UiIcon name="logout" :size="15" />登录</button>
  </section>
</template>
