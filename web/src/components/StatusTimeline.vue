<script setup>
import { computed } from "vue";
import { STATUS_LABELS } from "../store/state.js";

const props = defineProps({ message: Object });
const history = computed(() => (props.message && props.message.status_history) || []);
</script>

<template>
  <section class="card">
    <h2>状态回流追踪</h2>
    <p v-if="!message" class="muted">请先选择一条消息（空态）</p>
    <template v-else>
      <p class="muted">消息 {{ message.message_id }} · 当前 {{ STATUS_LABELS[message.status] || message.status }}</p>
      <p v-if="history.length === 0" class="muted">尚无状态流转记录（空态）</p>
      <ul v-else class="list">
        <li v-for="(row, index) in history" :key="index">
          <span class="muted">{{ row.occurred_at }}</span>
          <span>{{ STATUS_LABELS[row.from_status] || row.from_status || "—" }}</span>
          <span>→</span>
          <span class="tag" :class="row.to_status">{{ STATUS_LABELS[row.to_status] || row.to_status }}</span>
          <span class="muted">{{ row.reason || "" }}</span>
        </li>
      </ul>
      <p class="muted">失败节点以 send_failed / dead 标记，回执确认以 confirmed 为准。</p>
    </template>
  </section>
</template>
