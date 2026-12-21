// STOCK-05 데이터 추출 검증 화면(/data/extract) 브라우저 시험(가짜 회원·가짜 키·가짜 공급처 응답만, 실제 외부 호출 없음).
//   PYTHON=/tmp/v/bin/python node web/e2e/stock05.mjs [--shots <폴더>] [--port 8805]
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
const SHOTS = path.resolve(ROOT, arg("--shots", "docs/stock-integration/screens/STOCK-05"));
const PORT = Number(arg("--port", "8805"));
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
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-s05-"));
  const proc = spawn(PY, [path.join(ROOT, "web/e2e/stock05_server.py"), dir, String(PORT)], { env: env0, stdio: ["ignore", "ignore", "inherit"] });
  const calls = () => Number(fs.readFileSync(path.join(dir, "fake_calls.txt"), "utf8") || 0);
  const base = `http://127.0.0.1:${PORT}`;
  try {
    await up(base);
    const page = await newPage(browser, base, { cookie: cookieFor(ADMIN) }, errors);
    await page.goto(base + "/data");
    await page.locator(".snav a", { hasText: "데이터 추출 검증" }).first().waitFor();
    check("좌측 메뉴: 수집 관리 > 데이터 추출 검증", true);
    check("기존 메뉴 유지: 데이터 공급처·데이터 수집", await page.locator(".snav a", { hasText: "데이터 공급처" }).count() > 0
      && await page.locator(".snav a", { hasText: "데이터 수집" }).count() > 0);
    await page.locator(".snav a", { hasText: "데이터 추출 검증" }).first().click();
    await page.waitForURL(/\/data\/extract/);
    await page.locator(".card", { hasText: "추출 조건" }).first().waitFor();
    let text = await page.locator("body").innerText();
    check("요약: 전체 지표 62(STOCK-05A 확장)", /전체 지표\s*62/.test(text), text.match(/전체 지표\s*\d+/)?.[0]);
    check("요약: 일곱 가지 상태 칸", ["최근 실제 수신 성공", "기존 DB 조회 가능", "인증정보 미등록", "공급처 미확정", "구현 확인 필요", "최근 실제 호출 실패"].every((t) => text.includes(t)));
    check("요약: 야후 9개 → 기존 DB 조회 가능", /기존 DB 조회 가능\s*9/.test(text), text.match(/기존 DB 조회 가능\s*\d+/)?.[0]);
    // 조건 바꾸기 = 외부 호출 0
    await page.getByLabel("지표 검색").fill("VIX");
    await page.getByLabel("지표 검색").fill("");
    await page.locator("label", { hasText: "조회 방식" }).locator("select").selectOption("range");
    await page.locator("label", { hasText: "조회 방식" }).locator("select").selectOption("external");
    check("화면 열기·조건 변경: 외부 호출 0회", calls() === 0, `호출 ${calls()}`);
    await shot(page, "01-extract-overview");
    // 핵심 15개
    await page.getByRole("button", { name: "핵심 15개(주 공급처)" }).click();
    text = await page.locator("body").innerText();
    check("핵심 15개 선택(공급처 미확정 ICE DXY 는 안내)", /선택 14개/.test(text) && text.includes("공급처 미확정 1개"), text.match(/선택 \d+개[^\n]*/)?.[0]);
    await page.getByRole("button", { name: /실행 계획 보기/ }).click();
    await page.locator(".extract-plan").waitFor();
    text = await page.locator(".extract-plan").innerText();
    check("실행 계획: 예상 외부 호출 수 표시", /예상 외부 호출 \d+회/.test(text), text.slice(0, 120));
    check("실행 계획 보기: 외부 호출 0회", calls() === 0, `호출 ${calls()}`);
    await shot(page, "02-core15-plan");
    await page.getByRole("button", { name: "실행", exact: true }).click();
    await page.locator(".card", { hasText: "실행 결과" }).filter({ hasText: /· 완료 ·/ }).first().waitFor({ timeout: 60000 });
    check("실행 후 외부 호출 발생(가짜 응답)", calls() > 0, `호출 ${calls()}`);
    text = await page.locator(".card", { hasText: "실행 결과" }).first().innerText();
    // STOCK-05A: 국내 지수 주 공급처가 공공데이터포털(웹 조회 가능)로 바뀌어 핵심 15개에 '워커 연동 필요' 항목이 없을 수 있음 → 성공 수와 비성공 상태 구분만 확인
    { const m = text.match(/(\d+)\/(\d+) · 성공 (\d+)/);
      check("결과: 성공 수와 비성공 상태 구분", m && +m[3] < +m[2] && /자료 없음|확인 필요|워커 연동 필요|미등록|활용 신청 필요|실패/.test(text), m?.[0]); }
    await page.locator(".card", { hasText: "실행 결과" }).first().scrollIntoViewIfNeeded();
    await shot(page, "03-core15-results");
    // 항목 상세(FRED 10년물)
    const row = page.locator(".card", { hasText: "실행 결과" }).locator("tbody tr", { hasText: "DGS10" }).first();
    if (await row.count()) {
      await row.click();
    } else {
      await page.locator(".card", { hasText: "실행 결과" }).locator("tbody tr", { hasText: "성공" }).first().click();
    }
    await page.locator(".extract-detail").waitFor();
    await page.locator(".extract-detail .chart, .extract-detail svg").first().waitFor({ timeout: 10000 });
    const allBtn = page.locator(".extract-detail .fold-ctl button", { hasText: /전체 \d+개 보기/ });
    if (await allBtn.count()) await allBtn.first().click();
    text = await page.locator(".extract-detail").innerText();
    check("항목 상세: 요청·수신 기간·단위·품질 검사·자료표", ["요청 기간", "실제 수신 기간", "단위(등록)", "품질", "기준일"].every((t) => text.includes(t)));
    check("항목 상세: 결측은 0 이 아닌 결측 표시", text.includes("결측(0 아님)") || !text.includes("DGS10"));
    check("항목 상세: CSV·JSON 내려받기", text.includes("CSV 내려받기") && text.includes("JSON 내려받기"));
    await page.locator(".extract-detail").scrollIntoViewIfNeeded();
    await shot(page, "04-item-detail");
    const csvHref = await page.locator(".extract-detail a", { hasText: "CSV 내려받기" }).getAttribute("href");
    const csv = await (await page.request.get(base + csvHref)).text();
    check("CSV: 이용조건 문구·키 없음", csv.includes("#") && !SECRETS.some((s) => csv.includes(s)));
    await page.locator(".extract-detail").getByRole("button", { name: "닫기" }).click();
    // 공급처 비교
    await page.getByRole("button", { name: "선택 해제" }).click();
    await page.getByRole("button", { name: "핵심 15개 전 공급처(비교용)" }).click();
    await page.locator("label", { hasText: "조회 방식" }).locator("select").selectOption("compare");
    await page.getByRole("button", { name: /실행 계획 보기/ }).click();
    await page.locator(".extract-plan").waitFor();
    await page.getByRole("button", { name: "실행", exact: true }).click();
    await page.locator(".card", { hasText: "실행 결과" }).filter({ hasText: /· 완료 ·/ }).first().waitFor({ timeout: 90000 });
    await page.locator(".extract-compare").first().waitFor();
    text = await page.locator(".extract-compare").first().innerText();
    check("공급처 비교: 같은 표준 ID 쌍·판정 표시", /↔/.test(text) && /일치|기준 미확인|기준 다름|정합성 오류 후보|비교 불가/.test(text));
    check("공급처 비교: 한투 국채(가격·수익률 미확인)를 오류로 판정 안 함", !/RATE\.US\.UST10Y[^\n]*정합성 오류 후보/.test(text));
    await page.locator(".extract-compare").first().scrollIntoViewIfNeeded();
    await shot(page, "05-compare");
    // 오류 결과(공공데이터포털: 오퍼레이션 없음 → 확인 필요)
    const err = page.locator(".card", { hasText: "실행 결과" }).locator("tbody tr", { hasText: "공공데이터포털" }).first();
    await err.click();
    await page.locator(".extract-detail").waitFor();
    text = await page.locator(".extract-detail").innerText();
    check("오류 결과: 공공데이터포털 오퍼레이션 확인 필요(성공으로 꾸미지 않음)", text.includes("확인 필요") && !text.includes("CSV 내려받기"));
    await page.locator(".extract-detail").scrollIntoViewIfNeeded();
    await shot(page, "07-error-result");
    await page.locator(".extract-detail").getByRole("button", { name: "닫기" }).click();
    // 과거 범위 탐색
    await page.getByRole("button", { name: "선택 해제" }).click();
    await page.getByLabel("지표 검색").fill("VIXCLS");
    await page.locator(".extract-pick tbody tr").first().locator("input[type=checkbox]").check();
    await page.getByLabel("지표 검색").fill("");
    await page.locator("label", { hasText: "조회 방식" }).locator("select").selectOption("range");
    await page.getByRole("button", { name: /실행 계획 보기/ }).click();
    await page.locator(".extract-plan").waitFor();
    await page.getByRole("button", { name: "실행", exact: true }).click();
    await page.locator(".card", { hasText: "실행 결과" }).filter({ hasText: /· 완료 ·/ }).first().waitFor({ timeout: 60000 });
    await page.locator(".card", { hasText: "실행 결과" }).locator("tbody tr").first().click();
    await page.locator(".extract-detail").waitFor();
    text = await page.locator(".extract-detail").innerText();
    check("범위 탐색: 공식 시작·표본 가장 오래된 날·DB 최초 구분", ["공식 제공 시작", "표본에서 본 가장 오래된 날", "DB 최초 저장일"].every((t) => text.includes(t)));
    check("범위 탐색: 실제 최초 제공일로 단정하지 않음", text.includes("단정하지 않습니다"));
    await page.locator(".extract-detail").scrollIntoViewIfNeeded();
    await shot(page, "06-range-probe");
    // 보고서
    const rep = await page.request.get(base + "/api/data/extract/report?format=md");
    const md = await rep.text();
    check("보고서 MD: 파일명·내용·비밀 없음", /stock-extraction-check-\d{8}-\d{6}\.md/.test(rep.headers()["content-disposition"] || "")
      && md.includes("추출") && !SECRETS.some((s) => md.includes(s)) && !md.includes(dir) && !md.includes(ADMIN));
    // 공급처 상태 여섯 가지
    text = await page.locator(".card", { hasText: "공급처 상태(여섯 가지" }).innerText();
    check("공급처 상태: 인증정보·연결 확인·실제 수신·저장 보유·최신성·수집 상태", ["인증정보", "연결 확인", "실제 수신", "저장 보유", "최신성", "수집 상태"].every((t) => text.includes(t)));
    const html = await page.content();
    const mainHtml = await page.locator(".extract").first().innerHTML();
    const leaked = SECRETS.filter((s) => html.includes(s)).concat([ADMIN, MEMBER].filter((s) => mainHtml.includes(s)));
    check("화면 전체: 키·토큰·회원 ID 미표시", leaked.length === 0, leaked.map((s) => s.slice(0, 3) + "…").join(","));
    // 기존 관리자 화면 회귀
    for (const [p, t] of [["/data/providers", "공급처"], ["/data/system", "앱"], ["/data/storage", "저장소별 현황"], ["/data/collect", "매크로"]]) {
      await page.goto(base + p);
      await page.locator("main, .main, body").getByText(t).first().waitFor({ timeout: 15000 });
      check(`기존 화면 유지: ${p}`, true);
    }
    await page.goto(base + "/data/providers");
    await page.waitForTimeout(500);
    // 모바일
    const mob = await newPage(browser, base, { cookie: cookieFor(ADMIN), mobile: true }, errors);
    await mob.goto(base + "/data/extract");
    await mob.locator(".card", { hasText: "추출 조건" }).first().waitFor();
    const over = await mob.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check("모바일: 가로 넘침 없음", over <= 2, `넘침 ${over}px`);
    await shot(mob, "08-mobile");
    // 일반 회원·비로그인
    const mem = await newPage(browser, base, { cookie: cookieFor(MEMBER) }, errors);
    await mem.goto(base + "/data/extract");
    await mem.getByText("데이터 관리는 관리자만 쓸 수 있습니다").waitFor();
    check("일반 회원: 화면 차단", true);
    check("일반 회원: API 403(목록·실행)", (await mem.request.get(base + "/api/data/extract/catalog")).status() === 403
      && (await mem.request.post(base + "/api/data/extract/run", { data: { keys: [] } })).status() === 403);
    check("비로그인: API 401", (await fetch(base + "/api/data/extract/catalog")).status === 401);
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
