import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Backend для dev-прокси можно переопределить: BACKEND_URL=http://... npm run dev
const BACKEND_URL = process.env.BACKEND_URL || "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Слушаем все интерфейсы: иначе в некоторых окружениях (docker, IPv6-only
    // резолв localhost) сервер недоступен по 127.0.0.1.
    host: true,
    // Все запросы /api уходят на backend через прокси dev-сервера —
    // интерфейс работает на любом порту и без настройки CORS.
    proxy: {
      "/api": {
        target: BACKEND_URL,
        changeOrigin: true,
      },
    },
  },
});
