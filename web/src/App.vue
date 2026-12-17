<script setup>
// ENH-01 重档重构：壳层改为「顶栏 + 导航 rail + 三栏值班台」，双主题/密度/动效可切换。
// 业务语义不变：状态以服务端为准，回复受理后等 WS 回流，不乐观假报成功。
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";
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
import { NOTIFY_LABELS, loadPrefs as loadNotifyPrefs, savePrefs as saveNotifyPrefs, notifyFromEvent, updateBadge, requestNotificationPermission } from "./notify/desktop.js";
import { loadPrefs, savePrefs, applyPrefs, nextTheme, DENSITIES } from "./ui/prefs.js";

const state = reactive(createInitialState());
const client = createClient({ onUnauthorized: () => Object.assign(state, reduce(state, { type: "auth.unauthorized" })) });
let stream = null;
const notifyPrefs = reactive(loadNotifyPrefs());
const notifyLabels = NOTIFY_LABELS;
let unread = 0;

// 显示偏好只写 localStorage + documentElement 的 data-*，不进 API 契约、不新增依赖。
const prefs = reactive(loadPrefs());
const railOpen = ref(false);
const ctxOpen = ref(false);

function applyDisplayPrefs() {
  applyPrefs(prefs);
  // 首屏显式写一次，避免样式表尚未应用时暗/亮主题闪烁。
  document.documentElement.dataset.theme = prefs.theme;
}
function toggleTheme() { prefs.theme = nextTheme(prefs.theme); savePrefs(prefs); applyDisplayPrefs(); }
function changeDensity(event) { prefs.density = event.target.value; savePrefs(prefs); applyDisplayPrefs(); }
function toggleMotion() { prefs.motion = !prefs.motion; savePrefs(prefs); applyDisplayPrefs(); }

const views = [
  { key: "inbox", label: "消息值班台" },
  { key: "reply", label: "会话处理与回复" },
  { key: "todos", label: "待办中心" },
  { key: "status", label: "状态回流" },
  { key: "failures", label: "异常与恢复" },
  { key: "stats", label: "数据反馈" },
];
const selected = computed(() => state.messages.find((item) => item.message_id === state.selectedId) || null);
const failures = computed(() => state.messages.filter((item) => ["send_failed", "dead", "parse_failed"].includes(item.status)));
const bannerClass = computed(() => state.connection === "online" ? "" : (state.connection === "offline" ? "error" : "warn"));
const activeCount = computed(() => state.messages.filter((item) => !["confirmed", "dead"].includes(item.status)).length);
const counts = computed(() => ({
  inbox: activeCount.value,
  todos: state.todos.length,
  status: state.messages.length,
  failures: failures.value.length,
  stats: state.messages.length,
}));

function apply(action) { Object.assign(state, reduce(state, action)); }

// PROD-03：WS 事件触发三类可配置提醒；权限不可用时降级为标题角标，不阻断入库。
function handleNotifyEvent(event) {
  const result = notifyFromEvent(event, notifyPrefs);
  if (result.kind === "new_message" && result.reason !== "disabled" && result.reason !== "unmapped_event") {
    unread += 1;
    updateBadge(unread);
  }
  return result;
}

function clearBadge() { unread = 0; updateBadge(0); }
function toggleNotify(kind) { notifyPrefs[kind] = !notifyPrefs[kind]; saveNotifyPrefs(notifyPrefs); }
function askNotifyPermission() { return requestNotificationPermission(); }
function selectView(view) {
  apply({ type: "view", view: view.key });
  if (view.key === "inbox") clearBadge();
  if (window.innerWidth < 1024) railOpen.value = false;
}

function upsertFromEvent(event) {
  handleNotifyEvent(event);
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
  clearBadge();
}

onMounted(async () => {
  applyDisplayPrefs();
  window.addEventListener("resize", onResize);
  try {
    await client.me();
    apply({ type: "auth.ok" });
    await refresh();
    startStream();
  } catch (error) {
    apply({ type: "auth.unauthorized" });
  }
});

function onResize() {
  if (window.innerWidth >= 1024) railOpen.value = false;
  if (window.innerWidth >= 1240) ctxOpen.value = false;
}

onUnmounted(() => {
  if (stream) stream.stop();
  window.removeEventListener("resize", onResize);
});
</script>

<template>
  <div v-if="!state.authenticated" class="layout">
    <main class="main">
      <div class="banner" :class="bannerClass">{{ CONNECTION_LABELS[state.connection] }}</div>
      <LoginView :unauthorized="state.unauthorized" @submit="onLogin" />
    </main>
  </div>
  <div v-else class="shell">
    <header class="topbar">
      <button class="ctx-toggle" @click="railOpen = !railOpen" aria-label="切换导航">☰</button>
      <h1>统一消息管理 · 值班控制台</h1>
      <span class="conn" :class="bannerClass">{{ CONNECTION_LABELS[state.connection] }}</span>
      <span class="cursor">游标 #{{ state.cursor }}</span>
      <span class="grow"></span>
      <button @click="toggleTheme" :aria-pressed="prefs.theme === 'light'">
        {{ prefs.theme === 'dark' ? '浅色主题' : '深色主题' }}
      </button>
      <select :value="prefs.density" @change="changeDensity" aria-label="界面密度" style="width:auto">
        <option v-for="option in DENSITIES" :key="option" :value="option">{{ option }}</option>
      </select>
      <button @click="toggleMotion" :aria-pressed="!prefs.motion">动效 {{ prefs.motion ? '开' : '关' }}</button>
      <button class="ctx-toggle" @click="ctxOpen = !ctxOpen" aria-label="切换上下文">上下文</button>
      <button @click="onLogout">退出登录</button>
    </header>

    <div class="layout">
      <nav class="rail" :class="{ on: railOpen }">
        <div class="group">值班</div>
        <button v-for="view in views.slice(0, 2)" :key="view.key"
          :class="{ active: state.activeView === view.key }" @click="selectView(view)">
          <span>{{ view.label }}</span><span class="n">{{ counts[view.key] || '' }}</span>
        </button>
        <div class="group">运营</div>
        <button v-for="view in views.slice(2)" :key="view.key"
          :class="{ active: state.activeView === view.key }" @click="selectView(view)">
          <span>{{ view.label }}</span><span class="n">{{ counts[view.key] || '' }}</span>
        </button>
        <div class="foot muted">状态以服务端为准<br />{{ STATUS_LABELS.replying }}不等于已送达</div>
      </nav>

      <div class="workspace">
        <!-- 栏一：消息流常驻，选中消息不再切走整个页面 -->
        <section class="pane-stream">
          <div class="pane-h"><h2>消息流</h2><span class="cnt">{{ activeCount }}</span></div>
          <p v-if="state.error" class="banner error">{{ state.error }}</p>
          <MessageWorkbench :messages="state.messages" :loading="state.loading" :client="client"
            @select="apply({ type: 'select', messageId: $event })" />
        </section>

        <!-- 栏二：会话处理与辅助视图 -->
        <section class="pane-conversation">
          <div class="pane-h"><h2>会话处理与回复</h2><span class="grow"></span><span class="cnt">状态以服务端为准</span></div>
          <DemoControls @refresh="refresh" />
          <ConversationReply v-if="state.activeView === 'reply'" :message="selected" :client="client" @refresh="refresh" />
          <TodoCenter v-else-if="state.activeView === 'todos'" :todos="state.todos" />
          <StatsPanel v-else-if="state.activeView === 'stats'" :client="client" />
          <FailureCenter v-else-if="state.activeView === 'failures'" :failures="failures"
            :connection="state.connection" :client="client" @refresh="refresh" />
          <StatusTimeline v-else-if="state.activeView === 'status'" :message="selected" />
          <section v-else class="card">
            <h2>选择一个会话开始处理</h2>
            <p class="muted">左侧消息流点选任意消息后，回复、回执确认与状态回流都会在此栏展开；消息流与上下文栏保持常驻。</p>
          </section>
        </section>

        <!-- 栏三：上下文常驻，窄屏转抽屉 -->
        <aside class="pane-context" :class="{ on: ctxOpen }">
          <div class="pane-h"><h2>上下文</h2><span class="grow"></span>
            <button class="ctx-toggle" @click="ctxOpen = false" aria-label="关闭上下文">关闭</button>
          </div>
          <StatusTimeline :message="selected" />
          <div class="card muted notify-settings">
            <p>桌面通知设置</p>
            <label v-for="(label, kind) in notifyLabels" :key="kind">
              <input type="checkbox" :checked="notifyPrefs[kind]" @change="toggleNotify(kind)" /> {{ label }}
            </label>
            <button @click="askNotifyPermission">启用桌面通知权限</button>
          </div>
          <div class="card">
            <h3>实时通道</h3>
            <p class="muted">{{ CONNECTION_LABELS[state.connection] }} · 游标 #{{ state.cursor }}</p>
            <p class="muted">断线按 cursor 补拉，去重后入库；主题与密度偏好仅存本地。</p>
          </div>
        </aside>
      </div>
    </div>
  </div>
</template>
