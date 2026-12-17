<script setup>
// 状态回流时间线 + 11 态状态机示意图（showGraph 仅用于“状态回流”整页视图）。
import { computed } from "vue";
import { STATUS_LABELS } from "../store/state.js";
import UiIcon from "./UiIcon.vue";

const props = defineProps({ message: Object, showGraph: Boolean });
const history = computed(() => (props.message && props.message.status_history) || []);
const MAIN_FLOW = ["received", "stored", "displayed", "processed", "replying", "replied", "confirmed"];
const EXCEPTIONS = ["parse_failed", "send_failed", "dead", "ignored"];
const visited = computed(() => {
  const set = new Set();
  if (props.message && props.message.status) set.add(props.message.status);
  history.value.forEach((row) => { if (row.from_status) set.add(row.from_status); if (row.to_status) set.add(row.to_status); });
  return set;
});
</script>

<template>
  <section class="card timeline-card">
    <div class="card-head">
      <h3><UiIcon name="status" :size="15" />状态回流时间线</h3>
      <span class="cnt">{{ history.length }}</span>
    </div>

    <template v-if="showGraph">
      <p class="muted">11 态状态机 · 合法转移与当前消息路径</p>
      <div class="sm-graph" role="img" aria-label="11 态状态机示意图">
        <div class="sm-flow">
          <template v-for="(node, index) in MAIN_FLOW" :key="node">
            <span class="sm-node" :class="{ visited: visited.has(node), current: message && message.status === node }">
              <strong>{{ STATUS_LABELS[node] || node }}</strong><small>{{ node }}</small>
            </span>
            <span v-if="index < MAIN_FLOW.length - 1" class="sm-edge">→</span>
          </template>
        </div>
        <div class="sm-branch">
          <span class="muted">异常分支：</span>
          <span v-for="node in EXCEPTIONS" :key="node" class="sm-node sm-ex" :class="{ visited: visited.has(node) }">
            <strong>{{ STATUS_LABELS[node] || node }}</strong><small>{{ node }}</small>
          </span>
        </div>
      </div>
      <h3 class="sm-sub">完整流转记录</h3>
    </template>

    <p v-if="!message" class="muted">请先选择一条消息（空态）</p>
    <template v-else>
      <p class="muted">消息 #{{ message.message_id }} · 当前 {{ STATUS_LABELS[message.status] || message.status }}</p>
      <p v-if="history.length === 0" class="muted">尚无状态流转记录（空态）</p>
      <ol v-else class="timeline-list">
        <li v-for="(row, index) in history" :key="index">
          <span class="tl-dot" :class="row.to_status"></span>
          <div class="tl-body">
            <p>
              <span class="tag" :class="row.to_status">{{ STATUS_LABELS[row.to_status] || row.to_status }}</span>
              <span class="muted">{{ STATUS_LABELS[row.from_status] || row.from_status || "—" }} → {{ STATUS_LABELS[row.to_status] || row.to_status }}</span>
            </p>
            <p class="muted tl-reason">{{ row.reason || "" }}</p>
            <p class="mono muted">{{ row.occurred_at }}</p>
          </div>
        </li>
      </ol>
      <p v-if="!showGraph" class="muted">失败节点以 send_failed / dead 标记，回执确认以 confirmed 为准。</p>
    </template>
  </section>
</template>
