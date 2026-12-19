<script setup>
// PROD-18 站内通知中心：四类提醒（新消息 / 失败 / 超期 / 回执）+ 未读计数 + 点击跳回对应消息。
// 纯展示组件：条目与已读集合由壳层的通知中心控制器持有，已读持久化在 localStorage。
import { computed, ref } from "vue";
import { CENTER_KINDS, CENTER_LABELS } from "../notify/center.js";
import { formatTime, fullTime } from "../ui/time.js";

const props = defineProps({
  entries: { type: Array, default: () => [] },
  readKeys: { type: Array, default: () => [] },
  unread: { type: Number, default: 0 },
});
const emit = defineEmits(["select", "read-all"]);

const kinds = CENTER_KINDS;
const labels = CENTER_LABELS;
const filter = ref("all");
const readSet = computed(() => new Set(props.readKeys));
const shown = computed(() => (filter.value === "all"
  ? props.entries
  : props.entries.filter((item) => item.kind === filter.value)));
const kindCounts = computed(() => {
  const counts = {};
  for (const kind of CENTER_KINDS) counts[kind] = 0;
  for (const item of props.entries) if (item.kind in counts) counts[item.kind] += 1;
  return counts;
});
function platformName(platform) { return platform === "feishu" ? "飞书" : platform === "dingtalk" ? "钉钉" : (platform || "内部"); }
</script>

<template>
  <div class="notify-center">
    <div class="nc-head">
      <p class="pop-title">通知中心<span v-if="unread" class="nc-unread">{{ unread }} 条未读</span></p>
      <button type="button" class="tb-btn ghost nc-all" :disabled="!unread" @click="emit('read-all')">全部已读</button>
    </div>
    <div class="nc-tabs" role="tablist" aria-label="通知分类">
      <button type="button" role="tab" :class="{ on: filter === 'all' }" :aria-selected="filter === 'all'" @click="filter = 'all'">
        全部<span class="seg-n">{{ entries.length }}</span>
      </button>
      <button v-for="kind in kinds" :key="kind" type="button" role="tab" :class="{ on: filter === kind }" :aria-selected="filter === kind" @click="filter = kind">
        {{ labels[kind] }}<span class="seg-n">{{ kindCounts[kind] }}</span>
      </button>
    </div>
    <ul v-if="shown.length" class="nc-list">
      <li v-for="item in shown" :key="item.key">
        <button type="button" class="nc-item" :class="{ unread: !readSet.has(item.key) }"
          :aria-label="`打开消息 ${item.messageId}：${item.title}`" @click="emit('select', item)">
          <span class="nc-kind" :class="item.kind">{{ labels[item.kind] }}</span>
          <span class="nc-main">
            <span class="nc-title">{{ item.title }}</span>
            <span class="nc-text">{{ item.body }}</span>
            <span class="nc-meta">
              <span class="mono">#{{ item.messageId }}</span> · {{ platformName(item.platform) }}
              <template v-if="item.at"> · <span :title="fullTime(item.at)">{{ formatTime(item.at) }}</span></template>
            </span>
          </span>
          <span v-if="!readSet.has(item.key)" class="nc-dot" title="未读"></span>
        </button>
      </li>
    </ul>
    <p v-else class="nc-empty muted">暂无通知</p>
  </div>
</template>