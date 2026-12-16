<script setup>
// PROD-06 AI 供应商管理面板（ADR-0004 契约内路由）。
// 切换只改后端内存激活项，运行时生效、无需重部署；密钥只存后端环境变量，前端只见 key_present。
import { computed, onMounted, ref } from "vue";
import {
  activeLabel,
  degradedLabel,
  errorReason,
  formatMetrics,
  modelOptions,
  switchPayload,
} from "../ai/provider.js";

const props = defineProps({ client: Object, messageId: { type: Number, default: null } });
const emit = defineEmits(["select"]);

const registry = ref(null);
const metrics = ref(null);
const summary = ref(null);
const selected = ref("");
const error = ref("");
const busy = ref(false);

const options = computed(() => modelOptions(registry.value));
const currentLabel = computed(() => activeLabel(registry.value));
const shown = computed(() => formatMetrics(metrics.value));
const budget = computed(() => (registry.value && registry.value.budget) || { limit: 0, used: 0, exceeded: false });

async function load() {
  error.value = "";
  try {
    registry.value = await props.client.listAiProviders();
    selected.value = registry.value.active;
    metrics.value = await props.client.aiMetrics();
  } catch (failure) {
    error.value = String(failure);
  }
}

async function apply() {
  const option = options.value.find((item) => item.value === selected.value);
  if (!option) return;
  busy.value = true;
  error.value = "";
  try {
    registry.value = { ...registry.value, ...(await props.client.setActiveModel(switchPayload(option.provider, option.value))) };
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

async function summarize() {
  if (props.messageId === null) return;
  busy.value = true;
  error.value = "";
  try {
    summary.value = await props.client.summarize(props.messageId);
    metrics.value = await props.client.aiMetrics();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

onMounted(load);
</script>

<template>
  <section class="card ai-panel">
    <h2>AI 供应商与模型</h2>
    <p v-if="error" class="banner error">{{ error }}</p>
    <p v-if="!registry" class="muted">注册表加载中…</p>
    <template v-else>
      <p class="muted">当前激活：{{ currentLabel }}（切换运行时生效，无需重部署）</p>
      <div class="row">
        <select v-model="selected" aria-label="选择模型">
          <option v-for="option in options" :key="option.value" :value="option.value">
            {{ option.label }}{{ option.ready ? "" : "（未配置密钥）" }}
          </option>
        </select>
        <button type="button" :disabled="busy" @click="apply">切换模型</button>
        <button type="button" :disabled="busy || messageId === null" @click="summarize">生成摘要</button>
        <button type="button" :disabled="busy" @click="load">刷新</button>
      </div>
      <p class="muted">
        预算 {{ budget.used }} / {{ budget.limit }}
        <span v-if="budget.exceeded">· 已超限，后续调用降级为规则式</span>
      </p>
      <p v-if="messageId === null" class="muted">在消息列表点「摘要」选择一条消息后可生成摘要。</p>
      <div v-if="summary" class="ai-summary">
        <p>
          <span class="tag">{{ degradedLabel(summary) }}</span>
          <span v-if="summary.degraded" class="muted">{{ errorReason(summary.error_kind) }}</span>
          <span class="muted">{{ summary.model }} · {{ summary.latency_ms }} ms</span>
        </p>
        <p>{{ summary.summary }}</p>
        <button type="button" class="link" @click="emit('select', summary.message_id)">
          回溯原文 message_id={{ summary.message_id }}
        </button>
      </div>
      <p class="muted">
        AI 调用 {{ shown.calls }} 次 · 成功率 {{ shown.successRate }} · 平均响应 {{ shown.latency }}
        · 降级率 {{ shown.degradeRate }}
      </p>
    </template>
  </section>
</template>