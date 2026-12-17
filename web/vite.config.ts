import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 빌드 결과는 파이썬 패키지 안(src/stockapp/web/static)으로 넣어 'stockapp serve' 하나로 화면을 띄운다.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../src/stockapp/web/static", emptyOutDir: true, chunkSizeWarningLimit: 800 },
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
});
