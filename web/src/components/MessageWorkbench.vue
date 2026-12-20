<script setup>
// 消息流：工具栏按设计稿上移到三栏之上（Teleport 到 App 的统一工具栏），消息卡片 + 排序。
// 归档逻辑复用 PROD-05 的 filterMessages（活跃/归档互斥、occurred_at 闭区间）。
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { STATUS_LABELS } from "../store/state.js";
import { ARCHIVE_STATUSES, filterMessages, isArchived } from "../archive/filter.js";
import {
  ACTION_LABELS,
  BATCH_LABELS,
  MAX_BATCH_SIZE,
  actionableIds,
  chunk,
  keepVisible,
  mergeIgnored,
  partitionIgnored,
  summarize,
  toggleAll,
  toggleId,
} from "../batch/select.js";
import { formatTime, fullTime } from "../ui/time.js";
import AiProviderPanel from "./AiProviderPanel.vue";
import UiIcon from "./UiIcon.vue";

const props = defineProps({
  messages: { type: Array, default: () => [] },
  loading: Boolean,
  client: Object,
  selectedId: { type: [Number, String], default: null },
  // PROD-21：交班简报数字回链的临时过滤（message_id 列表）；为空即常规视图。
  focusIds: { type: Array, default: () => [] },
  focusLabel: { type: String, default: "" },
});
const emit = defineEmits(["select", "clear-focus"]);
const keyword = ref("");
const statusFilter = ref("all");
const platformFilter = ref("all");
// PROD-05：主工作台默认只显示活跃消息，归档视图需显式切换。
const view = ref("active");
const from = ref("");
const to = ref("");
const sort = ref("newest");
const summaryTarget = ref(null);
// Teleport 目标在 App 的稍后位置渲染；挂载完成后再传送，避免目标尚未存在。
const ready = ref(false);
onMounted(() => { ready.value = true; });

// PROD-21：按回链 message_id 过滤；当前加载列表里没有的消息按 id 补拉详情，避免旧消息缺回链。
const focusSet = computed(() => new Set((props.focusIds || []).map((id) => Number(id))));
const focusExtra = ref([]);
let focusSeq = 0;
watch(
  () => props.focusIds,
  async (ids) => {
    const seq = ++focusSeq;
    const wanted = (ids || []).map((id) => Number(id)).filter((id) => Number.isFinite(id));
    if (!wanted.length) { focusExtra.value = []; return; }
    const have = new Set((props.messages || []).map((item) => Number(item.message_id)));
    const missing = wanted.filter((id) => !have.has(id));
    if (!missing.length || !props.client) { focusExtra.value = []; return; }
    try {
      const fetched = await Promise.all(missing.map((id) => props.client.getMessage(id).catch(() => null)));
      if (seq === focusSeq) focusExtra.value = fetched.filter(Boolean);
    } catch {
      if (seq === focusSeq) focusExtra.value = [];
    }
  },
  { immediate: true },
);

// PROD-08：关键词或日期一旦生效就改走服务端搜索，覆盖未加载的历史与归档消息；
// remote 为 null 表示未启用，仍用 WS 实时列表。状态/平台/视图/排序仍在本地叠加。
const PAGE_SIZE = 50;
const remote = ref(null);
const remoteTotal = ref(0);
const remoteLoading = ref(false);
const remoteError = ref("");
const serverSearch = computed(() => Boolean(keyword.value.trim() || from.value || to.value));
let searchTimer = null;
let searchSeq = 0;

async function runSearch(append = false) {
  const seq = ++searchSeq;
  if (!serverSearch.value || !props.client) {
    remote.value = null;
    remoteTotal.value = 0;
    remoteError.value = "";
    return;
  }
  const previous = append && remote.value ? remote.value : [];
  remoteLoading.value = true;
  remoteError.value = "";
  try {
    const page = await props.client.searchMessages({
      q: keyword.value.trim(),
      dateFrom: from.value,
      dateTo: to.value,
      limit: PAGE_SIZE,
      offset: previous.length,
    });
    if (seq !== searchSeq) return; // 丢弃过期响应，避免旧结果覆盖新条件
    const items = (page && page.items) || [];
    remote.value = [...previous, ...items];
    remoteTotal.value = (page && page.total) ?? remote.value.length;
  } catch (error) {
    if (seq !== searchSeq) return;
    remote.value = previous;
    remoteError.value = "搜索失败，请重试";
  } finally {
    if (seq === searchSeq) remoteLoading.value = false;
  }
}

watch([keyword, from, to], () => {
  if (searchTimer) clearTimeout(searchTimer);
  searchTimer = setTimeout(() => runSearch(), 250);
});
onUnmounted(() => { if (searchTimer) clearTimeout(searchTimer); });

const PRIORITY = { send_failed: 0, dead: 1, parse_failed: 2, stored: 3, displayed: 4, processed: 5, replying: 6, replied: 7, confirmed: 8, ignored: 9 };

// P1：统计 chip 即快捷筛选（原型基线交互）。chip 是 statusFilter 之上的本地分组overlay，
// 基础筛选仍复用 filterMessages，不新增筛选引擎；点状态 selects 时清除 chip。
const CHIP_GROUPS = {
  unprocessed: ["stored", "displayed"],
  receipt: ["replied"],
  fail: ["send_failed", "dead", "parse_failed"],
};
const chip = ref(null);
function toggleChip(key) {
  chip.value = chip.value === key ? null : key;
  statusFilter.value = "all";
}

// PROD-14：多选 + 批量已处理 / 重试 / 忽略。忽略是服务端视图标记，不动 status / version；
// 标记集合同步走同一批量端点的只读 status 动作，因此不新增契约路由。
const selected = ref(new Set());
const ignoredIds = ref(new Set());
const batchBusy = ref(false);
const batchError = ref("");
const batchView = ref(null);
const batchAction = ref("");
const ignoreError = ref("");
let ignoreTimer = null;
let ignoreSeq = 0;
let ignoreSignature = "";

const sourceRows = computed(() => (remote.value !== null ? remote.value : props.messages) || []);
const sourceIds = computed(() => [...new Set(
  sourceRows.value.map((item) => item && item.message_id).filter((id) => Number.isInteger(id)),
)]);
const ignoredCount = computed(
  () => sourceRows.value.filter((item) => item && ignoredIds.value.has(item.message_id)).length,
);

async function syncIgnored() {
  const seq = ++ignoreSeq;
  const ids = sourceIds.value;
  if (!props.client || ids.length === 0) {
    ignoredIds.value = new Set();
    return;
  }
  try {
    const results = [];
    for (const part of chunk(ids, MAX_BATCH_SIZE)) {
      const page = await props.client.batchMessages({ action: "status", messageIds: part });
      results.push(...((page && page.results) || []));
    }
    if (seq !== ignoreSeq) return;
    const known = new Set(ids);
    const kept = new Set([...ignoredIds.value].filter((id) => known.has(id)));
    ignoredIds.value = mergeIgnored(kept, results);
    ignoreError.value = "";
  } catch (error) {
    if (seq !== ignoreSeq) return;
    ignoreError.value = "忽略标记同步失败，列表可能仍显示已忽略消息";
  }
}

watch(sourceIds, () => {
  if (ignoreTimer) clearTimeout(ignoreTimer);
  ignoreTimer = setTimeout(() => {
    const signature = sourceIds.value.join(",");
    if (signature === ignoreSignature) return;
    ignoreSignature = signature;
    syncIgnored();
  }, 300);
}, { immediate: true });
onUnmounted(() => { if (ignoreTimer) clearTimeout(ignoreTimer); });

const batchCounts = computed(() => ({
  process: actionableIds(selected.value, sourceRows.value, "process", ignoredIds.value).length,
  retry: actionableIds(selected.value, sourceRows.value, "retry", ignoredIds.value).length,
  ignore: actionableIds(selected.value, sourceRows.value, "ignore", ignoredIds.value).length,
  unignore: actionableIds(selected.value, sourceRows.value, "unignore", ignoredIds.value).length,
}));

// 已忽略视图里只给逆动作，避免对已忽略消息再点「批量忽略」得到整批「无需变更」。
const batchButtons = computed(
  () => (chip.value === "ignored" ? { unignore: ACTION_LABELS.unignore } : BATCH_LABELS),
);

async function runBatch(action) {
  if (batchBusy.value || !props.client || selected.value.size === 0) return;
  const ids = [...selected.value];
  batchBusy.value = true;
  batchError.value = "";
  batchAction.value = action;
  try {
    const results = [];
    for (const part of chunk(ids, MAX_BATCH_SIZE)) {
      const page = await props.client.batchMessages({ action, messageIds: part });
      results.push(...((page && page.results) || []));
    }
    ignoredIds.value = mergeIgnored(ignoredIds.value, results);
    batchView.value = summarize({ results });
    selected.value = new Set();
    if (remote.value !== null) await runSearch();
  } catch (error) {
    batchError.value = "批量操作失败，请重试";
    batchView.value = null;
  } finally {
    batchBusy.value = false;
  }
}

function clearSelection() {
  selected.value = new Set();
  batchView.value = null;
  batchError.value = "";
}

const filtered = computed(() => {
  if (focusSet.value.size > 0) {
    const seen = new Set();
    const rows = [...(props.messages || []), ...focusExtra.value].filter((item) => {
      if (!item) return false;
      const id = Number(item.message_id);
      if (!focusSet.value.has(id) || seen.has(id)) return false;
      seen.add(id);
      return true;
    });
    const direction = sort.value === "oldest" ? 1 : -1;
    return [...rows].sort((a, b) => String(a.occurred_at || "").localeCompare(String(b.occurred_at || "")) * direction);
  }
  const searching = remote.value !== null;
  let rows = filterMessages(searching ? remote.value : props.messages, {
    // 关键词与日期已由服务端过滤；再套本地关键词会漏掉「命中发送人/会话」的结果。
    keyword: searching ? "" : keyword.value,
    status: statusFilter.value,
    platform: platformFilter.value,
    view: view.value,
    from: searching ? "" : from.value,
    to: searching ? "" : to.value,
  });
  if (chip.value === "ignored") {
    rows = partitionIgnored(rows, ignoredIds.value, true);
  } else {
    rows = partitionIgnored(rows, ignoredIds.value, false);
    if (chip.value) rows = rows.filter((item) => CHIP_GROUPS[chip.value].includes(item.status));
  }
  if (sort.value === "priority") {
    return [...rows].sort((a, b) => (PRIORITY[a.status] ?? 99) - (PRIORITY[b.status] ?? 99));
  }
  if (sort.value === "platform") {
    return [...rows].sort((a, b) => String(a.platform).localeCompare(String(b.platform)));
  }
  const direction = sort.value === "oldest" ? 1 : -1;
  return [...rows].sort((a, b) => String(a.occurred_at || "").localeCompare(String(b.occurred_at || "")) * direction);
});
const activeMessages = computed(() => (props.messages || []).filter(
  (item) => item && !isArchived(item) && !ignoredIds.value.has(item.message_id),
));

const visibleIds = computed(() => filtered.value.map((item) => item.message_id));
const allVisibleSelected = computed(
  () => visibleIds.value.length > 0 && visibleIds.value.every((id) => selected.value.has(id)),
);
const someVisibleSelected = computed(
  () => !allVisibleSelected.value && visibleIds.value.some((id) => selected.value.has(id)),
);
watch(visibleIds, (ids) => { selected.value = keepVisible(selected.value, ids); });

const metrics = computed(() => ({
  unprocessed: activeMessages.value.filter((item) => item.status === "stored" || item.status === "displayed").length,
  today: activeMessages.value.length,
  pendingReceipt: activeMessages.value.filter((item) => item.status === "replied").length,
  failures: activeMessages.value.filter((item) => ["send_failed", "dead", "parse_failed"].includes(item.status)).length,
  archived: (props.messages || []).filter((item) => item && isArchived(item)).length,
}));

function toggleView() {
  view.value = view.value === "archive" ? "active" : "archive";
}
function resetFilters() {
  keyword.value = "";
  statusFilter.value = "all";
  platformFilter.value = "all";
  sort.value = "newest";
  from.value = "";
  to.value = "";
  chip.value = null;
  remote.value = null;
  remoteTotal.value = 0;
  remoteError.value = "";
  if (focusSet.value.size) emit("clear-focus");
  clearSelection();
}
function platformName(platform) { return platform === "feishu" ? "飞书" : platform === "dingtalk" ? "钉钉" : platform; }
function convTitle(item) { return (item.conversation && item.conversation.title) || ""; }
</script>

<template>
  <Teleport v-if="ready" to="#console-toolbar-slot">
    <div class="tb-seg" role="group" aria-label="活跃与归档视图">
      <button type="button" :class="{ on: view === 'active' }" :aria-pressed="view === 'active'" @click="view = 'active'">活跃</button>
      <button type="button" :class="{ on: view === 'archive' }" :aria-pressed="view === 'archive'" :title="view === 'active' ? '查看归档' : '返回工作台'" @click="toggleView">归档<span v-if="metrics.archived" class="seg-n">{{ metrics.archived }}</span></button>
    </div>
    <div class="tb-search">
      <UiIcon name="search" :size="14" />
      <input v-model="keyword" aria-label="搜索消息内容" placeholder="搜索内容 / 发送人 / 会话" />
    </div>
    <select v-model="statusFilter" class="tb-select" aria-label="状态筛选" @change="chip = null">
      <option value="all">全部状态</option>
      <option v-for="(label, key) in STATUS_LABELS" :key="key" :value="key">{{ label }}</option>
    </select>
    <select v-model="platformFilter" class="tb-select" aria-label="平台筛选">
      <option value="all">全部平台</option>
      <option value="feishu">飞书</option>
      <option value="dingtalk">钉钉</option>
    </select>
    <select v-model="sort" class="tb-select" aria-label="排序">
      <option value="newest">时间 ↓ 最新</option>
      <option value="oldest">时间 ↑ 最早</option>
      <option value="priority">按状态优先级</option>
      <option value="platform">按平台</option>
    </select>
    <template v-if="view === 'archive'">
      <input v-model="from" class="tb-date" type="date" aria-label="归档起始日期" />
      <span class="tb-arrow">→</span>
      <input v-model="to" class="tb-date" type="date" aria-label="归档结束日期" />
    </template>
    <button type="button" class="tb-btn ghost" @click="resetFilters">重置</button>
  </Teleport>

  <div v-if="focusSet.size" class="briefing-focus" role="status">
    <span>来自交班简报的回链：<strong>{{ focusLabel || "所选数字" }}</strong>（{{ focusSet.size }} 条）</span>
    <button type="button" class="tb-btn ghost" @click="emit('clear-focus')">清除回链筛选</button>
  </div>

  <div class="chips" role="group" aria-label="快捷筛选">
    <button type="button" class="chip" :class="{ on: chip === 'unprocessed' }" :aria-pressed="chip === 'unprocessed'" @click="toggleChip('unprocessed')">未处理 <b>{{ metrics.unprocessed }}</b></button>
    <button type="button" class="chip" :class="{ on: chip === 'receipt' }" :aria-pressed="chip === 'receipt'" @click="toggleChip('receipt')">待回执 <b>{{ metrics.pendingReceipt }}</b></button>
    <button type="button" class="chip" :class="{ on: chip === 'fail' }" :aria-pressed="chip === 'fail'" @click="toggleChip('fail')">异常 <b>{{ metrics.failures }}</b></button>
    <button type="button" class="chip" :class="{ on: chip === 'ignored' }" :aria-pressed="chip === 'ignored'" title="服务端忽略标记，不改消息状态" @click="toggleChip('ignored')">已忽略 <b>{{ ignoredCount }}</b></button>
    <span class="muted small chips-hint">{{ view === "archive" ? "归档：已确认 / 已转人工" : "活跃消息" }}</span>
  </div>

  <div v-if="selected.size > 0 || batchView || batchError || ignoreError" class="batch-dock">
    <p v-if="ignoreError" class="muted small batch-note">{{ ignoreError }}</p>
    <div v-if="selected.size > 0" class="batch-bar" role="group" aria-label="批量操作">
      <label class="batch-all">
        <input
          type="checkbox"
          aria-label="全选当前列表"
          :checked="allVisibleSelected"
          :indeterminate="someVisibleSelected"
          @change="selected = toggleAll(selected, visibleIds)"
        />
        <span>已选 <b>{{ selected.size }}</b> 条</span>
      </label>
      <button
        v-for="(label, action) in batchButtons"
        :key="action"
        type="button"
        class="tb-btn"
        :disabled="batchBusy || batchCounts[action] === 0"
        :title="`可变更 ${batchCounts[action]} 条；其余条目按条回显无需变更或被拒绝`"
        @click="runBatch(action)"
      >{{ label }}<span v-if="batchCounts[action]" class="seg-n">{{ batchCounts[action] }}</span></button>
      <button type="button" class="tb-btn ghost" :disabled="batchBusy" @click="clearSelection">取消选择</button>
      <span v-if="batchBusy" class="muted small">正在提交…</span>
    </div>

    <p v-if="batchError" class="muted small batch-note">{{ batchError }}</p>
    <div v-if="batchView" class="batch-results">
      <p class="muted small">{{ ACTION_LABELS[batchAction] }}：共 {{ batchView.total }} 条 · 成功 {{ batchView.succeeded }} · 失败 {{ batchView.failed }}</p>
      <ul>
        <li v-for="line in batchView.lines" :key="line.messageId" :class="{ bad: !line.ok }">
          <span class="batch-id">#{{ line.messageId }}</span>
          <span class="batch-label">{{ line.label }}</span>
          <span v-if="line.reason" class="muted">{{ line.reason }}</span>
        </li>
      </ul>
      <button type="button" class="tb-btn ghost" @click="batchView = null">收起结果</button>
    </div>
  </div>

  <p v-if="loading" class="muted loading-line">正在加载…</p>
  <div v-else-if="filtered.length === 0" class="empty-state">
    <UiIcon name="inbox" :size="28" />
    <p class="muted">{{ chip === "ignored" ? "没有被忽略的消息" : remote !== null ? "没有匹配的消息" : view === "archive" ? "该时间范围内没有归档消息" : "暂无待处理消息" }}</p>
    <p class="muted small">尝试调整搜索或筛选条件</p>
  </div>
  <ul v-else class="msg-list">
    <li
      v-for="item in filtered"
      :key="item.message_id"
      :class="{ selected: props.selectedId === item.message_id }"
      @click="emit('select', item.message_id)"
    >
      <div class="msg-top">
        <label class="msg-check" @click.stop>
          <input
            type="checkbox"
            :aria-label="`选择消息 ${item.message_id}`"
            :checked="selected.has(item.message_id)"
            @change="selected = toggleId(selected, item.message_id)"
          />
        </label>
        <span class="plat-glyph" :title="platformName(item.platform)">{{ platformName(item.platform)[0] }}</span>
        <strong class="msg-sender">{{ item.sender_name || "未知发送人" }}</strong>
        <span class="msg-time" :title="fullTime(item.occurred_at)">{{ formatTime(item.occurred_at) }}</span>
      </div>
      <p class="msg-text">{{ item.content_text }}</p>
      <div class="msg-meta">
        <span class="tag" :class="item.status">{{ STATUS_LABELS[item.status] || item.status }}</span>
        <span v-if="ignoredIds.has(item.message_id)" class="tag mark-ignored" title="服务端忽略标记，消息状态未改动">已忽略</span>
        <span v-if="convTitle(item) && convTitle(item) !== item.sender_name" class="msg-conv muted">{{ convTitle(item) }}</span>
        <button type="button" class="msg-act" title="AI 摘要" aria-label="AI 摘要" @click.stop="summaryTarget = item.message_id"><UiIcon name="sparkles" :size="13" />摘要</button>
      </div>
    </li>
  </ul>

  <div v-if="remote !== null" class="chips" role="group" aria-label="搜索结果分页">
    <span class="muted small">命中 {{ remoteTotal }} 条 · 已加载 {{ remote.length }} 条</span>
    <span v-if="remoteError" class="muted small">{{ remoteError }}</span>
    <button
      v-if="remote.length < remoteTotal"
      type="button"
      class="chip chips-hint"
      :disabled="remoteLoading"
      @click="runSearch(true)"
    >加载更多</button>
  </div>

  <Teleport v-if="ready" to="#context-ai">
    <AiProviderPanel
      :client="client"
      :message-id="summaryTarget"
      @select="emit('select', $event)"
    />
  </Teleport>
</template>
