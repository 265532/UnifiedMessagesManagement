<script setup>
// 会话处理与回复：原消息、状态步骤条、回复草稿与模板、回执确认、失败重试。
// 诚实语义：回复受理后保持 replying，最终状态由服务端 WS 回流，不乐观假报成功。
import { computed, ref } from "vue";
import { STATUS_LABELS } from "../store/state.js";
import { formatTime, fullTime } from "../ui/time.js";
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
// P1：模板只显示短标签，点击填充完整句子（TEMPLATES 数据不动）。
const TEMPLATE_LABELS = ["已收到", "处理中", "已完成"];
// P1：状态机驱动唯一主按钮——可回复/回复中时主按钮是发送回复，其余状态降为 ghost。
const submitPrimary = computed(() => canReply.value || phase.value === "replying");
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
    <p class="muted">点选左侧消息后，在此回复、确认回执并查看状态回流。</p>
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
        <span class="tag" :class="message.status" :title="message.status === 'replied' ? '已回复不等于平台已确认，以回执为准' : undefined">{{ STATUS_LABELS[currentStatus] || currentStatus }}</span>
      </header>

      <div class="conv-original">
        <p class="conv-label">原消息 <span class="muted" :title="fullTime(message.occurred_at)">{{ formatTime(message.occurred_at) }}</span></p>
        <p class="conv-text">{{ message.content_text }}</p>
      </div>

      <ol class="stepper" aria-label="状态步骤">
        <li v-for="stage in STAGES" :key="stage.key" :class="{ done: stageRank >= stage.rank, current: currentStatus === stage.key }">
          <span class="step-dot"><UiIcon v-if="stageRank >= stage.rank" name="check" :size="11" /></span>
          <span class="step-label">{{ stage.label }}</span>
        </li>
      </ol>

      <div class="conv-actions">
        <button v-if="canProcess" type="button" class="ghost" :disabled="phase === 'replying'" @click="markProcessed">
          <UiIcon name="check" :size="14" />标记已处理
        </button>
      </div>
    </section>

    <section class="card composer-card">
      <div class="composer-head">
        <h3><UiIcon name="send" :size="15" />回复草稿</h3>
        <span class="muted">{{ text.length }} 字</span>
      </div>
      <div class="tpl-row" aria-label="回复模板">
        <button v-for="(tpl, index) in TEMPLATES" :key="index" type="button" class="tpl-chip" :title="tpl" @click="useTemplate(tpl)">{{ TEMPLATE_LABELS[index] }}</button>
      </div>
      <textarea v-model="text" placeholder="输入回复内容…" aria-label="回复内容"></textarea>
      <div class="composer-foot">
        <button type="button" :class="submitPrimary ? 'primary' : 'ghost'" :disabled="phase === 'replying' || !text.trim() || !canReply" @click="submit">
          <UiIcon :name="phase === 'replying' ? 'clock' : 'send'" :size="14" />{{ phase === 'replying' ? '等待平台确认…' : '发送回复' }}
        </button>
        <button type="button" class="ghost" @click="clearDraft">清空草稿</button>
        <span class="grow"></span>
      </div>
      <p v-if="phase === 'replying'" class="banner warn">回复已提交，等待平台送达确认。</p>
      <p v-if="isFailure" class="banner error">
        发送失败：{{ error || "平台发送未成功，可在异常与恢复中重试" }}
        <button type="button" class="primary" @click="retry">重试</button>
      </p>
      <p v-if="currentStatus === 'dead'" class="banner error">自动重试已耗尽，已转人工处理。</p>
      <div v-if="currentStatus === 'replied'" class="receipt-action">
        <button type="button" class="primary" title="确认平台已送达后，消息进入「已确认」" @click="confirmReceipt"><UiIcon name="check" :size="14" />确认已送达</button>
      </div>
      <p v-if="error && !isFailure" class="banner error">{{ error }}</p>
    </section>
  </template>
</template>
