<script setup>
import { computed, onMounted, onUnmounted, reactive } from "vue";
import MessageWorkbench from "./components/MessageWorkbench.vue";
import ConversationReply from "./components/ConversationReply.vue";
import TodoCenter from "./components/TodoCenter.vue";
import StatusTimeline from "./components/StatusTimeline.vue";
import FailureCenter from "./components/FailureCenter.vue";
import LoginView from "./components/LoginView.vue";
import DemoControls from "./components/DemoControls.vue";
import StatsPanel from "./components/StatsPanel.vue";
import { createClient } from "./api/client.js";
import { createStream } from "./api/stream.js";
import { createInitialState, reduce, CONNECTION_LABELS, STATUS_LABELS } from "./store/state.js";

const state = reactive(createInitialState());
const client = createClient({ onUnauthorized: () => Object.assign(state, reduce(state, { type: "auth.unauthorized" })) });
let stream = null;

const views = [
  { key: "inbox", label: "消息工作台" },
  { key: "reply", label: "会话处理与回复" },
  { key: "todos", label: "待办中心" },
  { key: "status", label: "状态回流" },
  { key: "failures", label: "异常与恢复" },
  { key: "stats", label: "数据反馈面板" },
];
const selected = computed(() => state.messages.find((item) => item.message_id === state.selectedId) || null);
const failures = computed(() => state.messages.filter((item) => ["send_failed", "dead", "parse_failed"].includes(item.status)));
const bannerClass = computed(() => state.connection === "online" ? "" : (state.connection === "offline" ? "error" : "warn"));

function apply(action) { Object.assign(state, reduce(state, action)); }

function upsertFromEvent(event) {
  const message = event.data && event.data.message;
  if (message) apply({ type: "message.upsert", message });
}

async function refresh() {
  apply({ type: "load.start" });
  try {
    const [page, todos] = await Promise.all([client.listMessages(), client.listTodos()]);
    apply({ type: "messages.set", messages: page.items || [] });
    apply({ type: "todos.set", todos: todos.items || [] });
  } catch (error) {
    apply({ type: "load.error", error: String(error) });
  }
}

function startStream() {
  if (stream) stream.stop();
  stream = createStream({
    fetchMessages: (query) => client.listMessages(query),
    onEvent: upsertFromEvent,
    onStatus: (connection) => apply({ type: "connection", connection }),
    onCursor: (cursor) => apply({ type: "cursor", cursor }),
  });
  stream.start();
}

async function onLogin(credentials) {
  await client.login(credentials.username, credentials.password);
  apply({ type: "auth.ok" });
  await refresh();
  startStream();
}

async function onLogout() {
  if (stream) stream.stop();
  await client.logout();
  Object.assign(state, createInitialState());
}

onMounted(async () => {
  try {
    await client.me();
    apply({ type: "auth.ok" });
    await refresh();
    startStream();
  } catch (error) {
    apply({ type: "auth.unauthorized" });
  }
});

onUnmounted(() => { if (stream) stream.stop(); });
</script>

<template>
  <div v-if="!state.authenticated" class="layout" style="grid-template-columns: 1fr">
    <main class="main">
      <div class="banner" :class="bannerClass">{{ CONNECTION_LABELS[state.connection] }}</div>
      <LoginView :unauthorized="state.unauthorized" @submit="onLogin" />
    </main>
  </div>
  <div v-else class="layout">
    <aside class="sidebar">
      <h1>统一消息管理</h1>
      <button v-for="view in views" :key="view.key" :class="{ active: state.activeView === view.key }" @click="apply({ type: 'view', view: view.key })">
        {{ view.label }}
      </button>
      <button @click="onLogout">退出登录</button>
      <p class="muted">游标 {{ state.cursor }}</p>
    </aside>
    <main class="main">
      <div class="banner" :class="bannerClass">
        {{ CONNECTION_LABELS[state.connection] }} · 当前状态以服务端为准（{{ STATUS_LABELS.replying }}不等于已送达）
      </div>
      <p v-if="state.error" class="banner error">{{ state.error }}</p>
      <DemoControls @refresh="refresh" />
      <MessageWorkbench v-if="state.activeView === 'inbox'" :messages="state.messages" :loading="state.loading" @select="apply({ type: 'select', messageId: $event })" />
      <ConversationReply v-else-if="state.activeView === 'reply'" :message="selected" :client="client" @refresh="refresh" />
      <TodoCenter v-else-if="state.activeView === 'todos'" :todos="state.todos" />
      <StatusTimeline v-else-if="state.activeView === 'status'" :message="selected" />
      <FailureCenter v-else-if="state.activeView === 'failures'" :failures="failures" :connection="state.connection" :client="client" @refresh="refresh" />
      <StatsPanel v-else-if="state.activeView === 'stats'" :client="client" />
    </main>
  </div>
</template>
