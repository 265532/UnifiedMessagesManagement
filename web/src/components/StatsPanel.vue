<script setup>
// CL-01 数据反馈面板：接 GET /api/v1/stats（契约内，ADR-0003）。
// 图表用纯 CSS 条形/环，不新增任何 npm 依赖；分类建议逐条带 message_id，可追踪。
import { computed, onMounted, ref } from "vue";
import { STATUS_LABELS } from "../store/state.js";
import UiIcon from "./UiIcon.vue";

function platformName(platform) { return platform === "feishu" ? "飞书" : platform === "dingtalk" ? "钉钉" : platform; }

const props = defineProps({ client: Object });
const stats = ref(null);
const error = ref("");
const loading = ref(false);

async function load() {
  loading.value = true;
  error.value = "";
  try {
    stats.value = await props.client.stats();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    loading.value = false;
  }
}

onMounted(load);

function pct(count) {
  return stats.value && stats.value.total ? Math.round((100 * count) / stats.value.total) : 0;
}
const completionPct = computed(() => (stats.value ? Math.round(stats.value.completion_rate * 100) : 0));
const platformRows = computed(() => Object.entries((stats.value && stats.value.by_platform) || {}).sort((a, b) => b[1] - a[1]));
const statusRows = computed(() => Object.entries((stats.value && stats.value.by_status) || {}).sort((a, b) => b[1] - a[1]));
</script>

<template>
  <section class="stats-page">
    <div class="page-actions">
      <div>
        <h3><UiIcon name="chart" :size="15" />数据反馈面板</h3>
        <p class="muted">实时聚合 · 建议逐条可追踪</p>
      </div>
      <button type="button" :disabled="loading" @click="load"><UiIcon name="refresh" :size="14" />刷新统计</button>
    </div>
    <p v-if="error" class="banner error">{{ error }}</p>
    <p v-if="loading && !stats" class="muted">统计加载中…</p>

    <template v-if="stats">
      <div class="kpi-row kpi-row-4">
        <div class="card kpi"><span class="kpi-label">消息总数</span><strong>{{ stats.total }}</strong><small>全部记录</small></div>
        <div class="card kpi"><span class="kpi-label">闭环完成率</span><strong>{{ completionPct }}%</strong><small>已确认 / 总数</small></div>
        <div class="card kpi"><span class="kpi-label">待处理 · 待回执</span><strong>{{ stats.pending_todos }} · {{ stats.awaiting_receipt }}</strong><small>需要跟进</small></div>
        <div class="card kpi"><span class="kpi-label">异常</span><strong>{{ stats.failure_count }}</strong><small>失败与回执超时</small></div>
      </div>

      <div class="stats-grid">
        <section class="card ring-card">
          <h3>闭环完成率</h3>
          <div class="ring" :style="{ '--pct': completionPct }">
            <div class="ring-in"><strong>{{ completionPct }}%</strong><span class="muted">已确认</span></div>
          </div>
          <p class="muted">已确认 / 消息总数</p>
        </section>
        <section class="card">
          <h3>平台分布</h3>
          <p v-if="platformRows.length === 0" class="muted">暂无消息</p>
          <div v-for="[name, count] in platformRows" :key="name" class="row bar-row">
            <span class="bar-label">{{ name === "feishu" ? "飞书" : name === "dingtalk" ? "钉钉" : name }}</span>
            <div class="bar"><div class="bar-fill" :style="{ width: pct(count) + '%' }"></div></div>
            <span class="mono">{{ count }}</span>
          </div>
        </section>
        <section class="card">
          <h3>状态漏斗（到达该态的消息数）</h3>
          <p v-if="statusRows.length === 0" class="muted">暂无消息</p>
          <div v-for="[status, count] in statusRows" :key="status" class="row bar-row">
            <span class="bar-label">{{ STATUS_LABELS[status] || status }}</span>
            <div class="bar"><div class="bar-fill" :style="{ width: pct(count) + '%' }"></div></div>
            <span class="mono">{{ count }}</span>
          </div>
        </section>
        <section class="card suggestion-card">
          <div class="card-head"><h3>分类建议</h3><span class="cnt">{{ stats.suggestions.length }}</span></div>
          <p v-if="!stats.suggestions.length" class="muted">暂无建议</p>
          <ul v-else class="suggestion-list">
            <li v-for="item in stats.suggestions" :key="item.message_id + '-' + item.kind">
              <span class="tag">{{ item.kind }}</span>
              <span>消息 #{{ item.message_id }}（{{ platformName(item.platform) }} / {{ STATUS_LABELS[item.status] || item.status }}）：{{ item.reason }}</span>
            </li>
          </ul>
        </section>
      </div>
    </template>
  </section>
</template>
