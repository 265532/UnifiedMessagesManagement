<script setup>
// CL-01 演示控制条：仅演示模式显示（探测 /api/v1/demo/mode）。
// demo 端点不进冻结契约（ADR-0003），因此这里直接用 fetch 访问，不经 client.js 的契约路由表。
// 平台只有钉钉 / 飞书；合成事件经真实管线，回复走 MockTransport，不连接真实平台。
import { onMounted, ref } from "vue";
import { API_BASE } from "../config.js";

const emit = defineEmits(["refresh"]);
const demo = ref(false);
const platform = ref("dingtalk");
const text = ref("");
const notice = ref("");
const busy = ref(false);

async function call(path, body) {
  const response = await fetch(`${API_BASE}${path}`, {
    method: body === undefined ? "GET" : "POST",
    credentials: "include",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  return { status: response.status, data: await response.json().catch(() => ({})) };
}

onMounted(async () => {
  try {
    const result = await call("/demo/mode");
    demo.value = result.status === 200 && result.data.demo === true;
  } catch (error) {
    demo.value = false;
  }
});

async function inject() {
  busy.value = true;
  notice.value = "";
  try {
    const result = await call("/demo/inject", { platform: platform.value, text: text.value || undefined });
    notice.value = result.status === 200 && result.data.message_id
      ? `已注入演示消息 #${result.data.message_id}（真实管线入库）`
      : `注入结果：${result.data.result || result.status}`;
    text.value = "";
    emit("refresh");
  } finally {
    busy.value = false;
  }
}

async function duplicate() {
  notice.value = "";
  const result = await call("/demo/duplicate", { platform: platform.value });
  notice.value = result.status === 409
    ? "重复事件已被真实去重分支拦截（409，未重复入库）"
    : `重复投递结果：${result.data.result || result.status}`;
  emit("refresh");
}

async function reset() {
  notice.value = "";
  const result = await call("/demo/reset", {});
  notice.value = result.status === 200 ? "演示库已清空（真实库不受影响）" : `清空失败：${result.status}`;
  emit("refresh");
}
</script>

<template>
  <section v-if="demo" class="card demo-controls">
    <h2>
      演示模式
      <span class="demo-badge">合成事件 · MockTransport · 不连接真实平台</span>
    </h2>
    <div class="row">
      <select v-model="platform" aria-label="演示平台">
        <option value="dingtalk">钉钉</option>
        <option value="feishu">飞书</option>
      </select>
      <input v-model="text" placeholder="演示消息内容（可选，自动加「演示」标识）" aria-label="演示消息内容" />
    </div>
    <div class="row">
      <button class="primary" :disabled="busy" @click="inject">模拟新消息 inject</button>
      <button :disabled="busy" @click="duplicate">投递重复事件 duplicate</button>
      <button :disabled="busy" @click="reset">清空重来 reset</button>
    </div>
    <p v-if="notice" class="muted">{{ notice }}</p>
  </section>
</template>

<style scoped>
.demo-badge {
  margin-left: 8px;
  padding: 2px 8px;
  border-radius: 10px;
  background: rgba(240, 179, 91, .16);
  color: var(--amber);
  font-size: 12px;
  font-weight: normal;
}
</style>