<script setup>
// 命令面板：Ctrl/Cmd+K 打开；本地搜索消息与视图，纯前端交互，不发网络请求。
import { computed, nextTick, ref, watch } from "vue";
import UiIcon from "./UiIcon.vue";

const props = defineProps({
  open: Boolean,
  views: { type: Array, default: () => [] },
  messages: { type: Array, default: () => [] },
});
const emit = defineEmits(["close", "run"]);

const query = ref("");
const active = ref(0);
const input = ref(null);

const items = computed(() => {
  const q = query.value.trim().toLowerCase();
  const result = [];
  (props.views || []).forEach((view) => {
    if (!q || view.label.toLowerCase().includes(q)) {
      result.push({ id: "view:" + view.key, kind: "view", title: view.label, hint: "跳转视图", icon: view.icon, key: view.key });
    }
  });
  (props.messages || []).forEach((message) => {
    const haystack = [message.sender_name || "", message.content_text || "", "#" + message.message_id, message.platform || ""].join(" ").toLowerCase();
    if (!q || haystack.includes(q)) {
      result.push({
        id: "message:" + message.message_id,
        kind: "message",
        title: message.content_text || "（无文本消息）",
        hint: "消息 #" + message.message_id + " · " + (message.sender_name || "未知发送人") + " · " + (message.platform === "feishu" ? "飞书" : message.platform === "dingtalk" ? "钉钉" : message.platform),
        icon: "inbox",
        messageId: message.message_id,
      });
    }
  });
  if (!q) result.push({ id: "action:theme", kind: "theme", title: "切换主题", hint: "深色 / 浅色", icon: "sun" });
  return result.slice(0, 24);
});

watch(() => props.open, async (open) => {
  if (!open) return;
  query.value = "";
  active.value = 0;
  await nextTick();
  if (input.value) input.value.focus();
});
watch(items, () => {
  if (active.value >= items.value.length) active.value = Math.max(0, items.value.length - 1);
});

function choose(item) {
  if (!item) return;
  if (item.kind === "view") emit("run", { kind: "view", key: item.key });
  else if (item.kind === "message") emit("run", { kind: "message", messageId: item.messageId });
  else emit("run", { kind: item.kind });
  emit("close");
}

function onKey(event) {
  if (event.key === "ArrowDown") {
    event.preventDefault();
    if (items.value.length) active.value = (active.value + 1) % items.value.length;
  } else if (event.key === "ArrowUp") {
    event.preventDefault();
    if (items.value.length) active.value = (active.value - 1 + items.value.length) % items.value.length;
  } else if (event.key === "Enter") {
    event.preventDefault();
    choose(items.value[active.value]);
  } else if (event.key === "Escape") {
    event.preventDefault();
    emit("close");
  }
}
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="palette-scrim" @click.self="emit('close')">
      <div class="palette" role="dialog" aria-modal="true" aria-label="命令面板">
        <div class="palette-input">
          <UiIcon name="search" :size="18" />
          <input
            ref="input"
            v-model="query"
            aria-label="命令面板搜索"
            placeholder="搜索消息、跳转视图、执行动作…"
            autocomplete="off"
            @keydown="onKey"
          />
          <kbd>Esc</kbd>
        </div>
        <p v-if="items.length === 0" class="palette-empty muted">没有匹配结果</p>
        <ul v-else class="palette-list" role="listbox" aria-label="命令列表">
          <li
            v-for="(item, index) in items"
            :key="item.id"
            :class="{ on: index === active }"
            role="option"
            :aria-selected="index === active"
            @mouseenter="active = index"
            @click="choose(item)"
          >
            <span class="palette-ic"><UiIcon :name="item.icon" :size="15" /></span>
            <span class="palette-tt"><strong>{{ item.title }}</strong><small>{{ item.hint }}</small></span>
            <span v-if="index === active" class="palette-enter">↵</span>
          </li>
        </ul>
        <div class="palette-foot muted">↑↓ 选择 · Enter 执行 · Esc 关闭</div>
      </div>
    </div>
  </Teleport>
</template>
