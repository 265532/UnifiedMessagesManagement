<script setup>
import { computed, ref } from "vue";
import { STATUS_LABELS } from "../store/state.js";
import { ARCHIVE_STATUSES, filterMessages, isArchived } from "../archive/filter.js";
import AiProviderPanel from "./AiProviderPanel.vue";

const props = defineProps({
  messages: { type: Array, default: () => [] },
  loading: Boolean,
  client: Object,
});
const emit = defineEmits(["select"]);
const keyword = ref("");
const statusFilter = ref("all");
const platformFilter = ref("all");
// PROD-05：主工作台默认只显示活跃消息，归档视图需显式切换。
const view = ref("active");
const from = ref("");
const to = ref("");

const filtered = computed(() => filterMessages(props.messages, {
  keyword: keyword.value,
  status: statusFilter.value,
  platform: platformFilter.value,
  view: view.value,
  from: from.value,
  to: to.value,
}));
const activeMessages = computed(() => (props.messages || []).filter((item) => item && !isArchived(item)));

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

// PROD-06：摘要目标消息，供 AI 面板按 message_id 生成并回溯原文。
const summaryTarget = ref(null);
</script>

<template>
  <section class="card">
    <h2>统一消息流</h2>
    <div class="metrics">
      <div class="metric"><span class="muted">未处理</span><strong>{{ metrics.unprocessed }}</strong></div>
      <div class="metric"><span class="muted">活跃消息</span><strong>{{ metrics.today }}</strong></div>
      <div class="metric"><span class="muted">待回执</span><strong>{{ metrics.pendingReceipt }}</strong></div>
      <div class="metric"><span class="muted">异常</span><strong>{{ metrics.failures }}</strong></div>
      <div class="metric"><span class="muted">归档</span><strong>{{ metrics.archived }}</strong></div>
    </div>
    <div class="row">
      <input v-model="keyword" placeholder="搜索消息内容" aria-label="搜索消息内容" />
      <select v-model="statusFilter" aria-label="状态筛选">
        <option value="all">全部状态</option>
        <option v-for="(label, key) in STATUS_LABELS" :key="key" :value="key">{{ label }}</option>
      </select>
      <select v-model="platformFilter" aria-label="平台筛选">
        <option value="all">全部平台</option>
        <option value="feishu">飞书</option>
        <option value="dingtalk">钉钉</option>
      </select>
      <button type="button" class="archive-toggle" @click="toggleView">
        {{ view === "archive" ? "返回工作台" : "查看归档" }}
      </button>
    </div>
    <div v-if="view === 'archive'" class="row archive-range">
      <label>起始日期 <input v-model="from" type="date" aria-label="归档起始日期" /></label>
      <label>结束日期 <input v-model="to" type="date" aria-label="归档结束日期" /></label>
      <span class="muted">归档状态：confirmed / dead（{{ ARCHIVE_STATUSES.length }} 类），时间为 occurred_at 闭区间</span>
    </div>
    <p v-if="loading" class="muted">正在加载…</p>
    <p v-else-if="filtered.length === 0" class="muted">
      {{ view === "archive" ? "该时间范围内没有归档消息（空态）" : "当前没有活跃消息（空态）" }}
    </p>
    <ul v-else class="list">
      <li v-for="item in filtered" :key="item.message_id" @click="emit('select', item.message_id)">
        <span class="tag">{{ item.platform }}</span>
        <span class="tag" :class="item.status">{{ STATUS_LABELS[item.status] || item.status }}</span>
        <span>{{ item.sender_name || item.sender_platform_user_id }}</span>
        <span class="muted">{{ item.content_text }}</span>
        <span v-if="view === 'archive'" class="muted">{{ item.occurred_at }}</span>
        <button type="button" class="link" @click.stop="summaryTarget = item.message_id">摘要</button>
      </li>
    </ul>
  </section>
  <AiProviderPanel
    :client="client"
    :message-id="summaryTarget"
    @select="emit('select', $event)"
  />
</template>
