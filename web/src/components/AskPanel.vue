<script setup>
// PROD-24 问消息：自然语言检索问答（ADR-0012）——自然语言 → 结构化筛选 → 只读摘要回答。
// 每条结论附 message_id 可跳回原文；模型不可用时退化为关键词搜索；只读、沿用会话权限（不改消息/不写审计）。
import { computed, ref } from "vue";
import { errorReason } from "../ai/provider.js";
import { STATUS_LABELS } from "../store/state.js";
import UiIcon from "./UiIcon.vue";

const props = defineProps({ client: Object });
const emit = defineEmits(["select"]);

const EXAMPLES = [
  "昨天飞书关于发票的消息有哪些？",
  "今天待处理的钉钉消息",
  "最近 3 天关于打印机的消息",
  "已确认的消息有哪些？",
];

const question = ref("");
const result = ref(null);
const busy = ref(false);
const error = ref("");

const modeLabel = computed(() => {
  const mode = result.value && result.value.search_mode;
  if (mode === "structured") return "结构化筛选";
  if (mode === "keyword_fallback") return "关键词搜索（模型降级）";
  return "关键词搜索";
});

function platformText(value) {
  if (value === "feishu") return "飞书";
  if (value === "dingtalk") return "钉钉";
  return value || "任意";
}

function filterText(filters) {
  if (!filters) return "—";
  const parts = [];
  if (filters.platform) parts.push(`平台=${platformText(filters.platform)}`);
  if (filters.status) parts.push(`状态=${STATUS_LABELS[filters.status] || filters.status}`);
  if (filters.date_from || filters.date_to) parts.push(`日期 ${filters.date_from || "…"}~${filters.date_to || "…"}`);
  if (filters.keyword) parts.push(`关键词「${filters.keyword}」`);
  return parts.join(" · ") || "无条件";
}

async function ask() {
  const text = question.value.trim();
  if (!text) {
    error.value = "请输入问题（如：昨天飞书关于发票的消息有哪些？）";
    return;
  }
  busy.value = true;
  error.value = "";
  try {
    result.value = await props.client.ask(text);
  } catch (failure) {
    result.value = null;
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

function useExample(text) {
  question.value = text;
  ask();
}

function pick(messageId) {
  emit("select", messageId);
}
</script>

<template>
  <section class="ask-page">
    <div class="page-actions">
      <div>
        <h3><UiIcon name="search" :size="15" />问消息 · 自然语言检索问答</h3>
        <p class="muted">自然语言 → 结构化筛选（平台 / 状态 / 日期 / 关键词）→ 只读摘要回答；每条结论附 message_id 可跳回原文；模型不可用退化为关键词搜索。</p>
        <p class="muted small">只读：不修改消息状态/版本、不写 outbox / 审计；沿用既有会话权限（未登录 401）。</p>
      </div>
    </div>

    <section class="card ask-form">
      <label class="ask-label">你的问题
        <input
          v-model="question"
          maxlength="200"
          aria-label="自然语言问题"
          placeholder="例如：昨天飞书关于发票的消息有哪些？"
          @keyup.enter="ask"
        />
      </label>
      <button type="button" class="primary" :disabled="busy" @click="ask">{{ busy ? "检索中…" : "提问" }}</button>
      <div class="ask-examples">
        <span class="muted small">示例：</span>
        <button v-for="text in EXAMPLES" :key="text" type="button" class="chip" @click="useExample(text)">{{ text }}</button>
      </div>
      <p v-if="error" class="banner error">{{ error }}</p>
    </section>

    <template v-if="result">
      <section class="card ask-result" aria-label="问消息结果">
        <header class="ask-head">
          <div>
            <p class="ask-kicker">提问 · {{ result.created_at }}</p>
            <h3>{{ result.question }}</h3>
          </div>
          <span class="tag ask-mode">{{ modeLabel }}</span>
        </header>

        <section class="ask-block">
          <h4>解析出的结构化筛选</h4>
          <p class="ask-filters">{{ filterText(result.filters) }}</p>
          <p v-if="result.search_mode === 'keyword_fallback'" class="muted small">
            模型不可用 → 已退化为关键词搜索；实际检索条件：{{ filterText(result.filters_used) }}
          </p>
        </section>

        <section class="ask-block">
          <h4>
            回答
            <span class="tag" :class="result.answer.source === 'ai' ? 'ask-ai' : 'ask-rule'">
              {{ result.answer.source === "ai" ? "AI 回答" : "规则式回答" }}
            </span>
            <span v-if="result.answer.degraded" class="muted small">{{ errorReason(result.answer.error_kind) }} · 已退化为关键词搜索</span>
            <span class="muted small">{{ result.answer.model }} · {{ result.answer.latency_ms }} ms</span>
          </h4>
          <p class="ask-answer">{{ result.answer.text }}</p>
        </section>

        <section class="ask-block">
          <h4>结论（每条附 message_id，点击跳回原文）<span class="muted small">· 命中 {{ result.matched }} 条 · 引用 {{ result.references.length }} 条</span></h4>
          <p v-if="result.conclusions.length === 0" class="muted">没有命中的消息：换一个关键词，或去掉平台 / 状态 / 日期条件再试。</p>
          <ol v-else class="ask-conclusions">
            <li v-for="item in result.conclusions" :key="item.message_id">
              <button type="button" class="link" @click="pick(item.message_id)">#{{ item.message_id }}</button>
              <span class="ask-conclusion-text">{{ item.text }}</span>
            </li>
          </ol>
        </section>

        <section v-if="result.references.length" class="ask-block">
          <h4>引用消息（可跳回原文）</h4>
          <ul class="ask-references">
            <li v-for="item in result.references" :key="item.message_id">
              <button type="button" class="link" @click="pick(item.message_id)">#{{ item.message_id }}</button>
              <span class="tag">{{ platformText(item.platform) }}</span>
              <span class="tag">{{ STATUS_LABELS[item.status] || item.status }}</span>
              <span class="muted small">{{ item.sender_name }} · {{ item.occurred_at }}</span>
              <span class="ask-ref-text">{{ item.content_excerpt }}</span>
            </li>
          </ul>
        </section>

        <p class="muted small">只读问答：检索与回答均不修改消息、不写 outbox / 审计；命中的 `message_id` 即原文回链。</p>
      </section>
    </template>
    <p v-else-if="!busy" class="muted">输入问题或点击示例开始；结果会显示解析出的条件、只读回答、带 message_id 的结论与引用消息。</p>
  </section>
</template>
