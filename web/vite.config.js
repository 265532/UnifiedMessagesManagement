import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// 本地开发把 /api 与 /ws 代理到实时运行入口；生产构建产物由后端同源托管。
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/ws": { target: "ws://127.0.0.1:8000", ws: true },
    },
  },
  build: { outDir: "dist", emptyOutDir: true },
});
