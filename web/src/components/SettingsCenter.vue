<script setup>
// PROD-11 统一设置中心：五个 Tab 聚合既有契约路由（health / ai / users / auth.me）。
// 敏感值永不回显：平台只给「已配置/未配置」，AI 只给 key_present，账号只取 UserPublic 白名单。
// 值班员（agent）只读：不请求仅 admin 的账号列表，也不渲染任何写操作控件。
import { computed, onMounted, reactive, ref } from "vue";
import AiProviderPanel from "./AiProviderPanel.vue";
import UiIcon from "./UiIcon.vue";
import { activeLabel, formatMetrics, modelOptions } from "../ai/provider.js";
import { fullTime } from "../ui/time.js";
import {
  EXPORT_OPTIONS,
  READONLY_NOTICE,
  RETENTION_NOTICE,
  SETTINGS_TABS,
  accountPatch,
  accountRows,
  cleanupNotice,
  isReadOnly,
  notifyRows,
  platformRows,
  retentionFacts,
  retentionView,
  roleLabel,
  sessionView,
  validateNewAccount,
  validateRetentionDays,
} from "../settings/center.js";

const props = defineProps({ client: Object, session: Object, notifyPrefs: Object });
const emit = defineEmits(["toggle-notify", "notify-permission", "session-refresh"]);

const TAB_ICONS = { platforms: "bolt", ai: "sparkles", notify: "bell", data: "archive", account: "user" };
const tabs = SETTINGS_TABS;
const tab = ref("platforms");
const health = ref(null);
const healthError = ref("");
const registry = ref(null);
const metrics = ref(null);
const aiError = ref("");
const users = ref([]);
const usersError = ref("");
const busy = ref(false);
const notice = ref("");
const retention = ref(null);
const retentionError = ref("");
const retentionBusy = ref(false);
const retentionNotice = ref("");
const daysDraft = ref("");
const daysError = ref("");
const cleanupConfirm = ref(false);
const retentionState = computed(() => retentionView(retention.value));
const editing = ref(null);
const draft = reactive({ username: "", password: "", displayName: "", role: "agent" });
const draftErrors = ref({});
const patchDraft = reactive({ displayName: "", role: "agent", active: true, password: "" });

const readOnly = computed(() => isReadOnly(props.session && props.session.role));
const session = computed(() => sessionView(props.session));
const platforms = computed(() => platformRows(health.value));
const facts = computed(() => retentionFacts(health.value));
const notify = computed(() => notifyRows(props.notifyPrefs));
const aiOptions = computed(() => modelOptions(registry.value));
const aiActive = computed(() => activeLabel(registry.value));
const aiShown = computed(() => formatMetrics(metrics.value));

async function loadHealth() {
  healthError.value = "";
  try {
    health.value = await props.client.health();
  } catch (failure) {
    healthError.value = String(failure);
  }
}

async function loadAi() {
  aiError.value = "";
  try {
    registry.value = await props.client.listAiProviders();
    metrics.value = await props.client.aiMetrics();
  } catch (failure) {
    aiError.value = String(failure);
  }
}

async function loadUsers() {
  if (readOnly.value) return;
  usersError.value = "";
  try {
    users.value = accountRows(await props.client.listUsers());
  } catch (failure) {
    usersError.value = String(failure);
  }
}

// PROD-16：保留配置只读聚合（GET /api/v1/retention）；导出清单可选，下载链接直接由
// client.exportUrl 生成，同域 Cookie 自动携带，不经过 fetch 的 JSON 解析。
async function loadRetention() {
  retentionError.value = "";
  try {
    retention.value = await props.client.retention();
    if (daysDraft.value === "") daysDraft.value = String(retentionState.value.days);
  } catch (failure) {
    retentionError.value = String(failure);
  }
}

async function saveRetention() {
  const check = validateRetentionDays(daysDraft.value);
  daysError.value = check.error || "";
  if (!check.ok) return;
  retentionBusy.value = true;
  retentionNotice.value = "";
  try {
    retention.value = await props.client.updateRetention(check.value);
    await loadRetention();
    retentionNotice.value = `保留天数已设为 ${check.value} 天；操作已留审计。`;
  } catch (failure) {
    retentionError.value = String(failure);
  } finally {
    retentionBusy.value = false;
  }
}

async function runCleanup() {
  retentionBusy.value = true;
  retentionNotice.value = "";
  cleanupConfirm.value = false;
  try {
    const result = await props.client.cleanupRetention();
    retentionNotice.value = cleanupNotice(result);
    await loadRetention();
  } catch (failure) {
    retentionError.value = String(failure);
  } finally {
    retentionBusy.value = false;
  }
}

async function reload() {
  await Promise.all([loadHealth(), loadAi(), loadUsers(), loadRetention()]);
}

async function createUser() {
  const check = validateNewAccount(draft);
  draftErrors.value = check.errors;
  if (!check.ok) return;
  busy.value = true;
  usersError.value = "";
  notice.value = "";
  try {
    await props.client.createUser({
      username: draft.username.trim(),
      password: draft.password,
      role: draft.role,
      displayName: draft.displayName,
    });
    Object.assign(draft, { username: "", password: "", displayName: "", role: "agent" });
    await loadUsers();
    notice.value = "账号已创建";
  } catch (failure) {
    usersError.value = String(failure);
  } finally {
    busy.value = false;
  }
}

function startEdit(user) {
  editing.value = user.user_id;
  Object.assign(patchDraft, {
    displayName: user.display_name || "",
    role: user.role,
    active: user.active !== false,
    password: "",
  });
}

async function saveEdit(user) {
  busy.value = true;
  usersError.value = "";
  notice.value = "";
  try {
    const patch = accountPatch(patchDraft);
    await props.client.updateUser(user.user_id, patch);
    editing.value = null;
    patchDraft.password = "";
    await loadUsers();
    notice.value = "账号已更新；改角色、停用或改密会撤销该用户既有会话";
    if (props.session && user.user_id === props.session.user_id) emit("session-refresh");
  } catch (failure) {
    usersError.value = String(failure);
  } finally {
    busy.value = false;
  }
}

onMounted(reload);
</script>

<template>
  <section class="card settings-center">
    <div class="page-actions">
      <div>
        <h3><UiIcon name="sliders" :size="15" />设置中心</h3>
        <p class="muted">平台凭据只存后端环境变量，本页只读展示配置状态，不显示任何明文或摘要。</p>
      </div>
      <button class="tb-btn" type="button" :disabled="busy" @click="reload"><UiIcon name="refresh" :size="14" />刷新</button>
    </div>
    <p v-if="readOnly" class="banner warn">{{ READONLY_NOTICE }}</p>
    <p v-if="notice" class="banner">{{ notice }}</p>

    <div class="ctx-tabs set-tabs" role="tablist" aria-label="设置中心分类">
      <button v-for="item in tabs" :key="item.key" type="button" role="tab" :class="{ on: tab === item.key }"
        :aria-selected="tab === item.key" @click="tab = item.key">
        <UiIcon :name="TAB_ICONS[item.key]" :size="14" />{{ item.label }}
      </button>
    </div>

    <div v-if="tab === 'platforms'" role="tabpanel" aria-label="平台接入状态">
      <p v-if="healthError" class="banner error">{{ healthError }}</p>
      <p v-if="!health && !healthError" class="muted">接入状态加载中…</p>
      <table v-else class="set-table">
        <thead><tr><th>平台</th><th>接入状态</th></tr></thead>
        <tbody>
          <tr v-for="row in platforms" :key="row.id">
            <td>{{ row.label }}<span class="muted mono"> · {{ row.id }}</span></td>
            <td><span class="tag" :class="row.configured ? 'confirmed' : 'ignored'">{{ row.state }}</span></td>
          </tr>
        </tbody>
      </table>
      <p class="muted">「已配置」表示后端已装配该平台 Adapter；未配置需在部署环境的 .env 补齐凭据后重启服务。</p>
    </div>

    <div v-else-if="tab === 'ai'" role="tabpanel" aria-label="AI 供应商">
      <p v-if="aiError" class="banner error">{{ aiError }}</p>
      <AiProviderPanel v-if="!readOnly" :client="client" />
      <template v-else>
        <p v-if="!registry && !aiError" class="muted">注册表加载中…</p>
        <template v-else-if="registry">
          <p class="muted">当前激活：{{ aiActive }}</p>
          <table class="set-table">
            <thead><tr><th>供应商 · 模型</th><th>密钥</th></tr></thead>
            <tbody>
              <tr v-for="option in aiOptions" :key="option.value">
                <td>{{ option.label }}</td>
                <td><span class="tag" :class="option.ready ? 'confirmed' : 'ignored'">{{ option.ready ? '已配置' : '未配置' }}</span></td>
              </tr>
            </tbody>
          </table>
          <p class="muted">AI 调用 {{ aiShown.calls }} 次 · 成功率 {{ aiShown.successRate }} · 平均响应 {{ aiShown.latency }} · 降级率 {{ aiShown.degradeRate }}</p>
        </template>
      </template>
    </div>

    <div v-else-if="tab === 'notify'" role="tabpanel" aria-label="通知偏好">
      <label v-for="row in notify" :key="row.kind" class="pop-check">
        <input type="checkbox" :checked="row.enabled" @change="emit('toggle-notify', row.kind)" /> {{ row.label }}
      </label>
      <div class="row">
        <button class="tb-btn" type="button" @click="emit('notify-permission')"><UiIcon name="bell" :size="14" />启用通知权限</button>
      </div>
      <p class="muted">通知偏好只保存在本机浏览器，不写入服务端；权限不可用时降级为标题角标。</p>
    </div>

    <div v-else-if="tab === 'data'" role="tabpanel" aria-label="会话与数据保留">
      <h3><UiIcon name="clock" :size="15" />当前会话</h3>
      <div class="meta-card">
        <p class="meta-row"><span>账号</span><span class="mono">{{ session.username || '—' }}</span></p>
        <p class="meta-row"><span>显示名</span><span>{{ session.display_name || '—' }}</span></p>
        <p class="meta-row"><span>角色</span><span>{{ session.roleLabel }}</span></p>
        <p class="meta-row"><span>会话到期</span><span class="mono">{{ session.session_expires_at ? fullTime(session.session_expires_at) : '—' }}</span></p>
      </div>
      <h3><UiIcon name="archive" :size="15" />数据保留</h3>
      <p v-if="healthError" class="banner error">{{ healthError }}</p>
      <div class="meta-card">
        <p v-for="fact in facts" :key="fact.key" class="meta-row"><span>{{ fact.label }}</span><span class="mono">{{ fact.value }}</span></p>
      </div>
      <p class="muted">{{ RETENTION_NOTICE }}</p>
      <p v-if="retentionError" class="banner error">{{ retentionError }}</p>
      <p v-if="retentionNotice" class="banner">{{ retentionNotice }}</p>
      <div class="meta-card">
        <p class="meta-row"><span>保留天数</span><span class="mono">{{ retentionState.days }} 天（{{ retentionState.sourceLabel }}）</span></p>
        <p class="meta-row"><span>清理截止日</span><span class="mono">{{ retentionState.cutoff }}</span></p>
        <p class="meta-row"><span>可清理超期归档</span><span class="mono">{{ retentionState.purgeable }} 条</span></p>
        <p class="meta-row"><span>可清理状态</span><span class="mono">{{ retentionState.archiveStatuses.join(" / ") }}</span></p>
      </div>
      <h3>导出 CSV</h3>
      <div class="row">
        <a v-for="option in EXPORT_OPTIONS" :key="option.kind" class="tb-btn"
          :href="client.exportUrl(option.kind)" download :title="option.description">{{ option.label }}</a>
      </div>
      <p class="muted">导出为只读下载；服务端已中和 CSV 公式注入，内部备注不随文件外带，每次下载留审计。</p>
      <div v-if="!readOnly" class="set-form">
        <h3>保留策略（仅管理员）</h3>
        <div class="set-grid">
          <label>保留天数<input v-model="daysDraft" inputmode="numeric" aria-label="保留天数" /></label>
        </div>
        <p v-if="daysError" class="banner error">{{ daysError }}</p>
        <div class="row">
          <button class="primary" type="button" :disabled="retentionBusy" @click="saveRetention">保存保留天数</button>
        </div>
        <div class="row">
          <button v-if="!cleanupConfirm" class="ghost" type="button" :disabled="retentionBusy" @click="cleanupConfirm = true">立即清理</button>
          <template v-else>
            <span class="muted">确认清理 {{ retentionState.purgeable }} 条超期归档消息？活跃消息不会被删除，操作会留审计。</span>
            <button class="primary" type="button" :disabled="retentionBusy" @click="runCleanup">确认清理</button>
            <button class="ghost" type="button" @click="cleanupConfirm = false">取消</button>
          </template>
        </div>
      </div>
    </div>

    <div v-else role="tabpanel" aria-label="账号">
      <h3><UiIcon name="user" :size="15" />我的账号</h3>
      <div class="meta-card">
        <p class="meta-row"><span>账号</span><span class="mono">{{ session.username || '—' }}</span></p>
        <p class="meta-row"><span>显示名</span><span>{{ session.display_name || '—' }}</span></p>
        <p class="meta-row"><span>角色</span><span>{{ session.roleLabel }}</span></p>
      </div>
      <template v-if="readOnly">
        <p class="muted">{{ READONLY_NOTICE }}</p>
      </template>
      <template v-else>
        <h3><UiIcon name="shield" :size="15" />账号管理（仅管理员）</h3>
        <p v-if="usersError" class="banner error">{{ usersError }}</p>
        <table class="set-table">
          <thead><tr><th>账号</th><th>显示名</th><th>角色</th><th>状态</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="user in users" :key="user.user_id">
              <td class="mono">{{ user.username }}</td>
              <td>{{ user.display_name || '—' }}</td>
              <td>{{ roleLabel(user.role) }}</td>
              <td><span class="tag" :class="user.active === false ? 'ignored' : 'confirmed'">{{ user.active === false ? '已停用' : '启用中' }}</span></td>
              <td><button class="link" type="button" @click="startEdit(user)">编辑</button></td>
            </tr>
          </tbody>
        </table>
        <p v-if="!users.length && !usersError" class="muted">暂无账号</p>

        <div v-if="editing !== null" class="set-form">
          <h3>编辑账号 #{{ editing }}</h3>
          <div class="set-grid">
            <label>显示名<input v-model="patchDraft.displayName" maxlength="64" aria-label="编辑显示名" /></label>
            <label>角色
              <select v-model="patchDraft.role" aria-label="编辑角色">
                <option value="agent">值班员</option>
                <option value="admin">管理员</option>
              </select>
            </label>
            <label>新口令（留空不改）<input v-model="patchDraft.password" type="password" autocomplete="new-password" aria-label="编辑新口令" /></label>
          </div>
          <label class="pop-check"><input v-model="patchDraft.active" type="checkbox" /> 启用该账号</label>
          <div class="row">
            <button class="primary" type="button" :disabled="busy" @click="saveEdit(users.find((u) => u.user_id === editing))">保存</button>
            <button class="ghost" type="button" :disabled="busy" @click="editing = null">取消</button>
          </div>
        </div>

        <div class="set-form">
          <h3>新建账号</h3>
          <div class="set-grid">
            <label>账号<input v-model="draft.username" maxlength="32" autocomplete="off" aria-label="新账号名" /></label>
            <label>显示名<input v-model="draft.displayName" maxlength="64" aria-label="新账号显示名" /></label>
            <label>口令<input v-model="draft.password" type="password" autocomplete="new-password" aria-label="新账号口令" /></label>
            <label>角色
              <select v-model="draft.role" aria-label="新账号角色">
                <option value="agent">值班员</option>
                <option value="admin">管理员</option>
              </select>
            </label>
          </div>
          <p v-for="(message, field) in draftErrors" :key="field" class="banner error">{{ message }}</p>
          <div class="row">
            <button class="primary" type="button" :disabled="busy" @click="createUser">创建账号</button>
          </div>
          <p class="muted">口令只用于本次提交，服务端只存摘要；本页任何位置都不回显口令或摘要。</p>
        </div>
      </template>
    </div>
  </section>
</template>