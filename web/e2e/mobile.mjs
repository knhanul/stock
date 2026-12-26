// 스마트폰 화면(/m) 최소 시험(합성 전용): 첫 접속 분기, 다섯 탭, 이동·뒤로 가기, 관찰 등록·해제·되돌리기, 시점 고정, 가로 넘침, 손님 계정.
//   PYTHON=python node web/e2e/mobile.mjs [--shots /tmp/mobile] [--port 8821]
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
const SHOTS = path.resolve(ROOT, arg("--shots", path.join(os.tmpdir(), "mobile")));
const PORT = Number(arg("--port", "8821"));
const BASE = `http://127.0.0.1:${PORT}`, AUTH = `http://127.0.0.1:${PORT + 1}`;
const PY = process.env.PYTHON || "python3";
const PHONE = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true };

let fails = 0, n = 0;
const check = (name, ok, detail = "") => { n++; if (!ok) fails++; console.log(`${ok ? "통과" : "실패"}  ${name}${!ok && detail ? ` — ${detail}` : ""}`); };
const post = (u, body) => fetch(BASE + u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());
const up = async (b) => { for (let i = 0; i < 150; i++) { try { if ((await fetch(`${b}/api/health`)).ok) return; } catch { /* 대기 */ } await new Promise((r) => setTimeout(r, 200)); } throw new Error("서버가 뜨지 않음"); };

async function main() {
  fs.mkdirSync(SHOTS, { recursive: true });
  const env = { ...process.env, PYTHONPATH: path.join(ROOT, "src"), STOCKAPP_LIVE_START_HHMM: "09:20" };
  const authEnv = { ...env, STOCKAPP_AUTH_MODE: "nuni_id", STOCKAPP_PUBLIC_READ: "1", NUNI_ID_ISSUER: "https://id.example", NUNI_ID_CLIENT_ID: "ux", NUNI_ID_CLIENT_SECRET: "mobile-only-not-real",
    NUNI_ID_REDIRECT_URI: `${AUTH}/auth/nuni/callback`, STOCKAPP_ALLOWED_NUNI_SUBS: "11111111-1111-4111-8111-111111111111", STOCKAPP_COOKIE_SECURE: "0" };
  const dirs = [0, 1].map(() => fs.mkdtempSync(path.join(os.tmpdir(), "mobile-")));
  execFileSync(PY, [path.join(ROOT, "web/e2e/ux_home_fixture.py"), dirs[0]], { env, stdio: "ignore" });
  const run = (dir, port, e) => spawn(PY, ["-m", "stockapp", "serve", "--data-dir", dir, "--port", String(port)], { env: e, stdio: "ignore" });
  const srv = [run(dirs[0], PORT, env), run(dirs[1], PORT + 1, authEnv)];
  let browser;
  try {
    await Promise.all([up(BASE), up(AUTH)]);
    await post("/api/clock", { action: "set", t: "10:30" }); await post("/api/clock", { action: "pause" });
    browser = await chromium.launch();
    const errors = [];
    const open = async (opt = PHONE, base = BASE) => {
      const p = await (await browser.newContext(opt)).newPage();
      p.on("pageerror", (e) => errors.push(`${p.url()} ${e.message}`));
      p.settle = () => p.waitForTimeout(900);
      p.at = async (u) => { await p.goto(base + u); await p.settle(); };
      p.path = () => new URL(p.url()).pathname;
      p.text = () => p.locator("#main").innerText();
      p.tap1 = async (l) => { await l.tap(); await p.settle(); };
      p.wide = () => p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      p.shot = async (name) => { check(`${name}: 가로로 넘치지 않는다`, (await p.wide()) <= 0, String(await p.wide())); await p.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true }); };
      return p;
    };

    // ---- 1. 첫 접속과 화면 선택
    const pc = await open({ viewport: { width: 1440, height: 900 } });
    await pc.at("/");
    check("PC 첫 접속은 기존 홈", pc.path() === "/home" && !(await pc.locator(".to-m").isVisible()));
    const p = await open();
    await p.at("/");
    check("휴대폰 첫 접속은 스마트폰 홈", p.path() === "/m" && (await p.locator(".m-tabs a").count()) === 5);
    await p.at("/?symbol=900402&sid=builtin:orb5");
    check("분석 조건이 붙은 옛 주소는 조건을 지닌 채 시장 현황", p.path() === "/m/market" && p.url().includes("symbol=900402"));
    for (const [u, to] of [["/home", "/m"], ["/market?mode=fixed&date=2026-12-17&t=09%3A40", "/m/market"], ["/theme?theme=T04", "/m/theme"], ["/symbol", "/m/find"], ["/symbol?symbol=900402", "/m/symbol"], ["/watch", "/m/watch"], ["/watch?watch_id=5", "/m/watch/5"], ["/stories#st-fx", "/m/story"], ["/learn", "/m/learn"], ["/learn/rsi#one", "/m/learn/rsi"],
      ["/stories/similar?pick=2026-08-31", "/m/similar"], ["/stories/events", "/m/events"], ["/stories/archive", "/m/archive"], ["/story", "/m/chart"], ["/replay", "/m/replay"], ["/lab", "/m/lab"], ["/trend-lab", "/m/trend-lab"], ["/experiment", "/m/experiment"], ["/batch", "/m/batch"]]) {
      await p.at(u); check(`기존 주소 ${u} 도 아래 메뉴가 있는 화면`, p.path() === to && (await p.locator(".m-tabs").isVisible()) && new URL(u, BASE).hash === new URL(p.url()).hash, p.url());
    }
    for (const u of ["/ops", "/data"]) {
      await p.at(u); check(`스마트폰 화면이 없는 ${u} 에도 아래 메뉴`, p.path() === u && (await p.locator(".m-tabs").isVisible()) && (await p.locator(".m-tabs").count()) === 1, p.url());
    }
    await p.screenshot({ path: path.join(SHOTS, "15-pc-screen.png") });
    const f = await open({ ...PHONE, viewport: { width: 690, height: 830 } });
    await f.at("/home"); check("펼친 접이식 휴대폰", f.path() === "/m" && (await f.locator(".m-tabs").isVisible()));
    const doc = await fetch(`${BASE}/m`); check("첫 문서는 새 판이 있는지 늘 확인한다", doc.headers.get("cache-control") === "no-cache");
    await p.evaluate(() => localStorage.clear()); await p.at("/");
    await p.shot("01-home");

    // ---- 2. 시장 → 테마 → 종목 → 뒤로
    await p.tap1(p.getByRole("button", { name: "시장 현황 자세히 보기" }));
    check("시장 현황", p.path() === "/m/market"); await p.shot("02-market");
    await p.tap1(p.locator("#market-themes .m-row").first());
    check("테마", p.path() === "/m/theme" && (await p.text()).includes("구성 종목")); await p.shot("03-theme");
    await p.tap1(p.locator("#theme-members .m-row").first());
    check("종목", p.path() === "/m/symbol" && (await p.locator(".m-chart svg").isVisible())); await p.shot("04-symbol");
    await p.tap1(p.getByRole("button", { name: "뒤로" }));
    check("뒤로 단추는 직전 화면", p.path() === "/m/theme");

    // ---- 3. 종목 찾기
    await p.tap1(p.locator(".m-tabs a", { hasText: "종목 찾기" }));
    await p.shot("05-find");
    await p.tap1(p.getByRole("button", { name: /조건 바꾸기/ }));
    await p.getByLabel(/최근 15분 상대 거래량/).fill("0.5");
    await p.screenshot({ path: path.join(SHOTS, "06-find-filter.png") });
    await p.tap1(p.getByRole("button", { name: "적용", exact: true }));
    check("조건을 바꾸면 화면에 적용한 값이 나온다", (await p.text()).includes("상대 거래량 0.5배 이상"));
    await p.getByRole("searchbox").fill("조선B"); await p.settle();
    await p.tap1(p.locator(".m-row").first());
    check("이름으로 찾아 종목을 연다", p.path() === "/m/symbol" && (await p.locator("h1").innerText()) === "합성조선B");

    // ---- 4. 관찰 등록 → 목록 → 상세 → 해제 → 되돌리기
    await p.tap1(p.getByRole("button", { name: "이 기법으로 관찰하기" }));
    check("관찰 등록", (await p.text()).includes("관찰을 시작했습니다"));
    await p.tap1(p.locator(".m-tabs a", { hasText: "관찰" }));
    check("관찰 목록에 나온다", (await p.locator(".m-wcard").count()) === 1); await p.shot("07-watch");
    await p.tap1(p.locator(".m-wcard"));
    check("관찰 상세는 따로 주소를 갖는다", /^\/m\/watch\/\d+$/.test(p.path())); await p.shot("08-watch-one");
    await p.goBack(); await p.settle();
    check("휴대폰 뒤로 가기로 목록에 돌아온다", p.path() === "/m/watch");
    await p.tap1(p.locator(".m-wcard"));
    await p.tap1(p.getByRole("button", { name: "관찰 해제" })); await p.tap1(p.getByRole("button", { name: "해제", exact: true }));
    check("해제하면 목록에서 빠진다", p.path() === "/m/watch" && (await p.locator(".m-wcard").count()) === 0);
    await p.tap1(p.getByRole("button", { name: "되돌리기" }));
    check("되돌리기", (await p.locator(".m-wcard").count()) === 1);
    await p.tap1(p.locator(".m-tabs a", { hasText: "홈" }));
    check("홈에도 내 관찰이 나온다", (await p.text()).includes("합성조선B"));

    // ---- 5. 시장 이야기
    await p.tap1(p.locator(".m-tabs a", { hasText: "시장 이야기" }));
    const scenes = await p.locator(".m-st > .m-chips .chip").count();
    check("한 장면씩 보인다", scenes > 3 && (await p.locator(".m-scene section").count()) === 1); await p.shot("09-story");
    for (let i = 1; i < scenes; i++) { await p.locator(".m-next button").last().tap(); await p.waitForTimeout(150); check(`장면 ${i + 1} 표시`, (await p.locator(".m-scene section").count()) === 1 && (await p.wide()) <= 0); if (i === 2) await p.shot("10-story-world"); }

    // ---- 6. 개념 배우기와 연결
    await p.at("/m/learn"); await p.shot("11-learn");
    await p.tap1(p.locator(".learn-list a").first());
    check("개념 배우기 읽기", /^\/m\/learn\/.+/.test(p.path()) && (await p.locator(".comic").count()) > 0); await p.shot("12-article");
    const links = await p.evaluate(() => [...document.querySelectorAll("#main a[href]")].map((a) => new URL(a.href).pathname));
    check("글 안의 연결도 스마트폰 화면", links.every((x) => x === "/m" || x.startsWith("/m/")), links.join());

    // ---- 7. 시점 고정, 용어 설명, 더보기
    await p.at("/m/market");
    await p.tap1(p.locator(".m-time-b"));
    await p.locator(".m-sheet input[type=time]").fill("09:40");
    await p.tap1(p.getByRole("button", { name: "이 시점으로 보기" }));
    check("지난 시점으로 본다", new URL(p.url()).searchParams.get("mode") === "fixed" && (await p.locator(".m-time").innerText()).includes("09:40"));
    await p.tap1(p.getByRole("button", { name: "지금으로" }));
    check("실시간으로 돌아온다", !new URL(p.url()).searchParams.get("mode"));
    await p.tap1(p.locator(".cb").first());
    check("용어 설명 판", await p.locator(".cp-sheet").isVisible());
    await p.keyboard.press("Escape");
    await p.at("/m/more"); await p.shot("13-more");
    await p.tap1(p.getByRole("button", { name: "운영·설정" }));
    check("더보기에서 기존 화면을 열고 돌아올 수 있다", p.path() === "/ops" && (await p.locator("button.back").count()) === 1);
    await p.tap1(p.locator("button.back")); check("PC 화면에서 돌아온다", p.path() === "/m/more");
    await p.tap1(p.getByRole("button", { name: "뒤로" })); check("돌아온 뒤의 뒤로는 PC 화면이 아니라 윗단계로 간다", p.path() === "/m");
    await p.at("/m/more"); await p.tap1(p.getByRole("button", { name: "PC 화면으로 보기" }));
    check("PC 화면 고르기", p.path() === "/home");
    await p.at("/"); check("고른 뒤에는 첫 접속도 PC 홈", p.path() === "/home" && (await p.locator(".m-tabs").count()) === 0);
    await p.tap1(p.locator(".to-m")); check("스마트폰 화면으로 보기", p.path() === "/m" && (await p.locator(".m-tabs").isVisible()));
    await p.at("/home"); check("돌아온 뒤에는 기존 주소도 다시 스마트폰 화면", p.path() === "/m");

    // ---- 7-2. 종목 장면 차트, 다시보기, 과거 유사 시장, 연구소, 시뮬레이션(2차)
    const q = await open(), chip = (t) => q.locator(".m-chips .chip", { hasText: t }).first(), btn = (name) => q.getByRole("button", { name, exact: true }), sp = (k) => new URL(q.url()).searchParams.get(k);
    await q.at("/m/symbol?symbol=900402"); await q.tap1(q.locator(".m-row", { hasText: "종목 장면 차트" }));
    check("종목에서 종목 장면 차트", q.path() === "/m/chart" && (await q.locator("h1").innerText()) === "합성조선B" && (await q.locator(".chart.compact svg").isVisible())); await q.shot("16-chart");
    await q.tap1(q.locator(".m-next button").last()); await q.tap1(q.locator(".m-next button").last());
    check("장면을 넘기면 글과 차트가 함께 바뀐다", (await chip("2.").getAttribute("aria-pressed")) === "true" && (await q.locator(".story-text").innerText()).length > 5);
    await q.tap1(chip("전체")); const bars = () => q.locator(".chart.compact rect[rx='1']").count(); const allBars = await bars(); await q.tap1(chip("최근 30분")); check("차트 구간 바꾸기", (await bars()) < allBars, `${allBars} → ${await bars()}`);
    await q.at("/m/replay?mode=replay&date=2026-12-17&t=10:00"); const steps = () => q.evaluate(() => history.length); const h0 = await steps();
    for (let i = 0; i < 3; i++) await q.tap1(btn("다음 봉")); check("다시보기 한 봉씩 옮기기, 방문 기록은 쌓지 않음", sp("t") > "10:00" && (await steps()) === h0, q.url());
    check("모의훈련에서는 이후 사건을 보이지 않는다", (await q.locator(".m-row .pill", { hasText: "이후" }).count()) === 0 && (await btn("다음 사건").count()) === 0);
    await q.tap1(q.locator("#main .m-row").first()); check("후보를 누르면 그 시각까지의 그래프", await q.locator("#rp-pick .m-chart svg").isVisible()); await q.shot("17-replay");
    const t0 = sp("t"); await q.tap1(btn("재생")); await q.waitForTimeout(1500); await q.tap1(btn("멈춤")); const t1 = sp("t"); await q.waitForTimeout(1200); check("재생과 멈춤", t1 > t0 && sp("t") === t1, `${t0} ${t1} ${sp("t")}`);
    await q.getByRole("slider").fill("30"); await q.getByRole("slider").blur(); await q.settle(); check("막대로 시각 옮기기", sp("t") === "09:30", sp("t"));
    await q.at("/m/similar"); check("닮은 날", (await q.locator(".sim-cases > li").count()) > 0); await q.shot("18-similar");
    await q.tap1(q.locator(".sim-cases button").nth(1)); check("고른 날과 나란히 비교", (await q.locator("#sim-compare .pathchart svg").isVisible()) && (await q.locator(".sim-cases").count()) === 0); await q.shot("19-similar-compare");
    for (const l of ["지금 시장", "그 뒤 흐름", "계산 기준"]) { await q.tap1(chip(l)); check(`과거 유사 시장: ${l}`, (await q.locator(".card").count()) === 1 && (await q.wide()) <= 0); }
    await q.at("/m/archive"); await q.shot("20-archive"); await q.tap1(q.locator(".st-day a").first()); check("지난 이야기를 스마트폰 화면으로 연다", q.path() === "/m/story" && (await q.locator(".m-scene").count()) === 1);
    await q.at("/m/events"); await q.shot("21-events");
    await q.at("/m/lab"); await q.shot("22-lab"); await q.tap1(q.locator(".m-choose")); await q.tap1(q.locator(".m-sheet .m-row").nth(2)); check("기법 고르기", (await q.locator(".m-sheet").count()) === 0 && !!sp("sid"), q.url());
    await q.at("/m/lab?sid=builtin:orb_story"); await q.tap1(chip("조건 고치기")); const inp = q.locator(".editor input[type=number]").nth(1); await inp.fill("3"); await inp.blur(); await q.settle(); await q.shot("23-lab-edit");
    await q.tap1(chip("미리보기")); await q.waitForTimeout(800); check("고친 조건 미리보기", (await q.locator(".preview .chart.compact svg").isVisible()) && (await q.text()).includes("3배")); await q.shot("24-lab-preview");
    await q.tap1(chip("저장·실행")); await q.tap1(q.getByRole("button", { name: "복사해서 내 전략으로 저장" })); check("휴대폰에서도 내 전략으로 저장", (await q.text()).includes("(내 수정)") && !sp("sid").startsWith("builtin:")); await q.shot("25-lab-save");
    await q.at("/m/experiment?symbol=900402&sid=builtin:orb5"); await q.tap1(btn("실험 실행")); await q.locator(".report").waitFor(); await q.settle(); check("실험을 실행하면 결과로 넘어간다", (await chip("결과").getAttribute("aria-pressed")) === "true"); await q.shot("26-experiment");
    await q.tap1(q.locator("#main .m-row").first()); check("거래를 누르면 상세 판", await q.locator(".m-sheet .moments").isVisible()); await q.screenshot({ path: path.join(SHOTS, "27-trade.png") });
    await q.tap1(q.locator(".m-sheet .moments button").first()); check("거래에서 그 시각의 차트로", q.path() === "/m/chart" && sp("mode") === "fixed"); await q.goBack(); await q.locator(".m-sheet .moments").waitFor({ timeout: 5000 }).catch(() => {}); check("돌아오면 보던 거래", q.path() === "/m/experiment" && (await q.locator(".m-sheet .moments").isVisible()));
    await q.at("/m/batch"); await q.tap1(btn("일괄 검증 실행")); await q.locator(".report").first().waitFor({ timeout: 30000 }); await q.settle(); await q.shot("28-batch");
    for (const l of ["전략 비교", "시장·시간대별", "사례", "상세"]) { await q.tap1(chip(l)); check(`일괄 검증: ${l}`, (await q.wide()) <= 0); }

    // ---- 8. 작은 화면과 손님 계정
    const s = await open({ ...PHONE, viewport: { width: 320, height: 640 } });
    for (const u of ["", "/market", "/theme?theme=T04", "/find", "/symbol?symbol=900402", "/watch", "/story", "/learn", "/more", "/similar", "/events", "/archive", "/chart?symbol=900402", "/replay?symbol=900402", "/lab", "/trend-lab", "/experiment", "/batch"]) { await s.at(`/m${u}`); check(`320px /m${u}`, (await s.wide()) <= 0, String(await s.wide())); }
    const g = await open(PHONE, AUTH);
    const calls = []; g.on("response", (r) => { if (r.status() >= 400) calls.push(`${r.status()} ${new URL(r.url()).pathname}`); });
    await g.at("/m"); check("손님 홈: 로그인 안내", (await g.text()).includes("로그인")); await g.shot("14-guest-home");
    await g.at("/m/story"); check("손님 이야기: 읽기 전용 공개", !(await g.text()).includes("로그인한 회원에게만") && (await g.getByRole("button", { name: "새 자료로 다시 만들기" }).count()) === 0);
    await g.at("/m/symbol?symbol=900402"); check("손님 종목: 관찰 단추 대신 안내", (await g.getByRole("button", { name: "이 기법으로 관찰하기" }).count()) === 0);
    for (const u of ["/similar", "/archive", "/events", "/calendar"]) { await g.at(`/m${u}`); check(`손님 /m${u}: 읽기 전용 공개`, !(await g.text()).includes("로그인한 회원에게만")); }
    await g.at("/m/experiment"); check("손님 실험: 실행 단추 막음", await g.getByRole("button", { name: "실험 실행" }).isDisabled());
    await g.at("/m/watch"); check("손님 화면에서 거절된 요청이 없다", calls.length === 0, calls.join());
    check("화면 오류 없음", errors.length === 0, errors.join(" / "));
  } finally {
    await browser?.close();
    for (const x of srv) x.kill();
    for (const d of dirs) fs.rmSync(d, { recursive: true, force: true });
  }
  console.log(`\n${n - fails}/${n} 통과`);
  process.exit(fails ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(1); });
