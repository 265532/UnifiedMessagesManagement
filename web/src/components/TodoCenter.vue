<script setup>
// 待办中心：由消息派生的跟进事项；状态以服务端为准，前端只做本地筛选展示。
// PROD-13：截止时间 / 负责人 / 内部备注由服务端侧表承载，超期由服务端判定（overdue 字段）。
import { computed, ref } from "vue";
import { formatTime, fullTime } from "../ui/time.js";
import UiIcon from "./UiIcon.vue";

const TYPE_LABELS = { text: "文本", image: "图片", file: "文件", post: "富文本" };

const props = defineProps({
  todos: { type: Array, default: () => [] },
  overdueTodos: { type: Array, default: () => [] },
  client: { type: Object, default: null },
});
const emit = defineEmits(["refresh"]);
const filter = ref("all");
const tabs = [
  { key: "all", label: "全部" },
  { key: "pending", label: "待处理" },
  { key: "processed", label: "已处理" },
  { key: "overdue", label: "超期" },
];
const counts = computed(() => ({
  all: props.todos.length,
  pending: props.todos.filter((todo) => todo.status === "pending").length,
  processed: props.todos.filter((todo) => todo.status === "processed").length,
  overdue: props.overdueTodos.length,
}));
const shown = computed(() => {
  if (filter.value === "all") return props.todos;
  if (filter.value === "overdue") return props.overdueTodos;
  return props.todos.filter((todo) => todo.status === filter.value);
});
function platformName(platform) { return platform === "feishu" ? "飞书" : platform === "dingtalk" ? "钉钉" : (platform || "内部"); }

const editing = ref(null);
const draft = ref({ due_at: "", assignee: "", note: "" });
const saving = ref(false);
const error = ref("");

function localInput(iso) {
  if (!iso) return "";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return "";
  const pad = (value) => String(value).padStart(2, "0");
  return `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())}T${pad(parsed.getHours())}:${pad(parsed.getMinutes())}`;
}

function openEditor(todo) {
  error.value = "";
  editing.value = todo.message_id;
  draft.value = {
    due_at: localInput(todo.due_at),
    assignee: todo.assignee || "",
    note: todo.note || "",
  };
}

async function save(todo) {
  if (!props.client || saving.value) return;
  saving.value = true;
  error.value = "";
  // datetime-local 无时区，按本机时区解析后转 UTC ISO，服务端只接受带时区的时间。
  const due = draft.value.due_at ? new Date(draft.value.due_at) : null;
  if (due && Number.isNaN(due.getTime())) {
    error.value = "截止时间格式不正确";
    saving.value = false;
    return;
  }
  try {
    await props.client.updateTodo(todo.message_id, {
      due_at: due ? due.toISOString() : null,
      assignee: draft.value.assignee.trim() || null,
      note: draft.value.note.trim() || null,
    });
    editing.value = null;
    emit("refresh");
  } catch (exc) {
    error.value = exc.message || "保存失败";
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <section class="todo-page">
    <div class="todo-toolbar">
      <div class="seg" role="tablist" aria-label="待办筛选">
        <button v-for="tab in tabs" :key="tab.key" type="button" role="tab" :aria-selected="filter === tab.key" :class="{ on: filter === tab.key }" @click="filter = tab.key">
          {{ tab.label }} <span class="cnt">{{ counts[tab.key] }}</span>
        </button>
      </div>
      <p class="muted">由消息派生的跟进事项，完成状态与超期判定以服务端为准</p>
    </div>
    <p v-if="shown.length === 0" class="card empty-state">
      <UiIcon name="todo" :size="26" /><span class="muted">暂无待办</span>
    </p>
    <div v-else class="todo-grid">
      <article v-for="todo in shown" :key="todo.message_id || todo.title" class="card todo-card" :class="'st-' + todo.status">
        <header>
          <span class="plat-tag" :class="todo.platform">{{ platformName(todo.platform) }}</span>
          <span class="tag" :class="todo.status === 'pending' ? 'replied' : 'confirmed'">{{ todo.status === "pending" ? "待处理" : "已处理" }}</span>
          <span v-if="todo.overdue" class="tag send_failed todo-overdue">超期</span>
          <span class="grow"></span>
          <span class="mono muted">#{{ todo.message_id }}</span>
        </header>
        <h3>{{ todo.title }}</h3>
        <dl class="todo-meta">
          <div><dt>截止</dt><dd :title="fullTime(todo.due_at)">{{ todo.due_at ? formatTime(todo.due_at) : "未设置" }}</dd></div>
          <div><dt>负责人</dt><dd>{{ todo.assignee || "未指派" }}</dd></div>
        </dl>
        <p v-if="todo.note" class="todo-note"><span class="muted">内部备注</span>{{ todo.note }}</p>
        <footer class="muted">
          <span>{{ TYPE_LABELS[todo.message_type] || "消息" }}</span>
          <span :title="fullTime(todo.occurred_at)">{{ formatTime(todo.occurred_at) }}</span>
          <span class="grow"></span>
          <button v-if="client" type="button" class="tb-btn todo-edit" @click="openEditor(todo)">设置</button>
        </footer>
        <form v-if="editing === todo.message_id" class="todo-form" @submit.prevent="save(todo)">
          <label>截止时间<input v-model="draft.due_at" type="datetime-local" /></label>
          <label>负责人<input v-model="draft.assignee" type="text" maxlength="64" placeholder="已启用账号用户名" /></label>
          <label>内部备注<textarea v-model="draft.note" rows="2" maxlength="500" placeholder="仅本系统可见，不发往平台"></textarea></label>
          <p class="muted todo-hint">内部备注只存本系统，不会随回复发往平台。</p>
          <p v-if="error" class="todo-error">{{ error }}</p>
          <div class="todo-actions">
            <button type="submit" class="tb-btn primary" :disabled="saving">{{ saving ? "保存中" : "保存" }}</button>
            <button type="button" class="tb-btn" @click="editing = null">取消</button>
          </div>
        </form>
      </article>
    </div>
  </section>
</template>