<script setup>
// PROD-22 可交互可靠性沙盘（仅演示入口挂载；demo 端点契约外，沿用 DemoControls 的 fetch 直连方式）。
// 按钮触发 5 个可靠性场景：重复事件 / 429 限流 / Token 过期 / 发送超时 / 崩溃恢复；
// 右侧实时展示预期对照、状态流转、重试次数、降级标志与对应单测名。合成事件 + 沙盘 MockTransport，零网络请求。
import { onMounted, ref } from "vue";
import { API_BASE } from "../config.js";
import UiIcon from "./UiIcon.vue";

const emit = defineEmits(["select"]);

const scenarios = ref([]);
const result = ref(null);
const activeId = ref("");
const busyId = ref("");
const error = ref("");
const loaded = ref(false);

async function call(path, body) {
  const response = await fetch(`${API_BASE}${path}`, {
    method: body === undefined ? "GET" : "POST",
    credentials: "include",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  return { status: response.status, data: await response.json().catch(() => ({})) };
}

async function loadScenarios() {
  try {
    const response = await call("/demo/scenarios");
    if (response.status === 200 && Array.isArray(response.data.scenarios)) {
      scenarios.value = response.data.scenarios;
    }
  } catch {
    scenarios.value = [];
  } finally {
    loaded.value = true;
  }
}

async function runScenario(id) {
  if (busyId.value) return;
  busyId.value = id;
  activeId.value = id;
  error.value = "";
  try {
    const response = await call(`/demo/scenarios/${id}/run`, {});
    if (response.status === 200 && response.data && response.data.verdict) {
      result.value = response.data;
    } else {
      result.value = null;
      error.value = (response.data && response.data.message) || `场景执行失败（${response.status}）`;
    }
  } catch (failure) {
    result.value = null;
    error.value = String(failure);
  } finally {
    busyId.value = "";
  }
}

function verdictLabel(value) {
  return value === "pass" ? "符合预期" : "与预期不符";
}

function flowText(flow) {
  return (flow || []).join(" → ");
}

onMounted(loadScenarios);
</script>

<template>
  <section class="sandbox-page">
    <div class="page-actions">
      <div>
        <h3><UiIcon name="bolt" :size="15" />可靠性演练 · 可交互可靠性沙盘</h3>
        <p class="muted">仅演示模式 · 合成事件 + 沙盘 MockTransport（零网络请求）· 预期 vs 实际对照 · 附对应单测名</p>
      </div>
    </div>

    <section class="card sandbox-intro">
      <p class="muted small">
        <strong>沙盘边界：</strong>只在演示入口（demo_serve）挂载，真实入口不注册这些端点；每个场景在独立演示库产生一条合成消息，
        发送全部交给沙盘 MockTransport（仅内存记录调用、不读取真实凭据、不向真实平台发任何请求）。
        「降级标志」表示该场景是否进入失败/降级路径（如重试耗尽 → send_failed）。
      </p>
    </section>

    <section class="card sandbox-scenarios">
      <h4>演练场景（点击按钮触发）</h4>
      <div class="sandbox-buttons">
        <button
          v-for="item in scenarios"
          :key="item.id"
          type="button"
          class="sandbox-btn"
          :class="{ on: activeId === item.id }"
          :disabled="Boolean(busyId)"
          @click="runScenario(item.id)"
        >
          <span class="sandbox-btn-title">{{ busyId === item.id ? "演练中…" : item.title }}</span>
          <span class="sandbox-btn-fault">{{ item.fault }}</span>
        </button>
      </div>
      <p v-if="loaded && scenarios.length === 0" class="muted">未发现沙盘场景（仅演示模式可用）。</p>
      <p v-if="error" class="banner error">{{ error }}</p>
    </section>

    <template v-if="result">
      <section class="card sandbox-result" aria-label="可靠性演练结果">
        <header class="sandbox-result-head">
          <div>
            <p class="sandbox-kicker">场景 {{ result.scenario }} · {{ result.fault }}</p>
            <h3>{{ result.title }}</h3>
            <p class="muted small">执行于 {{ result.run_at }} · 合成消息 #{{ result.message_id }} · {{ result.transport }}</p>
          </div>
          <span class="tag sandbox-verdict" :class="result.verdict">{{ verdictLabel(result.verdict) }}</span>
        </header>

        <div class="sandbox-compare">
          <div class="sandbox-expect">
            <p class="sandbox-label">预期行为</p>
            <p>{{ result.expected }}</p>
          </div>
          <div class="sandbox-actual">
            <p class="sandbox-label">实际结果</p>
            <p>{{ result.actual }}</p>
          </div>
        </div>

        <div class="sandbox-metrics">
          <div class="sandbox-metric"><span class="kpi-label">状态流转</span><strong class="sandbox-flow">{{ flowText(result.state_flow) }}</strong></div>
          <div class="sandbox-metric"><span class="kpi-label">尝试 / 重试</span><strong>{{ result.attempts }} / {{ result.retry_count }}</strong></div>
          <div class="sandbox-metric"><span class="kpi-label">退避（ms）</span><strong>{{ result.backoff_ms.length ? result.backoff_ms.join(" / ") : "—" }}</strong></div>
          <div class="sandbox-metric"><span class="kpi-label">Token 刷新</span><strong>{{ result.token_refreshes }}</strong></div>
          <div class="sandbox-metric"><span class="kpi-label">降级标志</span><strong :class="{ degraded: result.degraded }">{{ result.degraded ? "已降级" : "未降级" }}</strong></div>
          <div class="sandbox-metric"><span class="kpi-label">最终状态</span><strong>{{ result.final_status }}</strong></div>
        </div>
        <p v-if="result.degraded && result.degrade_reason" class="sandbox-degrade muted small">降级说明：{{ result.degrade_reason }}</p>

        <section class="sandbox-block">
          <h4>预期 vs 实际（逐项核对）</h4>
          <ul class="sandbox-checks">
            <li v-for="(check, index) in result.checks" :key="index" :class="{ ok: check.ok, bad: !check.ok }">
              <span class="sandbox-check-mark">{{ check.ok ? "✓" : "✗" }}</span>
              <span class="sandbox-check-name">{{ check.name }}</span>
              <span class="muted small">预期：{{ check.expected }}</span>
              <span class="muted small">实际：{{ check.actual }}</span>
            </li>
          </ul>
        </section>

        <section class="sandbox-block">
          <h4>实时步骤</h4>
          <ol class="sandbox-steps">
            <li v-for="step in result.steps" :key="step.n" :class="{ bad: !step.ok }">
              <span class="sandbox-step-n">{{ step.n }}</span>
              <span class="sandbox-step-body">
                <strong>{{ step.label }}</strong>
                <small class="muted">{{ step.detail }}</small>
              </span>
              <span v-if="step.state" class="tag sandbox-state">{{ step.state }}</span>
            </li>
          </ol>
        </section>

        <section class="sandbox-block">
          <h4>对应单测（可复跑）</h4>
          <ul class="sandbox-refs">
            <li v-for="ref in result.test_refs" :key="ref.path + ref.case">
              <code>{{ ref.path }}</code> · <span>{{ ref.case }}</span>
            </li>
          </ul>
          <button type="button" class="link" @click="emit('select', result.message_id)">查看本次合成消息 #{{ result.message_id }}</button>
        </section>
      </section>
    </template>
    <p v-else-if="loaded && scenarios.length" class="muted">选择一个场景按钮开始演练；结果会实时显示预期对照、状态流转、重试次数与降级标志。</p>
  </section>
</template>
