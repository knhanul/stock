// STOCK-03 데이터 공급처·인증정보 통합 관리 브라우저 시험(가짜 인증정보·가짜 공급처 응답만, 실제 외부 호출 없음).
//   node web/e2e/stock03.mjs [--shots <폴더>] [--port 8794]
// A. 시험 서버(web/e2e/stock03_server.py): 실시세 모드 + 누니 ID 로그인 + 관리자 설정, 외부 호출은 가짜 응답(호출 수를 파일에 기록)
// B. 로그인 없는 합성 서버: 투자 분석 회귀, 외부 연결 차단 확인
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
const SHOTS = path.resolve(ROOT, arg("--shots", "docs/stock-integration/screens/STOCK-03"));
const PORT0 = Number(arg("--port", "8794"));
const PY = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
const ADMIN = "0190f5a2-7c1e-7d3a-9b2f-1234567890ab";   // 가짜
const MEMBER = "0190f5a2-7c1e-7d3a-9b2f-0000000000aa";  // 가짜
const AUTH = { STOCKAPP_AUTH_MODE: "nuni_id", NUNI_ID_ISSUER: "https://id.example.test", NUNI_ID_CLIENT_ID: "stock-e2e",
  NUNI_ID_CLIENT_SECRET: "e2e-client-secret-not-real", STOCKAPP_SESSION_SECRET: "e2e-session-secret-not-real",
  STOCKAPP_ALLOWED_NUNI_SUBS: `${ADMIN},${MEMBER}`, STOCKAPP_COOKIE_SECURE: "0" };
const FRED_GOOD = "abcdef0123456789abcdef0123456789";   // 가짜
const FRED_BAD = "bad0000000000000000000000000000x";     // 가짜(가짜 서버가 400 으로 답함)

const results = [];
function check(name, ok, detail = "") {
  results.push({ name, ok: !!ok, detail: String(detail).slice(0, 300) });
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
async function newPage(browser, base, { w = 1440, h = 900, cookie } = {}, errors) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 2 });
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
  // ------------------------------------------------------------------ A
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-s03-"));
  const calls = () => Number(fs.readFileSync(path.join(dir, "fake_calls.txt"), "utf8") || 0);
  const srv = spawn(PY, [path.join(ROOT, "web/e2e/stock03_server.py"), dir, String(PORT0)], { env: env0, stdio: ["ignore", "ignore", "inherit"] });
  const base = `http://127.0.0.1:${PORT0}`;
  try {
    await up(base);
    const admin = cookieFor(ADMIN);
    const page = await newPage(browser, base, { cookie: admin }, errors);
    const reqs = [];
    page.on("request", (r) => reqs.push(new URL(r.url()).pathname));

    // 대시보드: 7개, 외부 호출 없음, 상태가 공급처 목록과 같음
    await page.goto(base + "/data");
    await page.locator("table caption", { hasText: "데이터 공급처 상태 표" }).waitFor({ state: "attached" });
    const dashRows = await page.locator(".data-home table").first().locator("tbody tr").evaluateAll((trs) => trs.map((tr) => [...tr.querySelectorAll("td")].map((td) => td.innerText.trim())));
    check("대시보드: 공급처 7곳(FRED 포함)", dashRows.length === 7 && dashRows.some((r) => r[0] === "FRED"), dashRows.map((r) => r[0]).join(","));
    check("대시보드 진입: 외부 API 호출 0회", calls() === 0, `호출 ${calls()}`);
    check("대시보드: 운영 시각은 서버 시각(5분 주기 동기화)", (await page.locator(".tb-ops").innerText()).includes("서버 시각") && reqs.filter((p) => p === "/api/data/clock").length === 1);
    await shot(page, "01-data-dashboard");
    // 대시보드 공급처명 → 상세
    await page.locator(".data-home table a", { hasText: "FRED" }).click();
    await page.waitForURL((u) => u.pathname === "/data/providers" && u.searchParams.get("p") === "fred");
    await page.locator(".pv-drawer").waitFor();
    check("대시보드 공급처명 → 공급처 상세", (await page.locator(".pv-drawer h2").innerText()).includes("FRED"));
    await page.keyboard.press("Escape");
    await page.locator(".pv-drawer").waitFor({ state: "detached" });

    // 공급처 목록: 대시보드와 같은 상태
    const listRows = await page.locator(".pv-table tbody tr").evaluateAll((trs) => trs.map((tr) => [...tr.querySelectorAll("td")].map((td) => td.innerText.trim())));
    const byName = Object.fromEntries(listRows.map((r) => [r[0].split("\n")[0], r]));
    const same = dashRows.every((d) => byName[d[0]] && byName[d[0]][3].startsWith(d[1]) && byName[d[0]][4] === d[2] && byName[d[0]][5] === d[3]);
    check("대시보드와 공급처 목록 상태 일치(인증정보·인증·수신)", same && listRows.length === 7, JSON.stringify(dashRows.map((r) => r.slice(0, 4))).slice(0, 250));
    check("목록: 야후 '인증키 불필요'·토스 '워커 관리'·ECOS '환경변수 사용'·한투 '일부 설정'",
      byName["Yahoo Finance"][3].includes("인증키 불필요") && byName["토스증권"][3].includes("워커 관리") && byName["한국은행 ECOS"][3].includes("환경변수 사용") && byName["한국투자증권"][3].includes("일부 설정"));
    const sum = await page.locator(".pv-stats").innerText();
    check("상단 요약 6항목", ["전체 공급처", "인증정보 등록 완료", "추가 설정 필요", "최근 연결 성공", "최근 연결 실패", "미확인"].every((k) => sum.includes(k)));
    await page.reload();
    await page.locator(".pv-table tbody tr").first().waitFor();
    check("새로고침: 외부 API 호출 0회", calls() === 0, `호출 ${calls()}`);
    const tw = await page.locator(".pv-table table").evaluate((t) => t.scrollWidth <= t.parentElement.clientWidth + 1);
    check("1440 폭에서 공급처 표가 가로 스크롤 없이 한 화면", tw);
    await shot(page, "02-provider-list");

    // 상세·인증정보 등록
    await page.locator("tr[data-pid=fred]").getByRole("button", { name: "설정" }).click();
    await page.locator(".pv-drawer form").waitFor();
    await page.getByLabel("API Key", { exact: true }).fill(FRED_GOOD);
    check("입력란: 저장된 원문 미리 채우지 않음·password 형식", (await page.getByLabel("API Key", { exact: true }).getAttribute("type")) === "password");
    await shot(page, "04-credential-register");
    await page.locator(".pv-drawer").getByRole("button", { name: "저장" }).click();
    await page.locator(".pv-drawer .ok-text").waitFor();
    await page.locator("tr[data-pid=fred] td:nth-child(4)", { hasText: "등록됨" }).waitFor();
    check("설정 변경 후 목록 갱신(FRED 등록됨)", true);
    check("저장 후 입력값 지움·원문 미표시", (await page.getByLabel("API Key", { exact: true }).inputValue()) === "" && !(await page.content()).includes(FRED_GOOD));
    const ls = await page.evaluate(() => JSON.stringify(localStorage));
    check("인증정보를 localStorage 에 저장하지 않음", !ls.includes(FRED_GOOD));
    await shot(page, "03-provider-detail-cred");

    // 연결 확인 성공
    await page.locator(".pv-drawer").getByRole("tab", { name: "연결 확인" }).click();
    const before = calls();
    await page.locator(".pv-drawer").getByRole("button", { name: "연결 확인" }).click();
    await page.locator(".pv-drawer .pk-result").waitFor();
    const ok = await page.locator(".pv-drawer .pk-result").innerText();
    check("연결 확인 성공: 요청·응답 시각·소요·수신·기준일 표시", ok.includes("수신 성공") && ok.includes("소요 시간") && ok.includes("2026-12-18") && ok.includes("DGS10"), ok.replace(/\n/g, " ").slice(0, 160));
    check("연결 확인 1회 = 외부 호출 1회", calls() - before === 1, `호출 ${calls() - before}`);
    await shot(page, "05-check-success");
    // 중복 클릭: 10초 간격 제한(서버)
    await page.locator(".pv-drawer").getByRole("button", { name: "연결 확인" }).click();
    await page.locator(".pv-drawer .errorbox").waitFor();
    check("중복·연속 클릭은 서버가 거절(429), 추가 외부 호출 없음", (await page.locator(".pv-drawer .errorbox").innerText()).includes("429") && calls() - before === 1);
    // 제공 데이터: 실제 수신 확인과 공식 문서 확인 구분
    await page.locator(".pv-drawer").getByRole("tab", { name: "제공 데이터" }).click();
    const ds = await page.locator(".pv-ds tbody").innerText();
    check("제공 데이터: DGS10 실제 수신 확인 / DGS2 공식 문서 확인 / DFF 제공 여부 확인 필요 구분", /DGS10[\s\S]*실제 수신 확인/.test(ds) && /DGS2[\s\S]*공식 문서 확인/.test(ds) && /DFF[\s\S]*제공 여부 확인 필요/.test(ds));
    await shot(page, "07-datasets");
    // 인증정보 변경 → 이전 성공 무효 → 실패 확인
    await page.locator(".pv-drawer").getByRole("tab", { name: "인증정보" }).click();
    await page.getByLabel("API Key", { exact: true }).fill(FRED_BAD);
    await page.locator(".pv-drawer").getByRole("button", { name: "저장" }).click();
    await page.locator(".pv-drawer .ok-text").waitFor();
    await page.locator("tr[data-pid=fred] td:nth-child(6)", { hasText: "미확인" }).waitFor();
    check("인증정보 변경 후 이전 성공을 현재 결과로 표시하지 않음", (await page.locator("tr[data-pid=fred]").innerText()).includes("이전 설정"));
    await sleep(10500);   // 서버의 공급처별 10초 간격
    await page.locator(".pv-drawer").getByRole("tab", { name: "연결 확인" }).click();
    await page.locator(".pv-drawer").getByRole("button", { name: "연결 확인" }).click();
    await page.locator(".pv-drawer .pk-result").waitFor();
    const bad = await page.locator(".pv-drawer .pk-result").innerText();
    check("연결 확인 실패: 인증 실패·오류 유형·해결 방법", bad.includes("인증 실패") && bad.includes("잘못된 인증정보") && bad.includes("해결 방법"), bad.replace(/\n/g, " ").slice(0, 160));
    check("오류 화면에 인증정보 원문 없음", !(await page.content()).includes(FRED_BAD));
    await shot(page, "06-check-failure");
    await page.locator(".pv-drawer").getByRole("tab", { name: "최근 이력" }).click();
    check("최근 연결 이력 2건 이상", (await page.locator(".pv-drawer tbody tr").count()) >= 2);
    // 이용조건
    await page.locator(".pv-drawer").getByRole("tab", { name: "이용조건" }).click();
    await page.getByLabel("자동 수집 상태").selectOption("conditional");
    await page.getByLabel("자동 수집 근거").fill("시험용 근거(가짜)");
    await page.getByLabel("자동 수집 제한 사항").fill("시험용 제한 사항(STOCK-06: 조건부 허용은 제한 사항 필수)");
    await page.locator(".pv-drawer").getByRole("button", { name: /바뀐 1개 저장/ }).click();
    await page.locator(".pv-drawer .ok-text").waitFor();
    check("이용조건 저장(근거 포함)", (await page.getByLabel("자동 수집 상태").inputValue()) === "conditional");
    await shot(page, "08-terms");
    await page.locator(".pv-drawer").getByRole("button", { name: "상세 닫기" }).click();

    // 워커 관리·공공데이터포털 서비스별
    await page.locator("tr[data-pid=toss]").getByRole("button", { name: "연결 확인" }).click();
    await page.locator("tr[data-pid=toss] td:nth-child(6)", { hasText: "수신 성공" }).waitFor();
    check("토스: 워커 기록으로 확인(외부 호출 없음)", calls() - before === 2, `호출 ${calls() - before}`);
    await page.locator("tr[data-pid=kiwoom]").getByRole("button", { name: "연결 확인" }).click();
    await page.locator("tr[data-pid=kiwoom] td:nth-child(6)", { hasText: "수신 성공" }).waitFor();
    check("키움: 수집기 기록으로 확인(실시간 연결 닫힘 → 인증 미확인, 웹 토큰 발급·외부 호출 없음)",
      (await page.locator("tr[data-pid=kiwoom] td:nth-child(5)").innerText()).includes("미확인") && calls() - before === 2);
    await page.locator("tr[data-pid=datago]").getByRole("button", { name: "상세", exact: true }).click();
    await page.locator(".pv-drawer").getByRole("tab", { name: "연결 확인" }).click();
    await page.locator(".pv-svc tbody tr").first().getByRole("button", { name: "연결 확인" }).click();
    await page.locator(".pv-drawer .pk-result").waitFor();
    const svc = await page.locator(".pv-svc").innerText();
    check("공공데이터포털: 서비스별 상태(지수시세 활용 미신청 가능성, 주식시세 구현 확인 필요)", svc.includes("미신청") && svc.includes("구현 확인 필요"), svc.replace(/\n/g, " ").slice(0, 160));
    await shot(page, "09-datago-services");
    await page.keyboard.press("Escape");

    // 접이식 사이드바
    await page.locator("button.snav-toggle, button[aria-label*='메뉴 접기'], button[aria-label*='접기']").first().click();
    await sleep(300);
    const w = await page.locator("nav.snav").evaluate((e) => e.getBoundingClientRect().width);
    check("접이식 사이드바 정상 동작(접힘 56px)", Math.round(w) === 56, `${w}`);
    await page.locator("button[aria-label*='펼치기']").first().click().catch(() => {});

    // 기존 운영·설정: 같은 저장소, FRED 표시
    await page.goto(base + "/ops#ops-providers");
    await page.locator("#ops-providers .pk-card").first().waitFor();
    const ops = await page.locator("#ops-providers").innerText();
    check("기존 운영·설정 공급처 화면도 같은 저장소(FRED 화면 등록됨 표시)", ops.includes("FRED") && ops.includes("같은 인증정보 저장소"));

    // 모바일
    const m = await newPage(browser, base, { w: 390, h: 844, cookie: admin }, errors);
    await m.goto(base + "/data/providers?p=fred&tab=info");
    await m.locator(".pv-drawer").waitFor();
    const mw = await m.locator(".pv-drawer").evaluate((e) => e.getBoundingClientRect().width);
    const ovf = await m.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
    const wide = await m.evaluate(() => [...document.querySelectorAll("body *")].filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1 && !e.closest(".tablewrap")).slice(0, 5).map((e) => e.className || e.tagName).join(","));
    check("모바일: 상세는 전체 화면, 가로 넘침 없음", Math.round(mw) === 390 && ovf, `${mw} ${wide}`);
    await shot(m, "10-mobile-detail");
    await m.keyboard.press("Escape");
    await shot(m, "11-mobile-list");

    // 일반 회원: 차단 + 좌측에 시스템 관리 남지 않음
    const mem = await newPage(browser, base, { cookie: cookieFor(MEMBER) }, errors);
    await mem.goto(base + "/data/providers");
    await mem.getByText("데이터 관리는 관리자만").waitFor();
    const side = await mem.locator("nav.snav").innerText();
    check("일반 회원 /data/* 직접 접근: 차단·좌측에 시스템 관리 메뉴 없음(투자 분석 메뉴)", !side.includes("시스템 관리") && side.includes("오늘의 시장"), side.replace(/\n/g, " ").slice(0, 120));
    check("일반 회원: 공급처 API 403", (await mem.evaluate(async () => (await fetch("/api/data/providers")).status)) === 403);
    await shot(mem, "12-member-denied");
    // 비로그인
    const anon = await newPage(browser, base, {}, errors);
    const r = await anon.request.get(base + "/api/data/providers");
    check("비로그인: 공급처 API 401", r.status() === 401);
    check("시험 중 외부 호출은 연결 확인 버튼에서만(총 3회: FRED 2·공공데이터포털 1)", calls() === 3, `호출 ${calls()}`);
  } finally {
    for (const c of browser.contexts()) await c.close();   // 서버를 끄기 전에 화면을 닫는다(끈 뒤 남은 요청이 오류로 잡히지 않게)
    srv.kill();
  }
  // ------------------------------------------------------------------ B. 합성·로그인 없음
  const dirB = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-s03b-"));
  const envB = { ...env0, STOCKAPP_AUTH_MODE: "none", STOCKAPP_LIVE_START_HHMM: "09:20", STOCKAPP_LIVE_SPEED: "1" };
  for (const k of ["STOCKAPP_OPS_ADMIN_SUBS", "FRED_API_KEY"]) delete envB[k];
  const B = spawn(PY, ["-m", "stockapp", "serve", "--data-dir", dirB, "--port", String(PORT0 + 1)], { env: envB, stdio: "ignore" });
  const bb = `http://127.0.0.1:${PORT0 + 1}`;
  try {
    await up(bb);
    const p = await newPage(browser, bb, {}, errors);
    await p.goto(bb + "/market");
    await p.locator(".lede").first().waitFor();
    check("투자 분석 회귀: 오늘의 시장 정상", (await p.locator(".errorbox").count()) === 0);
    await p.goto(bb + "/data/providers");
    await p.locator(".pv-table tbody tr").first().waitFor();
    check("로그인 없는 합성 서버: 공급처 화면은 열리되 외부 연결 차단 안내", (await p.locator(".pv").innerText()).includes("외부 연결 확인"));
  } finally {
    B.kill();
  }
  check("콘솔·페이지 오류 없음", errors.length === 0, errors.slice(0, 3).join(" | "));
  await browser.close();
  const n = results.filter((x) => x.ok).length;
  fs.writeFileSync(path.join(SHOTS, "stock03-result.json"), JSON.stringify({ at: new Date().toISOString(), passed: n, total: results.length, results }, null, 2));
  console.log(`\n결과: ${n}/${results.length} 통과`);
  process.exit(n === results.length ? 0 : 1);
}

main().catch((e) => { console.error(e); process.exit(1); });
