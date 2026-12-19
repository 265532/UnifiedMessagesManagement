<script setup>
// PROD-17 只读运维面板：数据只来自 GET /api/v1/health 与 GET /api/v1/stats（契约内）。
// 不提供任何写操作；重试/处理仍在消息值班台与异常中心，避免绕过状态机。
import { computed, onMounted, ref } from "vue";
import { STATUS_LABELS } from "../store/state.js";
import { formatTime, fullTime } from "../ui/time.js";
import UiIcon from "./UiIcon.vue";
import { backlog, checkRows, failureCount, opsStatus, recentFailures, wsClients } from "../ops/health.js";

const props = defineProps({ client: Object });
const health = ref(null);
const stats = ref(null);
const error = ref("");
const loading = ref(false);
const loadedAt = ref("");

const LEVEL_TAG = { ok: "confirmed", warn: "replying", error: "send_failed", info: "displayed" };
const rows = computed(() => checkRows(health.value));
const status = computed(() => opsStatus(health.value));
const queue = computed(() => backlog(health.value));
const clients = computed(() => wsClients(health.value));
const failures = computed(() => recentFailures(stats.value));
const failureTotal = computed(() => failureCount(stats.value));

function platformName(platform) {
  return platform === "feishu" ? "飞书" : platform === "dingtalk" ? "钉钉" : platform;
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    const [healthPayload, statsPayload] = await Promise.all([props.client.health(), props.client.stats()]);
    health.value = healthPayload;
    stats.value = statsPayload;
    loadedAt.value = new Date().toISOString();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    loading.value = false;
  }
}

onMounted(load);
</script>

<template>
  <section class="ops-page">
    <div class="page-actions">
      <div>
        <h3><UiIcon name="shield" :size="15" />深度健康检查</h3>
        <p class="muted">只读运维视图 · 数据来自 /api/v1/health 与 /api/v1/stats<span v-if="loadedAt"> · 更新于 <span :title="fullTime(loadedAt)">{{ formatTime(loadedAt) }}</span></span></p>
      </div>
      <button class="tb-btn" type="button" :disabled="loading" @click="load"><UiIcon name="refresh" :size="14" />刷新</button>
    </div>
    <p v-if="error" class="banner error">{{ error }}</p>
    <p v-if="loading && !health" class="muted">健康检查加载中…</p>

    <template v-if="health">
      <div class="kpi-row kpi-row-4">
        <div class="card kpi" title="服务端 health.status 结论"><span class="kpi-label">服务端结论</span><strong class="ops-verdict" :class="status.status">{{ status.label }}</strong></div>
        <div class="card kpi" title="当前 WebSocket 连接数"><span class="kpi-label">WS 连接</span><strong>{{ clients }}</strong></div>
        <div class="card kpi" title="outbox 待发送"><span class="kpi-label">待发送队列</span><strong>{{ queue.pending }}</strong></div>
        <div class="card kpi" title="发送失败 / 已转人工"><span class="kpi-label">失败 · 转人工</span><strong>{{ queue.sendFailed }} · {{ queue.dead }}</strong></div>
      </div>

      <div class="ops-grid">
        <section class="card">
          <h3><UiIcon name="bolt" :size="15" />健康探测</h3>
          <table class="set-table">
            <thead><tr><th>检查项</th><th>当前值</th></tr></thead>
            <tbody>
              <tr v-for="row in rows" :key="row.key">
                <td>{{ row.label }}</td>
                <td><span class="tag" :class="LEVEL_TAG[row.level]">{{ row.value }}</span></td>
              </tr>
            </tbody>
          </table>
          <p class="muted">Worker 心跳 absent 表示该部署未运行回执 Worker，如实标注，不冒充正常。</p>
        </section>

        <section class="card">
          <div class="card-head"><h3><UiIcon name="alert" :size="15" />最近失败与跟进</h3><span class="cnt">{{ failureTotal }}</span></div>
          <p v-if="!failures.length" class="muted">暂无失败与跟进项</p>
          <ul v-else class="ops-failures">
            <li v-for="item in failures" :key="item.messageId + '-' + item.kind">
              <span class="tag" :class="item.kind === 'manual' ? 'send_failed' : 'replying'">{{ item.kindLabel }}</span>
              <span>消息 <span class="mono">#{{ item.messageId }}</span>（{{ platformName(item.platform) }} / {{ STATUS_LABELS[item.status] || item.status }}）：{{ item.reason }}</span>
            </li>
          </ul>
          <p class="muted">按消息编号倒序取最近 {{ failures.length }} 条；本面板只读，重试与处理请到消息值班台或异常中心。</p>
        </section>
      </div>
    </template>
  </section>
</template>