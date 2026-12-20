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
import SettingsCenter from "./components/SettingsCenter.vue";
import OpsPanel from "./components/OpsPanel.vue";
import NotificationCenter from "./components/NotificationCenter.vue";
import HelpOverlay from "./components/HelpOverlay.vue";
import GlobalErrorPage from "./components/GlobalErrorPage.vue";
import BriefingPanel from "./components/BriefingPanel.vue";
import SandboxPanel from "./components/SandboxPanel.vue";
import RuleCenter from "./components/RuleCenter.vue";
import AskPanel from "./components/AskPanel.vue";
import EventCenter from "./components/EventCenter.vue";
import { createClient } from "./api/client.js";
import { createStream } from "./api/stream.js";
import { API_BASE } from "./config.js";
import { createInitialState, reduce, CONNECTION_LABELS, STATUS_LABELS } from "./store/state.js";
import { NOTIFY_LABELS, loadPrefs as loadNotifyPrefs, savePrefs as saveNotifyPrefs, notifyFromEvent, updateBadge, requestNotificationPermission } from "./notify/desktop.js";
import { createNotificationCenter } from "./notify/center.js";
import { loadPrefs, savePrefs, applyPrefs, nextTheme, DENSITIES } from "./ui/prefs.js";
import { fullTime } from "./ui/time.js";
import { isTypingTarget, markOnboardingSeen, resolveShortcut, shouldShowOnboarding } from "./ui/help.js";
import { clearFatalError, errorState } from "./ui/errors.js";

// 密度选项显示中文；存储值仍为 prefs.js 的英文枚举，不改逻辑层。
const DENSITY_LABELS = { compact: "紧凑", standard: "标准", comfortable: "宽松" };

const state = reactive(createInitialState());
// 401 只在「已登录后会话失效」时提示；首访未登录属正常态，不显示失效横幅。
const client = createClient({ onUnauthorized: () => { if (state.authenticated) Object.assign(state, reduce(state, { type: "auth.unauthorized" })); } });
let stream = null;
const notifyPrefs = reactive(loadNotifyPrefs());
const notifyLabels = NOTIFY_LABELS;
// PROD-18：站内通知中心与桌面通知共用 WS 事件源，但不受桌面开关与通知权限影响。
const notifyCenter = createNotificationCenter();
const notifications = ref([]);
const notifyRead = ref([]);
const unread = ref(0);
// PROD-11：会话身份（契约 UserSession）只存在壳层，设置中心据此判定 admin 可写 / agent 只读。
const session = ref(null);
const paletteOpen = ref(false);
const toast = ref("");
let toastTimer = null;
// PROD-19：首次引导 / 快捷键帮助弹层；全局错误页状态来自 errors.js（main.js 已安装捕获）。
const helpOpen = ref(false);
const helpMode = ref("shortcuts");
// PROD-22：仅演示入口挂载「可靠性演练」视图（探测 /api/v1/demo/mode；真实入口 404 → 不显示）。
const demoMode = ref(false);
// PROD-21：交班简报数字回链 → 消息列表的临时过滤（{bucket,label,messageIds} | null）。
const briefingFocus = ref(null);

// 显示偏好只写 localStorage + documentElement 的 data-*，不进 API 契约、不新增依赖。
const prefs = reactive(loadPrefs());
const railOpen = ref(false);
const ctxOpen = ref(false);
const todoOverdue = ref([]);
// P1：右栏 Tab 化（时间线 / AI 摘要 / 详情）；顶栏弹出层（通知 / 显示设置）互斥打开。
const ctxTab = ref("timeline");
const ctxTabs = [
  { key: "timeline", label: "时间线" },
  { key: "ai", label: "AI 摘要" },
  { key: "meta", label: "详情" },
];
const pop = ref("");
function togglePop(key) {
  pop.value = pop.value === key ? "" : key;
  if (pop.value === "notify") syncOverdue();
}
function closePops() { pop.value = ""; }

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

const BASE_VIEWS = [
  { key: "inbox", label: "消息值班台", icon: "inbox" },
  { key: "todos", label: "待办中心", icon: "todo" },
  { key: "status", label: "状态回流", icon: "status" },
  { key: "failures", label: "异常与恢复", icon: "alert" },
  { key: "stats", label: "数据反馈", icon: "chart" },
  { key: "briefing", label: "交班简报", icon: "clock" },
  { key: "ops", label: "运维面板", icon: "shield" },
  { key: "settings", label: "设置中心", icon: "sliders" },
];
// PROD-22：演示模式才追加第 9 个视图（不占 Alt+1..8 快捷键；rail 归到「运维」组）。
const SANDBOX_VIEW = { key: "sandbox", label: "可靠性演练", icon: "bolt" };
// PROD-23：规则自动化中心（任意模式可用；rail 归到「自动化」组；不占 Alt+1..8）。
const RULE_VIEW = { key: "rules", label: "规则自动化", icon: "filter" };
// PROD-24：问消息（自然语言检索问答；rail「自动化」组；不占 Alt+1..8）。
const ASK_VIEW = { key: "ask", label: "问消息", icon: "search" };
// PROD-25：统一事件（跨平台同事件合并；rail「自动化」组；不占 Alt+1..8）。
const EVENT_VIEW = { key: "events", label: "统一事件", icon: "archive" };
const views = computed(() => {
  const list = [...BASE_VIEWS, RULE_VIEW, ASK_VIEW, EVENT_VIEW];
  if (demoMode.value) list.push(SANDBOX_VIEW);
  return list;
});
const consoleMode = computed(() => state.activeView === "inbox" || state.activeView === "reply");
const activeNav = computed(() => (state.activeView === "reply" ? "inbox" : state.activeView));
const viewTitle = computed(() => (views.value.find((view) => view.key === activeNav.value) || views.value[0]).label);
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
// PROD-18：同一事件同时进站内通知中心，桌面通知关闭或被拒权限时站内仍有提醒与未读数。
function handleNotifyEvent(event) {
  const result = notifyFromEvent(event, notifyPrefs);
  notifyCenter.onEvent(event);
  syncNotifyCenter();
  return result;
}

function syncNotifyCenter() {
  notifications.value = notifyCenter.getEntries();
  notifyRead.value = notifyCenter.getReadKeys();
  unread.value = notifyCenter.getUnread();
  updateBadge(unread.value);
}

// 超期来自服务端统计建议：receipt_follow_up（回执超时）与 todo_due（待办过 due_at），
// 不在前端自造截止时间。PROD-13：新增的待办超期同时进桌面提醒，两通道共用同一服务端判定。
async function syncOverdue() {
  try {
    const added = notifyCenter.syncStats(await client.stats());
    syncNotifyCenter();
    for (const item of added) {
      if (item.source === "todo") {
        notifyFromEvent({ type: "todo.due", message_id: `#${item.messageId}` }, notifyPrefs);
      }
    }
  } catch (error) {
    // 统计不可用只影响超期类提醒，WS 三类通知与主闭环不受影响。
  }
}

function openNotification(item) {
  notifyCenter.markRead(item.key);
  syncNotifyCenter();
  closePops();
  selectMessage(item.messageId);
}

function clearBadge() { notifyCenter.markAllRead(); syncNotifyCenter(); }
function toggleNotify(kind) { notifyPrefs[kind] = !notifyPrefs[kind]; saveNotifyPrefs(notifyPrefs); }
function askNotifyPermission() { return requestNotificationPermission(); }
function selectView(view) {
  apply({ type: "view", view: view.key });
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

// PROD-21：简报上的数字/回链 → 回到消息值班台并按 message_id 列表过滤。
function focusFromBriefing(payload) {
  if (!payload || !Array.isArray(payload.messageIds) || payload.messageIds.length === 0) return;
  briefingFocus.value = payload;
  selectView({ key: "inbox" });
}

function runPalette(command) {
  if (!command) return;
  if (command.kind === "view") selectView({ key: command.key });
  else if (command.kind === "message") selectMessage(command.messageId);
  else if (command.kind === "theme") toggleTheme();
  paletteOpen.value = false;
}

function openHelp() {
  helpMode.value = "shortcuts";
  helpOpen.value = true;
}

function closeHelp() {
  // 首次引导被关闭（跳过 / Esc / 点遮罩）也算已看过，不再重复弹出。
  if (helpMode.value === "onboard") markOnboardingSeen(window.localStorage);
  helpOpen.value = false;
}

function finishOnboarding() {
  markOnboardingSeen(window.localStorage);
  helpOpen.value = false;
}

function maybeShowOnboarding() {
  if (shouldShowOnboarding(window.localStorage)) {
    helpMode.value = "onboard";
    helpOpen.value = true;
  }
}

// PROD-22：探测演示模式（demo 端点契约外，直接 fetch）。真实入口 404 → 不追加沙盘视图。
async function probeDemoMode() {
  try {
    const response = await fetch(`${API_BASE}/demo/mode`, { credentials: "include" });
    if (response.status === 200) {
      const data = await response.json();
      demoMode.value = Boolean(data && data.demo === true);
    } else {
      demoMode.value = false;
    }
  } catch {
    demoMode.value = false;
  }
}

function reloadPage() {
  window.location.reload();
}

function onKeydown(event) {
  const action = resolveShortcut(event, {
    typing: isTypingTarget(event.target),
    authenticated: state.authenticated,
  });
  if (!action) return;
  if (action.type === "palette") {
    event.preventDefault();
    paletteOpen.value = !paletteOpen.value;
    return;
  }
  if (action.type === "help") {
    event.preventDefault();
    openHelp();
    return;
  }
  if (action.type === "view") {
    const view = views.value[action.index];
    if (view) {
      event.preventDefault();
      selectView(view);
    }
    return;
  }
  if (action.type === "refresh") {
    event.preventDefault();
    if (state.authenticated) refresh();
    return;
  }
  if (action.type === "close") {
    if (helpOpen.value) closeHelp();
    if (paletteOpen.value) paletteOpen.value = false;
    closePops();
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
    // 超期页单独取服务端判定结果：超期筛选不能只在已加载的那一页里挑。
    const [page, todos, overdue] = await Promise.all([
      client.listMessages(), client.listTodos(), client.listTodos("?overdue=true"),
    ]);
    apply({ type: "messages.set", messages: page.items || [] });
    apply({ type: "todos.set", todos: todos.items || [] });
    todoOverdue.value = overdue.items || [];
    if (state.selectedId !== null && state.selectedId !== undefined) hydrateSelected(state.selectedId);
    await syncOverdue();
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

async function refreshSession() {
  try {
    session.value = await client.me();
  } catch (error) {
    // 401 由 client 的 onUnauthorized 统一处理，这里不重复提示。
  }
}

async function onLogin(credentials) {
  await client.login(credentials.username, credentials.password);
  apply({ type: "auth.ok" });
  await refreshSession();
  await refresh();
  startStream();
  maybeShowOnboarding();
  probeDemoMode();
}

async function onLogout() {
  if (stream) stream.stop();
  await client.logout();
  Object.assign(state, createInitialState());
  session.value = null;
  notifyCenter.reset();
  syncNotifyCenter();
  paletteOpen.value = false;
  demoMode.value = false;
  briefingFocus.value = null;
}

onMounted(async () => {
  applyDisplayPrefs();
  window.addEventListener("resize", onResize);
  window.addEventListener("keydown", onKeydown);
  window.addEventListener("click", closePops);
  try {
    session.value = await client.me();
    apply({ type: "auth.ok" });
    await refresh();
    startStream();
    maybeShowOnboarding();
    probeDemoMode();
  } catch (error) {
    // 首访未登录：保持匿名登录页，不误报「会话已失效」；登录态内失效由 401 回调处理。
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
  window.removeEventListener("click", closePops);
});
</script>

<template>
  <GlobalErrorPage v-if="errorState.fatal" :error="errorState.fatal" @retry="reloadPage" @dismiss="clearFatalError" />
  <template v-else>
  <div v-if="!state.authenticated" class="login-shell">
    <div class="login-wrap">
      <section class="login-hero">
        <div class="brand brand-lg">
          <span class="brand-mark"><UiIcon name="inbox" :size="22" /></span>
          <span class="brand-text"><strong>统一消息管理</strong><small>DUTY CONSOLE · 值班台</small></span>
        </div>
        <h1>一个入口，<br />接住所有平台的消息。</h1>
        <p class="login-lead">飞书、钉钉消息统一接收、处理、回复，全程状态可追踪。</p>
        <div class="login-facts">
          <div><strong>2</strong><span>接入平台</span></div>
          <div><strong>{{ state.messages.length }}</strong><span>当前消息</span></div>
        </div>
      </section>
      <section class="login-card-wrap">
        <LoginView :unauthorized="state.unauthorized" @submit="onLogin" />
      </section>
    </div>
  </div>
  <div v-else class="shell">
    <header class="topbar">
      <button class="icon-btn rail-toggle" type="button" @click="railOpen = !railOpen" aria-label="切换导航"><UiIcon name="menu" /></button>
      <div class="brand">
        <span class="brand-mark"><UiIcon name="inbox" :size="18" /></span>
        <span class="brand-text"><strong>统一消息管理</strong></span>
      </div>
      <button class="palette-trigger" type="button" @click="paletteOpen = true" aria-label="打开命令面板">
        <UiIcon name="search" :size="15" /><span>搜索消息、跳转视图、执行动作…</span><kbd>Ctrl K</kbd>
      </button>
      <span class="conn-pill" :class="bannerClass" :title="`断线按游标补拉，去重后入库 · 当前游标 #${state.cursor}`"><i class="dot"></i>{{ CONNECTION_LABELS[state.connection] }}</span>
      <span class="grow"></span>
      <span class="pop-wrap">
        <button class="icon-btn" type="button" @click.stop="togglePop('display')" title="显示设置" aria-label="显示设置" :aria-expanded="pop === 'display'">
          <UiIcon name="sliders" />
        </button>
        <div v-if="pop === 'display'" class="pop" @click.stop>
          <p class="pop-title">显示设置</p>
          <div class="pop-row">
            <span>主题</span>
            <button type="button" class="tb-btn" @click="toggleTheme"><UiIcon :name="prefs.theme === 'dark' ? 'sun' : 'moon'" :size="14" />{{ prefs.theme === 'dark' ? '深色' : '浅色' }}</button>
          </div>
          <div class="pop-row">
            <span>密度</span>
            <select :value="prefs.density" @change="changeDensity" aria-label="界面密度">
              <option v-for="option in DENSITIES" :key="option" :value="option">{{ DENSITY_LABELS[option] }}</option>
            </select>
          </div>
          <div class="pop-row">
            <span>动效</span>
            <button type="button" class="tb-btn" :aria-pressed="prefs.motion" @click="toggleMotion">{{ prefs.motion ? '开' : '关' }}</button>
          </div>
        </div>
      </span>
      <span class="pop-wrap">
        <button class="icon-btn bell-btn" type="button" @click.stop="togglePop('notify')" title="通知中心与未读" aria-label="通知中心与未读" :aria-expanded="pop === 'notify'">
          <UiIcon name="bell" /><span v-if="unread" class="badge-n">{{ unread }}</span>
        </button>
        <div v-if="pop === 'notify'" class="pop pop-notify" @click.stop>
          <NotificationCenter :entries="notifications" :read-keys="notifyRead" :unread="unread"
            @select="openNotification" @read-all="clearBadge" />
          <p class="pop-title nc-set-title">桌面通知</p>
          <label v-for="(label, kind) in notifyLabels" :key="kind" class="pop-check">
            <input type="checkbox" :checked="notifyPrefs[kind]" @change="toggleNotify(kind)" /> {{ label }}
          </label>
          <div class="pop-foot">
            <button type="button" class="tb-btn" @click="askNotifyPermission">启用通知权限</button>
          </div>
        </div>
      </span>
      <button class="icon-btn ctx-toggle" type="button" @click="ctxOpen = !ctxOpen" title="上下文" aria-label="切换上下文"><UiIcon name="clock" /></button>
      <button class="icon-btn help-btn" type="button" title="快捷键帮助 (?)" aria-label="快捷键帮助" @click="openHelp">?</button>
      <span class="user-chip" :title="session ? `${session.username} · ${session.role === 'admin' ? '管理员' : '值班员'}` : undefined">
        <span class="avatar">{{ (session && (session.display_name || session.username) || "值").slice(0, 1) }}</span>
        <span class="user-name">{{ (session && (session.display_name || session.username)) || "值班员" }}</span>
      </span>
      <button class="icon-btn" type="button" title="退出登录" aria-label="退出登录" @click="onLogout"><UiIcon name="logout" /></button>
    </header>

    <DemoControls @refresh="refresh" />

    <div class="layout">
      <nav class="rail" :class="{ on: railOpen }" aria-label="主导航">
        <div class="group">值班</div>
        <button v-for="view in views.slice(0, 3)" :key="view.key" :class="{ active: activeNav === view.key }" :aria-current="activeNav === view.key ? 'page' : undefined" @click="selectView(view)">
          <span class="nav-label"><UiIcon :name="view.icon" :size="15" />{{ view.label }}</span>
          <span v-if="view.key in counts" class="n">{{ counts[view.key] }}</span>
        </button>
        <div class="group">运维</div>
        <button v-for="view in views.slice(3, 6)" :key="view.key" :class="{ active: activeNav === view.key }" :aria-current="activeNav === view.key ? 'page' : undefined" @click="selectView(view)">
          <span class="nav-label"><UiIcon :name="view.icon" :size="15" />{{ view.label }}</span>
          <span v-if="view.key in counts" class="n">{{ counts[view.key] }}</span>
        </button>
        <div class="group">自动化</div>
        <button :key="views[8].key" :class="{ active: activeNav === 'rules' }" :aria-current="activeNav === 'rules' ? 'page' : undefined" @click="selectView(views[8])">
          <span class="nav-label"><UiIcon name="filter" :size="15" />{{ views[8].label }}</span>
        </button>
        <button :key="views[9].key" :class="{ active: activeNav === 'ask' }" :aria-current="activeNav === 'ask' ? 'page' : undefined" @click="selectView(views[9])">
          <span class="nav-label"><UiIcon name="search" :size="15" />{{ views[9].label }}</span>
        </button>
        <button :key="views[10].key" :class="{ active: activeNav === 'events' }" :aria-current="activeNav === 'events' ? 'page' : undefined" @click="selectView(views[10])">
          <span class="nav-label"><UiIcon name="archive" :size="15" />{{ views[10].label }}</span>
        </button>
        <button v-if="demoMode && views.length > 11" :key="views[11].key" :class="{ active: activeNav === 'sandbox' }" :aria-current="activeNav === 'sandbox' ? 'page' : undefined" @click="selectView(views[11])">
          <span class="nav-label"><UiIcon name="bolt" :size="15" />{{ views[11].label }}</span>
        </button>
        <div class="group">配置</div>
        <button v-for="view in views.slice(6, 8)" :key="view.key" :class="{ active: activeNav === view.key }" :aria-current="activeNav === view.key ? 'page' : undefined" @click="selectView(view)">
          <span class="nav-label"><UiIcon :name="view.icon" :size="15" />{{ view.label }}</span>
          <span v-if="view.key in counts" class="n">{{ counts[view.key] }}</span>
        </button>
      </nav>

      <template v-if="consoleMode">
        <div class="console-toolbar" id="console-toolbar">
          <div id="console-toolbar-slot"></div>
          <span class="tb-sep"></span>
          <button class="tb-btn" type="button" @click="refresh"><UiIcon name="refresh" :size="14" />刷新</button>
        </div>
        <div class="workspace">
          <section class="pane-stream">
            <div class="pane-h"><h2>消息流</h2><span class="cnt">{{ activeCount }}</span></div>
            <p v-if="state.error" class="banner error">{{ state.error }}</p>
            <MessageWorkbench :messages="state.messages" :loading="state.loading" :client="client" :selected-id="state.selectedId"
              :focus-ids="briefingFocus ? briefingFocus.messageIds : []" :focus-label="briefingFocus ? briefingFocus.label : ''"
              @select="selectMessage" @clear-focus="briefingFocus = null" />
          </section>
          <section class="pane-conversation">
            <div class="pane-h"><h2>会话处理与回复</h2></div>
            <ConversationReply :message="selected" :client="client" @refresh="refresh" @select="selectMessage" />
          </section>
          <aside class="pane-context" :class="{ on: ctxOpen }">
            <div class="pane-h"><h2>上下文</h2><span class="grow"></span><button class="ctx-toggle" type="button" @click="ctxOpen = false" aria-label="关闭上下文">关闭</button></div>
            <div class="ctx-tabs" role="tablist" aria-label="上下文视图">
              <button v-for="tab in ctxTabs" :key="tab.key" type="button" role="tab" :class="{ on: ctxTab === tab.key }" :aria-selected="ctxTab === tab.key" @click="ctxTab = tab.key">{{ tab.label }}</button>
            </div>
            <div v-show="ctxTab === 'timeline'">
              <StatusTimeline :message="selected" />
            </div>
            <div v-show="ctxTab === 'ai'" id="context-ai"></div>
            <section v-show="ctxTab === 'meta'" class="card meta-card">
              <h3><UiIcon name="shield" :size="15" />回执与元数据</h3>
              <template v-if="selected">
                <p class="meta-row"><span>消息编号</span><span class="mono">#{{ selected.message_id }}</span></p>
                <p class="meta-row"><span>平台 / 会话</span><span>{{ selected.platform }} · {{ (selected.conversation && selected.conversation.title) || "—" }}</span></p>
                <p class="meta-row"><span>当前状态</span><span class="tag" :class="selected.status" :title="selected.status === 'replied' ? '已回复不等于平台已确认，以回执为准' : undefined">{{ STATUS_LABELS[selected.status] || selected.status }}</span></p>
                <p class="meta-row"><span>版本</span><span class="mono">v{{ selected.version }}</span></p>
                <p class="meta-row"><span>发生时间</span><span class="mono">{{ fullTime(selected.occurred_at) }}</span></p>
                <p v-if="selected.receipt && selected.receipt.platform_message_id" class="meta-row"><span>平台回执</span><span class="mono">{{ selected.receipt.platform_message_id }}</span></p>
              </template>
              <p v-else class="muted">选择消息后显示元数据</p>
            </section>
          </aside>
        </div>
      </template>
      <section v-else class="view-page">
        <header class="view-head">
          <div><h2>{{ viewTitle }}</h2></div>
        </header>
        <TodoCenter v-if="state.activeView === 'todos'" :todos="state.todos" :overdue-todos="todoOverdue" :client="client" @refresh="refresh" />
        <StatsPanel v-else-if="state.activeView === 'stats'" :client="client" />
        <BriefingPanel v-else-if="state.activeView === 'briefing'" :client="client" @drill="focusFromBriefing" />
        <RuleCenter v-else-if="state.activeView === 'rules'" :client="client" @select="selectMessage" />
        <AskPanel v-else-if="state.activeView === 'ask'" :client="client" @select="selectMessage" />
        <EventCenter v-else-if="state.activeView === 'events'" :client="client" @select="selectMessage" />
        <SandboxPanel v-else-if="state.activeView === 'sandbox'" @select="selectMessage" />
        <FailureCenter v-else-if="state.activeView === 'failures'" :failures="failures" :connection="state.connection" :client="client" @refresh="refresh" />
        <StatusTimeline v-else-if="state.activeView === 'status'" :message="selected" :show-graph="true" />
        <SettingsCenter v-else-if="state.activeView === 'settings'" :client="client" :session="session" :notify-prefs="notifyPrefs"
          @toggle-notify="toggleNotify" @notify-permission="askNotifyPermission" @session-refresh="refreshSession" />
        <OpsPanel v-else-if="state.activeView === 'ops'" :client="client" />
      </section>
    </div>

    <CommandPalette :open="paletteOpen" :views="views" :messages="state.messages" @close="paletteOpen = false" @run="runPalette" />
    <HelpOverlay :open="helpOpen" :mode="helpMode" @close="closeHelp" @finish-onboard="finishOnboarding" />
    <div v-if="toast" class="toast" role="status">{{ toast }}</div>
  </div>
  </template>
</template>
