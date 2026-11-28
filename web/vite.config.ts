import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// 화면은 /app/ 아래에서 제공한다 (API 에 /api 접두어가 없어 최상위에 두면 /agents 같은 주소가 API 와 겹친다).
// 개발 서버는 /app/ 밖의 모든 요청을 백엔드로 넘긴다. 이 PC 에서만 접속되게 localhost 에만 연다.
export default defineConfig({
  base: "/app/",
  plugins: [react()],
  server: {
    host: "localhost",
    port: 5173,
    proxy: {
      "^/(?!app(/|$))": { target: "http://127.0.0.1:8000", changeOrigin: false },
    },
  },
  build: { outDir: "dist", sourcemap: false },
});
