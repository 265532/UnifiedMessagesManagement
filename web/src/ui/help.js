// PROD-19 首次引导与快捷键纯逻辑：App.vue 的键盘处理与 HelpOverlay 共用这一份定义。
// 不依赖 DOM；可在 node --test 下独立单测。

export const ONBOARD_STORAGE_KEY = "umm.onboarded.v1";

export const ONBOARDING_STEPS = [
  {
    key: "one-entry",
    title: "一个入口，接住所有平台的消息",
    body: "飞书与钉钉的消息统一进入值班台；左侧消息流按状态与平台筛选，点选后进入处理。",
  },
  {
    key: "three-pane",
    title: "三栏各司其职",
    body: "左：消息流；中：会话处理与回复（回复草稿、模板、回执确认）；右：时间线、AI 摘要与元数据。",
  },
  {
    key: "honest-state",
    title: "状态以服务端为准",
    body: "发送回复后先显示「回复中」，平台回执到达才进入「已确认」；失败会在「异常与恢复」里可见、可重试。",
  },
  {
    key: "shortcuts",
    title: "键盘更快",
    body: "Ctrl/⌘ + K 打开命令面板；按 ? 随时查看快捷键帮助；Esc 关闭当前弹层。",
  },
];

export const SHORTCUTS = [
  { id: "palette", keys: ["Ctrl / ⌘", "K"], label: "命令面板", hint: "搜索消息、跳转视图、切换主题" },
  { id: "help", keys: ["?"], label: "快捷键帮助", hint: "随时查看这份快捷键清单" },
  {
    id: "views",
    keys: ["Alt", "1–8"],
    label: "切换主视图",
    hint: "消息值班台 / 待办中心 / 状态回流 / 异常与恢复 / 数据反馈 / 交班简报 / 运维面板 / 设置中心",
  },
  { id: "refresh", keys: ["Alt", "R"], label: "刷新数据", hint: "只读重拉当前数据，不改状态" },
  { id: "escape", keys: ["Esc"], label: "关闭弹层", hint: "命令面板 / 帮助 / 顶栏弹出层" },
];

export function isTypingTarget(target) {
  if (!target) return false;
  const tag = String(target.tagName || "").toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select" || Boolean(target.isContentEditable);
}

// 把键盘事件解析为动作；在输入框里不响应 ?（Alt 组合仍可用），Ctrl/⌘+K 与 Esc 始终有效。
export function resolveShortcut(event, { typing = false, authenticated = true } = {}) {
  if (!event) return null;
  const key = String(event.key == null ? "" : event.key);
  if ((event.ctrlKey || event.metaKey) && !event.altKey && key.toLowerCase() === "k") {
    return { type: "palette" };
  }
  if (key === "Escape") return { type: "close" };
  if (!authenticated) return null;
  if (!typing && (key === "?" || (event.shiftKey && key === "/"))) return { type: "help" };
  if (event.altKey && !event.ctrlKey && !event.metaKey) {
    if (/^[1-8]$/.test(key)) return { type: "view", index: Number(key) - 1 };
    if (key.toLowerCase() === "r") return { type: "refresh" };
  }
  return null;
}

export function shouldShowOnboarding(storage) {
  try {
    return storage.getItem(ONBOARD_STORAGE_KEY) !== "1";
  } catch {
    return false;
  }
}

export function markOnboardingSeen(storage) {
  try {
    storage.setItem(ONBOARD_STORAGE_KEY, "1");
    return true;
  } catch {
    return false;
  }
}
