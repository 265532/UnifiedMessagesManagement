<script setup>
import { computed, ref } from "vue";
import { STATUS_LABELS } from "../store/state.js";

const props = defineProps({ messages: { type: Array, default: () => [] }, loading: Boolean });
const emit = defineEmits(["select"]);
const keyword = ref("");
const statusFilter = ref("all");
const platformFilter = ref("all");

const filtered = computed(() => props.messages.filter((item) => {
  if (statusFilter.value !== "all" && item.status !== statusFilter.value) return false;
  if (platformFilter.value !== "all" && item.platform !== platformFilter.value) return false;
  if (keyword.value && !(item.content_text || "").includes(keyword.value)) return false;
  return true;
}));

const metrics = computed(() => ({
  unprocessed: props.messages.filter((item) => item.status === "stored" || item.status === "displayed").length,
  today: props.messages.length,
  pendingReceipt: props.messages.filter((item) => item.status === "replied").length,
  failures: props.messages.filter((item) => ["send_failed", "dead", "parse_failed"].includes(item.status)).length,
}));
</script>

<template>
  <section class="card">
    <h2>统一消息流</h2>
    <div class="metrics">
      <div class="metric"><span class="muted">未处理</span><strong>{{ metrics.unprocessed }}</strong></div>
      <div class="metric"><span class="muted">消息总数</span><strong>{{ metrics.today }}</strong></div>
      <div class="metric"><span class="muted">待回执</span><strong>{{ metrics.pendingReceipt }}</strong></div>
      <div class="metric"><span class="muted">异常</span><strong>{{ metrics.failures }}</strong></div>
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
    </div>
    <p v-if="loading" class="muted">正在加载…</p>
    <p v-else-if="filtered.length === 0" class="muted">当前没有消息（空态）</p>
    <ul v-else class="list">
      <li v-for="item in filtered" :key="item.message_id" @click="emit('select', item.message_id)">
        <span class="tag">{{ item.platform }}</span>
        <span class="tag" :class="item.status">{{ STATUS_LABELS[item.status] || item.status }}</span>
        <span>{{ item.sender_name || item.sender_platform_user_id }}</span>
        <span class="muted">{{ item.content_text }}</span>
      </li>
    </ul>
  </section>
</template>
