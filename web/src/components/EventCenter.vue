<script setup>
// PROD-25 统一事件：跨平台同事件合并（ADR-0013）。
// 内容归一化 + 时间窗识别近似重复 → 聚合为统一事件并保留来源（平台/消息回链）；
// 处理一次联动关联消息（成员 stored/displayed → processed 的既有合法流转）；支持手动合并 / 拆分 / 撤销。
// 不自动回复、不自动确认、不发平台请求；不改消息正文、不改状态机合法边。
import { computed, onMounted, ref } from "vue";
import { STATUS_LABELS } from "../store/state.js";
import UiIcon from "./UiIcon.vue";

const props = defineProps({ client: Object });
const emit = defineEmits(["select"]);

const events = ref([]);
const messages = ref([]);
const selected = ref([]);
const title = ref("");
const windowHours = ref(24);
const busy = ref(false);
const error = ref("");
const notice = ref("");
const processResult = ref(null);

const groupedIds = computed(() => {
  const set = new Set();
  for (const event of events.value) {
    for (const member of event.members || []) set.add(member.message_id);
  }
  return set;
});
const ungrouped = computed(() => messages.value.filter((message) => !groupedIds.value.has(message.message_id)));

function platformText(value) {
  if (value === "feishu") return "飞书";
  if (value === "dingtalk") return "钉钉";
  return value || "未知平台";
}

function toggleSelect(messageId) {
  const index = selected.value.indexOf(messageId);
  if (index >= 0) selected.value.splice(index, 1);
  else selected.value.push(messageId);
}

function clearSelection() {
  selected.value = [];
  title.value = "";
}

async function load() {
  busy.value = true;
  error.value = "";
  try {
    const [eventPage, messagePage] = await Promise.all([
      props.client.listEvents(),
      props.client.listMessages(),
    ]);
    events.value = (eventPage && eventPage.items) || [];
    messages.value = (messagePage && messagePage.items) || [];
    const known = new Set();
    for (const event of events.value) for (const member of event.members || []) known.add(member.message_id);
    selected.value = selected.value.filter((messageId) => !known.has(messageId));
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

async function scan() {
  busy.value = true;
  error.value = "";
  notice.value = "";
  processResult.value = null;
  try {
    const hours = Number(windowHours.value);
    const result = await props.client.scanEvents(Number.isFinite(hours) ? hours : 24);
    notice.value = `扫描 ${result.scanned} 条未归组消息，新建 ${result.groups_created} 个统一事件`;
    await load();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

async function merge() {
  if (selected.value.length < 2) {
    error.value = "请至少勾选 2 条未归组消息再合并";
    return;
  }
  busy.value = true;
  error.value = "";
  notice.value = "";
  processResult.value = null;
  try {
    const created = await props.client.mergeEvents([...selected.value], title.value.trim());
    notice.value = `已手动合并为统一事件 #${created.event_id}「${created.title}」（${created.member_count} 条来源）`;
    clearSelection();
    await load();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

async function processEvent(event) {
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    processResult.value = await props.client.processEvent(event.event_id);
    notice.value = `统一事件 #${event.event_id} 联动处理：${processResult.value.processed.length} 条已处理，${processResult.value.skipped.length} 条跳过`;
    await load();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

async function removeMember(event, member) {
  busy.value = true;
  error.value = "";
  notice.value = "";
  processResult.value = null;
  try {
    const result = await props.client.splitEvent(event.event_id, [member.message_id]);
    notice.value = result.dissolved
      ? `已移出 #${member.message_id}；统一事件 #${event.event_id} 剩余不足 2 条，已解散`
      : `已把 #${member.message_id} 从统一事件 #${event.event_id} 拆分移出`;
    await load();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

async function undo() {
  busy.value = true;
  error.value = "";
  notice.value = "";
  processResult.value = null;
  try {
    const result = await props.client.undoEvent();
    if (result.undone) {
      notice.value = `已撤销上一步操作（${result.op}），恢复 ${result.events.length} 个统一事件`;
    } else {
      notice.value = "没有可撤销的操作";
    }
    await load();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busy.value = false;
  }
}

onMounted(load);
</script>

<template>
  <section class="event-page">
    <div class="page-actions">
      <div>
        <h3><UiIcon name="archive" :size="15" />统一事件 · 跨平台同事件合并</h3>
        <p class="muted">内容归一化 + 时间窗识别近似重复 → 聚合为统一事件并保留来源；处理一次联动关联消息；支持手动合并 / 拆分 / 撤销。</p>
        <p class="muted small">联动处理只把成员中 <code>stored</code>/<code>displayed</code> 的消息按既有合法流转推进到 <code>processed</code>，其余跳过；<strong>不自动回复、不自动确认</strong>，不发平台请求。</p>
      </div>
      <button type="button" class="ghost" :disabled="busy" @click="load"><UiIcon name="refresh" :size="14" />刷新</button>
    </div>

    <p v-if="error" class="banner error">{{ error }}</p>
    <p v-if="notice" class="banner">{{ notice }}</p>

    <section class="card event-controls">
      <h3>自动识别（内容归一化 + 时间窗 + 相似度）</h3>
      <div class="event-controls-row">
        <label>时间窗（小时）<input v-model.number="windowHours" type="number" min="1" max="168" aria-label="时间窗小时" /></label>
        <button type="button" class="primary" :disabled="busy" @click="scan">扫描近似重复</button>
        <span class="grow"></span>
        <button type="button" class="ghost" :disabled="busy" @click="undo">撤销上一步</button>
      </div>
      <p class="muted small">只对不同平台、未归组的消息做自动聚合（相似度 ≥ 0.8；归一化后可互相包含视为重复）；已归组消息不会重复扫描。</p>
    </section>

    <section class="card event-ungrouped">
      <h3>未归组消息（{{ ungrouped.length }}）<span class="muted small">· 勾选 ≥2 条可手动合并</span></h3>
      <p v-if="ungrouped.length === 0" class="muted">没有未归组消息：全部消息都已聚合进统一事件，或还没有消息。</p>
      <ul v-else class="event-ungrouped-list">
        <li v-for="message in ungrouped" :key="message.message_id">
          <label class="event-pick">
            <input type="checkbox" :checked="selected.includes(message.message_id)" @change="toggleSelect(message.message_id)" />
            <button type="button" class="link" @click="emit('select', message.message_id)">#{{ message.message_id }}</button>
          </label>
          <span class="tag">{{ platformText(message.platform) }}</span>
          <span class="muted small">{{ message.sender_name }} · {{ STATUS_LABELS[message.status] || message.status }} · {{ message.occurred_at }}</span>
          <span class="event-excerpt">{{ message.content_text }}</span>
        </li>
      </ul>
      <div class="event-merge-row">
        <label>统一事件标题（可选）<input v-model="title" maxlength="60" placeholder="留空则取首条消息前 40 字" aria-label="合并标题" /></label>
        <button type="button" class="primary" :disabled="busy || selected.length < 2" @click="merge">合并所选（{{ selected.length }}）</button>
        <button type="button" class="ghost" :disabled="selected.length === 0" @click="clearSelection">清空选择</button>
      </div>
    </section>

    <section class="card event-list-card">
      <h3>统一事件（{{ events.length }}）<span class="muted small">· 保留各来源平台与 message_id 回链</span></h3>
      <p v-if="events.length === 0" class="muted">还没有统一事件：点「扫描近似重复」自动识别，或在上面勾选消息手动合并。</p>
      <ul v-else class="event-list">
        <li v-for="event in events" :key="event.event_id" class="event-item">
          <div class="event-head">
            <strong class="event-title">#{{ event.event_id }} {{ event.title }}</strong>
            <span class="tag" :class="event.source === 'auto' ? 'event-auto' : 'event-manual'">{{ event.source === "auto" ? "自动聚合" : "手动合并" }}</span>
            <span class="tag" v-for="platform in event.platforms" :key="platform">{{ platformText(platform) }}</span>
            <span class="muted small">{{ event.member_count }} 条来源 · {{ event.created_at }} · {{ event.created_by }}</span>
            <span class="grow"></span>
            <button type="button" class="primary" :disabled="busy" @click="processEvent(event)">联动处理</button>
          </div>
          <ul class="event-members">
            <li v-for="member in event.members" :key="member.message_id">
              <button type="button" class="link" @click="emit('select', member.message_id)">#{{ member.message_id }}</button>
              <span class="tag">{{ platformText(member.platform) }}</span>
              <span class="tag">{{ STATUS_LABELS[member.status] || member.status }}</span>
              <span class="muted small">{{ member.sender_name }} · {{ member.occurred_at }}</span>
              <span class="event-excerpt">{{ member.content_excerpt }}</span>
              <button type="button" class="ghost event-remove" :disabled="busy" @click="removeMember(event, member)">拆分移出</button>
            </li>
          </ul>
        </li>
      </ul>
    </section>

    <section v-if="processResult" class="card event-process-result">
      <h3>联动处理结果 · 统一事件 #{{ processResult.event_id }}</h3>
      <p>
        已处理 {{ processResult.processed.length }} 条<span v-if="processResult.processed.length">：<span v-for="id in processResult.processed" :key="id" class="tag">#{{ id }}</span></span>
        · 跳过 {{ processResult.skipped.length }} 条
        <span v-if="processResult.skipped.length">（不可处理状态，未改动）：<span v-for="item in processResult.skipped" :key="item.message_id" class="tag">#{{ item.message_id }} {{ STATUS_LABELS[item.status] || item.status }}</span></span>
      </p>
      <p class="muted small">一次处理联动全部可处理成员：各成员沿既有状态机合法流转到 processed；已回复/已确认/失败等状态跳过，不伪造。未自动回复、未自动确认。</p>
    </section>
  </section>
</template>
