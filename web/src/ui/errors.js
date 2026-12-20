// PROD-19 全局错误页状态：Vue 渲染/事件异常、window.error、unhandledrejection 统一收敛。
// 只保留第一条根因（避免级联噪声覆盖），由 App.vue 顶层的 GlobalErrorPage 渲染；可清除后返回。

import { reactive } from "vue";

export const errorState = reactive({ fatal: null });

export function describeFatal(error, source = "runtime") {
  const name = error && error.name ? String(error.name) : "Error";
  let message = "未知错误";
  if (error && error.message) message = String(error.message);
  else if (error !== undefined && error !== null) message = String(error);
  return {
    name,
    message: message.slice(0, 500),
    source: String(source || "runtime"),
    at: new Date().toISOString(),
  };
}

export function reportFatal(error, source = "runtime") {
  if (errorState.fatal) return errorState.fatal;
  errorState.fatal = describeFatal(error, source);
  return errorState.fatal;
}

export function clearFatalError() {
  errorState.fatal = null;
}

// 在 main.js 创建 app 后调用：Vue 组件异常 + 浏览器全局未捕获异常 + 未处理的 Promise 拒绝。
export function installGlobalErrorHandling(app, win) {
  if (app && app.config) {
    app.config.errorHandler = (error, _instance, info) => {
      reportFatal(error, `vue:${info || "error"}`);
    };
  }
  const target = win === undefined ? (typeof window !== "undefined" ? window : null) : win;
  if (target && typeof target.addEventListener === "function") {
    target.addEventListener("error", (event) => {
      if (event && event.error) reportFatal(event.error, "window.error");
    });
    target.addEventListener("unhandledrejection", (event) => {
      reportFatal(event && event.reason, "unhandledrejection");
    });
  }
  return errorState;
}
