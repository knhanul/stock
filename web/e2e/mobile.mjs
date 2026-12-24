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
    check("분석 조건이 붙은 옛 주소는 조건을 지닌 채 오늘의 시장", p.path() === "/m/market" && p.url().includes("symbol=900402"));
    for (const [u, to] of [["/home", "/m"], ["/market?mode=fixed&date=2026-12-17&t=09%3A40", "/m/market"], ["/theme?theme=T04", "/m/theme"], ["/symbol", "/m/find"], ["/symbol?symbol=900402", "/m/symbol"], ["/watch", "/m/watch"], ["/watch?watch_id=5", "/m/watch/5"], ["/stories#st-fx", "/m/story"], ["/learn", "/m/learn"], ["/learn/rsi#one", "/m/learn/rsi"]]) {
      await p.at(u); check(`기존 주소 ${u} 도 아래 메뉴가 있는 화면`, p.path() === to && (await p.locator(".m-tabs").isVisible()) && new URL(u, BASE).hash === new URL(p.url()).hash, p.url());
    }
    for (const u of ["/lab", "/story", "/experiment", "/replay", "/stories/similar", "/data"]) {
      await p.at(u); check(`스마트폰 화면이 없는 ${u} 에도 아래 메뉴`, p.path() === u && (await p.locator(".m-tabs").isVisible()) && (await p.locator(".m-tabs").count()) === 1, p.url());
    }
    await p.screenshot({ path: path.join(SHOTS, "15-pc-screen.png") });
    const f = await open({ ...PHONE, viewport: { width: 690, height: 830 } });
    await f.at("/home"); check("펼친 접이식 휴대폰", f.path() === "/m" && (await f.locator(".m-tabs").isVisible()));
    const doc = await fetch(`${BASE}/m`); check("첫 문서는 새 판이 있는지 늘 확인한다", doc.headers.get("cache-control") === "no-cache");
    await p.evaluate(() => localStorage.clear()); await p.at("/");
    await p.shot("01-home");

    // ---- 2. 시장 → 테마 → 종목 → 뒤로
    await p.tap1(p.getByRole("button", { name: "오늘의 시장 자세히 보기" }));
    check("오늘의 시장", p.path() === "/m/market"); await p.shot("02-market");
    await p.tap1(p.locator("#market-themes .m-row").first());
    check("테마", p.path() === "/m/theme" && (await p.text()).includes("구성 종목")); await p.shot("03-theme");
    await p.tap1(p.locator("#theme-members .m-row").first());
    check("종목", p.path() === "/m/symbol" && (await p.locator(".m-chart svg").isVisible())); await p.shot("04-symbol");
    await p.tap1(p.getByRole("button", { name: "뒤로" }));
    check("뒤로 단추는 직전 화면", p.path() === "/m/theme");

    // ---- 3. 종목 발굴
    await p.tap1(p.locator(".m-tabs a", { hasText: "종목 발굴" }));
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

    // ---- 6. 투자 이야기와 연결
    await p.at("/m/learn"); await p.shot("11-learn");
    await p.tap1(p.locator(".learn-list a").first());
    check("투자 이야기 읽기", /^\/m\/learn\/.+/.test(p.path()) && (await p.locator(".comic").count()) > 0); await p.shot("12-article");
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
    await p.tap1(p.getByRole("button", { name: "기법 연구소" }));
    check("더보기에서 기존 화면을 열고 돌아올 수 있다", p.path() === "/lab" && (await p.locator("button.back").count()) === 1);
    await p.tap1(p.locator("button.back")); check("PC 화면에서 돌아온다", p.path() === "/m/more");
    await p.tap1(p.getByRole("button", { name: "뒤로" })); check("돌아온 뒤의 뒤로는 PC 화면이 아니라 윗단계로 간다", p.path() === "/m");
    await p.at("/m/more"); await p.tap1(p.getByRole("button", { name: "PC 화면으로 보기" }));
    check("PC 화면 고르기", p.path() === "/home");
    await p.at("/"); check("고른 뒤에는 첫 접속도 PC 홈", p.path() === "/home" && (await p.locator(".m-tabs").count()) === 0);
    await p.tap1(p.locator(".to-m")); check("스마트폰 화면으로 보기", p.path() === "/m" && (await p.locator(".m-tabs").isVisible()));
    await p.at("/home"); check("돌아온 뒤에는 기존 주소도 다시 스마트폰 화면", p.path() === "/m");

    // ---- 8. 작은 화면과 손님 계정
    const s = await open({ ...PHONE, viewport: { width: 320, height: 640 } });
    for (const u of ["", "/market", "/theme?theme=T04", "/find", "/symbol?symbol=900402", "/watch", "/story", "/learn", "/more"]) { await s.at(`/m${u}`); check(`320px /m${u}`, (await s.wide()) <= 0, String(await s.wide())); }
    const g = await open(PHONE, AUTH);
    const calls = []; g.on("response", (r) => { if (r.status() >= 400) calls.push(`${r.status()} ${new URL(r.url()).pathname}`); });
    await g.at("/m"); check("손님 홈: 로그인 안내", (await g.text()).includes("로그인")); await g.shot("14-guest-home");
    await g.at("/m/story"); check("손님 이야기: 회원 전용 안내", (await g.text()).includes("로그인한 회원에게만"));
    await g.at("/m/symbol?symbol=900402"); check("손님 종목: 관찰 단추 대신 안내", (await g.getByRole("button", { name: "이 기법으로 관찰하기" }).count()) === 0);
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
