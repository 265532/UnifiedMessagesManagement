<script setup>
// CL-01 数据反馈面板：接 GET /api/v1/stats（契约内，ADR-0003）。
// 图表用纯 CSS 条形，不新增任何 npm 依赖；分类建议逐条带 message_id，可追踪。
import { onMounted, ref } from "vue";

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
</script>

<template>
  <section class="card">
    <h2>数据反馈面板</h2>
    <button :disabled="loading" @click="load">刷新统计</button>
    <p v-if="error" class="banner error">{{ error }}</p>
    <p v-if="loading && !stats" class="muted">统计加载中…</p>
    <template v-if="stats">
      <p>
        消息总数 {{ stats.total }} · 闭环完成率 {{ Math.round(stats.completion_rate * 100) }}%
        · 待处理 {{ stats.pending_todos }} · 待回执 {{ stats.awaiting_receipt }} · 异常 {{ stats.failure_count }}
      </p>
      <h3>平台分布</h3>
      <p v-if="!Object.keys(stats.by_platform).length" class="muted">暂无消息</p>
      <div v-for="(count, name) in stats.by_platform" :key="name" class="row bar-row">
        <span class="bar-label">{{ name }}</span>
        <div class="bar"><div class="bar-fill" :style="{ width: pct(count) + '%' }"></div></div>
        <span>{{ count }}</span>
      </div>
      <h3>状态漏斗</h3>
      <ul>
        <li v-for="(count, status) in stats.by_status" :key="status">{{ status }}：{{ count }}</li>
      </ul>
      <h3>分类建议（suggestions，逐条可追踪）</h3>
      <p v-if="!stats.suggestions.length" class="muted">暂无建议</p>
      <ul>
        <li v-for="item in stats.suggestions" :key="item.message_id + '-' + item.kind">
          消息 #{{ item.message_id }}（{{ item.platform }} / {{ item.status }}）：{{ item.reason }}
        </li>
      </ul>
    </template>
  </section>
</template>

<style scoped>
.bar-row {
  align-items: center;
  gap: 8px;
}
.bar-label {
  min-width: 64px;
}
.bar {
  flex: 1;
  height: 12px;
  background: var(--surface3);
  border-radius: 6px;
  overflow: hidden;
}
.bar-fill {
  height: 100%;
  background: var(--primary);
}
</style>