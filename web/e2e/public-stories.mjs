// 비로그인 시장 이야기 조회 시험(합성 서버 전용).
// PYTHON=python node web/e2e/public-stories.mjs
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const PORT = Number(process.env.PORT || 8836);
const BASE = `http://127.0.0.1:${PORT}`;
const PY = process.env.PYTHON || "python3";
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "public-stories-"));
const env = { ...process.env, PYTHONPATH: path.join(ROOT, "src"), STOCKAPP_MODE: "synthetic" };
const authEnv = { ...env, STOCKAPP_AUTH_MODE: "nuni_id", STOCKAPP_PUBLIC_READ: "1", NUNI_ID_ISSUER: "https://id.example", NUNI_ID_CLIENT_ID: "ux",
  NUNI_ID_CLIENT_SECRET: "test-only-not-real", NUNI_ID_REDIRECT_URI: `${BASE}/auth/nuni/callback`,
  STOCKAPP_ALLOWED_NUNI_SUBS: "11111111-1111-4111-8111-111111111111", STOCKAPP_COOKIE_SECURE: "0" };
let srv, browser;
try {
  execFileSync(PY, [path.join(ROOT, "web/e2e/ux_home_fixture.py"), dir], { env, stdio: "ignore" });
  srv = spawn(PY, ["-m", "stockapp", "serve", "--data-dir", dir, "--port", String(PORT)], { env: authEnv, stdio: "ignore" });
  let ready = false;
  for (let i = 0; i < 150; i++) {
    try { if ((await fetch(BASE + "/api/health")).ok) { ready = true; break; } } catch { /* 시작 대기 */ }
    await new Promise((r) => setTimeout(r, 200));
  }
  assert(ready, "합성 서버 시작 실패");
  assert.equal((await (await fetch(BASE + "/api/auth/me")).json()).guest, true);
  browser = await chromium.launch();
  const errors = [];
  for (const mobile of [false, true]) {
    const context = await browser.newContext(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
    const p = await context.newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("response", (r) => {
      if (new URL(r.url()).pathname.startsWith("/api/") && r.status() >= 400) errors.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`);
    });
    const pages = mobile ? ["/m", "/m/story", "/m/calendar", "/m/similar", "/m/events", "/m/archive"] : ["/home", "/stories", "/stories/calendar", "/stories/similar", "/stories/events", "/stories/archive"];
    for (const url of pages) {
      await p.goto(BASE + url);
      await p.waitForLoadState("networkidle");
      await p.waitForTimeout(200);
      const text = await p.locator("#main").innerText();
      assert(text.trim().length > 0, url);
      assert(!text.includes("로그인한 회원에게만") && !text.includes("내용은 로그인하면"), url);
      for (const name of ["새 자료로 다시 만들기", "이 시점의 이야기 만들기", "이날 사건 조사 요청", "분석 실행", "계산하기", "다시 계산"]) {
        assert.equal(await p.getByRole("button", { name, exact: true }).count(), 0, `${url}: ${name}`);
      }
      if (!mobile && url === "/stories") {
        for (const sub of ["/stories/calendar", "/stories/similar", "/stories/events", "/stories/archive"]) {
          assert(await p.locator(`a[href^="${sub}"]`).count() > 0, `메뉴 없음: ${sub}`);
        }
      }
      console.log(`통과: ${url}`);
    }
    await context.close();
  }
  for (const url of ["/api/market-stories/build", "/api/market-stories/research", "/api/market-analysis/run"]) {
    const r = await fetch(BASE + url, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    assert.equal(r.status, 403, url);
  }
  assert.deepEqual(errors, []);
  console.log("통과: 비로그인 쓰기 차단 및 화면 오류 없음");
} finally {
  if (browser) await browser.close();
  if (srv) {
    srv.kill();
    await new Promise((r) => srv.exitCode !== null ? r() : srv.once("exit", r));
  }
  fs.rmSync(dir, { recursive: true, force: true });
}
