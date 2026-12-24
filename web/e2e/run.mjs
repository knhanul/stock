// 브라우저 전체 흐름 시험(합성 전용). 서버를 임시 자료 폴더로 띄우고, 화면을 실제로 눌러 확인한 뒤 화면 사진을 남긴다.
//   node web/e2e/run.mjs [--shots docs/integration/screens] [--port 8799]
// 확인: 시장→테마→종목→관찰→종목 장면 차트→기법 수정·저장→가상 실험→재생→일괄 비교, 맥락(시각·선택·근거·버전) 유지,
//       정상·빈 데이터·지연·끊김 표시, 충돌 조합 실행 차단, 서버 오류를 그대로 표시.
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : d; };
const SHOTS = path.resolve(ROOT, arg("--shots", "docs/integration/screens"));
const PORT = Number(arg("--port", "8799"));
const BASE = `http://127.0.0.1:${PORT}`;
const PY = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");

const results = [];
function check(name, ok, detail = "") {
  results.push({ name, ok: !!ok, detail });
  console.log(`${ok ? "통과" : "실패"}  ${name}${detail ? ` — ${detail}` : ""}`);
}

async function waitHealth() {
  for (let i = 0; i < 100; i++) {
    try { const r = await fetch(`${BASE}/api/health`); if (r.ok) return; } catch { /* 대기 */ }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error("서버가 뜨지 않음");
}
const post = (u, body) => fetch(BASE + u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());

async function main() {
  fs.mkdirSync(SHOTS, { recursive: true });
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "stockapp-e2e-"));
  const env = { ...process.env, PYTHONPATH: path.join(ROOT, "src"), STOCKAPP_LIVE_START_HHMM: "09:20", STOCKAPP_LIVE_SPEED: "1" };
  const srv = spawn(PY, ["-m", "stockapp", "serve", "--data-dir", dataDir, "--port", String(PORT)], { env, stdio: "inherit" });
  const errors = [];
  let browser;
  try {
    await waitHealth();
    await post("/api/clock", { action: "set", t: "09:30" });
    await post("/api/clock", { action: "pause" });
    browser = await chromium.launch();
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => { if (m.type() === "error" && !m.text().includes("409")) errors.push(m.text()); });
    const shot = (n) => page.screenshot({ path: path.join(SHOTS, `${n}.jpg`), fullPage: true, type: "jpeg", quality: 82 });
    const url = () => new URL(page.url());
    // 메뉴(STOCK-02): 좌측 영역별 메뉴 → 하위 탭
    const navTo = async (group, tab) => {
      await page.locator("nav.snav a", { hasText: group }).click();
      if (tab) await page.locator("nav.subtabs a", { hasText: tab }).click();
    };

    // 1. 시장
    await page.goto(BASE + "/market");
    await page.locator(".lede").first().waitFor();
    check("합성 배지 표시", await page.getByText("합성 자료 · 실제 시장 아님").isVisible());
    check("기준 시각 09:30 표시", (await page.locator(".tb-ctx").innerText()).includes("09:30:00"));
    check("수신 상태 정상", (await page.locator(".feedbox .pill").first().innerText()) === "정상");
    await page.locator(".evchip").first().click();
    check("근거 숫자 펼침", await page.locator(".evidence").first().isVisible());
    await shot("01-market");

    // 2. 테마(행 클릭 → 선택 유지)
    await page.locator("tr.click", { hasText: "조선" }).first().click();
    await page.waitForURL(/\/theme/);
    check("테마 선택이 주소에 유지", url().searchParams.get("theme") === "T04", page.url());
    await page.getByRole("heading", { name: "구성 종목", exact: true }).waitFor();
    await shot("02-theme");

    // 3. 종목
    await page.locator("tr.click", { hasText: "합성조선B" }).first().click();
    await page.waitForURL(/\/symbol/);
    check("종목·테마 선택 함께 유지", url().searchParams.get("symbol") === "900402" && url().searchParams.get("theme") === "T04", page.url());
    await page.getByRole("button", { name: /관찰 등록 ·/ }).click();
    await page.getByText(/관찰 등록:|이미 관찰 중입니다/).first().waitFor();
    check("관찰 추가", true);
    await shot("03-symbol");

    // 4. 관찰
    await navTo("실시간 관찰");
    await page.getByText("상태 이력").first().waitFor();
    check("관찰 행 표시", (await page.locator("table.tbl tr", { hasText: "합성조선B" }).count()) > 0);
    check("관찰 이동 후에도 종목 선택 유지", url().searchParams.get("symbol") === "900402");
    await shot("04-watch");

    // 5. 종목 장면 차트
    await navTo("기법 연구소", "종목 장면 차트");
    await page.getByText("한 장면씩 보기").waitFor();
    await page.locator(".scenes button", { hasText: /^1$/ }).click();
    const s1 = await page.locator(".story-text").innerText();
    check("장면 1 문장(CLAUDE.md 예시)", s1.includes("처음 5분 동안 10,000원에서 10,300원 사이"), s1);
    await page.locator(".scenes button", { hasText: "전체" }).click();
    check("차트 그려짐", (await page.locator(".chart svg rect").count()) > 20);
    await shot("05-story");

    // 6. 연구소: 수정·새 전략 저장·버전
    await page.goto(BASE + "/lab" + url().search.replace(/sid=[^&]*&?/, "") + (url().search ? "&" : "?") + "sid=builtin:orb_story");
    await page.getByText("조합 검증").waitFor();
    const hold = page.getByLabel("2단계 유지(분)");
    await hold.fill("8");
    await page.getByRole("button", { name: "복사해서 내 전략으로 저장" }).click();
    await page.waitForURL(/sid=user/);
    const sid = url().searchParams.get("sid");
    check("새 전략 저장(버전 v1)", !!sid && url().searchParams.get("v") === "1", sid || "");
    await page.getByLabel("2단계 유지(분)").fill("9");
    await page.getByRole("button", { name: /새 버전 저장/ }).click();
    await page.waitForURL(/v=2/);
    check("새 버전 v2 저장", url().searchParams.get("v") === "2");
    await page.locator("table:has(caption:text-is('버전 목록')) tr", { hasText: "v1" }).getByRole("button", { name: "비교" }).click();
    await page.locator(".compare").waitFor();
    check("버전 비교 표시", (await page.locator(".compare").innerText()).includes("v1"));
    await shot("06-lab");
    // 충돌 조합은 실행 차단
    await page.getByRole("tab", { name: "고급(구조)" }).click();
    await page.locator("select", { has: page.locator("option", { hasText: "고르기…" }) }).selectOption({ label: "충돌: RSI ≥70 ∧ ≤30" });
    await page.locator(".analysis .pill", { hasText: "논리 충돌" }).waitFor();
    check("충돌 조합 실행 차단 표시", await page.getByText("실행이 차단됩니다").isVisible());
    await shot("06b-lab-conflict");
    await page.getByRole("button", { name: "저장한 버전으로 되돌리기" }).click();
    await page.getByRole("tab", { name: "기본(문장)" }).click();

    // 7. 가상 실험(전략·버전 유지)
    await page.getByRole("button", { name: "가상 실험", exact: true }).click();
    await page.waitForURL(/\/experiment/);
    check("실험 화면에 전략·버전 유지", url().searchParams.get("sid") === sid && url().searchParams.get("v") === "2", page.url());
    await page.getByRole("button", { name: "실험 실행" }).click();
    await page.getByText("1. 표본").waitFor({ timeout: 30000 });
    const kv = await page.locator(".card.hero").first().innerText();
    check("결과에 전략 버전 기록", kv.includes(`${sid} v2`), kv.split("\n")[0] || "");
    await page.locator("summary", { hasText: "근거(재현 정보)" }).click();
    check("결과 해시 표시", (await page.getByText(/[0-9a-f]{16} \(같은 입력이면 같은 해시\)/).count()) > 0);
    await shot("07-experiment");

    // 8. 재생(첫 거래 신호 시점)
    await page.locator("table:has(caption:text-is('거래 내역')) .rowlink").first().click();
    await page.getByRole("button", { name: /신호 확정 .* 시점 재생/ }).click();
    await page.waitForURL(/\/replay/);
    check("재생 모드·시각이 주소에 유지", url().searchParams.get("mode") === "replay" && !!url().searchParams.get("t"), page.url());
    await page.getByText("그 시점 후보").waitFor();
    check("상단 맥락이 재생 시각", (await page.locator(".seg [aria-checked=true]").innerText()) === "재생");
    const tBefore = url().searchParams.get("t");
    await page.getByRole("button", { name: "다음 봉 ▶" }).click();
    await page.waitForTimeout(500);
    check("다음 봉: 실제 이용 가능 시각으로 한 단계 전진(미래 조회 없음)", /^\d\d:\d\d:\d\d$/.test(url().searchParams.get("t") || "") && url().searchParams.get("t") > tBefore, `${tBefore} → ${url().searchParams.get("t")}`);
    await page.getByRole("button", { name: /기록 후 대조/ }).click();
    await page.getByText(/기록 \d+건 · 재생 \d+건/).waitFor({ timeout: 60000 });
    check("기록·재생 대조 일치", (await page.locator(".card", { hasText: "기록 대조" }).locator(".pill").first().innerText()) === "일치");
    await shot("08-replay");

    // 9. 일괄 검증
    await navTo("시뮬레이션", "일괄 검증");
    check("일괄 검증에도 전략 유지", url().searchParams.get("sid") === sid);
    await page.getByRole("button", { name: "일괄 검증 실행" }).click();
    await page.getByRole("heading", { name: "개발 구간" }).waitFor({ timeout: 60000 });
    check("개발·검증 구간 분리 표시", (await page.getByRole("heading", { name: "개발 구간" }).count()) > 0 && (await page.getByRole("heading", { name: "검증 구간" }).count()) > 0);
    await page.getByRole("tab", { name: "상세" }).click();
    await page.getByText("비교: 사후 선택 편향").waitFor();
    await shot("09-batch");

    // 10. 운영(STOCK-02: 관리자는 데이터 관리 > 시스템 관리, 그 밖의 회원은 상단 운영·설정 버튼)
    await page.locator(".btn-settings", { hasText: "데이터 관리" }).click();
    await page.locator("nav.snav a", { hasText: "운영·설정" }).click();
    await page.getByText("차단된 실제 기능").waitFor();
    await page.getByText("실제 증권사 연결").waitFor();
    await page.getByRole("button", { name: "대조 실행" }).click();
    await page.locator(".card", { hasText: "데이터 품질 대조" }).locator("td .pill").first().waitFor();
    check("품질 대조 모두 정상", (await page.locator(".card", { hasText: "데이터 품질 대조" }).locator(".pill-bad").count()) === 0);
    await page.getByRole("button", { name: "숫자 바꿈" }).click();
    await page.getByText(/폐기\(근거에 없는 수치/).waitFor();
    check("AI 모의: 숫자 바꾼 응답 폐기", true);
    await shot("10-ops");

    // 11. 수신 상태: 빈 데이터·지연·끊김
    await page.goto(BASE + "/market");
    await page.locator(".lede").first().waitFor();
    await page.getByRole("button", { name: "개발자 도구" }).click(); // 장애 주입은 개발자 도구 안에 있다
    const feed = page.getByLabel("피드 장면");
    await feed.selectOption("empty");
    await page.getByText(/0으로 채우지 않/).first().waitFor();
    check("빈 데이터: 값 대신 '데이터 없음'", (await page.locator(".feedbox .pill").first().innerText()) === "데이터 없음");
    await shot("11-empty");
    await feed.selectOption("delayed");
    await page.locator(".feedbox .pill", { hasText: "지연" }).waitFor();
    check("지연 표시", true);
    await shot("12-delayed");
    await feed.selectOption("disconnected");
    await post("/api/clock", { action: "set", t: "09:34" });
    await page.locator(".feedbox .pill", { hasText: "끊김" }).waitFor({ timeout: 10000 });
    check("끊김 표시", true);
    await navTo("실시간 관찰");
    await page.getByText(/판단 보류/).first().waitFor({ timeout: 10000 });
    check("끊김 중 관찰은 판단 보류(신규 알림 없음)", true);
    await shot("13-disconnected-watch");
    await post("/api/feed", { scenario: "normal" });

    check("브라우저 오류 없음", errors.length === 0, errors.slice(0, 3).join(" | "));

    // 12. 서버 오류는 그대로 표시(의도한 404)
    await page.goto(BASE + "/symbol?symbol=000000");
    await page.locator(".errorbox").first().waitFor();
    check("없는 종목: 서버 응답 404 그대로 표시", (await page.locator(".errorbox").first().innerText()).includes("404"));
  } finally {
    if (browser) await browser.close();
    srv.kill();
  }
  const failed = results.filter((r) => !r.ok);
  fs.writeFileSync(path.join(SHOTS, "e2e-result.json"), JSON.stringify({ when: new Date().toISOString(), passed: results.length - failed.length, failed: failed.length, results }, null, 2));
  console.log(`\n${results.length - failed.length}/${results.length} 통과`);
  process.exit(failed.length ? 1 : 0);
}

main().catch((e) => { console.error(e); process.exit(1); });
