// STOCK-02 통합 메뉴·공통 레이아웃 브라우저 시험(합성 전용, 외부 호출 없음).
//   node web/e2e/stock02.mjs [--shots <폴더>] [--port 8790]
// 서버를 임시 자료 폴더로 여러 번 띄운다:
//   A. 로그인 없는 합성 서버(시험용 관리자) — 메뉴·사이드바·URL 호환·상태 유지·반응형·데이터 관리 화면
//   B. 누니 ID 로그인 + 관리자 설정 있음 — 관리자 / 일반 회원 / 비로그인
//   C. 누니 ID 로그인 + 로그인 없이 보기(손님)
//   D. 누니 ID 로그인 + 관리자 설정 없음 — 기본 차단·설정 안내
// 회원 ID·세션 비밀값은 시험용 가짜 값이다(실제 값 아님). 화면 사진에는 가짜 값만 나온다.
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
const SHOTS = path.resolve(ROOT, arg("--shots", "docs/stock-integration/screens/STOCK-02"));
const PORT0 = Number(arg("--port", "8790"));
const PY = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
const ADMIN = "0190f5a2-7c1e-7d3a-9b2f-1234567890ab";   // 가짜
const MEMBER = "0190f5a2-7c1e-7d3a-9b2f-0000000000aa";  // 가짜
const NUNI = {
  STOCKAPP_AUTH_MODE: "nuni_id", NUNI_ID_ISSUER: "https://id.example.test", NUNI_ID_CLIENT_ID: "stock-e2e",
  NUNI_ID_CLIENT_SECRET: "e2e-client-secret-not-real", STOCKAPP_SESSION_SECRET: "e2e-session-secret-not-real",
  STOCKAPP_ALLOWED_NUNI_SUBS: `${ADMIN},${MEMBER}`, STOCKAPP_COOKIE_SECURE: "0",
};

const results = [];
function check(name, ok, detail = "") {
  results.push({ name, ok: !!ok, detail });
  console.log(`${ok ? "통과" : "실패"}  ${name}${detail ? ` — ${detail}` : ""}`);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function server(port, extraEnv) {
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-s02-"));
  const env = { ...process.env, PYTHONPATH: path.join(ROOT, "src"), STOCKAPP_LIVE_START_HHMM: "09:20", STOCKAPP_LIVE_SPEED: "1", ...extraEnv };
  for (const k of ["STOCKAPP_OPS_ADMIN_SUBS", "STOCKAPP_OPS_ADMIN_STRICT", "STOCKAPP_PUBLIC_READ"]) if (!(k in extraEnv)) delete env[k];
  if (!("STOCKAPP_AUTH_MODE" in extraEnv)) env.STOCKAPP_AUTH_MODE = "none";
  const p = spawn(PY, ["-m", "stockapp", "serve", "--data-dir", dataDir, "--port", String(port)], { env, stdio: "ignore" });
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 150; i++) {
    try { if ((await fetch(base + "/api/health")).ok) break; } catch { /* 대기 */ }
    await sleep(200);
  }
  return { base, env, stop: () => p.kill() };
}

function cookieFor(env, sub) {
  const code = "import json,sys; from stockapp import auth; e=json.loads(sys.argv[1]); print(auth.new_session(sys.argv[2], '시험 회원', auth.config(e)))";
  return execFileSync(PY, ["-c", code, JSON.stringify(env), sub], { env: { ...process.env, PYTHONPATH: path.join(ROOT, "src") } }).toString().trim();
}

async function newPage(browser, base, { w = 1440, h = 900, cookie } = {}, errors) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 2 });
  if (cookie) await ctx.addCookies([{ name: "stock_session", value: cookie, url: base }]);
  await ctx.addInitScript(() => localStorage.setItem("stockapp.ui", "pc")); // 좁은 폭에서도 PC 화면을 시험한다(스마트폰 화면은 mobile.mjs)
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error" && !/40[13]/.test(m.text())) errors.push(m.text()); });
  return page;
}

async function main() {
  fs.mkdirSync(SHOTS, { recursive: true });
  const browser = await chromium.launch();
  const errors = [];
  const shot = (page, n, full = false) => page.screenshot({ path: path.join(SHOTS, `${n}.jpg`), fullPage: full, type: "jpeg", quality: 80 });
  // ------------------------------------------------------------------ A. 합성 시험 서버
  let A = await server(PORT0, {});
  try {
    await fetch(A.base + "/api/clock", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "set", t: "10:30" }) });
    await fetch(A.base + "/api/clock", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "pause" }) });
    const page = await newPage(browser, A.base, {}, errors);
    const url = () => new URL(page.url());
    await page.goto(A.base + "/market");
    await page.locator(".lede").first().waitFor();
    const areas = await page.locator("nav.areas a").allInnerTexts();
    check("상단 대분류(시험용 관리자)", areas.map((s) => s.trim()).join("/") === "홈/시장 이야기/투자 분석/개념 배우기", areas.join("/"));
    check("초기 화면 / 는 시장 현황 유지(투자 분석 활성)", (await page.locator("nav.areas a.on").innerText()).includes("투자 분석") && (await page.locator("nav.snav a.on").innerText()).includes("시장 현황"));
    await shot(page, "01-invest-1440");

    // 기존 URL 호환: 직접 진입·새로고침 시 대분류·메뉴 활성
    const legacy = [["/market", "시장 현황"], ["/theme", "테마와 대장주"], ["/symbol", "종목 찾기"], ["/watch", "실시간 관찰"], ["/lab", "기법 연구소"], ["/story", "기법 연구소"],
      ["/trend-lab", "기법 연구소"], ["/experiment", "시뮬레이션"], ["/batch", "시뮬레이션"], ["/replay", "시장 다시보기"], ["/ops", "운영·설정"]];
    const bad = [];
    for (const [p, item] of legacy) {
      await page.goto(A.base + p + "?theme=T04&symbol=900402");
      await page.reload();
      await page.locator("nav.snav a.on").waitFor();
      const on = await page.locator("nav.snav a.on").innerText();
      const area = await page.locator(p === "/ops" ? ".btn-settings.on" : "nav.areas a.on").innerText();
      const wantArea = p === "/ops" ? "데이터 관리" : "투자 분석";
      if (url().pathname !== p || !on.includes(item) || !area.includes(wantArea) || !url().search.includes("symbol=900402") || (await page.locator(".errorbox").count())) bad.push(`${p}:${on}/${area}`);
    }
    check("기존 11개 주소 직접 진입·새로고침: 같은 주소·선택 유지·메뉴 활성", bad.length === 0, bad.join(", "));
    await page.goto(A.base + "/story");
    check("기존 /story 는 종목 장면 차트 그대로", (await page.locator("nav.subtabs a.on").innerText()).includes("종목 장면 차트"));

    // 하위 탭(기존 묶음 유지)
    await page.goto(A.base + "/lab");
    const tabs = await page.locator("nav.subtabs a").allInnerTexts();
    check("기법 연구소 하위 탭 3개 유지", tabs.join("/") === "기법 편집/종목 장면 차트/추세 백테스트", tabs.join("/"));

    // 시장 이야기
    await page.locator("nav.areas a", { hasText: "시장 이야기" }).click();
    await page.waitForURL((u) => u.pathname === "/stories");
    await page.getByText("앞으로 제공될 기능").waitFor();
    const sTxt = await page.locator("main").innerText();
    check("시장 이야기 안내: 목적·예정 기능·관련 기능·시장 현황 이동", sTxt.includes("서비스 목적") && sTxt.includes("세계시장 이야기") && sTxt.includes("종목 장면 차트") && (await page.getByRole("link", { name: "시장 현황으로 이동" }).count()) === 1);
    check("시장 이야기: 가상 시세·변동률 숫자 없음, 내부 단계 번호 없음", !/[+-]\d+\.\d+%/.test(sTxt) && !/STOCK-\d/.test(sTxt));
    check("시장 이야기 사이드바: 구현된 메뉴만 링크, 예정 메뉴는 '준비 중' 묶음", (await page.locator("nav.snav a").count()) === 1 && (await page.locator(".snav-planned summary").innerText()).includes("9"));
    await shot(page, "02-stories-1440", true);
    await page.goto(A.base + "/stories/world");
    check("준비 중 주소(/stories/world): 같은 안내 화면에서 준비 중 표시", (await page.locator(".area-note").innerText()).includes("세계시장 이야기") && (await page.locator("nav.areas a.on").innerText()).includes("시장 이야기"));
    await page.goto(A.base + "/performance");
    check("내 기록(/performance): 오늘 칸과 기법별 모음", (await page.getByText("기법별 가상 실험 모음").count()) === 1);

    // 데이터 관리
    let ctxCalls = 0;
    page.on("request", (r) => { if (r.url().includes("/api/context")) ctxCalls++; });
    await page.goto(A.base + "/data");
    await page.getByRole("heading", { name: "데이터 공급처 상태" }).waitFor();
    ctxCalls = 0;
    await sleep(4000);
    const dTxt = await page.locator("main").innerText();
    check("데이터 대시보드: 공급처 표·상태 구분 표시", dTxt.includes("한국은행 ECOS") && dTxt.includes("미등록") && dTxt.includes("미확인") && dTxt.includes("구현 예정"));
    check("데이터 관리: 상단은 운영 시각 줄(시장 기준 시각 미적용)", (await page.locator(".tb-ops").innerText()).includes("운영 시각") && (await page.locator(".seg").count()) === 0);
    check("데이터 관리 화면에서 /api/context 반복 호출 없음(4초)", ctxCalls === 0, String(ctxCalls));
    await shot(page, "03-data-home-1440", true);
    // STOCK-03: /data/providers 는 공급처 통합 관리 화면(같은 인증정보 저장소)으로 확장됐다. 나머지 둘은 기존 구역 재사용 그대로
    await page.goto(A.base + "/data/providers");
    await page.locator(".pv-table tbody tr").first().waitFor();
    check("/data/providers: 공급처 통합 관리 화면(STOCK-03)", (await page.locator("nav.snav a.on").count()) === 1 && (await page.locator(".pv-table tbody tr").count()) === 7);
    for (const [p, t] of [["/data/collect", "야후 파이낸스 원자재"], ["/data/browse", "DB 보기"]]) {
      await page.goto(A.base + p);
      await page.locator("h2.ops-h", { hasText: t }).first().waitFor();
      check(`${p}: 기존 운영·설정 구역 재사용(${t})`, (await page.locator("nav.snav a.on").count()) === 1);
    }
    await page.goto(A.base + "/ops");
    await page.locator("#ops-general").waitFor();
    check("기존 운영·설정(/ops) 전체 구역 유지", (await page.locator("section[id^=ops-]").count()) >= 7);
    await shot(page, "04-ops-1440");

    // 대분류 전환 시 상태 유지(시각 고정·선택), 마지막 메뉴 기억, 명시적 주소 우선
    await page.goto(A.base + "/data/providers");   // 데이터 관리의 마지막 메뉴
    await page.locator(".pv-table tbody tr").first().waitFor();   // STOCK-03 공급처 화면
    await page.goto(A.base + "/watch?mode=fixed&date=" + (await (await fetch(A.base + "/api/context")).json()).context.date + "&t=10:05&theme=T04&symbol=900402");
    await page.locator("nav.snav a.on", { hasText: "실시간 관찰" }).waitFor();
    await page.locator(".btn-settings", { hasText: "데이터 관리" }).click();
    await page.waitForURL((u) => u.pathname === "/data/providers");
    const keepNote = await page.locator(".tb-ops").innerText();
    await page.locator("nav.areas a", { hasText: "투자 분석" }).click();
    await page.waitForURL((u) => u.pathname === "/watch");
    check("대분류 전환 후 돌아오면 마지막 메뉴(/watch)·시각 고정·선택 유지", url().searchParams.get("mode") === "fixed" && url().searchParams.get("t") === "10:05" && url().searchParams.get("symbol") === "900402" && keepNote.includes("유지 중"), url().pathname + url().search);
    await page.goto(A.base + "/theme");
    check("명시적 주소가 마지막 메뉴보다 우선", url().pathname === "/theme" && (await page.locator("nav.snav a.on").innerText()).includes("대장주"));
    // 뒤로·앞으로
    await page.goto(A.base + "/market");
    await page.locator("nav.snav a", { hasText: "실시간 관찰" }).click();
    await page.waitForURL(/\/watch/);
    await page.locator("nav.areas a", { hasText: "시장 이야기" }).click();
    await page.waitForURL(/\/stories/);
    await page.goBack();
    await page.waitForURL(/\/watch/);
    const backOk = (await page.locator("nav.snav a.on").innerText()).includes("실시간 관찰") && (await page.locator("nav.areas a.on").innerText()).includes("투자 분석");
    await page.goForward();
    await page.waitForURL(/\/stories/);
    check("뒤로가기·앞으로가기: 대분류·메뉴 활성 따라감", backOk && (await page.locator("nav.areas a.on").innerText()).includes("시장 이야기"));

    // 사이드바 접기·펼치기·저장·툴팁·차트 너비 재계산
    await page.goto(A.base + "/story?symbol=900402");
    await page.locator(".chart svg").first().waitFor({ timeout: 20000 });
    const w0 = (await page.locator(".chart svg").first().boundingBox()).width;
    await page.locator(".snav-toggle").click();
    await sleep(400);
    const w1 = (await page.locator(".chart svg").first().boundingBox()).width;
    const sw = (await page.locator("nav.snav").boundingBox()).width;
    check("사이드바 접기: 48~60px, 차트가 넓어진 폭으로 다시 그려짐", sw >= 48 && sw <= 60 && w1 > w0 + 50, `사이드바 ${sw}px, 차트 ${Math.round(w0)}→${Math.round(w1)}px`);
    await page.locator("nav.snav a").nth(1).hover();
    check("접힌 상태 툴팁", (await page.locator(".snav-tip").innerText()).length > 0, await page.locator(".snav-tip").innerText());
    await page.reload();
    await page.locator("nav.snav").waitFor();
    check("접힘 상태가 새로고침 후에도 유지", ((await page.locator("nav.snav").boundingBox()).width) < 70);
    await page.goto(A.base + "/market");
    await page.locator(".lede").first().waitFor();
    await shot(page, "05-invest-collapsed-1440");
    await page.locator(".snav-toggle").click();
    await sleep(200);
    check("사이드바 펼침 폭 180~220px", (await page.locator("nav.snav").boundingBox()).width >= 180 && (await page.locator("nav.snav").boundingBox()).width <= 220);
    // 키보드: 아래 화살표로 다음 메뉴
    await page.locator("nav.snav a").first().focus();
    await page.keyboard.press("ArrowDown");
    check("키보드 ↓ 로 다음 메뉴로 이동", await page.evaluate(() => document.activeElement?.textContent?.includes("종목 찾기")));

    // 반응형: 가로 넘침 없음·메뉴 접근
    const sizes = [[1920, 1080], [1440, 900], [1366, 768], [1024, 768], [390, 844]];
    const pages = ["/market", "/theme", "/watch", "/lab", "/replay", "/stories", "/data", "/data/providers", "/ops"];
    for (const [w, h] of sizes) {
      await page.setViewportSize({ width: w, height: h });
      const over = [];
      for (const p of pages) {
        await page.goto(A.base + p);
        await page.waitForLoadState("networkidle");
        const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: innerWidth }));
        if (m.sw > m.iw + 1) over.push(`${p}(${m.sw})`);
        const navOk = w <= 860 ? await page.locator("#menu-btn").isVisible() : (await page.locator("nav.snav").isVisible()) && (await page.locator("nav.areas").isVisible());
        if (!navOk) over.push(`${p}:메뉴`);
      }
      check(`${w}×${h}: ${pages.length}개 화면 가로 넘침 없음·메뉴 접근`, over.length === 0, over.join(", "));
      if (w === 1366) { await page.goto(A.base + "/market"); await page.locator(".lede").first().waitFor(); await shot(page, "06-invest-1366"); }
      if (w === 1024) { await page.goto(A.base + "/market"); await page.locator(".lede").first().waitFor(); await shot(page, "07-invest-1024"); }
    }
    // 모바일 메뉴(390)
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(A.base + "/market");
    await page.locator(".lede").first().waitFor();
    await shot(page, "08-mobile-invest");
    await page.locator("#menu-btn").click();
    await page.locator("nav.snav.drawer").waitFor();
    const focusIn = await page.evaluate(() => !!document.activeElement?.closest("nav.snav"));
    await shot(page, "09-mobile-menu");
    await page.keyboard.press("Escape");
    await sleep(150);
    const closed = (await page.locator("nav.snav.drawer").count()) === 0 && (await page.evaluate(() => document.activeElement?.id === "menu-btn"));
    await page.locator("#menu-btn").click();
    await page.locator("nav.snav.drawer a", { hasText: "데이터 관리" }).click();
    await page.waitForURL((u) => u.pathname === "/ops");   // 데이터 관리에서 마지막으로 본 화면(위 반응형 시험의 마지막 /ops)
    await sleep(200);
    check("모바일 메뉴: 포커스 이동·Esc 닫기·대분류 이동 후 자동 닫힘", focusIn && closed && (await page.locator("nav.snav.drawer").count()) === 0);
    await page.goto(A.base + "/data");
    await page.getByRole("heading", { name: "데이터 공급처 상태" }).waitFor();
    await shot(page, "10-mobile-data");
    await page.context().close();
  } finally {
    A.stop();
  }

  // ------------------------------------------------------------------ B. 로그인 + 관리자 설정
  const B = await server(PORT0 + 1, { ...NUNI, STOCKAPP_OPS_ADMIN_SUBS: ADMIN });
  try {
    const ca = cookieFor(B.env, ADMIN), cm = cookieFor(B.env, MEMBER);
    const pa = await newPage(browser, B.base, { cookie: ca }, errors);
    await pa.goto(B.base + "/data");
    await pa.getByRole("heading", { name: "데이터 공급처 상태" }).waitFor();
    check("관리자: 데이터 관리 메뉴 표시·대시보드 접근", (await pa.locator(".btn-settings", { hasText: "데이터 관리" }).count()) === 1);
    const aTxt = await pa.locator("body").innerText();
    check("관리자 화면에 회원 ID 원문 없음", !aTxt.includes(ADMIN) && !aTxt.includes(MEMBER));
    await pa.context().close();

    const pm = await newPage(browser, B.base, { cookie: cm }, errors);
    await pm.goto(B.base + "/market");
    await pm.locator(".lede").first().waitFor();
    check("일반 회원: 데이터 관리 메뉴 숨김, 기존 운영·설정 버튼 유지", (await pm.locator(".btn-settings", { hasText: "데이터 관리" }).count()) === 0 && (await pm.locator(".btn-settings").count()) === 1);
    await pm.goto(B.base + "/data/providers");
    await pm.getByText("데이터 관리는 관리자만 쓸 수 있습니다").waitFor();
    check("일반 회원: /data 직접 접근 차단(내용 그리지 않음)", (await pm.locator("h2.ops-h").count()) === 0 && (await pm.locator(".pv-table").count()) === 0);
    const api = await pm.evaluate(async () => { const r = await fetch("/api/data/overview"); return [r.status, (await r.json()).code]; });
    check("일반 회원: 관리자 API 403(not_admin)", api[0] === 403 && api[1] === "not_admin", api.join(" "));
    await shot(pm, "11-member-data-denied");
    await pm.goto(B.base + "/ops");
    await pm.locator("#ops-general").waitFor();
    check("일반 회원: 기존 운영·설정은 기존 판정 그대로 접근(엄격 모드 꺼짐)", (await pm.locator(".btn-settings.on").count()) === 1);
    await pm.context().close();

    const r = await fetch(B.base + "/data/providers?symbol=900402", { redirect: "manual" });
    const loc = r.headers.get("location") || "";
    check("비로그인: 화면은 로그인으로 보내고 원래 주소를 next 로 보존", r.status === 303 && decodeURIComponent(loc).includes("next=/data/providers?symbol=900402"), `${r.status} ${decodeURIComponent(loc)}`);
    const r2 = await fetch(B.base + "/api/data/overview");
    check("비로그인: 관리자 API 401", r2.status === 401);
  } finally {
    B.stop();
  }

  // ------------------------------------------------------------------ C. 손님(로그인 없이 보기)
  const C = await server(PORT0 + 2, { ...NUNI, STOCKAPP_OPS_ADMIN_SUBS: ADMIN, STOCKAPP_PUBLIC_READ: "1" });
  try {
    const pg = await newPage(browser, C.base, {}, errors);
    await pg.goto(C.base + "/market");
    await pg.locator(".lede").first().waitFor();
    check("손님: 데이터 관리 메뉴 숨김·운영 버튼 없음", (await pg.locator(".btn-settings", { hasText: "데이터 관리" }).count()) === 0 && (await pg.locator(".btn-settings").count()) === 0);
    await pg.goto(C.base + "/data");
    await pg.getByText("데이터 관리는 로그인한 관리자만").waitFor();
    const s = await pg.evaluate(async () => (await fetch("/api/data/overview")).status);
    check("손님: /data 안내만, 관리자 API 403", s === 403);
    await pg.context().close();
  } finally {
    C.stop();
  }

  // ------------------------------------------------------------------ D. 관리자 설정 없음
  const D = await server(PORT0 + 3, { ...NUNI });
  try {
    const pd = await newPage(browser, D.base, { cookie: cookieFor(D.env, ADMIN) }, errors);
    await pd.goto(D.base + "/data");
    await pd.getByText("데이터 관리 관리자 설정이 필요합니다").waitFor();
    const s = await pd.evaluate(async () => { const r = await fetch("/api/data/overview"); return [r.status, (await r.json()).code]; });
    check("관리자 미설정: 데이터 관리 기본 차단·설정 안내·메뉴 숨김", s[0] === 403 && s[1] === "admin_not_configured" && (await pd.locator(".btn-settings", { hasText: "데이터 관리" }).count()) === 0, s.join(" "));
    await shot(pd, "12-admin-not-configured");
    await pd.goto(D.base + "/ops");
    await pd.locator("#ops-general").waitFor();
    check("관리자 미설정: 기존 운영·설정은 지금처럼 접근(갑자기 막히지 않음)", (await pd.locator(".errorbox").count()) === 0,
      (await pd.locator(".errorbox").allInnerTexts()).join(" | "));
    await pd.context().close();
  } finally {
    D.stop();
  }

  await browser.close();
  check("브라우저 콘솔 오류 없음", errors.length === 0, errors.slice(0, 3).join(" | "));
  const ok = results.filter((r) => r.ok).length;
  console.log(`\n결과: ${ok}/${results.length} 통과`);
  fs.writeFileSync(path.join(SHOTS, "stock02-result.json"), JSON.stringify({ when: new Date().toISOString(), passed: ok, total: results.length, results }, null, 1));
  process.exit(ok === results.length ? 0 : 1);
}

main().catch((e) => { console.error(e); process.exit(2); });
