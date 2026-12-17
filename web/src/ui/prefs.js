// ENH-01 前端重档重构：显示偏好的纯逻辑层（不依赖浏览器全局，可离线单测）。
// 主题 / 密度 / 动效只保存在本地 localStorage，不写入契约、不发请求、不引入新依赖。
export const STORAGE_KEY = "umm-ui-prefs";

export const THEMES = ["dark", "light"];
export const DENSITIES = ["compact", "standard", "comfortable"];
export const DEFAULTS = Object.freeze({ theme: "dark", density: "standard", motion: true });

function storageOrNull(storage) {
  if (storage !== undefined) return storage;
  try {
    return globalThis.localStorage || null;
  } catch (error) {
    return null;
  }
}

// 任何脏数据都回落到 DEFAULTS，绝不把未知值写进 data-theme / data-density。
export function normalizePrefs(raw) {
  let candidate = raw;
  if (typeof candidate === "string") {
    try {
      candidate = JSON.parse(candidate);
    } catch (error) {
      candidate = null;
    }
  }
  if (!candidate || typeof candidate !== "object") candidate = {};
  return {
    theme: THEMES.includes(candidate.theme) ? candidate.theme : DEFAULTS.theme,
    density: DENSITIES.includes(candidate.density) ? candidate.density : DEFAULTS.density,
    motion: typeof candidate.motion === "boolean" ? candidate.motion : DEFAULTS.motion,
  };
}

export const fallback = normalizePrefs;

export function loadPrefs(storage) {
  const target = storageOrNull(storage);
  if (!target) return { ...DEFAULTS };
  try {
    return normalizePrefs(target.getItem(STORAGE_KEY));
  } catch (error) {
    return { ...DEFAULTS };
  }
}

export function savePrefs(prefs, storage) {
  const value = normalizePrefs(prefs);
  const target = storageOrNull(storage);
  if (target) {
    try {
      target.setItem(STORAGE_KEY, JSON.stringify(value));
    } catch (error) {
      // 隐私模式 / 配额满时静默降级，不影响主闭环。
    }
  }
  return value;
}

// 写入 documentElement 的 data-* 属性，供 styles.css 的 token 层消费。
export function applyPrefs(prefs, root) {
  const value = normalizePrefs(prefs);
  const target = root || (typeof document === "undefined" ? null : document.documentElement);
  if (!target || !target.dataset) return value;
  target.dataset.theme = value.theme;
  target.dataset.density = value.density;
  target.dataset.motion = value.motion ? "on" : "off";
  return value;
}

export function nextTheme(theme) {
  return theme === "light" ? "dark" : "light";
}
