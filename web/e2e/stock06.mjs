// STOCK-06 /data/backfill 과거 데이터 수집 브라우저 시험: 화면 열기·조건·계획은 외부 호출 0, 이용조건 미확인 차단 → 공급처 화면에서
// 후보 미리보기·확인 값 적용 → 계획 → 요청 → 수집 워커 진행·완료 → NAS 저장 건수 → 상세(NAS 연도별·차트·값 목록) → 야후 이관 미리보기,
// 권한·모바일·비밀값 노출 없음(가짜 회원·가짜 키·가짜 응답·모의 NAS 만, 실제 외부 호출 없음).
//   PYTHON=/tmp/v/bin/python node web/e2e/stock06.mjs [--shots <폴더>] [--port 8807]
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
const SHOTS = path.resolve(ROOT, arg("--shots", "docs/stock-integration/screens/STOCK-06"));
const PORT = Number(arg("--port", "8807"));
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
const rowOf = (page, name, provLabel) => page.locator("table.tbl tbody tr", { hasText: name }).filter({ hasText: provLabel }).first();

async function main() {
  fs.mkdirSync(SHOTS, { recursive: true });
  const browser = await chromium.launch();
  const errors = [];
  const shot = (page, n, full = false) => page.screenshot({ path: path.join(SHOTS, `${n}.jpg`), fullPage: full, type: "jpeg", quality: 80 });
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-s06-"));
  const proc = spawn(PY, [path.join(ROOT, "web/e2e/stock06_server.py"), dir, String(PORT)], { env: env0, stdio: ["ignore", "ignore", "inherit"] });
  const calls = () => { try { return Number(fs.readFileSync(path.join(dir, "fake_calls.txt"), "utf8") || 0); } catch { return 0; } };
  const base = `http://127.0.0.1:${PORT}`;
  try {
    await up(base);
    const cookie = cookieFor(ADMIN);
    const page = await newPage(browser, base, { cookie }, errors);
    await page.goto(base + "/data/backfill");
    await page.locator(".card", { hasText: "수집 대상" }).first().waitFor();
    let text = await page.locator("body").innerText();
    check("요약 칸 10개(전체 지표…NAS 저장 용량)", ["전체 지표", "수집 가능", "대기", "진행 중", "완료", "부분 완료", "오류", "이용조건 확인 필요", "NAS 저장 건수", "NAS 저장 용량"].every((t) => text.includes(t)));
    check("전체 지표 62 · 연결 77 설명", /전체 지표\s*62/.test(text) && text.includes("목록 77개"), text.match(/목록 \d+개/)?.[0]);
    check("좌측 메뉴에 '과거 데이터 수집'", await page.locator("nav a", { hasText: "과거 데이터 수집" }).count() > 0);
    check("수집 워커 상태 표시", text.includes("수집 워커 실행 중"));
    const r10 = rowOf(page, "미국 국채 10년", "FRED");
    check("이용조건 미확인 → 수집 불가 사유 표시", (await r10.innerText()).includes("장기 데이터 저장"), await r10.innerText());
    // 필터
    await page.getByLabel("공급처").first().selectOption("fred");
    const nFred = await page.locator("table.tbl tbody tr").count();
    check("필터: 공급처 FRED 만", nFred >= 10 && nFred < 30, `${nFred}행`);
    await page.getByLabel("공급처").first().selectOption("");
    await page.getByLabel("핵심만").check();
    const nCore = await page.locator("table.tbl tbody tr").count();
    check("필터: 핵심만", nCore > 0 && nCore < 77, `${nCore}행`);
    await page.getByLabel("핵심만").uncheck();
    // 계획 미리보기(선택 없이 '수집 가능 전체') — 미확인이라 대상 0, 외부 호출 0
    await page.getByRole("button", { name: "수집 가능 전체 수집(계획)" }).click();
    await page.locator(".plan").waitFor();
    check("계획 미리보기: 이용조건 미확인이면 대상 0", (await page.locator(".plan").innerText()).includes("대상0개") || (await page.locator(".plan").innerText()).includes("0개 연결"));
    check("화면·필터·계획: 외부 호출 0회", calls() === 0, `호출 ${calls()}`);
    await shot(page, "01-backfill-before-terms");

    // 공급처 화면에서 이용조건: 후보 미리보기 → 적용
    await page.goto(base + "/data/providers?p=fred&tab=terms");
    await page.locator(".bulk-terms").waitFor();
    text = await page.locator("body").innerText();
    check("이용조건 항목 8종 + 제한 사항·메모 열", ["개인 조회", "개인 분석", "장기 데이터 저장", "자동 수집", "내부 웹서비스 표시", "외부 AI 전달", "외부 공개", "제3자 재배포"].every((t) => text.includes(t))
      && text.includes("제한 사항") && text.includes("관리자 메모"));
    await page.locator(".bulk-terms details summary").click();
    check("정책 후보 표시(자동 적용 안 함)", (await page.locator(".bulk-terms details").innerText()).includes("자동 적용 안 함"));
    check("개별 검토 대상 VIXCLS 표시", (await page.locator(".bulk-terms details").innerText()).includes("VIXCLS"));
    await page.getByRole("button", { name: "후보로 미리보기" }).click();
    await page.locator(".bulk-terms .plan").waitFor();
    const pvText = await page.locator(".bulk-terms .plan").innerText();
    check("미리보기: NAS 적재 준비 전→후 개수", pvText.includes("NAS 적재 준비") && /READY \d+/.test(pvText), pvText.slice(0, 160));
    await shot(page, "02-terms-preview", true);
    await page.getByRole("button", { name: "미리보기 내용대로 적용" }).click();
    await page.getByText("일괄 적용").first().waitFor();
    check("적용 완료 메시지(이력 보존)", (await page.locator("body").innerText()).includes("이전 값은 이력으로 남습니다"));
    // 개별 예외: 2년물 장기 저장 금지(여러 지표 고르기 UI)
    await page.locator(".bulk-terms .chips label", { hasText: "미국 국채 2년" }).first().locator("input").check();
    await page.getByLabel("일괄 예외 항목").selectOption("long_term");
    await page.getByLabel("일괄 예외 상태").selectOption("forbidden");
    await page.getByLabel("일괄 예외 근거").fill("시험: 지표별 예외");
    await page.getByRole("button", { name: /선택 1개 미리보기/ }).click();
    await page.locator(".bulk-terms .plan").waitFor();
    await page.getByRole("button", { name: "미리보기 내용대로 적용" }).click();
    await page.getByText("일괄 적용").first().waitFor();

    // 다시 과거 데이터 수집: 수집 가능 → 계획 → 요청 → 워커 완료
    await page.goto(base + "/data/backfill");
    await page.locator(".card", { hasText: "수집 대상" }).first().waitFor();
    const r10b = rowOf(page, "미국 국채 10년", "FRED");
    check("이용조건 적용 후 수집 가능", !(await r10b.innerText()).includes("수집 불가"), await r10b.innerText());
    check("지표별 예외: 2년물은 수집 불가", (await rowOf(page, "미국 국채 2년", "FRED").innerText()).includes("수집 불가"));
    await r10b.locator("input[type=checkbox]").check();
    await page.getByLabel("수집 기간", { exact: true }).selectOption("1y");
    await page.getByRole("button", { name: /선택 1개 계획 미리보기/ }).click();
    await page.locator(".plan").waitFor();
    const plan = await page.locator(".plan").innerText();
    check("계획: 예상 호출·구간·용량·소요 표시", ["예상 외부 호출", "예상 구간", "예상 NAS 용량", "예상 소요"].every((t) => plan.includes(t)));
    check("계획 미리보기도 외부 호출 0회", calls() === 0, `호출 ${calls()}`);
    await shot(page, "03-plan");
    await page.getByRole("button", { name: /이 계획으로 수집 요청/ }).click();
    await page.getByText(/작업 bf.* 요청/).waitFor();
    let done = false;
    for (let i = 0; i < 60 && !done; i++) {
      await sleep(1000);
      await page.getByRole("button", { name: "다시 읽기" }).click();
      done = (await rowOf(page, "미국 국채 10년", "FRED").innerText()).includes("수집 완료");
    }
    check("수집 워커가 완료(수집 완료 표시)", done, await rowOf(page, "미국 국채 10년", "FRED").innerText());
    check("수집 중 외부 호출은 워커만(1회 이상)", calls() >= 1, `호출 ${calls()}`);
    text = await page.locator(".stats").innerText();
    check("NAS 저장 건수 > 0", /NAS 저장 건수\s*[1-9]/.test(text), text.replace(/\n/g, " "));
    check("작업 목록에 완료 작업", (await page.locator(".card", { hasText: "수집 작업" }).innerText()).includes("완료"));
    await shot(page, "04-done", true);
    // 상세보기 → NAS 자료 보기
    await rowOf(page, "미국 국채 10년", "FRED").getByRole("button", { name: "상세보기" }).click();
    const det = page.locator(".card", { hasText: "FRED 상세" });
    await det.waitFor();
    await det.getByRole("heading", { name: "수집 이력" }).waitFor({ timeout: 10000 }).catch(() => undefined);
    check("상세: 수집 이력", (await det.innerText()).includes("수집 이력"));
    await det.getByRole("button", { name: "NAS 자료 보기(읽기 전용)" }).click();
    await det.getByText("연도별 건수").waitFor();
    const dt = await det.innerText();
    check("상세: 연도별 건수·누락 구간·NAS 수집 기록·값 목록", ["연도별 건수", "누락 구간", "NAS 수집 기록", "값 목록"].every((t) => dt.includes(t)));
    check("상세: 차트(서버에서 줄인 점)", (await det.locator("svg").count()) > 0 && dt.includes("전체 자료는 브라우저로 보내지 않습니다"));
    await det.getByRole("button", { name: "더 과거" }).click();
    await sleep(400);
    check("상세: 값 목록 다음 쪽", (await det.getByRole("button", { name: "더 최근" }).count()) > 0);
    await shot(page, "05-detail", true);
    // 야후 이관 미리보기
    const n0 = calls();
    await page.getByRole("button", { name: "이관 미리보기" }).click();
    const yc = page.locator(".card", { hasText: "야후 기존 자료" });
    await yc.getByText("미리보기").nth(1).waitFor();
    await sleep(300);
    const yt = await yc.innerText();
    check("야후 이관 미리보기: 9종·원본 건수·NAS 기존·새로 저장", (await yc.locator("tbody tr").count()) === 9 && yt.includes("새로 저장"), `${await yc.locator("tbody tr").count()}행`);
    check("야후 이관 미리보기: 외부 호출 0", calls() === n0);
    await shot(page, "06-yahoo-preview");
    // 비밀값 노출 없음
    const all = await page.content();
    check("화면에 키·세션 비밀 없음", SECRETS.every((s) => !all.includes(s)));
    // 모바일
    const m = await newPage(browser, base, { cookie, mobile: true }, errors);
    await m.goto(base + "/data/backfill");
    await m.locator(".card", { hasText: "수집 대상" }).first().waitFor();
    const ow = await m.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check("모바일: 화면 가로 넘침 없음(표는 표 안에서 스크롤)", ow <= 2, `넘침 ${ow}px`);
    await shot(m, "07-mobile");
    // 회원(관리자 아님)
    const mem = await newPage(browser, base, { cookie: cookieFor(MEMBER) }, errors);
    const resp = await mem.request.get(base + "/api/data/backfill/overview");
    check("회원은 API 403", resp.status() === 403);
    await mem.goto(base + "/data/backfill");
    await sleep(800);
    check("회원 화면: 수집 대상 표 없음", (await mem.locator(".card", { hasText: "수집 대상" }).count()) === 0);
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
