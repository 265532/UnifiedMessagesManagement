<script setup>
// PROD-20 AI 值班参谋「处置建议卡」（ADR-0008）：
// 规则侧给出分类/紧急度/建议动作/回复草稿/待办条目（每条带 message_id 回链与 rule 来源）；
// 研判走 PROD-06 模型通道（四类降级退规则式）。采纳只记录 + 填入回复框/待办备注，
// 绝不自动发送、不自动确认、不改消息状态——发送仍由用户点「发送回复」走既有 /reply。
import { onMounted, ref, watch } from "vue";
import { errorReason } from "../ai/provider.js";
import UiIcon from "./UiIcon.vue";

const props = defineProps({
  client: Object,
  messageId: { type: Number, default: null },
});
const emit = defineEmits(["use-draft", "todo-saved", "select"]);

const SOURCE_LABELS = { ai: "AI", rule: "规则" };
const card = ref(null);
const metrics = ref(null);
const busy = ref(false);
const error = ref("");
const notice = ref("");

function reset() {
  card.value = null;
  error.value = "";
  notice.value = "";
}

async function loadMetrics() {
  try {
    metrics.value = await props.client.adviceMetrics();
  } catch {
    metrics.value = null;
  }
}

async function generate() {
  if (props.messageId === null || props.messageId === undefined) return;
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    card.value = await props.client.adviseMessage(props.messageId);
    await loadMetrics();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

async function adoptDraft() {
  if (!card.value) return;
  busy.value = true;
  error.value = "";
  try {
    card.value = await props.client.adoptAdvice(card.value.advice_id, "draft");
    emit("use-draft", card.value.reply_draft.text);
    notice.value = "已把草稿填入回复框；请确认内容后自行点「发送回复」，AI 不会自动发送。";
    await loadMetrics();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

async function adoptTodo() {
  if (!card.value) return;
  busy.value = true;
  error.value = "";
  try {
    card.value = await props.client.adoptAdvice(card.value.advice_id, "todo");
    const item = (card.value.todo_items || [])[0];
    if (item) {
      await props.client.updateTodo(props.messageId, { note: item.title });
      notice.value = "已写入该待办的内部备注（只在本机系统内可见，不会发往平台）；消息状态未改变。";
      emit("todo-saved");
    }
    await loadMetrics();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

watch(() => props.messageId, reset);
onMounted(loadMetrics);
</script>

<template>
  <section class="card advice-card" aria-label="AI 值班参谋 · 处置建议">
    <header class="advice-head">
      <h3><UiIcon name="sparkles" :size="15" /> 处置建议</h3>
      <span class="muted small">每条建议带 #message_id 回链并标注 rule / AI 来源</span>
      <span class="grow"></span>
      <button type="button" class="primary" :disabled="busy || messageId === null" @click="generate">
        {{ busy ? "生成中…" : card ? "重新生成" : "生成处置建议" }}
      </button>
    </header>
    <p v-if="messageId === null" class="muted">先选中一条消息，再生成处置建议。</p>
    <p v-if="error" class="banner error">{{ error }}</p>
    <p v-if="notice" class="banner advice-notice">{{ notice }}</p>

    <template v-if="card">
      <p class="advice-tags">
        <span class="tag">分类：{{ card.category }}</span>
        <span class="tag" :class="`urgency-${card.urgency}`">紧急度：{{ card.urgency_label }}</span>
        <span class="tag" :class="{ 'tag-degraded': card.degraded }">{{ card.degraded ? "已降级为规则式" : "AI 研判" }}</span>
        <span v-if="card.degraded" class="muted small">{{ errorReason(card.error_kind) }}</span>
        <span class="muted small">{{ card.model }} · {{ card.latency_ms }} ms</span>
      </p>

      <div class="advice-block">
        <p class="advice-label">
          研判
          <span class="advice-src" :class="card.analysis.source">{{ SOURCE_LABELS[card.analysis.source] || card.analysis.source }}</span>
        </p>
        <p class="advice-text">{{ card.analysis.text }}</p>
        <button type="button" class="link" @click="emit('select', card.analysis.message_id)">查看原文 #{{ card.analysis.message_id }}</button>
      </div>

      <div class="advice-block">
        <p class="advice-label">建议动作 <span class="advice-src">规则</span></p>
        <ol class="advice-actions">
          <li v-for="(item, index) in card.suggested_actions" :key="index">
            <span class="advice-text">{{ item.text }}</span>
            <span class="advice-src" :class="item.source">{{ SOURCE_LABELS[item.source] || item.source }}</span>
            <button type="button" class="link" @click="emit('select', item.message_id)">#{{ item.message_id }}</button>
          </li>
        </ol>
      </div>

      <div class="advice-block">
        <p class="advice-label">
          回复草稿
          <span class="advice-src" :class="card.reply_draft.source">{{ SOURCE_LABELS[card.reply_draft.source] || card.reply_draft.source }}</span>
        </p>
        <p class="advice-text advice-draft">{{ card.reply_draft.text }}</p>
        <div class="advice-row">
          <button type="button" class="primary" :disabled="busy || card.adopted_draft" @click="adoptDraft">
            {{ card.adopted_draft ? "已采纳草稿" : "采纳草稿到回复框" }}
          </button>
          <button type="button" class="link" @click="emit('select', card.reply_draft.message_id)">原文 #{{ card.reply_draft.message_id }}</button>
          <span class="muted small">采纳只是填入回复框；仍需你手动点「发送回复」，AI 不会自动发送或确认。</span>
        </div>
      </div>

      <div class="advice-block">
        <p class="advice-label">待办建议 <span class="advice-src">规则</span></p>
        <ul class="advice-todos">
          <li v-for="(item, index) in card.todo_items" :key="index">
            <span class="advice-text">{{ item.title }}</span>
            <span class="advice-src" :class="item.source">{{ SOURCE_LABELS[item.source] || item.source }}</span>
            <button type="button" class="link" @click="emit('select', item.message_id)">#{{ item.message_id }}</button>
          </li>
        </ul>
        <div class="advice-row">
          <button type="button" class="ghost" :disabled="busy || card.adopted_todo" @click="adoptTodo">
            {{ card.adopted_todo ? "已转为待办备注" : "转为待办备注" }}
          </button>
          <span class="muted small">只写内部待办备注（不发往平台），不改变消息状态。</span>
        </div>
      </div>

      <p v-if="metrics" class="advice-metrics muted small">
        建议采纳率 {{ Math.round((metrics.adoption_rate || 0) * 100) }}%
        （已采纳 {{ metrics.adopted }} / 生成 {{ metrics.generated }}）· AI 生成 {{ metrics.ai_generated }}
        · 规则降级 {{ metrics.rule_generated }}
      </p>
    </template>
    <p v-else-if="messageId !== null" class="advice-empty muted">
      生成分类、紧急度、建议动作、回复草稿与待办条目；研判默认走 AI，四类降级时退回规则式。
    </p>
  </section>
</template>
