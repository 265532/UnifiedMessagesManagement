<script setup>
import { computed, ref } from "vue";
import { STATUS_LABELS } from "../store/state.js";

const props = defineProps({ message: Object, client: Object });
const emit = defineEmits(["refresh"]);
const text = ref("");
const phase = ref("idle");
const error = ref("");

const currentStatus = computed(() => (props.message && props.message.status) || "");

async function markProcessed() {
  if (!props.message) return;
  await props.client.process(props.message.message_id, props.message.version);
  emit("refresh");
}

async function submit() {
  if (!props.message || !text.value.trim()) return;
  phase.value = "replying";
  error.value = "";
  try {
    await props.client.reply(props.message.message_id, {
      text: text.value,
      clientRequestId: `web-${props.message.message_id}-${Date.now()}`,
      messageType: "text",
    });
    // 回复受理后保持「回复中」，最终状态由服务端 WebSocket 事件回流，不乐观假报成功。
    text.value = "";
    emit("refresh");
  } catch (failure) {
    phase.value = "send_failed";
    error.value = String(failure);
  }
}

async function retry() {
  error.value = "";
  phase.value = "replying";
  await props.client.retry(props.message.message_id);
  emit("refresh");
}

// CL-01：确认回执（replied → confirmed）。最终状态由服务端推进并经 WebSocket 回流，
// 这里不乐观修改本地状态；receipt.client_request_id 省略时由服务端取最近一次 outbox。
async function confirmReceipt() {
  if (!props.message) return;
  error.value = "";
  try {
    await props.client.confirm(props.message.message_id, {
      ok: true,
      platform_message_id: `manual-confirm-${props.message.message_id}`,
    });
    emit("refresh");
  } catch (failure) {
    error.value = String(failure);
  }
}
</script>

<template>
  <section class="card">
    <h2>会话处理与回复</h2>
    <p v-if="!message" class="muted">请先在消息工作台选择一条消息（空态）</p>
    <template v-else>
      <p class="muted">来源 {{ message.platform }} · 当前状态 {{ STATUS_LABELS[currentStatus] || currentStatus }}</p>
      <p>{{ message.content_text }}</p>
      <button class="primary" @click="markProcessed">标记已处理</button>
      <div class="row">
        <textarea v-model="text" placeholder="输入回复内容" aria-label="回复内容"></textarea>
      </div>
      <button class="primary" :disabled="phase === 'replying' || !text.trim()" @click="submit">发送回复</button>
      <p v-if="phase === 'replying'" class="banner warn">回复已受理（replying），等待平台发送结果，不代表已送达。</p>
      <template v-if="currentStatus === 'replied'">
        <button @click="confirmReceipt">确认回执 confirm</button>
        <p class="muted">平台已送达时点击确认，状态由服务端推进为 confirmed（重复确认幂等）。</p>
      </template>
      <p v-if="phase === 'send_failed'" class="banner error">
        发送失败（send_failed）：{{ error }}
        <button @click="retry">重试 retry</button>
      </p>
      <p v-if="currentStatus === 'dead'" class="banner error">重试耗尽，已转人工处理（dead）。</p>
    </template>
  </section>
</template>
