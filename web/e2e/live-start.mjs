// 새 화면·로그인 시작 시점과 명시적 과거 주소 확인. 운영 서버나 DB를 쓰지 않는다.
// 실행: node web/e2e/live-start.mjs (playwright 필요)
import assert from "node:assert/strict";
import http from "node:http";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { build } from "../node_modules/esbuild/lib/main.js";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const entry = `
import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { SelProvider, useSel } from "./src/ctx";
import { loginNext } from "./src/loginContext";
import { logout, goLogin } from "./src/api";
function View() {
  const c = useSel();
  window.ctx = { sel: c.sel, go: c.go, set: c.set, loginNext, logout, goLogin };
  return <pre id="sel">{JSON.stringify(c.sel)}</pre>;
}
createRoot(document.getElementById("root")).render(<React.StrictMode><BrowserRouter><SelProvider><View /></SelProvider></BrowserRouter></React.StrictMode>);
`;
const out = await build({
  stdin: { contents: entry, resolveDir: WEB, loader: "tsx" },
  bundle: true, write: false, format: "iife", jsx: "automatic",
  define: { "process.env.NODE_ENV": '"production"' },
});
const server = http.createServer((req, res) => {
  if (req.url === "/bundle.js") {
    res.setHeader("Content-Type", "text/javascript");
    res.end(out.outputFiles[0].text);
  } else if (req.url === "/api/health") {
    res.setHeader("Content-Type", "application/json");
    res.end('{"origin":"live"}');
  } else if (req.url === "/api/auth/logout") {
    res.setHeader("Content-Type", "application/json");
    res.end('{"redirect":"/"}');
  } else {
    res.setHeader("Content-Type", "text/html");
    res.end('<div id="root"></div><script src="/bundle.js"></script>');
  }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}`;
const picks = { theme: "T04", symbol: "900402", sid: "builtin:orb5", v: "2" };
const stale = { mode: "replay", date: "2026-12-17", t: "09:30", ...picks };
let browser;
try {
  browser = await chromium.launch();
  const context = await browser.newContext();
  const p = await context.newPage();
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  const open = async (url) => {
    await p.goto(base + url);
    await p.waitForFunction(() => !!window.ctx);
    await p.waitForTimeout(50);
  };
  const sel = () => p.evaluate(() => window.ctx.sel);
  const saved = () => p.evaluate(() => JSON.parse(localStorage.getItem("stockapp.sel")));
  const seed = () => p.evaluate((v) => {
    localStorage.setItem("stockapp.sel", JSON.stringify(v));
    localStorage.setItem("other.preference", "keep");
  }, stale);

  await open("/home");
  for (const url of ["/home", "/market"]) {
    await seed();
    await open(url);
    assert.deepEqual(await sel(), url === "/home" ? { mode: "live" } : { mode: "live", ...picks });
    assert.deepEqual(await saved(), picks);
    assert.equal(await p.evaluate(() => localStorage.getItem("other.preference")), "keep");
  }
  console.log("통과: 저장된 과거 시점을 무시하고 최신으로 열며 다른 선택은 유지");

  for (const mode of ["replay", "fixed"]) {
    await seed();
    await open(`/market?mode=${mode}&date=2026-12-17&t=09:30&symbol=900402`);
    const expected = { mode, date: "2026-12-17", t: "09:30", symbol: "900402" };
    assert.deepEqual(await sel(), expected);
    assert.deepEqual(await saved(), { symbol: "900402" });
    await p.reload();
    await p.waitForFunction(() => !!window.ctx);
    assert.deepEqual(await sel(), expected);
    await p.evaluate(() => window.ctx.go("/home"));
    await p.waitForFunction(() => location.pathname === "/home");
    assert.equal((await sel()).mode, mode);
    await p.evaluate(() => window.ctx.go("/watch"));
    await p.waitForFunction(() => location.pathname === "/watch");
    assert.deepEqual(await sel(), expected);
    assert.deepEqual(await saved(), { symbol: "900402" });
  }
  console.log("통과: 명시적 주소·새로고침·같은 탭 이동은 과거 시점 유지, 저장하지 않음");

  await seed();
  const fresh = await context.newPage();
  await fresh.goto(base + "/market");
  await fresh.waitForFunction(() => !!window.ctx);
  assert.deepEqual(await fresh.evaluate(() => window.ctx.sel), { mode: "live", ...picks });
  await fresh.close();
  console.log("통과: 새 탭은 최신으로 열림");

  const cases = [
    ["/market?mode=replay&date=2026-12-17&t=09:30&symbol=900402", "/market?symbol=900402"],
    ["/stories?sd=2026-12-17&sp=post&id=3", "/stories"],
    ["/stories/calendar?cd=2026-12-17&sid=X&view=month", "/stories/calendar?view=month"],
    ["/replay?mode=replay&date=2026-12-17&t=09:30", "/market"],
    ["/watch?watch_id=5", "/watch?watch_id=5"],
  ];
  for (const [a, b] of cases) assert.equal(await p.evaluate((x) => window.ctx.loginNext(x), a), b);

  await open("/market?mode=fixed&date=2026-12-17&t=09:30&symbol=900402");
  await p.evaluate(() => window.ctx.goLogin());
  await p.waitForURL((u) => u.pathname === "/auth/nuni/login");
  assert.equal(new URL(p.url()).searchParams.get("next"), "/market?symbol=900402");

  await open("/home");
  await seed();
  await p.evaluate(() => window.ctx.logout());
  await p.waitForURL(base + "/");
  assert.deepEqual(await saved(), picks);
  console.log("통과: 로그인·로그아웃 시 과거 시점 제거");
  assert.deepEqual(errors, []);
} finally {
  if (browser) await browser.close();
  await new Promise((r) => server.close(r));
}
