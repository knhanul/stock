// STOCK-07 /data/schedule 자동 수집 관리 · /data/gaps 누락 데이터 관리 브라우저 시험:
// 화면 열기·계획 미리보기·판단 실행·누락 탐색은 외부 공급처 호출 0, 전체 활성화는 이용조건이 확인된 지표만 켬, 판단 실행 → 수집 워커 수신 → NAS 저장 →
// 최신 상태, 같은 판단을 다시 해도 새 대기열 없음, 누락 탐색 결과, 시장 이야기 준비 현황, 내부 신호 토큰, 권한·모바일·비밀값 노출 없음.
// (가짜 회원·가짜 키·가짜 응답·모의 NAS 만, 실제 외부 호출 없음)
//   PYTHON=/tmp/v/bin/python node web/e2e/stock07.mjs [--shots <폴더>] [--port 8808]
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
const SHOTS = path.resolve(ROOT, arg("--shots", "docs/stock-integration/screens/STOCK-07"));
const PORT = Number(arg("--port", "8808"));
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
  for (let i = 0; i < 300; i++) {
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
  page.on("console", (m) => { if (m.type() === "error" && !/40[0-9]|429|503/.test(m.text())) errors.push(m.text()); });
  return page;
}
const listCard = (page) => page.locator(".card", { hasText: "자동 수집 목록" }).first();
const rowOf = (page, name, provLabel) => listCard(page).locator("table.tbl tbody tr", { hasText: name }).filter({ hasText: provLabel }).first();

async function main() {
  fs.mkdirSync(SHOTS, { recursive: true });
  const browser = await chromium.launch();
  const errors = [];
  const shot = (page, n, full = false) => page.screenshot({ path: path.join(SHOTS, `${n}.jpg`), fullPage: full, type: "jpeg", quality: 80 });
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-s07-"));
  const proc = spawn(PY, [path.join(ROOT, "web/e2e/stock07_server.py"), dir, String(PORT)], { env: env0, stdio: ["ignore", "ignore", "inherit"] });
  const calls = () => { try { return Number(fs.readFileSync(path.join(dir, "fake_calls.txt"), "utf8") || 0); } catch { return 0; } };
  const base = `http://127.0.0.1:${PORT}`;
  try {
    await up(base);
    const cookie = cookieFor(ADMIN);
    const page = await newPage(browser, base, { cookie }, errors);
    const c0 = calls();
    await page.goto(base + "/data/schedule");
    await listCard(page).waitFor();
    let text = await page.locator("body").innerText();
    check("요약 10칸", ["자동 수집 활성 지표", "오늘 수집 예정", "오늘 수집 완료", "현재 수집 중", "실패", "재시도 예정", "공급처 발표 대기", "데이터 누락", "NAS 연결 상태", "다음 수집 예정"].every((t) => text.includes(t)));
    const heads = await listCard(page).locator("table.tbl thead th").allInnerTexts();
    check("목록 13열(+선택)", heads.length >= 13 && ["지표명", "공급처", "데이터 분류", "자동 수집", "수집 예정 시간", "주기", "최종 데이터 기준일", "최종 정상 수집", "최근 수집 건수", "현재 상태", "연속 실패", "다음 실행 예정"].every((h) => heads.some((x) => x.includes(h))), heads.join("|"));
    check("오늘의 시장 이야기 준비 현황 표시", text.includes("오늘의 시장 이야기 준비 현황") && /핵심 지표 12개 중/.test(text), text.match(/핵심 지표 12개 중[^\n]*/)?.[0]);
    check("좌측 메뉴: 자동 수집 관리·누락 데이터 관리", (await page.locator("nav a", { hasText: "자동 수집 관리" }).count()) > 0 && (await page.locator("nav a", { hasText: "누락 데이터 관리" }).count()) > 0);
    check("처음엔 모두 꺼짐", /자동 수집 활성 지표\s*0/.test(text), text.match(/자동 수집 활성 지표\s*\d+/)?.[0]);
    await shot(page, "01-schedule", true);
    // 계획 미리보기
    await page.getByRole("button", { name: "실행 계획 미리보기" }).click();
    await page.getByText("지금 실행 대상").first().waitFor().catch(() => {});
    await sleep(300);
    check("화면 열기·계획 미리보기: 외부 호출 0", calls() === c0, `${calls() - c0}회`);
    // 전체 활성화(이용조건 확인된 것만)
    await page.getByRole("button", { name: "전체 활성화" }).click();
    await page.locator("[role=status]").first().waitFor();
    const em = await page.locator("[role=status]").first().innerText();
    check("전체 활성화: 변경 + 제외 사유 안내", /전체 활성화: \d+개 변경/.test(em) && em.includes("제외"), em);
    await sleep(500);
    const fredRow = await rowOf(page, "미국 국채 10년", "FRED").innerText();
    check("이용조건·실제 수신이 확인된 FRED 10년 켜짐", fredRow.includes("켜짐"), fredRow);
    const ecosRow = await rowOf(page, "국고채 3년", "ECOS").innerText().catch(() => "");
    check("이용조건 미확인 ECOS 는 켜지지 않음", !ecosRow || ecosRow.includes("꺼짐"), ecosRow);
    check("활성화: 외부 호출 0", calls() === c0);
    // 판단 실행 → 워커 수신
    await page.getByRole("button", { name: "지금 자동 수집 판단 실행" }).click();
    await page.getByText(/지금 판단 실행: 수집 \d+개/).waitFor();
    const tm = await page.locator("[role=status]").first().innerText();
    const enq = Number(tm.match(/수집 (\d+)개/)?.[1] || 0);
    check("판단 실행: 수집 대기열 등록(판단 자체는 외부 호출 0)", enq > 0, tm);
    let ok = false;
    for (let i = 0; i < 120 && !ok; i++) {
      await sleep(500);
      const r = await (await page.request.get(base + "/api/data/autocollect/overview")).json();
      const row = r.data.rows.find((x) => x.series_id === "RATE.US.UST10Y" && x.provider_id === "fred");
      ok = !!row?.last_ok_at && !row?.task;
    }
    check("수집 워커가 받아 NAS 저장 → 최종 정상 수집 기록", ok);
    check("실제 수신은 워커만(가짜 공급처 호출 > 0)", calls() > c0, `${calls() - c0}회`);
    // 같은 판단 다시
    const t2 = await (await page.request.post(base + "/api/data/autocollect/tick", { data: {} })).json();
    check("다시 판단해도 이미 받은 지표는 대기열에 넣지 않음", t2.data.enqueued < enq, JSON.stringify({ enq, again: t2.data.enqueued }));
    await page.reload();
    await listCard(page).waitFor();
    text = await page.locator("body").innerText();
    check("최근 실행 신호 기록 표시", text.includes("최근 실행 신호") && (text.includes("관리자") || text.includes("admin")));
    await shot(page, "02-schedule-after", true);
    // 보고서
    const rep = await page.request.get(base + "/api/data/autocollect/report?period=today&format=md");
    const repText = await rep.text();
    check("보고서(MD) 내려받기·비밀값 없음", rep.ok() && repText.includes("성공률") && SECRETS.every((s) => !repText.includes(s)) && !repText.includes(ADMIN));
    // 누락 데이터 관리
    const g0 = calls();
    await page.goto(base + "/data/gaps");
    await page.locator(".card", { hasText: "누락 목록" }).waitFor();
    text = await page.locator("body").innerText();
    check("누락 요약 8칸", ["누락이 있는 지표", "확정 누락", "누락 의심", "발표·제공 대기", "재수집 가능", "복구 완료", "관리자 확인 필요", "원천 자료 없음"].every((t) => text.includes(t)));
    const gh = await page.locator(".card", { hasText: "누락 목록" }).locator("table.tbl thead th").allInnerTexts();
    check("누락 목록 11열", gh.length === 11, gh.join("|"));
    await page.getByRole("button", { name: "전체 누락 탐색" }).click();
    await page.getByText(/누락 탐색 \d+개를 대기열/).waitFor();
    let scanned = false;
    for (let i = 0; i < 120 && !scanned; i++) {
      await sleep(500);
      const r = await (await page.request.get(base + "/api/data/gaps/overview")).json();
      scanned = !!r.data.summary.at_kst && r.data.scans.some((j) => j.kind === "gapscan" && j.state === "done");
    }
    check("누락 탐색 완료(워커가 NAS 만 읽음)", scanned);
    check("누락 화면·탐색: 외부 공급처 호출 0", calls() === g0, `${calls() - g0}회`);
    await page.reload();
    await page.locator(".card", { hasText: "누락 목록" }).waitFor();
    await shot(page, "03-gaps", true);
    // /data/schedules → /data/schedule
    await page.goto(base + "/data/schedules");
    await sleep(500);
    check("예전 주소 /data/schedules → /data/schedule", page.url().includes("/data/schedule") && !page.url().endsWith("/data/schedules"), page.url());
    // 내부 신호
    const ni = await fetch(base + "/api/internal/jobs/md-auto", { method: "POST" });
    check("내부 신호 md-auto: 토큰 없으면 거부", ni.status === 401 || ni.status === 403 || ni.status === 503, String(ni.status));
    // 비밀값
    const all = await page.content();
    const ovj = await (await page.request.get(base + "/api/data/autocollect/overview")).text();
    check("화면·응답에 키·세션 비밀 없음", SECRETS.every((s) => !all.includes(s) && !ovj.includes(s)));
    // 모바일
    const m = await newPage(browser, base, { cookie, mobile: true }, errors);
    await m.goto(base + "/data/schedule");
    await listCard(m).waitFor();
    const ow = await m.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check("모바일: 화면 가로 넘침 없음(표는 표 안에서 스크롤)", ow <= 2, `넘침 ${ow}px`);
    await shot(m, "04-mobile");
    // 회원(관리자 아님)
    const mem = await newPage(browser, base, { cookie: cookieFor(MEMBER) }, errors);
    const r1 = await mem.request.get(base + "/api/data/autocollect/overview");
    const r2 = await mem.request.get(base + "/api/data/gaps/overview");
    const r3 = await mem.request.post(base + "/api/data/autocollect/enable", { data: { enabled: true, scope: "all" } });
    check("회원은 API 403(조회·변경)", r1.status() === 403 && r2.status() === 403 && r3.status() === 403, `${r1.status()} ${r2.status()} ${r3.status()}`);
    await mem.goto(base + "/data/schedule");
    await sleep(800);
    check("회원 화면: 자동 수집 목록 없음", (await listCard(mem).count()) === 0);
    check("브라우저 오류 없음", errors.length === 0, errors.join(" | "));
  } finally {
    proc.kill();
    await browser.close();
  }
  const bad = results.filter((r) => !r.ok);
  console.log(`\n${results.length - bad.length}/${results.length} 통과`);
  process.exit(bad.length ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
