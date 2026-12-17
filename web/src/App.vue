<script setup>
// 值班控制台壳层（ENH-01 + 设计稿打磨）：顶栏 + rail + 三栏；双主题 / 密度 / 动效本地偏好。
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
import UiIcon from "./components/UiIcon.vue";
import CommandPalette from "./components/CommandPalette.vue";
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
const unread = ref(0);
const paletteOpen = ref(false);
const toast = ref("");
let toastTimer = null;

// 显示偏好只写 localStorage + documentElement 的 data-*，不进 API 契约、不新增依赖。
const prefs = reactive(loadPrefs());
const railOpen = ref(false);
const ctxOpen = ref(false);

function flash(text) {
  toast.value = text;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.value = ""; }, 2400);
}
function applyDisplayPrefs() {
  applyPrefs(prefs);
  // 首屏显式写一次，避免样式表尚未应用时暗/亮主题闪烁。
  document.documentElement.dataset.theme = prefs.theme;
}
function toggleTheme() {
  prefs.theme = nextTheme(prefs.theme);
  savePrefs(prefs);
  applyDisplayPrefs();
  flash(prefs.theme === "light" ? "已切换到浅色主题" : "已切换到深色主题");
}
function changeDensity(event) { prefs.density = event.target.value; savePrefs(prefs); applyDisplayPrefs(); }
function toggleMotion() { prefs.motion = !prefs.motion; savePrefs(prefs); applyDisplayPrefs(); }

const views = [
  { key: "inbox", label: "消息值班台", icon: "inbox" },
  { key: "todos", label: "待办中心", icon: "todo" },
  { key: "status", label: "状态回流", icon: "status" },
  { key: "failures", label: "异常与恢复", icon: "alert" },
  { key: "stats", label: "数据反馈", icon: "chart" },
];
const consoleMode = computed(() => state.activeView === "inbox" || state.activeView === "reply");
const activeNav = computed(() => (state.activeView === "reply" ? "inbox" : state.activeView));
const viewTitle = computed(() => (views.find((view) => view.key === activeNav.value) || views[0]).label);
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
    unread.value += 1;
    updateBadge(unread.value);
  }
  return result;
}

function clearBadge() { unread.value = 0; updateBadge(0); }
function toggleNotify(kind) { notifyPrefs[kind] = !notifyPrefs[kind]; saveNotifyPrefs(notifyPrefs); }
function askNotifyPermission() { return requestNotificationPermission(); }
function selectView(view) {
  apply({ type: "view", view: view.key });
  if (view.key === "inbox") clearBadge();
  if (window.innerWidth < 1024) railOpen.value = false;
}

// 详情补拉：列表与 WS 事件里的消息不含 status_history；补拉详情后时间线才完整。
// 失败不影响本地已选状态，也不阻断后续事件。
function hydrateSelected(messageId) {
  if (messageId === null || messageId === undefined) return;
  client.getMessage(messageId)
    .then((detail) => apply({ type: "message.upsert", message: detail }))
    .catch(() => {});
}

// 点选消息后补拉详情（带 status_history），让上下文时间线有真实数据。
function selectMessage(messageId) {
  apply({ type: "select", messageId });
  if (window.innerWidth < 1024) railOpen.value = false;
  hydrateSelected(messageId);
}

function runPalette(command) {
  if (!command) return;
  if (command.kind === "view") selectView({ key: command.key });
  else if (command.kind === "message") selectMessage(command.messageId);
  else if (command.kind === "theme") toggleTheme();
  paletteOpen.value = false;
}

function onKeydown(event) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    paletteOpen.value = !paletteOpen.value;
  } else if (event.key === "Escape" && paletteOpen.value) {
    paletteOpen.value = false;
  }
}

function upsertFromEvent(event) {
  handleNotifyEvent(event);
  const message = event.data && event.data.message;
  if (!message) return;
  apply({ type: "message.upsert", message });
  if (state.selectedId === message.message_id) hydrateSelected(message.message_id);
}

async function refresh() {
  apply({ type: "load.start" });
  try {
    const [page, todos] = await Promise.all([client.listMessages(), client.listTodos()]);
    apply({ type: "messages.set", messages: page.items || [] });
    apply({ type: "todos.set", todos: todos.items || [] });
    if (state.selectedId !== null && state.selectedId !== undefined) hydrateSelected(state.selectedId);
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
  paletteOpen.value = false;
}

onMounted(async () => {
  applyDisplayPrefs();
  window.addEventListener("resize", onResize);
  window.addEventListener("keydown", onKeydown);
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
  if (toastTimer) clearTimeout(toastTimer);
  window.removeEventListener("resize", onResize);
  window.removeEventListener("keydown", onKeydown);
});
</script>

<template>
  <div v-if="!state.authenticated" class="login-shell">
    <div class="login-wrap">
      <section class="login-hero">
        <div class="brand brand-lg">
          <span class="brand-mark"><UiIcon name="inbox" :size="22" /></span>
          <span class="brand-text"><strong>统一消息管理</strong><small>DUTY CONSOLE · 值班台</small></span>
        </div>
        <h1>一个入口，<br />接住所有平台的消息。</h1>
        <p class="login-lead">飞书与钉钉的群消息、单聊消息统一入库、统一展示、统一处理与回复，状态回流全程可追踪。回复已受理不等于已送达——以平台回执为准。</p>
        <div class="login-facts">
          <div><strong>2</strong><span>接入平台</span></div>
          <div><strong>11</strong><span>消息状态</span></div>
          <div><strong>17</strong><span>契约路由</span></div>
          <div><strong>{{ state.messages.length }}</strong><span>当前消息</span></div>
        </div>
      </section>
      <section class="login-card-wrap">
        <div class="banner" :class="bannerClass">{{ CONNECTION_LABELS[state.connection] }}</div>
        <LoginView :unauthorized="state.unauthorized" @submit="onLogin" />
      </section>
    </div>
  </div>
  <div v-else class="shell">
    <header class="topbar">
      <button class="icon-btn rail-toggle" type="button" @click="railOpen = !railOpen" aria-label="切换导航"><UiIcon name="menu" /></button>
      <div class="brand">
        <span class="brand-mark"><UiIcon name="inbox" :size="18" /></span>
        <span class="brand-text"><strong>统一消息管理</strong><small>DUTY CONSOLE · 值班台</small></span>
      </div>
      <button class="palette-trigger" type="button" @click="paletteOpen = true" aria-label="打开命令面板">
        <UiIcon name="search" :size="15" /><span>搜索消息、跳转视图、执行动作…</span><kbd>Ctrl K</kbd>
      </button>
      <span class="conn-pill" :class="bannerClass"><i class="dot"></i>{{ CONNECTION_LABELS[state.connection] }}<span class="cursor">#{{ state.cursor }}</span></span>
      <span class="grow"></span>
      <button class="icon-btn" type="button" @click="toggleTheme" :title="prefs.theme === 'dark' ? '切换为浅色主题' : '切换为深色主题'" :aria-label="prefs.theme === 'dark' ? '切换为浅色主题' : '切换为深色主题'">
        <UiIcon :name="prefs.theme === 'dark' ? 'sun' : 'moon'" />
      </button>
      <button class="icon-btn bell-btn" type="button" @click="clearBadge" title="未读提醒" aria-label="未读提醒">
        <UiIcon name="bell" /><span v-if="unread" class="badge-n">{{ unread }}</span>
      </button>
      <button class="icon-btn ctx-toggle" type="button" @click="ctxOpen = !ctxOpen" title="上下文" aria-label="切换上下文"><UiIcon name="clock" /></button>
      <span class="user-chip"><span class="avatar">值</span><span class="user-name">值班员</span></span>
      <button class="icon-btn" type="button" title="退出登录" aria-label="退出登录" @click="onLogout"><UiIcon name="logout" /></button>
    </header>

    <DemoControls @refresh="refresh" />

    <div class="layout">
      <nav class="rail" :class="{ on: railOpen }" aria-label="主导航">
        <div class="group">值班</div>
        <button v-for="view in views.slice(0, 3)" :key="view.key" :class="{ active: activeNav === view.key }" :aria-current="activeNav === view.key ? 'page' : undefined" @click="selectView(view)">
          <span class="nav-label"><UiIcon :name="view.icon" :size="15" />{{ view.label }}</span>
          <span class="n">{{ counts[view.key] || 0 }}</span>
        </button>
        <div class="group">运维</div>
        <button v-for="view in views.slice(3)" :key="view.key" :class="{ active: activeNav === view.key }" :aria-current="activeNav === view.key ? 'page' : undefined" @click="selectView(view)">
          <span class="nav-label"><UiIcon :name="view.icon" :size="15" />{{ view.label }}</span>
          <span class="n">{{ counts[view.key] || 0 }}</span>
        </button>
        <div class="rail-foot">
          <p class="rail-note">状态以服务端为准<br />{{ STATUS_LABELS.replying }} ≠ 已送达</p>
        </div>
      </nav>

      <template v-if="consoleMode">
        <div class="console-toolbar" id="console-toolbar">
          <div id="console-toolbar-slot"></div>
          <span class="tb-sep"></span>
          <label class="tb-field"><span class="muted">密度</span>
            <select :value="prefs.density" @change="changeDensity" aria-label="界面密度">
              <option v-for="option in DENSITIES" :key="option" :value="option">{{ option }}</option>
            </select>
          </label>
          <button class="tb-btn" type="button" :aria-pressed="prefs.motion" @click="toggleMotion">动效 {{ prefs.motion ? '开' : '关' }}</button>
          <button class="tb-btn" type="button" @click="refresh"><UiIcon name="refresh" :size="14" />刷新</button>
        </div>
        <div class="workspace">
          <section class="pane-stream">
            <div class="pane-h"><h2>消息流</h2><span class="cnt">{{ activeCount }}</span></div>
            <p v-if="state.error" class="banner error">{{ state.error }}</p>
            <MessageWorkbench :messages="state.messages" :loading="state.loading" :client="client" :selected-id="state.selectedId" @select="selectMessage" />
          </section>
          <section class="pane-conversation">
            <div class="pane-h"><h2>会话处理与回复</h2><span class="grow"></span><span class="cnt">状态以服务端为准</span></div>
            <ConversationReply :message="selected" :client="client" @refresh="refresh" />
          </section>
          <aside class="pane-context" :class="{ on: ctxOpen }">
            <div class="pane-h"><h2>上下文</h2><span class="grow"></span><button class="ctx-toggle" type="button" @click="ctxOpen = false" aria-label="关闭上下文">关闭</button></div>
            <StatusTimeline :message="selected" />
            <div id="context-ai"></div>
            <section class="card meta-card">
              <h3><UiIcon name="shield" :size="15" />回执与元数据</h3>
              <template v-if="selected">
                <p class="meta-row"><span>消息编号</span><span class="mono">#{{ selected.message_id }}</span></p>
                <p class="meta-row"><span>平台 / 会话</span><span>{{ selected.platform }} · {{ (selected.conversation && selected.conversation.title) || "—" }}</span></p>
                <p class="meta-row"><span>当前状态</span><span class="tag" :class="selected.status">{{ STATUS_LABELS[selected.status] || selected.status }}</span></p>
                <p class="meta-row"><span>版本 / 时间</span><span class="mono">v{{ selected.version }} · {{ selected.occurred_at }}</span></p>
                <p class="meta-note muted">「已回复」不等于「平台已确认」：确认回执前仍需核验平台回执。</p>
              </template>
              <p v-else class="muted">选择消息后显示元数据</p>
            </section>
            <div class="card muted notify-settings">
              <p>桌面通知设置</p>
              <label v-for="(label, kind) in notifyLabels" :key="kind">
                <input type="checkbox" :checked="notifyPrefs[kind]" @change="toggleNotify(kind)" /> {{ label }}
              </label>
              <button type="button" @click="askNotifyPermission">启用桌面通知权限</button>
            </div>
            <div class="card">
              <h3>实时通道</h3>
              <p class="muted">{{ CONNECTION_LABELS[state.connection] }} · 游标 #{{ state.cursor }}</p>
              <p class="muted">断线按 cursor 补拉，去重后入库；主题与密度偏好仅存本地。</p>
            </div>
          </aside>
        </div>
      </template>
      <section v-else class="view-page">
        <header class="view-head">
          <div><p class="eyebrow">DUTY CONSOLE</p><h2>{{ viewTitle }}</h2></div>
        </header>
        <TodoCenter v-if="state.activeView === 'todos'" :todos="state.todos" />
        <StatsPanel v-else-if="state.activeView === 'stats'" :client="client" />
        <FailureCenter v-else-if="state.activeView === 'failures'" :failures="failures" :connection="state.connection" :client="client" @refresh="refresh" />
        <StatusTimeline v-else-if="state.activeView === 'status'" :message="selected" :show-graph="true" />
      </section>
    </div>

    <CommandPalette :open="paletteOpen" :views="views" :messages="state.messages" @close="paletteOpen = false" @run="runPalette" />
    <div v-if="toast" class="toast" role="status">{{ toast }}</div>
  </div>
</template>
