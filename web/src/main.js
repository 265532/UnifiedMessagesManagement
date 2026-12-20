import { createApp } from "vue";
import App from "./App.vue";
import "./styles.css";
import { installGlobalErrorHandling } from "./ui/errors.js";
import { registerServiceWorker } from "./pwa/offline.js";

const app = createApp(App);
// PROD-19：Vue 渲染/事件异常、window.error、unhandledrejection 统一进全局错误页，避免白屏。
installGlobalErrorHandling(app);
app.mount("#app");
// 仅在构建产物（生产）注册 Service Worker，避免开发态缓存干扰 Vite HMR。
if (import.meta.env.PROD) registerServiceWorker();
