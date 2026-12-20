<script setup>
// 会话处理与回复：原消息、状态步骤条、回复草稿与模板、回执确认、失败重试。
// 诚实语义：回复受理后保持 replying，最终状态由服务端 WS 回流，不乐观假报成功。
import { computed, onMounted, ref, watch } from "vue";
import { STATUS_LABELS } from "../store/state.js";
import { formatTime, fullTime } from "../ui/time.js";
import { activeTemplates, renderTemplate } from "../reply/templates.js";
import { readDraft, saveDraft } from "../pwa/offline.js";
import UiIcon from "./UiIcon.vue";
import AdviceCard from "./AdviceCard.vue";

const props = defineProps({ message: Object, client: Object });
const emit = defineEmits(["refresh", "select"]);
const text = ref("");
const phase = ref("idle");
const error = ref("");
// PROD-15：入站附件清单（服务端 listAttachments）；下载入口走带 Cookie 的 GET 下载地址。
const attachments = ref([]);
let attachmentSeq = 0;

function formatBytes(value) {
  const size = Number(value) || 0;
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

async function loadAttachments() {
  const seq = ++attachmentSeq;
  if (!props.client || !props.message) {
    attachments.value = [];
    return;
  }
  try {
    const page = await props.client.listAttachments(props.message.message_id);
    if (seq === attachmentSeq) attachments.value = (page && page.items) || [];
  } catch {
    if (seq === attachmentSeq) attachments.value = [];
  }
}
watch(
  () => props.message && props.message.message_id,
  (messageId) => {
    loadAttachments();
    // PROD-19：切换消息时恢复该消息未发送的回复草稿（本机 localStorage；断网也能读）。
    text.value = readDraft(messageId);
    phase.value = "idle";
    error.value = "";
  },
  { immediate: true },
);

// PROD-19：草稿每次变化自动保存（同步 localStorage + 尽力镜像 Cache Storage）；
// 清空 / 提交成功后 text 变为空串，自动清除该消息的草稿与镜像。
watch(text, (value) => {
  if (!props.message) return;
  saveDraft(props.message.message_id, value);
});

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

// PROD-12：模板改由服务端 reply_templates 提供（不再前端硬编码）；只展示启用项。
const templates = ref([]);
const templatePick = ref("");
const visibleTemplates = computed(() => activeTemplates(templates.value));
onMounted(async () => {
  if (!props.client) return;
  try {
    const page = await props.client.listTemplates();
    templates.value = (page && page.items) || [];
  } catch {
    templates.value = [];
  }
});
function applyPickedTemplate() {
  const picked = templatePick.value;
  templatePick.value = "";
  const tpl = visibleTemplates.value.find((item) => String(item.id) === String(picked));
  if (tpl) text.value = renderTemplate(tpl.body, props.message || {});
}
// P1：状态机驱动唯一主按钮——可回复/回复中时主按钮是发送回复，其余状态降为 ghost。
const submitPrimary = computed(() => canReply.value || phase.value === "replying");
function clearDraft() { text.value = ""; error.value = ""; }

// PROD-20：只有用户点「采纳草稿」才把建议文本填进回复框；不自动发送/确认/改状态。
function applyAdviceDraft(value) {
  if (!value) return;
  text.value = value;
  error.value = "";
}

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
        <div v-if="attachments.length" class="conv-attachments" aria-label="附件">
          <p class="conv-label">附件（{{ attachments.length }}）</p>
          <ul class="att-list">
            <li v-for="att in attachments" :key="att.index" class="att-row">
              <span class="att-name">{{ att.file_name }}</span>
              <span class="muted small">{{ att.mime_type }} · {{ formatBytes(att.size_bytes) }}</span>
              <span v-if="!att.downloaded" class="tag" title="点击下载后按白名单、大小与 SHA-256 校验落地">待下载</span>
              <a
                class="tpl-chip att-link"
                :href="client.attachmentDownloadUrl(message.message_id, att.index)"
                :title="att.downloaded ? '下载附件' : '下载并校验附件'"
              >下载</a>
            </li>
          </ul>
        </div>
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
        <select
          v-if="visibleTemplates.length"
          v-model="templatePick"
          class="tpl-select"
          aria-label="套用回复模板"
          @change="applyPickedTemplate"
        >
          <option value="">套用模板…</option>
          <option v-for="tpl in visibleTemplates" :key="tpl.id" :value="String(tpl.id)">{{ tpl.title }}</option>
        </select>
        <span v-else class="muted small">暂无可用模板</span>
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

    <AdviceCard
      :client="client"
      :message-id="message.message_id"
      @use-draft="applyAdviceDraft"
      @todo-saved="emit('refresh')"
      @select="emit('select', $event)"
    />
  </template>
</template>
