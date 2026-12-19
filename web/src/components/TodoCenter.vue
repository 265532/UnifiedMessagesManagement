<script setup>
// 待办中心：由消息派生的跟进事项；状态以服务端为准，前端只做本地筛选展示。
import { computed, ref } from "vue";
import { formatTime, fullTime } from "../ui/time.js";
import UiIcon from "./UiIcon.vue";

const TYPE_LABELS = { text: "文本", image: "图片", file: "文件", post: "富文本" };

const props = defineProps({ todos: { type: Array, default: () => [] } });
const filter = ref("all");
const tabs = [
  { key: "all", label: "全部" },
  { key: "pending", label: "待处理" },
  { key: "processed", label: "已处理" },
];
const counts = computed(() => ({
  all: props.todos.length,
  pending: props.todos.filter((todo) => todo.status === "pending").length,
  processed: props.todos.filter((todo) => todo.status === "processed").length,
}));
const shown = computed(() => (filter.value === "all" ? props.todos : props.todos.filter((todo) => todo.status === filter.value)));
function platformName(platform) { return platform === "feishu" ? "飞书" : platform === "dingtalk" ? "钉钉" : (platform || "内部"); }
</script>

<template>
  <section class="todo-page">
    <div class="todo-toolbar">
      <div class="seg" role="tablist" aria-label="待办筛选">
        <button v-for="tab in tabs" :key="tab.key" type="button" role="tab" :aria-selected="filter === tab.key" :class="{ on: filter === tab.key }" @click="filter = tab.key">
          {{ tab.label }} <span class="cnt">{{ counts[tab.key] }}</span>
        </button>
      </div>
      <p class="muted">由消息派生的跟进事项，完成状态以服务端为准</p>
    </div>
    <p v-if="shown.length === 0" class="card empty-state">
      <UiIcon name="todo" :size="26" /><span class="muted">暂无待办</span>
    </p>
    <div v-else class="todo-grid">
      <article v-for="todo in shown" :key="todo.message_id || todo.title" class="card todo-card" :class="'st-' + todo.status">
        <header>
          <span class="plat-tag" :class="todo.platform">{{ platformName(todo.platform) }}</span>
          <span class="tag" :class="todo.status === 'pending' ? 'replied' : 'confirmed'">{{ todo.status === "pending" ? "待处理" : "已处理" }}</span>
          <span class="grow"></span>
          <span class="mono muted">#{{ todo.message_id }}</span>
        </header>
        <h3>{{ todo.title }}</h3>
        <footer class="muted">
          <span>{{ TYPE_LABELS[todo.message_type] || "消息" }}</span>
          <span :title="fullTime(todo.occurred_at)">{{ formatTime(todo.occurred_at) }}</span>
        </footer>
      </article>
    </div>
  </section>
</template>
