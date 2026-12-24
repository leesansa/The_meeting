import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const server = "http://127.0.0.1:8501";

export default defineConfig({
  plugins: [react()],
  // 서버의 CSP가 data: 글꼴을 막는다.
  build: { assetsInlineLimit: 0 },
  server: { proxy: { "/api": server, "/login": server, "/oauth2callback": server } },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "@testing-library/jest-dom/vitest",
    unstubGlobals: true,
    // 색 검사가 CSS 원문을 읽는다. 기본값이면 빈 문자열이 온다.
    css: true,
  },
});
