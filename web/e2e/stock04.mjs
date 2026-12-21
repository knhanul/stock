// STOCK-04 저장공간 관리 화면 브라우저 시험(가짜 회원·가짜 키·합성 자료만, 실제 외부 호출 없음).
//   STOCKAPP_TEST_MYSQL56=127.0.0.1:33306:root:<시험용 암호> PYTHON=/tmp/v/bin/python node web/e2e/stock04.mjs [--shots <폴더>] [--port 8797]
// 시험 서버는 STOCK-03 것(web/e2e/stock03_server.py)을 쓰고, NAS 는 시험용 MySQL 5.6(docker) 임시 DB(web/e2e/stock04_prep.py)를 쓴다.
// 운영 NAS 주소를 넣지 않는다. STOCKAPP_TEST_MYSQL56 이 없으면 NAS 연결 화면 시험만 건너뛴다.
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
const SHOTS = path.resolve(ROOT, arg("--shots", "docs/stock-integration/screens/STOCK-04"));
const PORT = Number(arg("--port", "8797"));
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


const MY = process.env.STOCKAPP_TEST_MYSQL56 || "";
function prep(dir) {
  return JSON.parse(execFileSync(PY, [path.join(ROOT, "web/e2e/stock04_prep.py"), "prep", MY, dir], { env: env0 }).toString().trim().split("\n").pop());
}
function nasEnvFrom(spec, db) {
  const [host, port, user, ...pw] = spec.split(":");
  return { NAS_STOCK_DB_HOST: host, NAS_STOCK_DB_PORT: port, NAS_STOCK_DB_USER: user, NAS_STOCK_DB_PASSWORD: pw.join(":"), NAS_STOCK_DB_NAME: db };
}
function startServer(dir, port, extra) {
  return spawn(PY, [path.join(ROOT, "web/e2e/stock03_server.py"), dir, String(port)], { env: { ...env0, ...extra }, stdio: ["ignore", "ignore", "inherit"] });
}
const tabBtn = (page, name) => page.getByRole("tab", { name });

async function main() {
  fs.mkdirSync(SHOTS, { recursive: true });
  const browser = await chromium.launch();
  const errors = [];
  const shot = (page, n, full = false) => page.screenshot({ path: path.join(SHOTS, `${n}.jpg`), fullPage: full, type: "jpeg", quality: 80 });
  const procs = [];
  let dropDb = null;
  try {
    // ================= A. 시험용 NAS(MySQL 5.6) 연결
    if (!MY) {
      console.log("STOCKAPP_TEST_MYSQL56 미지정 — NAS 연결 화면 시험은 건너뜀(실패로 세지 않음)");
    } else {
      const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-s04-"));
      const info = prep(dir);
      seedYahoo(dir);
      dropDb = info.db;
      const nasEnv = nasEnvFrom(MY, info.db);
      const secrets = [...FAKE_SECRETS, nasEnv.NAS_STOCK_DB_PASSWORD];
      const calls = () => Number(fs.readFileSync(path.join(dir, "fake_calls.txt"), "utf8") || 0);
      procs.push(startServer(dir, PORT, nasEnv));
      const base = `http://127.0.0.1:${PORT}`;
      await up(base);
      const page = await newPage(browser, base, { cookie: cookieFor(ADMIN) }, errors);
      await page.goto(base + "/data");
      await page.locator(".snav a", { hasText: "저장공간 관리" }).first().waitFor();
      check("좌측 메뉴: 시스템 관리 > 저장공간 관리", true);
      check("좌측 메뉴: 품질 관리 > 데이터 보관정책(이용 가능)", await page.locator(".snav a", { hasText: "데이터 보관정책" }).count() > 0);
      await page.locator(".snav a", { hasText: "저장공간 관리" }).first().click();
      await page.waitForURL(/\/data\/storage/);
      await page.locator(".card", { hasText: "저장소별 현황" }).first().waitFor();
      let text = await page.locator("main, .main, body").first().innerText();
      check("화면 열기: NAS 확인 전에는 '확인 안 함'", text.includes("확인 안 함"));
      check("화면 열기: 외부 API 호출 0회", calls() === 0, `호출 ${calls()}`);
      // 지금 확인
      await tabBtn(page, "NAS 연결 상태").click();
      await page.getByRole("button", { name: "지금 확인" }).click();
      await page.getByRole("status").filter({ hasText: "연결 성공" }).waitFor({ timeout: 20000 });
      text = await page.locator("main, .main, body").first().innerText();
      check("NAS 연결 상태: 연결 성공·MySQL 5.6", /연결 성공\(MySQL 5\.6/.test(text));
      check("NAS 연결 상태: 금융데이터 스키마 1/1 적용됨", /적용됨\s*1\/1/.test(text), text.match(/금융데이터 스키마[^\n]*\n?[^\n]*/)?.[0]);
      check("NAS 연결 상태: 기존 표·신규 md_ 표 목록", text.includes("toss_bars_1m") && text.includes("md_daily") && text.includes("신규 md_"));
      check("NAS 연결 상태: 기준정보 62개 지표 등록(STOCK-05A 확장)", /지표 62개/.test(text), text.match(/지표 \d+개/)?.[0]);
      await shot(page, "05-nas-connected", true);
      await tabBtn(page, "통합 저장 현황").click();
      await page.locator(".card", { hasText: "저장소별 현황" }).first().waitFor();
      text = await page.locator("main, .main, body").first().innerText();
      check("통합 저장 현황: OVH SQLite·메모리 캐시·NAS 3개 저장소", ["OVH SQLite", "OVH 메모리 캐시", "NAS MySQL(nuni_stock)"].every((t) => text.includes(t)));
      check("통합 저장 현황: NAS 연결 정상", /NAS MySQL\(nuni_stock\)[\s\S]{0,200}정상/.test(text));
      check("통합 저장 현황: 데이터별 저장 위치(원본·임시·재수집)", text.includes("데이터별 저장 위치") && text.includes("재수집 가능"));
      await shot(page, "01-storage-overview");
      await tabBtn(page, "금융데이터 보유 현황").click();
      await page.locator(".card", { hasText: "금융데이터 보유 현황" }).last().waitFor();
      text = await page.locator("main, .main, body").first().innerText();
      check("보유 현황: WTI 보유(2026-12-14~2026-12-18 · 5건)", /WTI[\s\S]{0,200}2026-12-14~2026-12-18 · 5건[\s\S]{0,200}보유/.test(text));
      check("보유 현황: 금은 로컬 yahoo.db 보유(이관 전)", /금[\s\S]{0,300}yahoo\.db \(GC=F\)[\s\S]{0,200}OVH yahoo\.db\(이관 전\)/.test(text));
      check("보유 현황: 자료 없는 지표는 '기준정보만'", /코스피[\s\S]{0,200}기준정보만/.test(text));
      check("보유 현황: 핵심 15개 표시", (await page.locator("text=핵심").count()) >= 15);
      await shot(page, "02-holdings");
      await tabBtn(page, "데이터별 보관정책").click();
      await page.locator(".card", { hasText: "로컬 보관 기간을 줄일 때 영향" }).first().waitFor();
      text = await page.locator("main, .main, body").first().innerText();
      check("보관정책: 현재·권장 구분, 기존 설정값 표시", text.includes("toss_keep_1m_days=30") && text.includes("권장 로컬"));
      check("보관정책: 5거래일 영향(trend_ref)", text.includes("5거래일이면") && text.includes("REF_DAYS=20"));
      await shot(page, "03-retention");
      await tabBtn(page, "OVH 저장공간").click();
      await page.locator(".card", { hasText: "정리 후보" }).first().waitFor();
      text = await page.locator("main, .main, body").first().innerText();
      check("OVH 저장공간: 단계 기준 60/70/75/80", text.includes("60% ~ 70%") && text.includes("80% ~ 100%"));
      check("OVH 저장공간: 토스 1분봉 보유 3거래일", /toss\.db:toss_bars_1m\s+3/.test(text));
      check("OVH 저장공간: 자동 삭제 꺼짐·삭제 버튼 없음", text.includes("자동 삭제 꺼짐") && (await page.getByRole("button", { name: /삭제|VACUUM|정리 실행/ }).count()) === 0);
      check("OVH 저장공간: 논리 삭제·재사용·실제 회수 구분", ["논리적 삭제 가능", "SQLite 내부 재사용 공간", "실제 파일시스템 회수 가능"].every((t) => text.includes(t)));
      await shot(page, "04-ovh-storage", true);
      const all = await page.content();
      // 상단 바의 본인 회원 ID 툴팁(기존 기능)은 제외하고, 이 화면 본문(.storage)에 회원 ID 가 없는지 따로 본다
      const mainHtml = await page.locator(".storage").first().innerHTML();
      const leaked = [...secrets.filter((s) => s !== ADMIN && s !== MEMBER), dir].filter((s) => all.includes(s))
        .concat([ADMIN, MEMBER].filter((s) => mainHtml.includes(s)));
      check("화면 전체: 비밀번호·키·회원 ID 미표시", leaked.length === 0, leaked.map((s) => s.slice(0, 3) + "…").join(","));
      check("화면·NAS 확인: 외부 공급처 호출 0회", calls() === 0, `호출 ${calls()}`);
      // 직접 주소 /data/retention
      await page.goto(base + "/data/retention");
      await page.locator(".card", { hasText: "로컬 보관 기간을 줄일 때 영향" }).first().waitFor();
      check("/data/retention: 보관정책 탭으로 열림", await tabBtn(page, "데이터별 보관정책").getAttribute("aria-selected") === "true");
      // 진단 내려받기에 저장 요약
      const md = await (await page.request.get(base + "/api/data/system/export?format=md")).text();
      check("진단 Markdown: 저장공간·NAS 금융데이터 구역, 비밀 없음", md.includes("저장공간·NAS 금융데이터") && !secrets.some((s) => md.includes(s)));
      // 모바일
      const mob = await newPage(browser, base, { cookie: cookieFor(ADMIN), mobile: true }, errors);
      await mob.goto(base + "/data/storage?tab=holdings");
      await mob.locator(".card", { hasText: "금융데이터 보유 현황" }).last().waitFor();
      const over = await mob.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      check("모바일: 가로 넘침 없음(표는 표 안에서 스크롤)", over <= 2, `넘침 ${over}px`);
      await mob.locator(".card", { hasText: "금융데이터 보유 현황" }).last().scrollIntoViewIfNeeded();
      await shot(mob, "07-mobile");
      // 일반 회원
      const mem = await newPage(browser, base, { cookie: cookieFor(MEMBER) }, errors);
      await mem.goto(base + "/data/storage");
      await mem.getByText("데이터 관리는 관리자만 쓸 수 있습니다").waitFor();
      check("일반 회원: 저장공간 화면 차단", true);
      check("일반 회원: API 403·확인 403", (await mem.request.get(base + "/api/data/storage")).status() === 403
        && (await mem.request.post(base + "/api/data/storage/nas-check")).status() === 403);
      check("비로그인: API 401", (await fetch(base + "/api/data/storage")).status === 401);
    }

    // ================= B. NAS 에 닿지 않음(접속 거부)
    const dirB = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-s04b-"));
    const PB = PORT + 1;
    const nasB = { NAS_STOCK_DB_HOST: "127.0.0.1", NAS_STOCK_DB_PORT: "1", NAS_STOCK_DB_USER: "nuni_stock", NAS_STOCK_DB_PASSWORD: "e2e-nas-pw-FAKE", NAS_STOCK_DB_NAME: "nuni_stock" };
    procs.push(startServer(dirB, PB, nasB));
    const baseB = `http://127.0.0.1:${PB}`;
    await up(baseB);
    const pb = await newPage(browser, baseB, { cookie: cookieFor(ADMIN) }, errors);
    await pb.goto(baseB + "/data/storage?tab=nas");
    await pb.getByRole("button", { name: "지금 확인" }).click();
    await pb.getByRole("status").filter({ hasText: "연결 실패" }).waitFor({ timeout: 20000 });
    let tb = await pb.locator("main, .main, body").first().innerText();
    check("NAS 미연결: 연결 실패 표시(접속 실패)", /연결 실패: 접속 실패|연결 실패/.test(tb));
    check("NAS 미연결: 화면은 계속 동작(OVH 정보 표시)", (await (await pb.request.get(baseB + "/api/data/storage")).json()).data.local != null);
    await pb.getByRole("button", { name: "지금 확인" }).click();
    await pb.getByRole("status").filter({ hasText: "연결 실패" }).waitFor({ timeout: 20000 });
    await pb.waitForTimeout(300);
    tb = await pb.locator("main, .main, body").first().innerText();
    check("NAS 미연결: 연속 실패 후 쉬는 시간·버튼 비활성", tb.includes("초 뒤 다시 확인 가능") && await pb.getByRole("button", { name: "지금 확인" }).isDisabled());
    check("NAS 미연결: 비밀번호 미표시", !(await pb.content()).includes("e2e-nas-pw-FAKE"));
    await shot(pb, "06-nas-offline");
    const r429 = await pb.request.post(baseB + "/api/data/storage/nas-check");
    check("NAS 미연결: 쉬는 시간 중 확인 요청 429", r429.status() === 429, r429.status());
    // 미설정 서버(C)
    const dirC = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-s04c-"));
    procs.push(startServer(dirC, PB + 1, {}));
    const baseC = `http://127.0.0.1:${PB + 1}`;
    await up(baseC);
    const pc = await newPage(browser, baseC, { cookie: cookieFor(ADMIN) }, errors);
    await pc.goto(baseC + "/data/storage?tab=nas");
    await pc.getByText("NAS 접속 정보(NAS_STOCK_DB_*)가 설정되지 않았습니다").waitFor();
    check("NAS 미설정: 안내·지금 확인 비활성", await pc.getByRole("button", { name: "지금 확인" }).isDisabled());
    await shot(pc, "08-nas-not-configured");
    check("브라우저 오류 없음", errors.length === 0, errors.join(" | "));
  } finally {
    for (const p of procs) p.kill();
    await browser.close();
    if (dropDb) execFileSync(PY, [path.join(ROOT, "web/e2e/stock04_prep.py"), "drop", MY, dropDb], { env: env0 });
  }
  const bad = results.filter((r) => !r.ok);
  console.log(`\n결과 ${results.length - bad.length}/${results.length} 통과`);
  process.exit(bad.length ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
