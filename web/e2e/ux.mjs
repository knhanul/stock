// UX 개편 단계별 브라우저 검증(합성 전용). 서버를 임시 자료 폴더로 띄워 화면을 실제로 조작한다.
//   node web/e2e/ux.mjs [--shots docs/ux/screens] [--port 8798] [--only UX-01,UX-02]
// 각 단계 완료 기준을 그대로 확인하고 결과를 <shots>/ux-result.json에 남긴다.
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : d; };
const SHOTS = path.resolve(ROOT, arg("--shots", "docs/ux/screens"));
const PORT = Number(arg("--port", "8798"));
const ONLY = (arg("--only", "") || "").split(",").filter(Boolean);
const BASE = `http://127.0.0.1:${PORT}`;
const PY = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");

const results = [];
let stage = "";
function check(name, ok, detail = "") {
  results.push({ stage, name, ok: !!ok, detail: String(detail).slice(0, 300) });
  console.log(`${ok ? "통과" : "실패"}  [${stage}] ${name}${detail ? ` — ${String(detail).slice(0, 200)}` : ""}`);
}
const want = (s) => !ONLY.length || ONLY.includes(s);

async function waitHealth() {
  for (let i = 0; i < 150; i++) {
    try { const r = await fetch(`${BASE}/api/health`); if (r.ok) return; } catch { /* 대기 */ }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error("서버가 뜨지 않음");
}
export const post = (u, body) => fetch(BASE + u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());
export const get = (u) => fetch(BASE + u).then((r) => r.json());

const STAGES = [];
export function stageDef(name, fn) { STAGES.push([name, fn]); }

async function main() {
  fs.mkdirSync(SHOTS, { recursive: true });
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-ux-"));
  const env = { ...process.env, PYTHONPATH: path.join(ROOT, "src"), STOCKAPP_LIVE_START_HHMM: "09:20", STOCKAPP_LIVE_SPEED: "1" };
  const srv = spawn(PY, ["-m", "stockapp", "serve", "--data-dir", dataDir, "--port", String(PORT)], { env, stdio: ["ignore", "ignore", "inherit"] });
  let browser;
  try {
    await waitHealth();
    await post("/api/clock", { action: "set", t: "10:30" });
    await post("/api/clock", { action: "pause" });
    browser = await chromium.launch();
    const mods = await import("./ux-stages.mjs");
    for (const [name, fn] of mods.STAGES) {
      if (!want(name)) continue;
      stage = name;
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
      await ctx.addInitScript(() => localStorage.setItem("stockapp.ui", "pc")); // 좁은 폭에서도 PC 화면을 시험한다(스마트폰 화면은 mobile.mjs)
      const page = await ctx.newPage();
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => { if (m.type() === "error" && !/409|404|400/.test(m.text()) && !(globalThis.__uxExpect500 && /500/.test(m.text()))) errors.push(m.text()); });
      const shot = (n, full = true) => page.screenshot({ path: path.join(SHOTS, `${n}.jpg`), fullPage: full, type: "jpeg", quality: 80 });
      try {
        await fn({ page, ctx, browser, BASE, check, shot, post, get, url: () => new URL(page.url()) });
      } catch (e) {
        check("단계 실행 중 예외 없음", false, e.message.split("\n")[0]);
      }
      check("브라우저 오류 없음", errors.length === 0, errors.slice(0, 3).join(" | "));
      await ctx.close();
    }
  } finally {
    if (browser) await browser.close();
    srv.kill("SIGTERM");
    const ok = results.filter((r) => r.ok).length;
    fs.writeFileSync(path.join(SHOTS, "ux-result.json"), JSON.stringify({ when: new Date().toISOString(), passed: ok, total: results.length, results }, null, 1));
    console.log(`\n결과: ${ok}/${results.length} 통과`);
    process.exitCode = ok === results.length ? 0 : 1;
  }
}
main().catch((e) => { console.error(e); process.exitCode = 2; });
