<script setup>
// PROD-23 规则自动化中心（无代码规则，ADR-0011）：
// 条件（平台/关键词/发送人/类型/时段）→ 内部动作（打标/待办/通知/星标）。
// 只做内部动作：不自动回复、不自动确认、不改消息状态/version、不写 outbox；预览只读，执行写命中与内部标记并留审计。
import { onMounted, reactive, ref } from "vue";
import UiIcon from "./UiIcon.vue";

const props = defineProps({ client: Object });
const emit = defineEmits(["select"]);

const rules = ref([]);
const marks = ref([]);
const audits = ref([]);
const auditVisible = ref(false);
const preview = ref(null);
const runResult = ref(null);
const error = ref("");
const notice = ref("");
const loading = ref(false);
const creating = ref(false);
const busyId = ref(null);

const form = reactive({
  name: "", platform: "", keyword: "", sender: "", message_type: "",
  time_from: "", time_to: "", tag: "", todo: false, notify: false, star: false,
});

const MESSAGE_TYPES = ["", "text", "file", "image", "audio", "video", "rich_text", "card"];

function condText(conditions) {
  const c = conditions || {};
  const parts = [];
  if (c.platform) parts.push(`平台=${c.platform}`);
  if (c.keyword) parts.push(`关键词「${c.keyword}」`);
  if (c.sender) parts.push(`发送人含「${c.sender}」`);
  if (c.message_type) parts.push(`类型=${c.message_type}`);
  if (c.time_from || c.time_to) parts.push(`时段 ${c.time_from || "00:00"}–${c.time_to || "23:59"}`);
  return parts.join(" 且 ") || "（无条件）";
}

function actText(actions) {
  const a = actions || {};
  const parts = [];
  if (a.tag) parts.push(`打标「${a.tag}」`);
  if (a.todo) parts.push("生成待办");
  if (a.notify) parts.push("内部通知");
  if (a.star) parts.push("加星标");
  return parts.join(" + ") || "（无动作）";
}

function resetForm() {
  Object.assign(form, {
    name: "", platform: "", keyword: "", sender: "", message_type: "",
    time_from: "", time_to: "", tag: "", todo: false, notify: false, star: false,
  });
}

function buildPayload() {
  const conditions = {};
  if (form.platform) conditions.platform = form.platform;
  if (form.keyword.trim()) conditions.keyword = form.keyword.trim();
  if (form.sender.trim()) conditions.sender = form.sender.trim();
  if (form.message_type) conditions.message_type = form.message_type;
  if (form.time_from) conditions.time_from = form.time_from;
  if (form.time_to) conditions.time_to = form.time_to;
  const actions = {};
  if (form.tag.trim()) actions.tag = form.tag.trim();
  if (form.todo) actions.todo = true;
  if (form.notify) actions.notify = true;
  if (form.star) actions.star = true;
  return { name: form.name.trim(), conditions, actions };
}

async function loadAudit() {
  try {
    const [run, created, updated] = await Promise.all([
      props.client.listAudit("rule.run"),
      props.client.listAudit("rule.create"),
      props.client.listAudit("rule.update"),
    ]);
    const merged = [...(run.items || []), ...(created.items || []), ...(updated.items || [])];
    merged.sort((a, b) => String(b.occurred_at || "").localeCompare(String(a.occurred_at || "")));
    audits.value = merged.slice(0, 10);
    auditVisible.value = true;
  } catch {
    auditVisible.value = false;
  }
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    const [rulePage, markPage] = await Promise.all([
      props.client.listRules(),
      props.client.listRuleMarks(),
    ]);
    rules.value = (rulePage && rulePage.items) || [];
    marks.value = (markPage && markPage.items) || [];
  } catch (failure) {
    error.value = String(failure);
  } finally {
    loading.value = false;
  }
  await loadAudit();
}

async function createRule() {
  const payload = buildPayload();
  if (!payload.name) { error.value = "请填写规则名称"; return; }
  creating.value = true;
  error.value = "";
  notice.value = "";
  try {
    const created = await props.client.createRule(payload);
    notice.value = `已创建规则 #${created.rule_id}「${created.name}」`;
    resetForm();
    await load();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    creating.value = false;
  }
}

async function toggleRule(rule) {
  busyId.value = rule.rule_id;
  error.value = "";
  notice.value = "";
  try {
    const updated = await props.client.updateRule(rule.rule_id, { enabled: !rule.enabled });
    notice.value = `规则 #${updated.rule_id} 已${updated.enabled ? "启用" : "停用"}`;
    await load();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busyId.value = null;
  }
}

async function previewRule(rule) {
  busyId.value = rule.rule_id;
  error.value = "";
  notice.value = "";
  runResult.value = null;
  try {
    preview.value = await props.client.previewRule(rule.rule_id);
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busyId.value = null;
  }
}

async function runRule(rule) {
  busyId.value = rule.rule_id;
  error.value = "";
  notice.value = "";
  try {
    runResult.value = await props.client.runRule(rule.rule_id);
    preview.value = null;
    notice.value = `规则 #${rule.rule_id} 已执行：命中 ${runResult.value.matched} 条，新增命中 ${runResult.value.new_hits} 条，累计命中 ${runResult.value.hit_count} 条`;
    await load();
  } catch (failure) {
    error.value = String(failure);
  } finally {
    busyId.value = null;
  }
}

async function clearPreview() {
  preview.value = null;
}

onMounted(load);
</script>

<template>
  <section class="rule-page">
    <div class="page-actions">
      <div>
        <h3><UiIcon name="bolt" :size="15" />规则自动化中心</h3>
        <p class="muted">无代码规则：条件（平台 / 关键词 / 发送人 / 类型 / 时段）→ 内部动作（打标 / 待办 / 通知 / 星标）</p>
        <p class="muted small">只做内部动作：<strong>不自动回复、不自动确认</strong>，不改消息状态/版本、不写 outbox、不发平台请求；预览只读，执行写命中与内部标记并留审计。</p>
      </div>
      <button type="button" class="ghost" :disabled="loading" @click="load"><UiIcon name="refresh" :size="14" />刷新</button>
    </div>

    <p v-if="error" class="banner error">{{ error }}</p>
    <p v-if="notice" class="banner">{{ notice }}</p>

    <section class="card rule-form">
      <h3>新建规则</h3>
      <div class="rule-form-grid">
        <label>规则名称<input v-model="form.name" maxlength="60" placeholder="如：报销类消息打标并加星" aria-label="规则名称" /></label>
        <label>平台
          <select v-model="form.platform" aria-label="条件平台">
            <option value="">任意平台</option>
            <option value="dingtalk">钉钉</option>
            <option value="feishu">飞书</option>
          </select>
        </label>
        <label>关键词<input v-model="form.keyword" maxlength="80" placeholder="正文包含…" aria-label="条件关键词" /></label>
        <label>发送人<input v-model="form.sender" maxlength="80" placeholder="发送人包含…" aria-label="条件发送人" /></label>
        <label>消息类型
          <select v-model="form.message_type" aria-label="条件消息类型">
            <option v-for="type in MESSAGE_TYPES" :key="type" :value="type">{{ type || "任意类型" }}</option>
          </select>
        </label>
        <label>时段起<input v-model="form.time_from" type="time" aria-label="时段起" /></label>
        <label>时段止<input v-model="form.time_to" type="time" aria-label="时段止" /></label>
        <label>打标文本<input v-model="form.tag" maxlength="20" placeholder="如：财务报销" aria-label="打标文本" /></label>
        <span class="rule-actions-row">
          <label class="rule-check"><input v-model="form.todo" type="checkbox" />生成待办</label>
          <label class="rule-check"><input v-model="form.notify" type="checkbox" />内部通知</label>
          <label class="rule-check"><input v-model="form.star" type="checkbox" />加星标</label>
        </span>
        <button type="button" class="primary" :disabled="creating" @click="createRule">{{ creating ? "创建中…" : "创建规则" }}</button>
      </div>
      <p class="muted small">条件至少填 1 项（全部给出的条件都要满足）；动作至少 1 项。时段按消息 occurred_at 自身时区的本地时刻，支持跨零点（如 22:00–06:00）。</p>
    </section>

    <section class="card rule-list-card">
      <h3>规则列表（{{ rules.length }}）<span class="muted small">· 命中计数由 rule_hits 实算</span></h3>
      <p v-if="rules.length === 0" class="muted">还没有规则：填写上方表单创建第一条无代码规则。</p>
      <ul v-else class="rule-list">
        <li v-for="rule in rules" :key="rule.rule_id" class="rule-item" :class="{ off: !rule.enabled }">
          <div class="rule-head">
            <strong class="rule-name">#{{ rule.rule_id }} {{ rule.name }}</strong>
            <span class="tag" :class="rule.enabled ? 'rule-on' : 'rule-off'">{{ rule.enabled ? "已启用" : "已停用" }}</span>
            <span class="rule-hit">命中 <b>{{ rule.hit_count }}</b> 条</span>
            <span class="grow"></span>
            <button type="button" class="ghost" :disabled="busyId === rule.rule_id" @click="toggleRule(rule)">
              {{ rule.enabled ? "停用" : "启用" }}
            </button>
            <button type="button" class="ghost" :disabled="busyId === rule.rule_id" @click="previewRule(rule)">预览</button>
            <button type="button" class="primary" :disabled="busyId === rule.rule_id" @click="runRule(rule)">执行规则</button>
          </div>
          <p class="rule-meta"><span class="rule-meta-k">条件</span>{{ condText(rule.conditions) }}</p>
          <p class="rule-meta"><span class="rule-meta-k">动作</span>{{ actText(rule.actions) }} <span class="muted small">（仅内部动作）</span></p>
          <p class="muted small">创建 {{ rule.created_at }} · {{ rule.created_by }} · 更新 {{ rule.updated_at }} · {{ rule.updated_by }}</p>
        </li>
      </ul>
    </section>

    <section v-if="preview" class="card rule-preview">
      <h3>预览结果 · #{{ preview.rule_id }} {{ preview.rule_name }} <span class="muted small">（只读，未写入任何数据）</span></h3>
      <p>匹配 <strong>{{ preview.matched_count }}</strong> 条消息<span v-if="preview.matches.length < preview.matched_count">（仅展示前 {{ preview.matches.length }} 条）</span></p>
      <ul v-if="preview.matches.length" class="rule-matches">
        <li v-for="item in preview.matches" :key="item.message_id">
          <button type="button" class="link" @click="emit('select', item.message_id)">#{{ item.message_id }}</button>
          <span class="tag">{{ item.platform }}</span>
          <span class="muted small">{{ item.sender_name }} · {{ item.message_type }} · {{ item.occurred_at }}</span>
          <span class="rule-excerpt">{{ item.content_excerpt }}</span>
        </li>
      </ul>
      <p v-else class="muted">当前没有消息满足这些条件。</p>
      <button type="button" class="link" @click="clearPreview">关闭预览</button>
    </section>

    <section v-if="runResult" class="card rule-run-result">
      <h3>执行结果 · #{{ runResult.rule_id }} {{ runResult.rule_name }}</h3>
      <p>
        匹配 {{ runResult.matched }} 条 · 新增命中 {{ runResult.new_hits }} 条 · 累计命中 {{ runResult.hit_count }} 条 ·
        写入/刷新内部标记 {{ runResult.applied }} 条
      </p>
      <p class="muted small">执行只写命中与内部标记（打标/待办/通知/星标）并写 rule.run 审计；不改消息状态/version，不写 outbox，不回复、不确认。</p>
    </section>

    <section class="card rule-marks-card">
      <h3>内部标记（打标 / 星标 / 待办 / 通知）<span class="muted small">· {{ marks.length }} 条</span></h3>
      <p v-if="marks.length === 0" class="muted">还没有内部标记：执行一条规则后会在这里出现，并可回链到消息。</p>
      <ul v-else class="rule-marks">
        <li v-for="mark in marks" :key="mark.rule_id + '-' + mark.message_id">
          <button type="button" class="link" @click="emit('select', mark.message_id)">#{{ mark.message_id }}</button>
          <span class="muted small">规则 #{{ mark.rule_id }} {{ mark.rule_name }}</span>
          <span v-if="mark.tag" class="tag rule-tag">打标：{{ mark.tag }}</span>
          <span v-if="mark.starred" class="tag rule-star">★ 星标</span>
          <span v-if="mark.todo" class="tag rule-todo">待办</span>
          <span v-if="mark.notify" class="tag rule-notify">内部通知</span>
        </li>
      </ul>
    </section>

    <section v-if="auditVisible" class="card rule-audit-card">
      <h3>最近规则审计 <span class="muted small">· 来自既有 audit_log（rule.create / rule.update / rule.run）</span></h3>
      <p v-if="audits.length === 0" class="muted">暂无规则审计记录。</p>
      <ul v-else class="rule-audits">
        <li v-for="item in audits" :key="item.id || item.occurred_at + item.action">
          <span class="muted small">{{ item.occurred_at }}</span>
          <span class="tag">{{ item.action }}</span>
          <span>{{ item.actor }}</span>
          <span class="muted small">对象 #{{ item.object_id }}</span>
          <span class="muted small">{{ item.result }}</span>
        </li>
      </ul>
    </section>
  </section>
</template>
