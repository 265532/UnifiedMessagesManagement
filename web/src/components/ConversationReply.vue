<script setup>
// 会话处理与回复：原消息、状态步骤条、回复草稿与模板、回执确认、失败重试。
// 诚实语义：回复受理后保持 replying，最终状态由服务端 WS 回流，不乐观假报成功。
import { computed, ref } from "vue";
import { STATUS_LABELS } from "../store/state.js";
import UiIcon from "./UiIcon.vue";

const props = defineProps({ message: Object, client: Object });
const emit = defineEmits(["refresh"]);
const text = ref("");
const phase = ref("idle");
const error = ref("");

const currentStatus = computed(() => (props.message && props.message.status) || "");
const canProcess = computed(() => ["stored", "displayed"].includes(currentStatus.value));
const canReply = computed(() => ["stored", "displayed", "processed"].includes(currentStatus.value));
const isFailure = computed(() => phase.value === "send_failed" || currentStatus.value === "send_failed");
const canConfirm = computed(() => currentStatus.value === "replied");
const senderInitial = computed(() => ((props.message && props.message.sender_name) || "?").slice(0, 1));
const conversationTitle = computed(() => (props.message && props.message.conversation && props.message.conversation.title) || "会话");
const platformName = computed(() => (props.message && props.message.platform === "feishu" ? "飞书" : "钉钉"));

const STAGES = [
  { key: "displayed", label: "已展示", rank: 2 },
  { key: "processed", label: "已处理", rank: 3 },
  { key: "replying", label: "回复中", rank: 4 },
  { key: "replied", label: "已发送", rank: 5 },
  { key: "confirmed", label: "已确认", rank: 6 },
];
const RANK = { received: 0, stored: 1, displayed: 2, processed: 3, replying: 4, replied: 5, confirmed: 6 };
const stageRank = computed(() => RANK[currentStatus.value] ?? 0);

const TEMPLATES = [
  "已收到，正在核实处理中，稍后回复您。",
  "已定位问题，正在处理，预计 10 分钟内反馈。",
  "已处理完成，请确认，谢谢。",
];
function useTemplate(value) { text.value = value; }
function clearDraft() { text.value = ""; error.value = ""; }

async function markProcessed() {
  if (!props.message) return;
  await props.client.process(props.message.message_id, props.message.version);
  emit("refresh");
}

let requestId = "";
function newRequestId() {
  requestId = "web-" + (props.message ? props.message.message_id : 0) + "-" + Date.now();
  return requestId;
}

async function submit() {
  if (!props.message || !text.value.trim()) return;
  phase.value = "replying";
  error.value = "";
  try {
    await props.client.reply(props.message.message_id, {
      text: text.value,
      clientRequestId: newRequestId(),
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
      platform_message_id: "manual-confirm-" + props.message.message_id,
    });
    emit("refresh");
  } catch (failure) {
    error.value = String(failure);
  }
}
</script>

<template>
  <div v-if="!message" class="card empty-state">
    <UiIcon name="inbox" :size="28" />
    <h2>选择一个会话开始处理</h2>
    <p class="muted">在左侧消息流点选任意消息后，回复、回执确认与状态回流都会在此栏展开；消息流与上下文栏保持常驻。</p>
  </div>
  <template v-else>
    <section class="card conv-card">
      <header class="conv-head">
        <span class="avatar avatar-lg">{{ senderInitial }}</span>
        <div class="conv-id">
          <h2>{{ message.sender_name || "未知发送人" }}</h2>
          <p class="muted">{{ conversationTitle }} · {{ platformName }} · #{{ message.message_id }}</p>
        </div>
        <span class="grow"></span>
        <span class="tag" :class="message.status">{{ STATUS_LABELS[currentStatus] || currentStatus }}</span>
      </header>

      <div class="conv-original">
        <p class="conv-label">原消息 <span class="mono muted">v{{ message.version }} · {{ message.occurred_at }}</span></p>
        <p class="conv-text">{{ message.content_text }}</p>
      </div>

      <ol class="stepper" aria-label="状态步骤">
        <li v-for="stage in STAGES" :key="stage.key" :class="{ done: stageRank >= stage.rank, current: currentStatus === stage.key }">
          <span class="step-dot"><UiIcon v-if="stageRank >= stage.rank" name="check" :size="11" /></span>
          <span class="step-label">{{ stage.label }}</span>
        </li>
      </ol>

      <div class="conv-actions">
        <button v-if="canProcess" type="button" class="primary" :disabled="phase === 'replying'" @click="markProcessed">
          <UiIcon name="check" :size="14" />标记已处理
        </button>
        <span v-if="!canProcess && canReply" class="muted">消息已处理，可直接回复。</span>
        <span v-if="canConfirm" class="muted">平台已送达后确认回执，状态由服务端推进为 confirmed。</span>
      </div>
    </section>

    <section class="card composer-card">
      <div class="composer-head">
        <h3><UiIcon name="send" :size="15" />回复草稿</h3>
        <span class="muted">{{ text.length }} 字</span>
      </div>
      <div class="tpl-row" aria-label="回复模板">
        <button v-for="(tpl, index) in TEMPLATES" :key="index" type="button" class="tpl-chip" @click="useTemplate(tpl)">{{ tpl }}</button>
      </div>
      <textarea v-model="text" placeholder="输入回复内容，发送后进入「回复中」，最终状态由服务端推送回流…" aria-label="回复内容"></textarea>
      <div class="composer-foot">
        <button type="button" class="primary" :disabled="phase === 'replying' || !text.trim() || !canReply" @click="submit">
          <UiIcon name="send" :size="14" />发送回复
        </button>
        <button type="button" class="ghost" @click="clearDraft">清空草稿</button>
        <span class="grow"></span>
        <span v-if="requestId" class="mono muted">幂等键 {{ requestId }}</span>
        <span v-else class="muted">发送时生成幂等键，避免重复提交</span>
      </div>
      <p v-if="phase === 'replying'" class="banner warn">回复已受理（replying），等待平台发送结果，不代表已送达。</p>
      <p v-if="isFailure" class="banner error">
        发送失败（send_failed）：{{ error || "平台发送未成功，可在异常与恢复中重试" }}
        <button type="button" @click="retry">重试 retry</button>
      </p>
      <p v-if="currentStatus === 'dead'" class="banner error">重试耗尽，已转人工处理（dead）。</p>
      <div v-if="currentStatus === 'replied'" class="receipt-action">
        <button type="button" class="primary" @click="confirmReceipt"><UiIcon name="check" :size="14" />确认回执 confirm</button>
        <span class="muted">平台已送达时点击确认，状态由服务端推进为 confirmed（重复确认幂等）。</span>
      </div>
      <p v-if="error && !isFailure" class="banner error">{{ error }}</p>
    </section>
  </template>
</template>
