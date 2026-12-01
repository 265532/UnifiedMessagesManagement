<script setup>
import { computed } from "vue";
import { CONNECTION_LABELS, STATUS_LABELS } from "../store/state.js";

const props = defineProps({
  failures: { type: Array, default: () => [] },
  connection: { type: String, default: "offline" },
  client: Object,
});
const emit = defineEmits(["refresh"]);
const connectionLabel = computed(() => CONNECTION_LABELS[props.connection] || props.connection);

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
  <section class="card">
    <h2>异常与失败恢复</h2>
    <div class="banner" :class="connection === 'online' ? '' : 'warn'">
      连接状态：{{ connectionLabel }}
    </div>
    <p class="muted">断线后按最后游标补拉缺失消息，恢复后消息不遗漏；失败项不标记为已发送。</p>
    <button @click="backfill">手动补拉</button>
    <h3>发送失败与恢复</h3>
    <p v-if="failures.length === 0" class="muted">当前没有失败消息（空态）</p>
    <ul v-else class="list">
      <li v-for="item in failures" :key="item.message_id">
        <span class="tag" :class="item.status">{{ STATUS_LABELS[item.status] || item.status }}</span>
        <span class="muted">消息 {{ item.message_id }} · 幂等键 {{ item.client_request_id || "—" }}</span>
        <span>{{ item.error_message || item.content_text }}</span>
        <button v-if="item.status !== 'dead'" @click="retry(item.message_id)">重试</button>
        <span v-else class="muted">已转人工</span>
      </li>
    </ul>
  </section>
</template>
