<script setup>
// 异常与失败恢复：KPI、连接与补拉、失败清单（不把失败标成已发送）。
import { computed } from "vue";
import { CONNECTION_LABELS, STATUS_LABELS } from "../store/state.js";
import { formatTime } from "../ui/time.js";
import UiIcon from "./UiIcon.vue";

const props = defineProps({
  failures: { type: Array, default: () => [] },
  connection: { type: String, default: "offline" },
  client: Object,
});
const emit = defineEmits(["refresh"]);
const connectionLabel = computed(() => CONNECTION_LABELS[props.connection] || props.connection);
const counts = computed(() => ({
  sendFailed: props.failures.filter((item) => item.status === "send_failed").length,
  parseFailed: props.failures.filter((item) => item.status === "parse_failed").length,
  dead: props.failures.filter((item) => item.status === "dead").length,
}));

async function retry(messageId) {
  await props.client.retry(messageId);
  emit("refresh");
}

async function backfill() {
  await props.client.listMessages();
  emit("refresh");
}
</script>

<template>
  <section class="failure-page">
    <div class="page-actions">
      <div>
        <h3><UiIcon name="alert" :size="15" />异常与失败恢复</h3>
        <p class="muted">失败不标记为已发送 · 断线按游标补拉 · 重试耗尽转人工</p>
      </div>
      <button type="button" class="primary" @click="backfill"><UiIcon name="refresh" :size="14" />手动补拉</button>
    </div>

    <div class="kpi-row">
      <div class="card kpi"><span class="kpi-label">发送失败</span><strong>{{ counts.sendFailed }}</strong><small>可重试</small></div>
      <div class="card kpi"><span class="kpi-label">解析失败</span><strong>{{ counts.parseFailed }}</strong><small>需重新解析</small></div>
      <div class="card kpi"><span class="kpi-label">已转人工</span><strong>{{ counts.dead }}</strong><small>重试耗尽</small></div>
    </div>

    <section class="card">
      <h3>连接与补拉</h3>
      <p class="banner" :class="connection === 'online' ? '' : 'warn'">连接状态：{{ connectionLabel }}</p>
      <p class="muted">断线后按最后游标补拉缺失消息，恢复后消息不遗漏；失败项不标记为已发送。</p>
    </section>

    <section class="card">
      <div class="card-head"><h3>失败清单</h3><span class="cnt">{{ failures.length }}</span></div>
      <p v-if="failures.length === 0" class="empty-state muted"><UiIcon name="shield" :size="24" />当前没有失败消息</p>
      <ul v-else class="fail-list">
        <li v-for="item in failures" :key="item.message_id">
          <span class="tag" :class="item.status">{{ STATUS_LABELS[item.status] || item.status }}</span>
          <div class="fail-body">
            <p>{{ item.error_message || item.content_text }}</p>
            <p class="muted" :title="'幂等键 ' + (item.client_request_id || '—')">消息 #{{ item.message_id }} · {{ formatTime(item.occurred_at) }}</p>
          </div>
          <button v-if="item.status !== 'dead'" type="button" @click="retry(item.message_id)">重试</button>
          <span v-else class="muted">已转人工</span>
        </li>
      </ul>
    </section>
  </section>
</template>
