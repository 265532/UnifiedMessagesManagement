<script setup>
// PROD-21 交班简报 / 值班日报（ADR-0009）：
// 按班次时间窗实算（新增/已办结/待处理/失败/回执超时/待回执/完成率/首响与办结时长/高频分类），
// 附 AI 摘要（失败退纯数据版）；快照落库、历史可回看、复制 Markdown、导出 .md/.csv；
// 点击指标/回链数字可把对应 message_id 列表交回 App 过滤消息列表；「确认交班」只记录班次边界。
import { onMounted, ref } from "vue";
import { errorReason } from "../ai/provider.js";
import UiIcon from "./UiIcon.vue";

const props = defineProps({ client: Object });
const emit = defineEmits(["drill"]);

const BUCKET_LABELS = {
  new: "新增", closed: "已办结", pending: "待处理", failed: "失败", timeout: "回执超时", awaiting_receipt: "待回执",
};
const BUCKETS = ["new", "closed", "pending", "failed", "timeout", "awaiting_receipt"];
const PRESETS = [
  { key: "8h", label: "最近 8 小时" },
  { key: "today", label: "今日 00:00 至今" },
  { key: "24h", label: "最近 24 小时" },
  { key: "custom", label: "自定义时间窗" },
];

const snapshots = ref([]);
const current = ref(null);
const loading = ref(false);
const busy = ref(false);
const error = ref("");
const notice = ref("");
const preset = ref("8h");
const customStart = ref("");
const customEnd = ref("");
const windowLabel = ref("");
const handoverNote = ref("");

function pad(value) { return String(value).padStart(2, "0"); }
function localInput(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}
function initCustom() {
  const end = new Date();
  const start = new Date(end.getTime() - 8 * 3600 * 1000);
  customStart.value = localInput(start);
  customEnd.value = localInput(end);
}

function resolveWindow() {
  const now = new Date();
  const label = windowLabel.value.trim();
  if (preset.value === "8h") {
    return { windowStart: new Date(now.getTime() - 8 * 3600 * 1000).toISOString(), windowEnd: now.toISOString(), label: label || "最近 8 小时" };
  }
  if (preset.value === "24h") {
    return { windowStart: new Date(now.getTime() - 24 * 3600 * 1000).toISOString(), windowEnd: now.toISOString(), label: label || "最近 24 小时" };
  }
  if (preset.value === "today") {
    const start = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0);
    return { windowStart: start.toISOString(), windowEnd: now.toISOString(), label: label || "今日 00:00 至今" };
  }
  const start = new Date(customStart.value);
  const end = new Date(customEnd.value);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime()) || start.getTime() >= end.getTime()) return null;
  return { windowStart: start.toISOString(), windowEnd: end.toISOString(), label: label || "自定义时间窗" };
}

function durationText(seconds) {
  if (seconds === null || seconds === undefined) return "—";
  const value = Number(seconds);
  if (!Number.isFinite(value)) return "—";
  if (value < 60) return `${value} 秒`;
  if (value < 3600) return `${(value / 60).toFixed(1)} 分钟`;
  return `${(value / 3600).toFixed(1)} 小时`;
}

async function loadHistory() {
  try {
    const page = await props.client.listBriefings(20);
    snapshots.value = (page && page.items) || [];
    if (!current.value && snapshots.value.length) current.value = snapshots.value[0];
  } catch (failure) {
    error.value = String(failure);
  }
}

async function refresh() {
  loading.value = true;
  error.value = "";
  await loadHistory();
  loading.value = false;
}

async function generate() {
  if (!props.client) return;
  const spec = resolveWindow();
  if (!spec) {
    error.value = "自定义时间窗无效：请填写开始与结束时间，且开始必须早于结束。";
    return;
  }
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    current.value = await props.client.createBriefing(spec);
    await loadHistory();
    notice.value = "简报已生成并落库（快照已冻结，之后状态变化不回写历史）。";
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

function select(item) {
  current.value = item;
  error.value = "";
  notice.value = "";
}

function drill(bucket) {
  const ids = (current.value && current.value.links && current.value.links[bucket]) || [];
  if (!ids.length) return;
  const label = `简报「${current.value.window.label}」· ${BUCKET_LABELS[bucket] || bucket}`;
  emit("drill", { bucket, label, messageIds: ids });
}

async function copyMarkdown() {
  if (!current.value) return;
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    const text = await props.client.briefingExport(current.value.briefing_id, "markdown");
    if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      notice.value = "已复制 Markdown 到剪贴板。";
    } else {
      notice.value = "当前环境不支持剪贴板，请使用「导出 .md」。";
    }
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

async function exportFile(format) {
  if (!current.value) return;
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    const text = await props.client.briefingExport(current.value.briefing_id, format);
    const mime = format === "csv" ? "text/csv;charset=utf-8" : "text/markdown;charset=utf-8";
    const blob = new Blob([text], { type: mime });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `briefing-${current.value.briefing_id}.${format === "csv" ? "csv" : "md"}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    notice.value = `已导出 ${format === "csv" ? "CSV" : "Markdown"} 文件。`;
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

async function confirmHandover() {
  if (!current.value) return;
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    current.value = await props.client.handoverBriefing(current.value.briefing_id, handoverNote.value.trim());
    handoverNote.value = "";
    await loadHistory();
    notice.value = "已记录交班确认（只记录班次边界，不改变任何消息状态）。";
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

onMounted(async () => {
  initCustom();
  loading.value = true;
  await loadHistory();
  loading.value = false;
});
</script>

<template>
  <section class="briefing-page">
    <div class="page-actions">
      <div>
        <h3><UiIcon name="clock" :size="15" />交班简报 / 值班日报</h3>
        <p class="muted">按班次时间窗实算 · 快照落库 · 数字可回链消息列表 · 只统计不代替人工确认 · AI 摘要（失败退纯数据）</p>
      </div>
      <button type="button" class="ghost" :disabled="loading" @click="refresh"><UiIcon name="refresh" :size="14" />刷新历史</button>
    </div>

    <section class="card briefing-form">
      <div class="briefing-form-row">
        <label>时间窗
          <select v-model="preset" aria-label="简报时间窗">
            <option v-for="item in PRESETS" :key="item.key" :value="item.key">{{ item.label }}</option>
          </select>
        </label>
        <template v-if="preset === 'custom'">
          <label>开始 <input v-model="customStart" type="datetime-local" aria-label="自定义开始时间" /></label>
          <label>结束 <input v-model="customEnd" type="datetime-local" aria-label="自定义结束时间" /></label>
        </template>
        <label>班次标签（可选）<input v-model="windowLabel" maxlength="60" placeholder="如：早班 08:00–16:00" aria-label="班次标签" /></label>
        <button type="button" class="primary" :disabled="busy" @click="generate"><UiIcon name="clock" :size="14" />{{ busy ? "生成中…" : "生成交班简报" }}</button>
      </div>
      <p v-if="error" class="banner error">{{ error }}</p>
      <p v-if="notice" class="banner">{{ notice }}</p>
    </section>

    <template v-if="current">
      <section class="card briefing-card" aria-label="交班简报快照">
        <header class="briefing-head">
          <div>
            <p class="briefing-kicker">简报 #{{ current.briefing_id }} · {{ current.window.label }}</p>
            <h3 class="briefing-range">{{ current.window.start }} → {{ current.window.end }}</h3>
            <p class="muted small">生成于 {{ current.created_at }} · 生成人 {{ current.generated_by }}</p>
          </div>
          <div class="briefing-actions">
            <button type="button" class="ghost" :disabled="busy" @click="copyMarkdown">复制 Markdown</button>
            <button type="button" class="ghost" :disabled="busy" @click="exportFile('markdown')">导出 .md</button>
            <button type="button" class="ghost" :disabled="busy" @click="exportFile('csv')">导出 .csv</button>
          </div>
        </header>

        <div class="briefing-kpis">
          <button
            v-for="key in BUCKETS"
            :key="key"
            type="button"
            class="briefing-kpi"
            :disabled="!((current.links[key] || []).length)"
            :title="`点击回链「${BUCKET_LABELS[key]}」的消息`"
            @click="drill(key)"
          >
            <span class="kpi-label">{{ BUCKET_LABELS[key] }}</span>
            <strong>{{ current.counts[key] }}</strong>
            <small class="muted">回链 →</small>
          </button>
          <div class="briefing-kpi"><span class="kpi-label">闭环完成率</span><strong>{{ Math.round((current.counts.completion_rate || 0) * 100) }}%</strong></div>
          <div class="briefing-kpi"><span class="kpi-label">首响均值</span><strong>{{ durationText(current.counts.first_response_avg_seconds) }}</strong><small class="muted">{{ current.counts.first_response_count }} 条</small></div>
          <div class="briefing-kpi"><span class="kpi-label">办结均值</span><strong>{{ durationText(current.counts.closed_avg_seconds) }}</strong><small class="muted">{{ current.counts.closed_duration_count }} 条</small></div>
        </div>

        <section class="briefing-block">
          <h4>AI 摘要 <span class="tag">{{ current.summary.source === "ai" ? "AI 生成" : "纯数据版" }}</span></h4>
          <p v-if="current.summary.source === 'ai'" class="advice-text">{{ current.summary.text }}</p>
          <p v-else class="muted">
            AI 摘要不可用（{{ errorReason(current.summary.error_kind) || current.summary.error_kind || "未知原因" }}），
            已退回纯数据版：上方指标与下方回链即为完整简报。
          </p>
          <p class="muted small">摘要模型：{{ current.summary.model }} · {{ current.summary.latency_ms }} ms</p>
        </section>

        <section class="briefing-block">
          <h4>高频分类</h4>
          <p v-if="!current.top_categories.length" class="muted">本时间窗无消息分类数据。</p>
          <ul v-else class="briefing-cats">
            <li v-for="item in current.top_categories" :key="item.category">
              <span class="tag">{{ item.category }}</span>
              <strong>{{ item.count }}</strong>
            </li>
          </ul>
        </section>

        <section class="briefing-block">
          <h4>平台 / 状态分布</h4>
          <p class="muted small">
            平台：<template v-for="(count, name) in current.by_platform" :key="'p-' + name">{{ name }} {{ count }} · </template>
            <template v-if="!Object.keys(current.by_platform).length">无</template>
          </p>
          <p class="muted small">
            状态：<template v-for="(count, name) in current.by_status" :key="'s-' + name">{{ name }} {{ count }} · </template>
            <template v-if="!Object.keys(current.by_status).length">无</template>
          </p>
        </section>

        <section class="briefing-block">
          <h4>各口径回链消息</h4>
          <ul class="briefing-links">
            <li v-for="key in BUCKETS" :key="'l-' + key">
              <button type="button" class="link" :disabled="!((current.links[key] || []).length)" @click="drill(key)">
                {{ BUCKET_LABELS[key] }}（{{ current.counts[key] }}）
              </button>
              <span class="muted small">{{ (current.links[key] || []).map((id) => "#" + id).join("、") || "无" }}</span>
            </li>
          </ul>
        </section>

        <section class="briefing-block">
          <h4>交班确认</h4>
          <p v-if="current.handover.at" class="briefing-handover">
            已由 <strong>{{ current.handover.by }}</strong> 于 {{ current.handover.at }} 确认交班<span v-if="current.handover.note"> · 备注：{{ current.handover.note }}</span>
          </p>
          <div v-else class="briefing-form-row">
            <input v-model="handoverNote" maxlength="200" placeholder="交班备注（可选）" aria-label="交班备注" />
            <button type="button" class="primary" :disabled="busy" @click="confirmHandover">确认交班</button>
          </div>
          <p class="muted small">{{ current.disclaimer }}</p>
        </section>
      </section>

      <section class="card briefing-history">
        <h3>历史简报快照（{{ snapshots.length }}）</h3>
        <p v-if="snapshots.length === 0" class="muted">暂无历史简报。</p>
        <ul v-else class="briefing-hist-list">
          <li v-for="item in snapshots" :key="item.briefing_id" :class="{ on: item.briefing_id === current.briefing_id }">
            <button type="button" class="briefing-hist-btn" @click="select(item)">
              <strong>#{{ item.briefing_id }} · {{ item.window.label }}</strong>
              <small class="muted">
                {{ item.created_at }} · 新增 {{ item.counts.new }} / 办结 {{ item.counts.closed }} ·
                {{ item.summary.source === "ai" ? "AI 摘要" : "纯数据版" }}{{ item.handover.at ? " · 已交班" : "" }}
              </small>
            </button>
          </li>
        </ul>
      </section>
    </template>
    <p v-else-if="!loading" class="muted">还没有简报：选择时间窗后点「生成交班简报」。</p>
  </section>
</template>
