// STOCK-05A /data/extract 확장 브라우저 시험: 지표·연결 기준 집계, 수집 대상 현황·NAS 적재 준비, 마지막 성공·최근 시도 열,
// 위기 구간 표본 선택, 한투 업종코드 후보 입력 검사, 후보 MD/JSON 내려받기, 권한(가짜 회원·가짜 키·가짜 응답만, 실제 외부 호출 없음).
//   PYTHON=/tmp/v/bin/python node web/e2e/stock05a.mjs [--shots <폴더>] [--port 8806]
// 시험 서버: web/e2e/stock05_server.py(외부 응답은 tests/test_stock05_extract.py 의 가짜 World, 서버 허용 목록은 그대로 거침).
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
const SHOTS = path.resolve(ROOT, arg("--shots", "docs/stock-integration/screens/STOCK-05A"));
const PORT = Number(arg("--port", "8806"));
const PY = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
const ADMIN = "0190f5a2-7c1e-7d3a-9b2f-1234567890ab";   // 가짜
const MEMBER = "0190f5a2-7c1e-7d3a-9b2f-0000000000aa";  // 가짜
const AUTH = { STOCKAPP_AUTH_MODE: "nuni_id", NUNI_ID_ISSUER: "https://id.example.test", NUNI_ID_CLIENT_ID: "stock-e2e",
  NUNI_ID_CLIENT_SECRET: "e2e-client-secret-not-real", STOCKAPP_SESSION_SECRET: "e2e-session-secret-not-real",
  STOCKAPP_ALLOWED_NUNI_SUBS: `${ADMIN},${MEMBER}`, STOCKAPP_COOKIE_SECURE: "0" };
const SECRETS = ["E2EFAKEECOSKEY", "E2Efake+key/abc=", "E2Efake%2Bkey", "E2E-FAKE-KIS-KEY", "E2E-FAKE-KIS-SECRET", "e2efake0123456789abcdef012345678",
  "TOKEN-E05-KIS", "e2e-client-secret-not-real", "e2e-session-secret-not-real"];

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
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-s05a-"));
  const proc = spawn(PY, [path.join(ROOT, "web/e2e/stock05_server.py"), dir, String(PORT)], { env: env0, stdio: ["ignore", "ignore", "inherit"] });
  const calls = () => { try { return Number(fs.readFileSync(path.join(dir, "fake_calls.txt"), "utf8") || 0); } catch { return 0; } };
  const base = `http://127.0.0.1:${PORT}`;
  try {
    await up(base);
    const page = await newPage(browser, base, { cookie: cookieFor(ADMIN) }, errors);
    await page.goto(base + "/data/extract");
    await page.locator(".card", { hasText: "추출 조건" }).first().waitFor();
    let text = await page.locator("body").innerText();
    // 3-4 집계: 지표 기준·연결 기준 분리
    check("집계: 표준 지표 62", /표준 지표\s*62/.test(text), text.match(/표준 지표\s*\d+/)?.[0]);
    const links = Number(text.match(/공급처 연결\s*(\d+)/)?.[1] || 0);
    check("집계: 공급처 연결(연결 기준) > 표준 지표", links > 62, `연결 ${links}`);
    check("집계: 일곱 칸(수신·보유·복수·사용 가능·미확보)", ["실제 수신 지표", "기존 자료 보유 지표", "복수 공급처 확인 지표", "사용 가능 고유 지표", "미확보 지표"].every((t) => text.includes(t)));
    check("집계: 산정 기준 표시(지표 기준/연결 기준)", text.includes("지표 기준") && text.includes("연결 기준"));
    check("요약: 실패 칸 이름이 '실제 호출 실패'(미등록은 실패 아님)", text.includes("최근 실제 호출 실패") && !text.includes("최근 검증 실패"));
    // 검증 안 한 것을 성공으로 표시하지 않음
    check("검증 전 항목을 성공으로 표시 안 함", !(await page.locator(".extract-pick").innerText()).includes("실제 수신 성공"));
    check("화면 열기: 외부 호출 0회", calls() === 0, `호출 ${calls()}`);
    // 수집 대상 현황
    await page.getByRole("button", { name: "현황 보기" }).click();
    const cand = page.locator(".card", { hasText: "수집 대상 현황" }).first();
    await cand.locator("table").waitFor();
    text = await cand.innerText();
    check("현황: 열(주·보조 공급처·수신 상태·DB 보유·장기 저장·NAS 적재·미확인 사유)", ["주 · 보조 공급처", "수신 상태", "DB 보유 기간", "장기 저장", "NAS 적재", "미확인 사유"].every((t) => text.includes(t)));
    check("현황: READY 기준 문구(실제 API 수신만으로 READY 아님)", text.includes("실제 API 수신만으로 READY 로 정하지 않음"));
    check("현황: 준비 상태 7종 집계", ["READY", "NEED_CREDENTIAL", "NEED_PERMISSION", "NEED_IMPLEMENTATION", "NEED_VERIFICATION", "STORAGE_REVIEW", "UNAVAILABLE"].every((t) => text.includes(t)));
    const groupSel = cand.locator("label", { hasText: "분류" }).locator("select");
    const opts = await groupSel.locator("option").allInnerTexts();
    check("현황 필터: 분류 8종", ["국내 시장", "해외 시장", "원자재", "환율", "금리", "경제통계", "투자자 수급", "자체 계산"].every((t) => opts.includes(t)), opts.join(","));
    await groupSel.selectOption({ label: "투자자 수급" });
    text = await cand.innerText();
    check("현황 필터: 투자자 수급(외국인 순매수·조사 항목)", text.includes("외국인") && text.includes("조사"), text.match(/\d+개/)?.[0]);
    await shot(page, "01-candidates-flow");
    await groupSel.selectOption({ label: "자체 계산" });
    text = await cand.innerText();
    check("현황 필터: 자체 계산 항목 표시", /\d+개/.test(text) && !text.includes("조건에 맞는 지표가 없습니다"), text.match(/\d+개/)?.[0]);
    await groupSel.selectOption({ label: "전체" });
    await cand.getByLabel("NAS 적재 가능(READY)만").check();
    text = await cand.innerText();
    check("현황 필터: READY 만(시험 DB 는 0개 — 수신만으로 READY 아님)", text.includes("조건에 맞는 지표가 없습니다"));
    await cand.getByLabel("NAS 적재 가능(READY)만").uncheck();
    await cand.getByLabel("핵심 지표만").check();
    await cand.getByLabel("미확보만").check();
    text = await cand.innerText();
    check("현황 필터: 핵심·미확보", /\d+개/.test(text));
    await cand.getByLabel("핵심 지표만").uncheck();
    await cand.getByLabel("미확보만").uncheck();
    check("현황 보기: 외부 호출 0회", calls() === 0, `호출 ${calls()}`);
    // 내려받기
    const md = await page.request.get(base + "/api/data/extract/candidates/export?format=md");
    const mdText = await md.text();
    check("후보 MD 내려받기(첨부 파일명 stock-06-candidates-*)", md.status() === 200 && /stock-06-candidates-\d{8}-\d{6}\.md/.test(md.headers()["content-disposition"] || "") && mdText.includes("READY"));
    const js = await page.request.get(base + "/api/data/extract/candidates/export?format=json");
    let parsed = null;
    try { parsed = JSON.parse(await js.text()); } catch { parsed = null; }
    check("후보 JSON 내려받기(전체 목록, 잘림 없음)", js.status() === 200 && parsed && parsed.items.length >= 62);
    check("내려받기에 비밀값 없음", SECRETS.every((s) => !mdText.includes(s) && !JSON.stringify(parsed).includes(s)));
    // 실행 → 마지막 성공·최근 시도
    await page.getByLabel("지표 검색").fill("DGS10");
    const row = page.locator(".extract-pick tr", { hasText: "DGS10" }).first();
    await row.locator("input[type=checkbox]").check();
    await page.getByRole("button", { name: /실행 계획 보기/ }).click();
    await page.locator(".extract-plan").waitFor();
    await page.getByRole("button", { name: "실행", exact: true }).click();
    await page.locator(".card", { hasText: "실행 결과" }).filter({ hasText: /· 완료 ·/ }).first().waitFor({ timeout: 60000 });
    await page.locator(".extract-pick tr", { hasText: "DGS10" }).first().filter({ hasText: "실제 수신 성공" }).waitFor({ timeout: 15000 });
    text = await page.locator(".extract-pick tr", { hasText: "DGS10" }).first().innerText();
    check("실행 후: 검증 상태 '실제 수신 성공' + 마지막 성공 시각", text.includes("실제 수신 성공") && /성공 \d{4}-\d{2}-\d{2}/.test(text), text.replace(/\s+/g, " "));
    await shot(page, "02-verify-columns");
    await page.getByLabel("지표 검색").fill("");
    // 위기 구간 표본
    const modeSel = page.locator("label", { hasText: "조회 방식" }).locator("select");
    await modeSel.selectOption("range");
    const ps = page.locator("label", { hasText: "탐색 표본" }).locator("select");
    check("범위 탐색: 탐색 표본 선택(기본·위기·전체)", (await ps.locator("option").count()) === 3);
    await ps.selectOption("crisis");
    text = await page.locator("body").innerText();
    check("위기 구간 안내(2008·2011·2015·2018·2020)", ["2008", "2011", "2015", "2018", "2020"].every((y) => text.includes(y)) && text.includes("전체 이력 수집이 아닙니다"));
    await modeSel.selectOption("external");
    // 한투 업종코드 후보 입력 검사
    const kin = page.locator("label", { hasText: "한투 국내 업종코드 후보" }).locator("input");
    await kin.fill("12a");
    check("업종코드: 4자리 숫자 아니면 추가 불가", await page.getByRole("button", { name: "후보 추가" }).isDisabled() && (await page.locator("body").innerText()).includes("숫자 4자리만"));
    await kin.fill("0002");
    check("업종코드: 4자리면 추가 가능", await page.getByRole("button", { name: "후보 추가" }).isEnabled());
    await page.getByRole("button", { name: "후보 추가" }).click();
    text = await page.locator("body").innerText();
    check("업종코드 후보 표시", /후보: 0002/.test(text));
    const callsBefore = calls();
    await page.getByRole("button", { name: /실행 계획 보기/ }).click();
    await page.locator(".extract-plan").waitFor();
    check("업종코드 후보: 계획 보기 외부 호출 0", calls() === callsBefore);
    const bad = await page.request.post(base + "/api/data/extract/run", { data: { kis_index: ["00002"] } });
    check("API: 잘못된 업종코드 400", bad.status() === 400);
    const bad2 = await page.request.post(base + "/api/data/extract/run", { data: { ecos: [{ table: "404Y014", item: "**AA", cycle: "M" }] } });
    check("API: 잘못된 ECOS 항목(**AA) 400", bad2.status() === 400);
    // 모바일
    const mob = await newPage(browser, base, { cookie: cookieFor(ADMIN), mobile: true }, errors);
    await mob.goto(base + "/data/extract");
    await mob.locator(".card", { hasText: "추출 조건" }).first().waitFor();
    await mob.getByRole("button", { name: "현황 보기" }).click();
    await mob.locator(".card", { hasText: "수집 대상 현황" }).first().locator("table").waitFor();
    const over = await mob.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check("모바일: 가로 넘침 없음(현황 열린 상태)", over <= 2, `넘침 ${over}px`);
    await shot(mob, "03-mobile");
    // 권한
    const mem = await newPage(browser, base, { cookie: cookieFor(MEMBER) }, errors);
    await mem.goto(base + "/data/extract");
    await mem.getByText("데이터 관리는 관리자만 쓸 수 있습니다").waitFor();
    check("일반 회원: 화면 차단", true);
    check("일반 회원: 후보 API 403", (await mem.request.get(base + "/api/data/extract/candidates")).status() === 403
      && (await mem.request.get(base + "/api/data/extract/candidates/export?format=json")).status() === 403);
    check("비로그인: 후보 API 401", (await fetch(base + "/api/data/extract/candidates")).status === 401);
    check("브라우저 오류 없음", errors.length === 0, errors.join(" | "));
  } finally {
    proc.kill();
    await browser.close();
  }
  const bad = results.filter((r) => !r.ok);
  console.log(`\n결과 ${results.length - bad.length}/${results.length} 통과`);
  process.exit(bad.length ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
