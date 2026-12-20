// STOCK-03A 시스템 진단 화면 브라우저 시험(가짜 회원·가짜 키·합성 자료만, 실제 외부 호출 없음).
//   PYTHON=/tmp/v/bin/python node web/e2e/stock03a.mjs [--shots <폴더>] [--port 8796]
// 시험 서버는 STOCK-03 것(web/e2e/stock03_server.py)을 그대로 쓴다: 실시세 모드 + 누니 ID 로그인 + 관리자 설정, 외부 호출은 가짜 응답(호출 수 기록).
import { execFileSync, spawn } from "node:child_process";
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : d; };
const SHOTS = path.resolve(ROOT, arg("--shots", "docs/stock-integration/screens/STOCK-03A"));
const PORT = Number(arg("--port", "8796"));
const PY = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
const ADMIN = "0190f5a2-7c1e-7d3a-9b2f-1234567890ab";   // 가짜
const MEMBER = "0190f5a2-7c1e-7d3a-9b2f-0000000000aa";  // 가짜
const AUTH = { STOCKAPP_AUTH_MODE: "nuni_id", NUNI_ID_ISSUER: "https://id.example.test", NUNI_ID_CLIENT_ID: "stock-e2e",
  NUNI_ID_CLIENT_SECRET: "e2e-client-secret-not-real", STOCKAPP_SESSION_SECRET: "e2e-session-secret-not-real",
  STOCKAPP_ALLOWED_NUNI_SUBS: `${ADMIN},${MEMBER}`, STOCKAPP_COOKIE_SECURE: "0" };
const FAKE_SECRETS = ["E2EFAKEECOSKEY", "E2Efake+key/abc=", "E2E-FAKE-KIS-KEY", "e2e-client-secret-not-real", "e2e-session-secret-not-real", ADMIN, MEMBER];

const results = [];
function check(name, ok, detail = "") {
  results.push({ name, ok: !!ok });
  console.log(`${ok ? "통과" : "실패"}  ${name}${detail ? ` — ${String(detail).slice(0, 200)}` : ""}`);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const env0 = { ...process.env, PYTHONPATH: path.join(ROOT, "src") };

async function up(base) {
  for (let i = 0; i < 200; i++) {
    try { if ((await fetch(base + "/api/health")).ok) return; } catch { /* 대기 */ }
    await sleep(200);
  }
  throw new Error("서버가 뜨지 않음 " + base);
}
function cookieFor(sub) {
  const code = "import json,sys; from stockapp import auth; e=json.loads(sys.argv[1]); print(auth.new_session(sys.argv[2], '시험 회원', auth.config(e)))";
  return execFileSync(PY, ["-c", code, JSON.stringify(AUTH), sub], { env: env0 }).toString().trim();
}
function seedYahoo(dir) {
  // 가짜 원자재 2건(야후 호출 없음): 진단이 건수·기간·NULL 을 읽는지 보기 위함
  const code = "import sys,time; from stockapp.yahoo import YahooStore; y=YahooStore(sys.argv[1]+'/yahoo.db'); "
    + "y.save('GC=F',[{'date':'2026-12-17','open':1,'high':2,'low':1,'close':1.5,'volume':None},{'date':'2026-12-18','open':1,'high':2,'low':1,'close':1.6,'volume':5}],{'currency':'USD'},'1y',int(time.time()))";
  execFileSync(PY, ["-c", code, dir], { env: env0 });
}
async function newPage(browser, base, { w = 1440, h = 900, cookie, mobile = false } = {}, errors) {
  const ctx = await browser.newContext(mobile ? { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true }
    : { viewport: { width: w, height: h }, deviceScaleFactor: 2 });
  if (cookie) await ctx.addCookies([{ name: "stock_session", value: cookie, url: base }]);
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error" && !/40[0-9]|429/.test(m.text())) errors.push(m.text()); });
  return page;
}

async function main() {
  fs.mkdirSync(SHOTS, { recursive: true });
  const browser = await chromium.launch();
  const errors = [];
  const shot = (page, n, full = false) => page.screenshot({ path: path.join(SHOTS, `${n}.jpg`), fullPage: full, type: "jpeg", quality: 80 });
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-s03a-"));
  seedYahoo(dir);
  const calls = () => Number(fs.readFileSync(path.join(dir, "fake_calls.txt"), "utf8") || 0);
  const srv = spawn(PY, [path.join(ROOT, "web/e2e/stock03_server.py"), dir, String(PORT)], { env: env0, stdio: ["ignore", "ignore", "inherit"] });
  const base = `http://127.0.0.1:${PORT}`;
  try {
    await up(base);
    // ---------------- 관리자
    const page = await newPage(browser, base, { cookie: cookieFor(ADMIN) }, errors);
    await page.goto(base + "/data");
    await page.locator(".snav a", { hasText: "시스템 진단" }).first().waitFor();
    check("좌측 메뉴: 데이터 관리 > 시스템 관리 > 시스템 진단", await page.locator(".snav a", { hasText: "시스템 진단" }).count() > 0);
    await page.locator(".snav a", { hasText: "시스템 진단" }).first().click();
    await page.waitForURL(/\/data\/system/);
    await page.locator(".card", { hasText: "애플리케이션" }).first().waitFor();
    const text = await page.locator("main, .main, body").first().innerText();
    for (const t of ["애플리케이션", "서버 자원", "운영 DB", "기존 SQLite 데이터", "야후 원자재 저장 현황", "수집기·워커", "공급처 상태", "PostgreSQL 도입 준비", "NAS 연동 준비", "관리자 엄격 모드 영향", "확인 필요 항목"]) {
      check(`진단 화면 구역: ${t}`, text.includes(t));
    }
    check("진단 화면: 컨테이너·호스트 구분 문구", text.includes("호스트 전체") || text.includes("호스트 디스크"));
    check("진단 화면: 005_provider_hub 적용 표시", text.includes("005_provider_hub.sql") && text.includes("적용됨"));
    check("진단 화면: 야후 금 2건", /GC=F[\s\S]{0,40}금[\s\S]{0,20}2/.test(text));
    check("진단 화면: 토스 워커 기록 정상", /토스 워커\(story-stock-toss\)\s+정상/.test(text));
    check("진단 화면: NAS 미설정이면 연결 확인 버튼 비활성", await page.getByRole("button", { name: "NAS 연결 확인" }).isDisabled());
    check("진단 화면 열기: 외부 API 호출 0회", calls() === 0, `호출 ${calls()}`);
    check("진단 화면: 비밀값·회원 ID 미표시", !FAKE_SECRETS.some((s) => text.includes(s)) && !text.includes(dir));
    await shot(page, "01-sysdiag-top");
    await shot(page, "02-sysdiag-full", true);
    // 내려받기
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Markdown 내려받기" }).click()]);
    const mdPath = path.join(dir, "dl.md");
    await dl.saveAs(mdPath);
    const md = fs.readFileSync(mdPath, "utf8");
    check("내려받기 Markdown: 파일 이름·제목", /stockapp-sysdiag-\d{8}-\d{6}\.md/.test(dl.suggestedFilename()) && md.startsWith("# 이야기가 있는 스톡 시스템 진단"), dl.suggestedFilename());
    const rj = await page.request.get(base + "/api/data/system/export?format=json");
    const js = await rj.text();
    check("내려받기 JSON: 200·형식", rj.status() === 200 && JSON.parse(js).app && JSON.parse(js).todo, rj.status());
    check("내려받기: 비밀값·회원 ID·서버 경로 없음", !FAKE_SECRETS.some((s) => md.includes(s) || js.includes(s)) && !md.includes(dir) && !js.includes(dir));
    check("내려받기: 외부 API 호출 0회", calls() === 0, `호출 ${calls()}`);
    // 모바일
    const mob = await newPage(browser, base, { cookie: cookieFor(ADMIN), mobile: true }, errors);
    await mob.goto(base + "/data/system");
    await mob.locator(".card", { hasText: "애플리케이션" }).first().waitFor();
    const over = await mob.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check("모바일: 가로 넘침 없음(표는 표 안에서 스크롤)", over <= 2, `넘침 ${over}px`);
    await shot(mob, "03-sysdiag-mobile");
    // ---------------- 일반 회원·비로그인
    const mem = await newPage(browser, base, { cookie: cookieFor(MEMBER) }, errors);
    await mem.goto(base + "/data/system");
    await mem.getByText("데이터 관리는 관리자만 쓸 수 있습니다").waitFor();
    check("일반 회원: 진단 화면 차단 안내", true);
    check("일반 회원: 진단 API 403", (await mem.request.get(base + "/api/data/system")).status() === 403);
    check("일반 회원: 내려받기 403", (await mem.request.get(base + "/api/data/system/export?format=json")).status() === 403);
    await shot(mem, "04-sysdiag-member-denied");
    const anon = await fetch(base + "/api/data/system");
    check("비로그인: 진단 API 401", anon.status === 401);
    check("브라우저 오류 없음", errors.length === 0, errors.join(" | "));
  } finally {
    srv.kill();
    await browser.close();
  }
  const bad = results.filter((r) => !r.ok);
  console.log(`\n결과 ${results.length - bad.length}/${results.length} 통과`);
  process.exit(bad.length ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
