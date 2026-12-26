// STOCK-UX-HOME-01 최소 화면 시험(합성 전용): 홈·경로 호환·권한별 요청·상태별 표시·왕복 이동·개념 설명·개념 배우기 체험.
//   PYTHON=python node web/e2e/ux-home.mjs [--shots /tmp/ux-home] [--port 8811]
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
const SHOTS = path.resolve(ROOT, arg("--shots", path.join(os.tmpdir(), "ux-home")));
const PORT = Number(arg("--port", "8811"));
const BASE = `http://127.0.0.1:${PORT}`, AUTH = `http://127.0.0.1:${PORT + 1}`;
const PY = process.env.PYTHON || "python3";
const D = "2026-12-17";

let fails = 0, n = 0;
const check = (name, ok, detail = "") => { n++; if (!ok) fails++; console.log(`${ok ? "통과" : "실패"}  ${name}${!ok && detail ? ` — ${detail}` : ""}`); };
const json = (r) => r.json();
const post = (u, body, base = BASE) => fetch(base + u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(json);
const get = (u) => fetch(BASE + u).then(json);
const up = async (b) => { for (let i = 0; i < 150; i++) { try { if ((await fetch(`${b}/api/health`)).ok) return; } catch { /* 대기 */ } await new Promise((r) => setTimeout(r, 200)); } throw new Error("서버가 뜨지 않음"); };

async function main() {
  fs.mkdirSync(SHOTS, { recursive: true });
  const pyenv = { ...process.env, PYTHONPATH: path.join(ROOT, "src"), STOCKAPP_LIVE_START_HHMM: "09:20" };
  const authEnv = { ...pyenv, STOCKAPP_AUTH_MODE: "nuni_id", STOCKAPP_PUBLIC_READ: "1", NUNI_ID_ISSUER: "https://id.example", NUNI_ID_CLIENT_ID: "ux", NUNI_ID_CLIENT_SECRET: "ux-home-only-not-real",
    NUNI_ID_REDIRECT_URI: `${AUTH}/auth/nuni/callback`, STOCKAPP_ALLOWED_NUNI_SUBS: "11111111-1111-4111-8111-111111111111,22222222-2222-4222-8222-222222222222", STOCKAPP_OPS_ADMIN_SUBS: "22222222-2222-4222-8222-222222222222", STOCKAPP_COOKIE_SECURE: "0" };
  const dirs = [0, 1].map(() => fs.mkdtempSync(path.join(os.tmpdir(), "ux-home-")));
  const run = (dir, port, env) => spawn(PY, ["-m", "stockapp", "serve", "--data-dir", dir, "--port", String(port)], { env, stdio: "ignore" });
  const srv = [run(dirs[0], PORT, pyenv), run(dirs[1], PORT + 1, authEnv)];
  let browser;
  try {
    await Promise.all([up(BASE), up(AUTH)]);
    await post("/api/clock", { action: "set", t: "10:30" }); await post("/api/clock", { action: "pause" });
    browser = await chromium.launch();
    const errors = [];
    const open = async (opt = {}, base = BASE) => {
      const c = await browser.newContext({ viewport: { width: 1440, height: 900 }, ...opt });
      await c.addInitScript(() => localStorage.setItem("stockapp.ui", "pc")); // 좁은 폭에서도 PC 화면을 시험한다(스마트폰 화면은 mobile.mjs)
      const p = await c.newPage(); p.reqs = [];
      p.on("pageerror", (e) => errors.push(e.message));
      p.on("request", (r) => { const u = new URL(r.url()); if (u.pathname.startsWith("/api/")) p.reqs.push(`${r.method()} ${u.pathname}`); });
      p.at = async (u) => { await p.goto(base + u); await p.waitForLoadState("load"); await p.waitForTimeout(650); };
      p.u = () => new URL(p.url());
      return p;
    };
    const p = await open();
    const text = (s = "main") => p.locator(s).innerText();

    // ---- 1. 경로 호환
    await p.at("/");
    check("새 브라우저의 / 는 홈", p.u().pathname === "/home" && (await p.locator("#home-h1").isVisible()));
    check("홈에는 사이드바·메뉴 버튼이 없다", (await p.locator("nav.snav").count()) === 0 && (await p.locator("#menu-btn").count()) === 0);
    check("대분류 순서", (await p.locator("nav.areas a").allInnerTexts()).map((x) => x.trim()).join("|") === "홈|시장 이야기|투자 분석|개념 배우기");
    check("해설이 없어도 나머지 영역은 쓸 수 있고 유사 시장은 생략", (await text()).includes("거래대금이 모이는 테마") && !(await text()).includes("비슷했던 시장이"));
    await p.evaluate(() => { localStorage.setItem("stockapp.sel", JSON.stringify({ mode: "live", theme: "T04", symbol: "900402", sid: "builtin:orb5" })); localStorage.setItem("stockapp.lastMenu", JSON.stringify({ invest: "/" })); });
    await p.at("/");
    check("저장된 선택이 있어도 / 는 홈이고 선택은 유지", p.u().pathname === "/home" && p.u().searchParams.get("symbol") === "900402");
    check("예전에 기억한 / 는 /market 으로 해석", ((await p.locator("nav.areas a", { hasText: "투자 분석" }).getAttribute("href")) || "").startsWith("/market"));
    await p.at(`/?mode=fixed&date=${D}&t=10:00&theme=T04#market-changes`);
    check("분석 조건이 붙은 / 는 검색·해시까지 그대로 /market", p.u().pathname === "/market" && p.u().search === `?mode=fixed&date=${D}&t=10:00&theme=T04` && p.u().hash === "#market-changes");
    await p.locator("a.logo").click(); await p.waitForTimeout(600);
    check("로고는 홈, 고정 시각은 유지하고 현재로 돌아가기 제공", p.u().pathname === "/home" && p.u().searchParams.get("t") === "10:00" && (await p.locator(".btn-now").isVisible()));
    await p.goBack(); await p.waitForTimeout(400);
    check("뒤로 가기가 갇히지 않음", p.u().pathname === "/market");
    await p.reload(); await p.waitForTimeout(500);
    check("새로고침해도 같은 화면", p.u().pathname === "/market" && p.u().searchParams.get("t") === "10:00");
    await p.at("/nothing");
    check("없는 주소 안내는 홈으로", ((await p.locator(".empty a").getAttribute("href")) || "").startsWith("/home"));

    // ---- 2. 관찰·알림 불변, 요청 종류
    const db = (q) => JSON.parse(execFileSync(PY, ["-c", "import sqlite3,sys,json,glob;f=[x for x in glob.glob(sys.argv[1]+'/*.db') if 'stock' in x or 'app' in x][0];print(json.dumps(sqlite3.connect(f).execute(sys.argv[2]).fetchall()))", dirs[0], q]).toString());
    for (const [symbol, sid] of [["900402", "builtin:orb_story"], ["900401", "builtin:orb5"], ["900101", "builtin:orb5"], ["900102", "builtin:orb5"]]) await post("/api/watch", { symbol, sid });
    execFileSync(PY, [path.join(ROOT, "web/e2e/ux_home_fixture.py"), dirs[0]], { stdio: "ignore" });
    const a0 = JSON.stringify(db("SELECT * FROM alerts ORDER BY 1")), w0 = JSON.stringify(db("SELECT * FROM watchlist"));
    p.reqs = []; await p.at("/home");
    for (let i = 0; i < 4; i++) { await p.evaluate(() => window.dispatchEvent(new Event("stockapp:refresh"))); await p.waitForTimeout(350); }
    check("홈 반복 갱신 뒤 알림 행·억제 수·관찰 목록 그대로", JSON.stringify(db("SELECT * FROM alerts ORDER BY 1")) === a0 && JSON.stringify(db("SELECT * FROM watchlist")) === w0);
    check("홈은 조회만: 쓰기·관찰 알림·관리자·AI·분석 요청 없음", p.reqs.every((r) => r.startsWith("GET ")) && !p.reqs.some((r) => /\/api\/(monitor|data|ops|ai|market-analysis|settings)/.test(r)), [...new Set(p.reqs)].join(", "));
    check("관찰 3건과 유사 시장 1건 표시", (await p.locator('ul[aria-label="최근 관찰"] li').count()) === 3 && (await text()).includes("비슷했던 시장이 있었을까?"));
    const live = await get("/api/monitor");
    check("관찰 화면은 예전처럼 알림을 만든다", live.data.alerts_generated && db("SELECT * FROM alerts").length > JSON.parse(a0).length);

    // ---- 3. 왕복
    const name = (await p.locator('ul[aria-label="최근 관찰"] li button').nth(1).getAttribute("aria-label")).split(" ")[0];
    await p.locator('ul[aria-label="최근 관찰"] li button').nth(1).click(); await p.waitForTimeout(900);
    check("관찰 행은 그 관찰을 선택", p.u().pathname === "/watch" && !p.u().search.includes("watch_id") && ((await p.locator(".side .card h3").first().innerText()) || "").startsWith(name));
    await p.locator("button.back").click(); await p.waitForTimeout(500);
    check("관찰에서 홈으로", p.u().pathname === "/home");
    const ch = p.locator('ul[aria-label="최근 변화"] li button').first(); const t0 = (await get("/api/market")).data.timeline[0].avail_kst.slice(11);
    await p.evaluate(() => window.scrollTo(0, 200)); await ch.click(); await p.waitForTimeout(900);
    check("변화를 누르면 자료 도착 시각으로 고정한 시장 화면", p.u().pathname === "/market" && p.u().searchParams.get("mode") === "fixed" && p.u().searchParams.get("t") === t0 && (await p.evaluate(() => scrollY)) === 0);
    await p.locator('table:has(caption:text-is("테마 순위")) tbody tr').first().click(); await p.waitForTimeout(900);
    check("시장 → 테마에서 시각 유지", p.u().pathname === "/theme" && p.u().searchParams.get("t") === t0);
    await p.locator("button.back").click(); await p.waitForTimeout(600);
    const back1 = p.u().pathname; await p.locator("button.back").click(); await p.waitForTimeout(700);
    check("차례로 돌아가 홈은 다시 실시간, 스크롤 복원", back1 === "/market" && p.u().pathname === "/home" && !p.u().searchParams.get("mode") && Math.abs((await p.evaluate(() => scrollY)) - 200) < 3);
    await p.getByRole("button", { name: "전체 보기" }).click(); await p.waitForTimeout(1200);
    const y = await p.evaluate(() => document.getElementById("market-changes").getBoundingClientRect().top);
    check("전체 보기는 변화 시간표 구역으로", p.u().pathname === "/market" && y > 0 && y < 400, String(y));
    await p.at("/home"); await p.getByRole("button", { name: "자세히 비교하기" }).click(); await p.waitForTimeout(500);
    check("유사 사례는 같은 결과(key)와 날짜(pick)로", p.u().pathname === "/stories/similar" && !!p.u().searchParams.get("key") && !!p.u().searchParams.get("pick"));

    // ---- 4. 개념 설명
    await p.at(`/market?mode=fixed&date=${D}&t=10:30&symbol=900402`);
    await p.locator('select[aria-label="테마 정렬"]').selectOption("breadth"); await p.evaluate(() => window.scrollTo(0, 260));
    const url0 = p.url(), cb = p.locator('button.cb').first();
    await cb.click();
    check("개념 설명을 열어도 주소·스크롤·정렬 유지", p.url() === url0 && (await p.locator(".cp-side").isVisible()) && (await p.evaluate(() => scrollY)) === 260 && (await p.locator('select[aria-label="테마 정렬"]').inputValue()) === "breadth");
    await p.keyboard.press("Escape");
    check("Esc 로 닫고 누른 버튼으로 초점 복귀", (await p.locator(".cp").count()) === 0 && (await cb.evaluate((e) => e === document.activeElement)));
    await cb.press("Enter"); await p.getByRole("button", { name: "그림과 이야기로 보기" }).click(); await p.waitForTimeout(500);
    p.reqs = []; await p.waitForTimeout(3500);
    check("개념 배우기는 시장 자료를 반복해서 부르지 않고 출발 시점을 알림", p.u().pathname === "/learn/index-and-my-stock" && p.reqs.length === 0 && (await text("header.topbar")).includes("10:30"), p.reqs.join(","));
    await p.locator("button.back").click(); await p.waitForTimeout(900);
    check("원래 분석 화면으로: 주소·정렬·스크롤 복원", p.url() === url0 && (await p.locator('select[aria-label="테마 정렬"]').inputValue()) === "breadth" && Math.abs((await p.evaluate(() => scrollY)) - 260) < 3);
    for (const [u, k] of [["/theme?theme=T04", "상승 종목 비율"], ["/theme?theme=T04", "테마 거래대금 점유율"], ["/theme?theme=T04", "동시간 상대 거래량"], ["/market", "테마 거래대금 점유율"], ["/market", "시장 대비 상대강도"], ["/theme?theme=T04", "시장 대비 상대강도"], ["/symbol?symbol=900402&sid=builtin:orb5", "시장 대비 상대강도"], ["/lab?sid=builtin:orb5", "RSI"], ["/lab?sid=builtin:orb5", "체결강도"], ["/symbol?symbol=900402&sid=builtin:orb5", "체결강도"], ["/symbol?symbol=900402&sid=builtin:pullback_rebound", "눌림목 반등"], ["/lab?sid=builtin:pullback_rebound", "눌림목 반등"], ["/lab?sid=builtin:failed_breakout", "고점 돌파 실패"], ["/lab?sid=builtin:orb5", "ATR"], ["/lab?sid=builtin:orb5", "시장 대비 상대강도"], ["/symbol?symbol=900402&sid=builtin:vwap_cross", "VWAP"], ["/watch", "첫 범위 돌파"], ["/story?symbol=900402&sid=builtin:orb5", "VWAP"], ["/lab?sid=builtin:orb5", "첫 범위 돌파"], ["/experiment?sid=builtin:orb5&symbol=900402", "첫 범위 돌파"]]) {
      await p.at(u);
      const c = await p.locator(`main button.cb[aria-label^="${k}"]`).count();
      check(`${u.split("?")[0]} 에 '${k}' 설명 한 번`, c === 1, String(c));
    }

    // ---- 5. 체험 3편
    const slide = async (v) => { await p.locator(".lab input[type=range]").fill(String(v)); return (await text(".lab")).replace(/\s+/g, " "); };
    const webp0 = (q) => q.evaluate(() => performance.getEntriesByType("resource").filter((x) => x.name.endsWith(".webp")).map((x) => [x.name.split("/").pop(), x.encodedBodySize]));
    await p.at("/home"); const homePics = (await webp0(p)).length;
    await p.at("/learn");
    check("홈·목록에서는 만화를 받지 않음", homePics === 0 && (await webp0(p)).length === 0);
    check("목록 51편, 기존 46편이 먼저", (await p.locator(".learn-list a").evaluateAll((x) => x.map((e) => new URL(e.href).pathname.split("/").pop()).join())) === "index-and-my-stock,vwap-and-volume,after-first-range,theme-value-share,relative-volume,foreign-net-buy,rsi,atr,market-relative-strength,execution-strength,pullback-rebound,failed-breakout,trading-value-rank,theme-value-ratio,theme-breadth,similar-market-score,signal-vs-fill,win-rate-net-pnl,planned-realized-payoff,maximum-drawdown,overfitting-validation,lookahead-bias,win-rate-sample-size,market-environment-mix,transaction-cost-net,liquidity-partial-fill,intrabar-order-ambiguity,capital-allocation-overlap,duplicate-signal-position,comparable-backtest-basis,market-share-vs-amount,recent-vs-cumulative-leader,candidate-entry-exit,near-is-not-probability,alert-cooldown-history,quote-bar-data-lag,similarity-score-percentile,similarity-data-coverage,similarity-outcome-horizon,similarity-weight-ranking,similar-market-date-deduplication,similar-outcome-mean-median,exchange-rate-stock-impact,interest-rate-present-value,oil-gold-copper-compare,us-korea-market-timing,mixed-macro-signals,news-price-causality,ai-market-explanation-verification,market-to-validation-workflow,expiry-day-closing-orders");
    for (const [w, t] of [["중복 테마", "100%를 넘을까"], ["RVOL", "두 배라는"], ["외국인 수급", "순매수했는데"], ["과매수", "70을 넘으면"], ["True Range", "ATR은 왜"], ["초과 등락률", "플러스일까"], ["FID 228", "120%면"], ["눌림목", "모두 눌림목"], ["실패 돌파", "돌파 실패라고"], ["상승률 순위", "주가는 내렸을까"], ["한 종목 쏠림", "모든 종목이 활발할까"], ["동반 상승", "대부분 종목은"], ["유사 상황", "유사도 80점이면"], ["다음 봉 시가", "그 가격에 체결"], ["평균 손익", "승률이 80%인데도"], ["손익분기 승률", "손절 기준보다 높으면"], ["MDD", "최대 낙폭은 왜"], ["과적합", "가장 좋았던 기법은"], ["수신 지연", "나중에 알게 된"], ["표본 편향", "승률 60%라면"], ["사후 분류", "시장에 따라 결과가"], ["매도세", "왜 손실이"], ["잔량 취소", "모두 체결되는"], ["낙관적 대안", "모두 지났다면"], ["동시 보유", "손익을 더하면"], ["중복 진입", "신호가 많으면"], ["비용 가정", "수익률이 높은"], ["동일 관측 범위", "점유율은 왜"], ["대장주 교체", "대장주는 왜"], ["재진입", "왜 사라졌을까"], ["관찰 목록", "근접 상태라면"], ["쿨다운", "알림이 또 오지"], ["분봉 늦음", "분봉은 왜 그대로"], ["모집단", "유사도 점수는 같은데 순위"], ["결측 지표", "비교할 지표가 부족한데 유"], ["유효 사례", "과거 유사 시장의 이후 수"], ["지표 중요도", "지표 중요도를 바꾸면"], ["중복 제거", "대표 사례는 왜 적을까"], ["극단값", "하락한 날이 더 많을"], ["환율 노출", "모든 수출주가"], ["할인율", "주가는 꼭 내려갈까"], ["상품 선물", "유가·금·구리는"], ["동행성", "왜 코스피는 내릴까"], ["엇갈림", "서로 다른 방향으로"], ["사건 기록", "뉴스가 나와서"], ["규칙 기반 문장", "AI 시장 해설을"], ["근거와 무효조건", "종목 찾기·관찰·검증까지"]]) { await p.locator(".learn-find input").fill(w); check(`검색: ${w}`, (await p.locator(".learn-list li").count()) === 1 && (await text(".learn-list")).includes(t)); }
    await p.locator(".learn-find input").fill("오프닝레인지"); check("별칭으로 검색", (await p.locator(".learn-list li").count()) === 1 && (await text(".learn-list")).includes("첫 5분"));
    await p.locator(".learn-find input").fill(""); await p.locator(".learn-list .fav").first().click(); await p.locator(".chip", { hasText: "즐겨찾기" }).click();
    check("즐겨찾기만 보기, 계정이 없으면 이 창에서만", (await p.locator(".learn-list li").count()) === 1 && (await text()).includes("이 창을 닫을 때까지만") && !(await p.evaluate(() => Object.keys(localStorage).some((k) => k.startsWith("stockapp.learn")))));
    await p.at("/learn/index-and-my-stock");
    // 도입부 만화: 넓은 화면은 받은 그림 한 장, 글 대화는 만화가 대신한다. 만화가 없는 편은 글 대화 그대로
    for (const [s, say, key, w1] of [["vwap-and-volume", "가중평균", "도현", "아홉 주"], ["after-first-range", "첫 5분 고점", "도현", "기준선이 확정"], ["theme-value-share", "중복 소속", "도현", "여러 테마에"], ["relative-volume", "이전 5거래일", "도현", "같은 시각과"], ["foreign-net-buy", "지수 하락이", "도현", "매도를 뺀"], ["rsi", "RSI가 70이어도", "도현", "하락 폭을 비교"], ["atr", "TR과 방향을", "도현", "이전 종가와의"], ["market-relative-strength", "덜 하락하면", "도현", "덜 내려도"], ["execution-strength", "방향별 체결량", "도현", "수량의 비율"], ["pullback-rebound", "추가 하락 가능성", "도현", "거래량은 줄었는지"], ["failed-breakout", "하향 교차가", "도현", "그 위에 있는지"], ["trading-value-rank", "다른 측정값", "도현", "거래된 돈의 크기"], ["theme-value-ratio", "거래 집중을", "도현", "어제 같은 시각"], ["theme-breadth", "평균을 높여도", "도현", "한 종목이 크게"], ["similar-market-score", "미래 상승 확률", "도현", "닮은 정도야"], ["signal-vs-fill", "신호 확정과", "도현", "확정된 뒤에"], ["win-rate-net-pnl", "8승 2패라도", "도현", "손실 두 번이"], ["planned-realized-payoff", "실제 발생한 이익", "도현", "처음 정한 목표와"], ["maximum-drawdown", "이전 고점 대비 낙폭", "도현", "얼마나 내려갔는지"], ["overfitting-validation", "처음 보는 검증 기간", "도현", "고른 기간은"], ["lookahead-bias", "나중에 알게 된 정보", "도현", "아직 알 수 없던"], ["win-rate-sample-size", "거래 횟수가 다르면", "도현", "횟수가 서로"], ["market-environment-mix", "전체 평균만 보면", "도현", "상황이 서로"], ["transaction-cost-net", "수수료 등 비용보다", "도현", "비용이 들어가"], ["liquidity-partial-fill", "잔량이 남을", "도현", "거래량이 적으면"], ["intrabar-order-ambiguity", "순서가 OHLC만으로는", "도현", "먼저였는지는"], ["capital-allocation-overlap", "같은 자금을 사용할", "도현", "같은 돈을 쓸"], ["duplicate-signal-position", "생략되는 원시 신호", "도현", "새로 진입하지"], ["comparable-backtest-basis", "검증 기간·비용 등", "도현", "비교 조건이 같은지"], ["market-share-vs-amount", "테마보다 빠르게", "도현", "시장 전체도 같이"], ["recent-vs-cumulative-leader", "대장주가 교체될", "도현", "최근 거래가 몰린"], ["candidate-entry-exit", "재진입 이력이 변할", "도현", "정해진 조건을 다시"], ["near-is-not-probability", "수익 확률이 아님", "도현", "남은 조건이 하나"], ["alert-cooldown-history", "반복 억제될 수", "도현", "일정 시간 반복"], ["quote-bar-data-lag", "자료 상태와 함께", "도현", "도착 시각이"], ["similarity-score-percentile", "비교 모집단 분포", "도현", "비교하는 과거 날짜가"], ["similarity-data-coverage", "남은 비교 비중", "도현", "남은 지표만 많이"], ["similarity-outcome-horizon", "수익률 시작점이 다르고", "도현", "시작점이 달라"], ["similarity-weight-ranking", "지표 중요도에 따라", "도현", "어떤 지표에 비중을"], ["similar-market-date-deduplication", "인접한 거래일을 묶어", "도현", "가까운 날짜는 묶어"], ["similar-outcome-mean-median", "큰 상승 사례 때문에", "도현", "큰 상승 사례 하나가"], ["exchange-rate-stock-impact", "기업별 영향이 다름을", "도현", "달러 매출은 원화로"], ["interest-rate-present-value", "현재가치와 할인율의 관계", "도현", "같은 미래 현금이라면"], ["oil-gold-copper-compare", "같은 비교 기간의 변화율로", "도현", "각각의 수요와 공급"], ["us-korea-market-timing", "거래일 및 자료 가용 시각을", "도현", "국내 시장만의 요인도"], ["mixed-macro-signals", "하나의 신호로 단정할 수 없음을", "도현", "같은 소식에도"], ["news-price-causality", "다른 사건과 인과관계의 한계", "도현", "뉴스와 가격의 시점"], ["ai-market-explanation-verification", "확인된 사실과 해석을 구별", "도현", "근거 자료와 기준 시각"], ["market-to-validation-workflow", "하나의 분석 흐름으로", "도현", "시장을 살피고"], ["index-and-my-stock", "하나씩 세므로", "도현", "하나씩 세거든"]]) {
      await p.at(`/learn/${s}`);
      const pic = await p.locator(".comic-all").evaluate((e) => ({ src: e.src, nw: e.naturalWidth, nh: e.naturalHeight, w: e.clientWidth, h: e.clientHeight, alt: e.alt, load: e.loading })), got = await webp0(p);
      check(`${s} 만화: 제 그림, 원본 비율, 대체 설명, 한 번만 받음`, pic.src.includes(`/${s}-1-`) && pic.nw === 1200 && pic.nh === 800 && pic.w >= 800 && Math.abs(pic.w / pic.h - 1.5) < 0.01 && pic.alt.includes(say) && pic.load === "eager" && got.length === 1 && got[0][1] < 200000, JSON.stringify([pic, got]));
      const shut = await p.locator("#talk dl").isVisible(); await p.getByText("대본 보기").click();
      check(`${s} 대본 보기: 접혀 있다가 대화 원문`, !shut && (await text("#talk dl")).includes(key) && (await text("#talk dl")).includes(w1)); await p.getByText("대본 보기").click();
    }
    check("순서: 궁금증 → 만화 → 원리 → 체험 → 한계 → 한 문장 → 실제 화면", (await p.locator(".learn-d > section").evaluateAll((x) => x.map((e) => e.id).join())) === "ask,talk,why,try,limits,one,real" && (await p.locator(".st-toc").innerText()).includes("만화"));
    // 원고(STOCK-EDU-01-03)의 검증값: 조절기를 그 값으로 옮겨 화면에 나온 결과를 본다
    let l = (await text(".lab")).replace(/\s+/g, " ");
    check("지수 편: 처음 값 38, 가상 사례 표시", (await p.locator(".lab input[type=range]").inputValue()) === "38" && l.includes("교육용 가상 사례") && l.includes("가상 지수"));
    for (const [up, down, pct, say] of [[38, 56, 38, "절반 미만이"], [50, 44, 50, "정확히 절반이"], [70, 24, 70, "절반을 넘게"], [0, 94, 0, "절반 미만이"], [94, 0, 94, "절반을 넘게"]]) {
      l = await slide(up); check(`검증값 상승 ${up} → 하락 ${down}, ${pct}%`, l.includes(`상승 종목 비율 ${pct}%`) && l.includes(`▲ 상승 ${up} 보합 6 ▼ 하락 ${down}`) && l.includes(say), l);
    }
    await p.getByRole("button", { name: "처음 값으로" }).click(); check("처음 값으로", (await p.locator(".lab input[type=range]").inputValue()) === "38");
    await p.getByRole("button", { name: "시장 숫자에서 확인하기" }).click(); await p.waitForTimeout(900);
    check("시장 숫자로 이동(가상 숫자를 주소에 싣지 않음)", p.u().pathname === "/market" && p.u().hash === "#market-numbers" && !/38|94/.test(p.u().search.replace("900402", "")));
    // VWAP: 기본 예시·초안을 쓰지 않음
    await p.evaluate(() => { localStorage.setItem("stockapp.sel", "{}"); localStorage.setItem("stockapp.draft.builtin:vwap_cross", JSON.stringify({ sid: "builtin:vwap_cross", base_version: 1, spec: { root: { op: "X" } }, updated: 1, from: "lab" })); });
    await p.at("/learn/vwap-and-volume");
    for (const [hi, lo, value, avg, dist, say] of [[1, 9, "101,000", "10,100", "8.91", "보다 낮습니다"], [5, 5, "105,000", "10,500", "4.76", "단순 평균이 같습니다"], [9, 1, "109,000", "10,900", "0.92", "보다 높습니다"]]) {
      l = await slide(hi); check(`검증값 11,000원 ${hi}주 → VWAP ${avg}원, 거리 ${dist}%`, l.includes(`VWAP ${avg}원 ${value}원 ÷ 10주`) && l.includes(`+${dist}%`) && l.includes(`${lo}주 · ${hi}주`) && l.includes(say), l);
    }
    check("VWAP 편: 조절 범위 1~9주", (await p.locator(".lab input[type=range]").getAttribute("min")) === "1" && (await p.locator(".lab input[type=range]").getAttribute("max")) === "9");
    const go = p.getByRole("button", { name: "종목 장면 차트에서 VWAP 보기" });
    check("종목·기법을 고르기 전에는 열리지 않음", await go.isDisabled());
    await p.locator('input[aria-label="종목 이름이나 코드"]').fill("900402"); await p.locator(".learn-hits button").first().click(); await p.locator('select[aria-label="기법"]').selectOption("builtin:vwap_cross");
    await go.click(); await p.waitForTimeout(1200);
    check("고른 종목·기법·버전으로 열고 VWAP 층을 켬", p.u().pathname === "/story" && p.u().searchParams.get("symbol") === "900402" && p.u().searchParams.get("sid") === "builtin:vwap_cross" && !!p.u().searchParams.get("v") && (await p.locator(".layers label", { hasText: "VWAP" }).locator("input").isChecked()) && !(await text()).includes("예시"));
    check("저장하지 않은 초안은 쓰지도 지우지도 않음", (await text()).includes("초안은 그대로 남아 있습니다") && (await p.evaluate(() => localStorage.getItem("stockapp.draft.builtin:vwap_cross").includes('"X"'))));
    // 첫 범위 돌파
    await p.at("/learn/after-first-range");
    check("첫 범위 편: 처음 값 9,970원", (await p.locator(".lab input[type=range]").inputValue()) === "9970");
    for (const [v, diff, twice, back, say] of [[9970, "-30원", false, true, "아래에서 끝났습니다"], [10000, "0원", false, false, "기준선과 같습니다"], [10030, "+30원", true, false, "두 종가 모두 기준 고점보다"]]) {
      l = await slide(v); const sd = (await text(".lab-sides")).replace(/\s+/g, " ");
      check(`검증값 다음 종가 ${v} → 차이 ${diff}, 두 종가 초과 ${twice}`, l.includes(`기준선과의 차이 -30원 ${diff}`) && l.includes(say) && /초과 ✓ 해당/.test(sd) === twice && /되돌림 ✓ 해당/.test(sd) === back, l);
    }
    await p.getByRole("button", { name: "9,970원" }).click();
    // 연결: 연구소는 이름을 밝힌 기법으로, 초안은 그대로. 종목 장면 차트는 첫 범위 기법만 고를 수 있다
    check("ORB 종목 장면 차트는 고르기 전 비활성, 첫 범위 기법만", (await p.getByRole("button", { name: "종목 장면 차트에서 유지 조건 보기" }).isDisabled()) && (await p.locator('select[aria-label="기법"] option').allInnerTexts()).slice(1).every((x) => x.includes("ORB")));
    await p.getByRole("button", { name: "기법 연구소에서 조건 비교하기" }).click(); await p.waitForTimeout(900);
    const labOk = p.u().pathname === "/lab" && p.u().searchParams.get("sid") === "builtin:orb_story";
    await p.locator("button.back").click(); await p.waitForTimeout(900);
    check("연구소로 갔다가 이야기로 돌아옴", labOk && p.u().pathname === "/learn/after-first-range");
    await p.at("/learn/vwap-and-volume"); await p.evaluate(() => { window.__d = localStorage.getItem("stockapp.draft.builtin:vwap_cross"); });
    const d0 = await p.evaluate(() => window.__d); await p.getByRole("button", { name: "VWAP 조건 살펴보기" }).click(); await p.waitForTimeout(900);
    check("VWAP 조건은 연구소의 VWAP 상향 돌파로", p.u().pathname === "/lab" && p.u().searchParams.get("sid") === "builtin:vwap_cross" && !!d0);
    await p.at("/learn/after-first-range");
    await p.evaluate(() => sessionStorage.setItem("stockapp.view.replay", JSON.stringify({ reveal: "review" })));
    await p.locator(".learn-pick select").first().selectOption("2026-12-16"); await p.getByRole("button", { name: "시장 다시보기에서 한 봉씩 확인하기" }).click(); await p.waitForTimeout(1200);
    check("고른 날을 모의훈련으로 엶", p.u().pathname === "/replay" && p.u().searchParams.get("date") === "2026-12-16" && p.u().searchParams.get("mode") === "replay" && (await p.evaluate(() => sessionStorage.getItem("stockapp.view.replay"))).includes("training"));
    // ---- 4~6편: 원고(STOCK-EDU-04-06)의 검증값과 화면 연결
    await p.at(`/learn/theme-value-share?mode=fixed&date=${D}&t=10:30&theme=T04`);
    check("4편: 처음 값 40, 가상 표시", (await p.locator(".lab input[type=range]").inputValue()) === "40" && (await text(".lab")).includes("교육용 가상 사례"));
    for (const [a, d, ga, sum, say] of [[0, 50, 50, 100, "공유하는 종목 A의 거래대금이 0이어서"], [10, 40, 60, 110, "100%를 넘습니다"], [40, 10, 90, 140, "100%를 넘습니다"], [50, 0, 100, 150, "100%를 넘습니다"]]) {
      l = await slide(a); check(`4편 검증값 A ${a}억 → D ${d}억, ${ga}% + 50% = ${sum}%`, l.includes(`두 점유율 합 ${sum}% ${ga}% + 50%`) && l.includes(`${a}억 원 · ${d}억 원`) && l.includes("관측 시장 100억 원") && l.includes(say), l);
    }
    await p.getByRole("button", { name: "주도 테마에서 점유율 확인하기" }).click(); await p.waitForTimeout(1300);
    const top = (id) => p.evaluate((i) => document.getElementById(i)?.getBoundingClientRect().top, id);
    check("4편 → 주도 테마의 숫자: 테마·시각 유지, 가상 숫자 없음", p.u().pathname === "/theme" && p.u().hash === "#theme-numbers" && p.u().searchParams.get("theme") === "T04" && p.u().searchParams.get("t") === "10:30" && [...p.u().searchParams.keys()].every((k) => ["mode", "date", "t", "theme", "symbol", "sid", "v"].includes(k)) && (await top("theme-numbers")) >= 0 && (await top("theme-numbers")) < 400, p.url());
    await p.locator("button.back").click(); await p.waitForTimeout(900); check("돌아오면 4편", p.u().pathname === "/learn/theme-value-share");
    await p.getByRole("button", { name: "시장 테마 순위 보기" }).click(); await p.waitForTimeout(1300);
    check("4편 → 시장 테마 순위", p.u().pathname === "/market" && (await top("market-themes")) >= 0 && (await top("market-themes")) < 500, String(await top("market-themes")));
    await p.at("/learn/relative-volume");
    for (const [v, x, say] of [[0, "0.0", "적게 거래"], [5000, "0.5", "적게 거래"], [10000, "1.0", "평균과 같습니다"], [17000, "1.7", "많이 거래"], [30000, "3.0", "많이 거래"], [20000, "2.0", "많이 거래"]]) {
      l = await slide(v); check(`5편 검증값 ${v}주 → ${x}배`, l.includes(`누적 상대 거래량 ${x}배 ${v.toLocaleString("ko-KR")}주 ÷ 10,000주`) && l.includes(say), l);
    }
    await p.getByRole("button", { name: "종목 찾기에서 비교 구간 확인하기" }).click(); await p.waitForTimeout(1200);
    check("5편 → 종목 찾기: 조건을 바꾸지 않음", p.u().pathname === "/symbol" && /거래대금 15위 이내 · 15분 상대 거래량 ≥ 2배/.test(await text()));
    await p.at("/learn/relative-volume?theme=T04"); await p.getByRole("button", { name: "테마 구성 종목에서 상대 거래량 보기" }).click(); await p.waitForTimeout(1300);
    check("5편 → 구성 종목 표", p.u().pathname === "/theme" && (await top("theme-members")) >= 0 && (await top("theme-members")) < 900, String(await top("theme-members")));
    await p.locator("#theme-members .cb").click(); const cpText = await text(".cp"); await p.getByRole("button", { name: "그림과 이야기로 보기" }).click(); await p.waitForTimeout(500);
    check("구성 종목 옆 설명 → 5편", cpText.includes("이전 5거래일") && p.u().pathname === "/learn/relative-volume");
    await p.at("/learn/foreign-net-buy");
    for (const [b, net, dir, say] of [[800, "-200", "순매도", "순매도입니다"], [1000, "0", "차이 없음", "순매수 금액은 0입니다"], [1400, "+400", "순매수", "순매수입니다"], [1200, "+200", "순매수", "순매수입니다"]]) {
      l = await slide(b); check(`6편 검증값 매수 ${b}억 → ${net}억 ${dir}`, l.includes(`매수 - 매도 ${net}억 원 ${dir}`) && l.includes(say) && l.includes("▼ -0.7%"), l);
    }
    await p.getByRole("button", { name: "오늘의 시장 이야기에서 수급 확인하기" }).click(); await p.waitForTimeout(1300);
    check("6편 → 오늘의 시장 이야기", p.u().pathname === "/stories" && (await text()).includes("시장 이야기"));
    // ---- 7~9편: 원고(STOCK-EDU-07-09)의 검증값 17개와 화면 연결
    const S0 = `mode=fixed&date=${D}&t=10:30&theme=T04&symbol=900402`, only = () => [...p.u().searchParams.keys()].every((k) => ["mode", "date", "t", "theme", "symbol", "sid", "v", "view"].includes(k)), kept = () => p.u().searchParams.get("t") === "10:30" && p.u().searchParams.get("theme") === "T04" && p.u().searchParams.get("symbol") === "900402" && only();
    await p.at(`/learn/rsi?${S0}&sid=builtin:orb5`);
    check("7편: 처음 값 20, 가상 표시", (await p.locator(".lab input[type=range]").inputValue()) === "20" && (await text(".lab")).includes("교육용 가상 사례"));
    for (const [v, g1, l1, r1, say] of [[-150, 70, 180, "28.00", "30을 밑돈다고"], [-140, 70, 170, "29.17", "30을 밑돈다고"], [-130, 70, 160, "30.43", "평균보다 큽니다"], [-40, 70, 70, "50.00", "크기가 같습니다"], [-20, 70, 50, "58.33", "하락 폭 평균보다 큽니다"], [0, 70, 30, "70.00", "기준선 70과 같습니다"], [20, 90, 30, "75.00", "이후 하락을 의미하지"], [100, 170, 30, "85.00", "이후 하락을 의미하지"]]) {
      l = await slide(v); const at = await p.locator(".gauge-b b").evaluate((e) => parseFloat(e.style.left));
      check(`7편 검증값 ${v}원 → RSI ${r1}`, l.includes(`첫 RSI ${r1} 100 × ${g1} ÷ (${g1} + ${l1})`) && l.includes(say) && Math.abs(at - Number(r1)) < 0.01, l);
    }
    check("7편: RSI 를 그리는 기법이 없으면 종목 장면 차트 연결을 내지 않음", (await p.getByRole("button", { name: "종목 장면 차트에서 RSI 확인하기" }).count()) === 0);
    await p.evaluate(() => localStorage.setItem("stockapp.draft.builtin:orb5", JSON.stringify({ sid: "builtin:orb5", base_version: 1, spec: { keep: 1 }, updated: 1, from: "lab" })));
    const st0 = (await get("/api/strategies")).data.length;
    await p.getByRole("button", { name: "기법 연구소에서 RSI 조건 확인하기" }).click(); await p.waitForTimeout(1500);
    const guide = (await text("#lab-inds")).replace(/\s+/g, " ");
    check("7편 → 연구소 지표 설명: 보던 기법·종목·시각 유지", p.u().pathname === "/lab" && p.u().searchParams.get("sid") === "builtin:orb5" && kept() && (await top("lab-inds")) < 900 && guide.includes("0~100") && guide.includes("와일더") && guide.includes("5분봉 선택 가능"), `${p.url()} ${await top("lab-inds")} ${guide}`);
    check("7편 연결: 초안과 기법 목록을 바꾸지 않음", (await p.evaluate(() => localStorage.getItem("stockapp.draft.builtin:orb5").includes('"keep"'))) && (await get("/api/strategies")).data.length === st0);
    await p.evaluate(() => localStorage.removeItem("stockapp.draft.builtin:orb5"));
    await p.locator('#lab-inds button.cb[aria-label^="RSI"]').click(); const rsiCp = await text(".cp"); await p.getByRole("button", { name: "그림과 이야기로 보기" }).click(); await p.waitForTimeout(500);
    check("연구소 RSI 설명 → 7편", rsiCp.includes("관례적 참고 기준") && p.u().pathname === "/learn/rsi");
    // RSI 를 쓰는 내 기법이 생기면 그 기법으로 잇고, 종목 장면 차트의 지표 칸에 RSI 가 나온다
    const mine = (await post("/api/strategy", { name: "내 RSI 시험", spec: { ...(await get("/api/strategy?sid=builtin:orb5")).data.spec, name: "내 RSI 시험", root: { op: "CMP", id: "c1", ind: "rsi", cmp: ">=", value: 70 } } })).data.strategy_id;
    await p.at(`/learn/rsi?${S0}&sid=builtin:orb5`);
    await p.locator('select[aria-label="기법"]').selectOption(mine); const onlyRsi = (await p.locator('select[aria-label="기법"] option').count()) === 2;
    await p.getByRole("button", { name: "종목 장면 차트에서 RSI 확인하기" }).click(); await p.waitForTimeout(1500);
    check("7편 → RSI 기법이 있으면 종목 장면 차트 지표 칸에 RSI", onlyRsi && p.u().pathname === "/story" && p.u().searchParams.get("sid") === mine && kept() && (await p.locator("main svg").first().textContent()).includes("RSI"), p.url());
    await p.at(`/learn/rsi?${S0}&sid=builtin:orb5`); await p.getByRole("button", { name: "기법 연구소에서 RSI 조건 확인하기" }).click(); await p.waitForTimeout(1200);
    check("7편 → RSI 조건을 쓰는 기법을 엶", p.u().pathname === "/lab" && p.u().searchParams.get("sid") === mine && (await text()).includes("RSI"));
    await p.at(`/learn/atr?${S0}&sid=builtin:orb5`);
    check("8편: 처음 값 10,000, 종목 장면 차트 연결 없음", (await p.locator(".lab input[type=range]").inputValue()) === "10000" && (await p.locator("#real button.primary, #real button.ghost").count()) === 1);
    for (const [v, tr, atr, say] of [[9700, 600, "135.71", "아래에 있습니다"], [10000, 300, "114.29", "아래에 있습니다"], [10200, 100, "100.00", "고저 차이 100원이 TR"], [10250, 100, "100.00", "고저 차이 100원이 TR"], [10300, 100, "100.00", "고저 차이 100원이 TR"], [10500, 300, "114.29", "위에 있습니다"]]) {
      l = await slide(v); check(`8편 검증값 이전 종가 ${v} → TR ${tr}, ATR ${atr}`, l.includes(`ATR ${atr}원 (1,300 + TR ${tr}) ÷ 14`) && l.includes(say) && (await p.locator(".lab-svg").textContent()).includes(`TR ${tr}원`), l);
    }
    await p.getByRole("button", { name: "기법 연구소에서 ATR의 단위와 기간 확인하기" }).click(); await p.waitForTimeout(1500);
    check("8편 → 연구소 지표 설명: 단위 원, 단순 평균", p.u().pathname === "/lab" && kept() && (await top("lab-inds")) < 900 && /ATR \? 단위 원 · 기본 14개 · 1분봉/.test((await text("#lab-inds")).replace(/\s+/g, " ")) && (await text("#lab-inds")).includes("단순 평균"), (await text("#lab-inds")).replace(/\s+/g, " "));
    await p.at(`/learn/market-relative-strength?${S0}`);
    for (const [v, pp, say] of [[-6, "-3", "더 하락하여"], [-3, "0", "0%p입니다"], [-1, "+2", "덜 하락하여"], [0, "+3", "3%p 높습니다"], [4, "+7", "시장은 하락해"]]) {
      l = await slide(v); check(`9편 검증값 종목 ${v}% → ${pp}%p`, l.includes(`시장 대비 상대강도 ${pp}%p ${v > 0 ? "+" : ""}${v}% - (-3%)`) && l.includes(say) && l.includes("▼ -3%"), l);
    }
    await p.getByRole("button", { name: "종목 찾기에서 시장 대비 상대강도 확인하기" }).click(); await p.waitForTimeout(1300);
    check("9편 → 종목 찾기: 종목·조건 그대로", p.u().pathname === "/symbol" && kept() && /시장 대비 ≥ 1%p/.test(await text()), p.url());
    await p.locator('main button.cb[aria-label^="시장 대비"]').first().click(); await p.getByRole("button", { name: "그림과 이야기로 보기" }).click(); await p.waitForTimeout(500);
    check("종목 찾기의 설명 → 9편", p.u().pathname === "/learn/market-relative-strength");
    await p.getByRole("button", { name: "주도 테마에서 시장 대비 움직임 비교하기" }).click(); await p.waitForTimeout(1300);
    check("9편 → 주도 테마의 숫자", p.u().pathname === "/theme" && kept() && (await top("theme-numbers")) >= 0 && (await top("theme-numbers")) < 500 && /시장 대비[\s?]*[+-]?[\d.]+%p/.test(await text("#theme-numbers")), `${p.url()} ${await text("#theme-numbers")}`);
    // ---- 10~12편: 원고(STOCK-EDU-10-12)의 검증값 18개와 화면 연결
    const lab0 = async (v) => { await p.getByRole("button", { name: "처음 값으로" }).click(); return (await p.locator(".lab input[type=range]").inputValue()) === v; };
    await p.at(`/learn/execution-strength?${S0}&sid=builtin:orb5`);
    check("10편: 처음 값 1,200, 가상 표시", (await p.locator(".lab input[type=range]").inputValue()) === "1200" && (await text(".lab")).includes("교육용 가상 사례"));
    for (const [v, sell, pct, share, say] of [[0, "2,200", "0%", "0%", "매도 방향으로 분류된 체결량이 더"], [1000, "1,200", "83.33%", "45.45%", "매도 방향으로 분류된 체결량이 더"], [1100, "1,100", "100%", "50%", "체결강도는 100%입니다"], [1200, "1,000", "120%", "54.55%", "매수 방향 체결량이 더"], [2000, "200", "1,000%", "90.91%", "매수 방향 체결량이 더"], [2200, "0", "계산 불가", "100%", "계산할 수 없습니다"]]) {
      l = await slide(v); check(`10편 검증값 매수 방향 ${v}주 → ${pct}`, l.includes(`체결강도 ${pct} ${v.toLocaleString("ko-KR")}주 ÷ ${sell}주`) && l.includes(`매수 방향 비중 ${share}`) && l.includes(say) && !/Infinity|NaN|∞/.test(l), l);
    }
    check("10편: 처음 값으로", await lab0("1200"));
    await p.getByRole("button", { name: "종목 찾기에서 체결강도 확인하기" }).click(); await p.waitForTimeout(1300);
    check("10편 → 종목 찾기: 종목·조건 유지, 자료가 없으면 자료 없음", p.u().pathname === "/symbol" && kept() && /거래대금 15위 이내 · 15분 상대 거래량 ≥ 2배/.test(await text()) && (await text(".chips")).includes("체결강도 증가 (자료 없음)"), p.url());
    await p.locator('.chips button.cb').click(); const esCp = await text(".cp"); await p.getByRole("button", { name: "그림과 이야기로 보기" }).click(); await p.waitForTimeout(500);
    check("종목 찾기의 체결강도 설명 → 10편", esCp.includes("체결량의 비율") && p.u().pathname === "/learn/execution-strength");
    await p.getByRole("button", { name: "기법 연구소에서 체결강도 조건 보기" }).click(); await p.waitForTimeout(1300);
    check("10편 → 연구소의 체결강도 기법과 지표 설명", p.u().pathname === "/lab" && p.u().searchParams.get("sid") === "builtin:exec_strength" && kept() && (await text("#lab-inds")).includes("FID 228"));
    await p.at(`/learn/pullback-rebound?${S0}&sid=builtin:orb5`);
    for (const [v, dd, rb, stt, say] of [[9700, "-5.366", "-3.000", "무효", "초기화됩니다"], [9840, "-4.000", "-1.600", "무효", "초기화됩니다"], [9850, "-3.902", "-1.500", "형성 중", "아직 충족되지 않았습니다"], [10000, "-2.439", "0.000", "형성 중", "아직 충족되지 않았습니다"], [10070, "-1.756", "+0.700", "형성 중", "아직 충족되지 않았습니다"], [10080, "-1.659", "+0.800", "충족", "반등 조건까지 충족"], [10200, "-0.488", "+2.000", "충족", "반등 조건까지 충족"]]) {
      l = await slide(v); check(`11편 검증값 09:25 종가 ${v} → ${stt}`, l.includes(`관찰 상태 ${stt} 고점 대비 ${dd}% 최근 3분 ${rb}%`) && l.includes(say), l);
    }
    check("11편: 처음 값으로", await lab0("10080"));
    await p.evaluate(() => localStorage.setItem("stockapp.draft.builtin:pullback_rebound", JSON.stringify({ sid: "builtin:pullback_rebound", base_version: 0, spec: { keep: 1 }, updated: 1, from: "lab" })));
    await p.getByRole("button", { name: "기법 연구소에서 눌림목 반등 조건 보기" }).click(); await p.waitForTimeout(1300);
    check("11편 → 연구소의 눌림목 반등 기법: 단계·무효 표시, 초안 그대로", p.u().pathname === "/lab" && p.u().searchParams.get("sid") === "builtin:pullback_rebound" && kept() && (await text()).includes("진행 중 이렇게 되면 무효") && (await p.evaluate(() => localStorage.getItem("stockapp.draft.builtin:pullback_rebound").includes('"keep"'))));
    await p.evaluate(() => localStorage.removeItem("stockapp.draft.builtin:pullback_rebound"));
    await p.at(`/learn/pullback-rebound?${S0}&sid=builtin:orb5`); const pbGo = p.getByRole("button", { name: "종목 장면 차트에서 순서 확인하기" });
    const pbOff = await pbGo.isDisabled(), pbOpts = (await p.locator('select[aria-label="기법"] option').allInnerTexts()).slice(1);
    await p.locator('select[aria-label="기법"]').selectOption("builtin:pullback_rebound"); await pbGo.click(); await p.waitForTimeout(1500);
    check("11편 → 종목 장면 차트: 눌림목 기법만 고르고 기준 시각까지만", pbOff && pbOpts.length === 1 && pbOpts[0].includes("눌림목") && p.u().pathname === "/story" && p.u().searchParams.get("sid") === "builtin:pullback_rebound" && kept() && (await text()).includes("고점 대비 하락률"), `${pbOpts} ${p.url()}`);
    await p.at(`/learn/failed-breakout?${S0}&sid=builtin:orb5`);
    for (const [v, tm, seen, say] of [[1, "09:11", "패턴 관측", "제한 시간 안에"], [7, "09:17", "패턴 관측", "제한 시간 안에"], [10, "09:20", "패턴 관측", "10분째를 포함하므로"], [11, "09:21", "시간 조건 미충족", "이미 지났습니다"], [15, "09:25", "시간 조건 미충족", "이미 지났습니다"]]) {
      l = await slide(v); check(`12편 검증값 ${v}분째 → ${tm} ${seen}`, l.includes(`하향 교차 ${v}분째 ${tm} · ${seen}`) && l.includes(say) && (await p.locator(".lab-svg circle").count()) === v + 2, l);
    }
    check("12편: 처음 값으로", await lab0("7"));
    await p.getByRole("button", { name: "기법 연구소에서 고점 돌파 실패 조건 보기" }).click(); await p.waitForTimeout(1300);
    check("12편 → 연구소의 고점 돌파 실패 기법", p.u().pathname === "/lab" && p.u().searchParams.get("sid") === "builtin:failed_breakout" && kept() && (await text()).includes("전일 고가"));
    await p.at(`/learn/failed-breakout?${S0}&sid=builtin:orb5`); await p.evaluate(() => sessionStorage.setItem("stockapp.view.replay", JSON.stringify({ reveal: "review" })));
    const recs0 = (await get("/api/replay/records")).data.length; p.reqs = [];
    await p.getByRole("button", { name: "시장 다시보기에서 교차 흐름 관찰하기" }).click(); await p.waitForTimeout(1500);
    check("12편 → 다시보기: 보던 날·시각·종목, 그 기법, 모의훈련", p.u().pathname === "/replay" && p.u().searchParams.get("mode") === "replay" && p.u().searchParams.get("date") === D && p.u().searchParams.get("sid") === "builtin:failed_breakout" && kept() && (await text()).includes("이후 사건은 모의훈련에서 미리 보여주지 않습니다"), p.url());
    check("12편 연결: 기록·실험·관찰을 자동 실행하지 않음", (await get("/api/replay/records")).data.length === recs0 && p.reqs.every((r) => r.startsWith("GET ")), p.reqs.join(","));
    // ---- 13~15편: 원고(STOCK-EDU-13-15)의 검증값 19개와 화면 연결
    const press = async (name) => { await p.getByRole("button", { name, exact: true }).click(); await p.waitForTimeout(1300); }, sid = () => p.u().searchParams.get("sid");
    await p.at(`/learn/trading-value-rank?${S0}&sid=builtin:orb5`);
    check("13편: 처음 값 100, 가상 표시", (await p.locator(".lab input[type=range]").inputValue()) === "100" && (await text(".lab")).includes("교육용 가상 사례") && (await text(".lab")).includes("가상 네 종목 안에서의 순위"));
    for (const [v, rank, total] of [[0, 4, 130], [20, 3, 150], [40, 2, 170], [60, 2, 190], [70, 1, 200], [120, 1, 250]]) {
      l = await slide(v); check(`13편 검증값 A ${v}억 → 거래대금 ${rank}위, 등락률 4위`, l.includes(`A 거래대금 순위 ${rank}위 등락률 순위 4위(-2%)`) && l.includes(`230억 원 ${total}억 원`) && l.includes(rank === 1 ? "거래대금 1위이지만 등락률은 여전히" : "순위는 바뀌었지만 등락률은 고정"), l);
    }
    check("13편: 처음 값으로", await lab0("100"));
    await press("종목 찾기의 거래대금 순위와 상승률 비교");
    check("13편 → 종목 찾기: 종목·조건 유지, 두 1위", p.u().pathname === "/symbol" && kept() && /거래대금 15위 이내 · 15분 상대 거래량 ≥ 2배/.test(await text()) && /상승률 1위[\s\S]*거래대금 1위/.test(await text(".highlights")));
    await p.locator(".highlights button.cb").click(); await p.getByRole("button", { name: "그림과 이야기로 보기" }).click(); await p.waitForTimeout(500);
    check("종목 찾기의 거래대금 순위 설명 → 13편", p.u().pathname === "/learn/trading-value-rank");
    await press("테마 안에서 두 대표 종목 비교");
    check("13편 → 테마 역할 카드: 고른 테마 그대로", p.u().pathname === "/theme" && kept() && (await top("theme-roles")) >= 0 && (await top("theme-roles")) < 600 && /거래대금 1위[\s\S]*상승률 1위/.test(await text("#theme-roles")), `${p.url()} ${await top("theme-roles")}`);
    await p.at(`/learn/trading-value-rank?${S0}&sid=builtin:orb5`); await press("기법 연구소의 거래대금 상위 조건");
    check("13편 → 연구소의 거래대금 상위 기법과 지표 설명", p.u().pathname === "/lab" && sid() === "builtin:value_top" && kept() && (await text("#lab-inds")).includes("실제 무거래를 뜻하지는 않습니다"), p.url());
    await p.at(`/learn/theme-value-ratio?${S0}&sid=builtin:orb5`);
    check("14편: 처음 값 80, 가상 표시", (await p.locator(".lab input[type=range]").inputValue()) === "80" && (await text(".lab")).includes("교육용 가상 사례"));
    for (const [v, each, a, b, cum, say] of [[20, 20, 40, 40, 20, "금액이 같습니다"], [40, 15, 60, 35, 30, "기준에는 미달"], [56, 11, 76, 31, 38, "기준에는 미달"], [60, 10, 80, 30, 40, "기준 이상입니다"], [80, 5, 100, 25, 50, "기준 이상입니다"], [100, 0, 120, 20, 60, "기준 이상입니다"]]) {
      l = await slide(v); const bars = await p.locator(".lab .hbars").evaluateAll((x) => x.map((e) => e.getAttribute("aria-label")));
      check(`14편 검증값 최근 A ${v}억 → 10분 ${v}%, 누적 ${cum}%, 2배`, l.includes("전일 동시간 배수 2배 오늘 200억 원 ÷ 직전 거래일 100억 원") && l.includes(`최대 종목 비중 ${v}%`) && l.includes(`최대 종목 비중 ${cum}%`) && l.includes(say) && l.includes(v >= 60 ? "60%(이상)" : "60%(미달)") && l.includes("다섯 종목 동률") === (v === 20)
        && bars[0].includes(`A ${v}억 원, B ${each}억 원`) && bars[1].includes(`A ${a}억 원, B ${b}억 원`), `${l} ${bars}`);
    }
    check("14편: 처음 값으로", await lab0("80"));
    await press("테마 탐색에서 전일 동시간 배수와 쏠림 확인");
    check("14편 → 테마 숫자: 배수와 최근 10분 비중", p.u().pathname === "/theme" && kept() && (await top("theme-numbers")) >= 0 && (await top("theme-numbers")) < 500 && /전일 동시간 거래대금[\s?]*[\d.]+배/.test(await text("#theme-numbers")) && /최근 10분 한 종목 비중\s*\d+%/.test(await text("#theme-numbers")), await text("#theme-numbers"));
    await p.locator('#theme-numbers button.cb[aria-label^="테마 거래대금 배수"]').click(); await p.getByRole("button", { name: "그림과 이야기로 보기" }).click(); await p.waitForTimeout(500);
    check("테마 숫자의 배수 설명 → 14편", p.u().pathname === "/learn/theme-value-ratio");
    await press("기법 연구소의 테마 거래대금 증가");
    check("14편 → 연구소의 테마 거래대금 증가 기법", p.u().pathname === "/lab" && sid() === "builtin:theme_value_up" && kept(), p.url());
    await p.at(`/learn/theme-breadth?${S0}&sid=builtin:orb5`);
    check("15편: 처음 값 10, 가상 표시", (await p.locator(".lab input[type=range]").inputValue()) === "10" && (await text(".lab")).includes("교육용 가상 사례"));
    for (const [v, avg, pct, cnt, rel, say] of [[-5, "-2", 0, "상승 0 · 보합 0 · 하락 5", "-1", "상승 종목이 없습니다"], [0, "-1", 0, "상승 0 · 보합 1 · 하락 4", "0", "보합으로 분류"], [1, "-0.8", 20, "상승 1 · 보합 0 · 하락 4", "+0.2", "평균 등락률은 0% 이하"], [5, "0", 20, "상승 1 · 보합 0 · 하락 4", "+1", "평균 등락률은 0% 이하"], [6, "+0.2", 20, "상승 1 · 보합 0 · 하락 4", "+1.2", "평균은 상승했지만"], [10, "+1", 20, "상승 1 · 보합 0 · 하락 4", "+2", "평균은 상승했지만"], [15, "+2", 20, "상승 1 · 보합 0 · 하락 4", "+3", "평균은 상승했지만"]]) {
      l = await slide(v); check(`15편 검증값 A ${v}% → 평균 ${avg}%, 상승 ${pct}%, ${rel}%p`, l.includes(`테마 평균 등락률 ${avg}% 유효 5/5종목`) && l.includes(`상승 종목 비율 ${pct}% ${cnt}`) && l.includes(`시장 대비 상대강도 ${rel}%p ${avg}% - (-1%)`) && l.includes(say), l);
    }
    check("15편: 처음 값으로", await lab0("10"));
    await press("테마 탐색의 평균과 상승 종목 비율 확인");
    check("15편 → 테마 숫자: 평균·상승 종목", p.u().pathname === "/theme" && kept() && (await top("theme-numbers")) < 500 && /상승 종목[\s?]*\d+\/\d+/.test(await text("#theme-numbers")));
    await p.locator('#theme-numbers button.cb[aria-label^="테마 상승 종목 비율"]').click(); await p.getByRole("button", { name: "그림과 이야기로 보기" }).click(); await p.waitForTimeout(500);
    check("테마 숫자의 상승 종목 설명 → 15편", p.u().pathname === "/learn/theme-breadth");
    p.reqs = []; await press("테마 동반 상승 조건 보기"); const sid1 = sid(), kept1 = kept();
    await p.at(`/learn/theme-breadth?${S0}&sid=builtin:orb5`); await press("테마 상대강도 조건 보기");
    check("15편 → 연구소: 두 기법을 따로 열고 실행·저장 없음", sid1 === "builtin:theme_corise" && kept1 && sid() === "builtin:theme_rs" && kept() && p.reqs.every((r) => /^GET |^POST \/api\/(lab\/check|story\/)/.test(r)) /* 연구소가 열릴 때 늘 하는 조건 계산만 */, `${sid1} ${p.url()} ${p.reqs}`);
    // ---- 16~18편: 원고(STOCK-EDU-16-18)의 검증값 20개와 화면 연결
    const runs = async () => [(await get("/api/experiments")).data.length, (await get("/api/batch")).data.length, (await get("/api/replay/records")).data.length].join(), readOnly = () => p.reqs.every((r) => r.startsWith("GET ")), runs0 = await runs();
    await p.at(`/learn/similar-market-score?${S0}&sid=builtin:orb5`);
    check("16편: 처음 값 100, 가상 표시", (await p.locator(".lab input[type=range]").inputValue()) === "100" && (await text(".lab")).includes("교육용 가상 사례") && (await text(".lab")).includes("확률이 아니라 닮은 정도"));
    for (const [v, score, stt, say] of [[20, null, "비교 불가", "30% 미만이라"], [30, "59", "비교 제한", "모두 충족하지 못합니다"], [60, "68", "비교 제한", "모두 충족하지 못합니다"], [70, "71", "비교 제한", "모두 충족하지 못합니다"], [80, "74", "비교 제한", "모두 충족하지 못합니다"], [85, "75.5", "비교 조건 충족", "미래 결과를 뜻하지"], [100, "80", "비교 조건 충족", "미래 결과를 뜻하지"]]) {
      l = await slide(v); const pct = await p.locator(".lab .hbars").first().getAttribute("aria-label");
      check(`16편 검증값 충족률 ${v}% → ${score ?? "없음"} ${stt}`, l.includes(`보정 점수 ${score ? `${score}점` : "자료 부족"} ${stt}`) && pct.includes("보정 점수") === !!score && l.includes(`기준 70%(${v >= 70 ? "이상" : "미달"})`) && l.includes(`기준 85%(${v >= 85 ? "이상" : "미달"})`) && l.includes(say) && l.includes("미래 상승 확률 계산하지 않음 계산하지 않음"), l);
    }
    await slide(60); check("16편: 처음 값으로", await lab0("100"));
    await p.evaluate(() => sessionStorage.setItem("stockapp.view.similar", JSON.stringify({ ...JSON.parse(sessionStorage.getItem("stockapp.view.similar") || "{}"), type: "us", count: 10 })));
    p.reqs = []; await press("과거 유사 시장에서 점수와 충족률 확인"); const simBody = await text();
    check("16편 → 과거 유사 시장: 선택·검색 조건 유지, 분석을 새로 실행하지 않음", p.u().pathname === "/stories/similar" && kept() && readOnly() && /유사도 \d+점 · 충족률 \d+%/.test(simBody) && (await p.locator(".filters select").first().inputValue()) === "us", `${p.url()} ${p.reqs} ${simBody.slice(0, 300)}`);
    await p.locator('main button.cb[aria-label^="시장 유사도 점수"]').click(); await p.getByRole("button", { name: "그림과 이야기로 보기" }).click(); await p.waitForTimeout(500);
    check("유사 시장의 용어 설명 → 16편", p.u().pathname === "/learn/similar-market-score");
    await press("현재와 과거를 비교하기");
    check("16편 → 현재와 과거 비교: 현재의 이후는 비움", p.u().pathname === "/stories/similar" && (await top("sim-compare")) < 500 && (await text("#sim-compare")).includes("현재의 이후는 아직 모르므로 비워 둡니다"), String(await top("sim-compare").catch(() => "없음")));
    await p.at(`/learn/signal-vs-fill?${S0}&sid=builtin:orb5`);
    check("17편: 처음 값 15, 가상 표시", (await p.locator(".lab input[type=range]").inputValue()) === "15" && (await text(".lab")).includes("교육용 가상 사례"));
    for (const [v, conf, at, open, want, cap, qty, cancel, amt, stt] of [[0, "09:01:00", "09:01:00", "10,100", 99, 20, 20, 79, "202,000", "부분 체결"], [15, "09:01:15", "09:02:00", "10,200", 98, 60, 60, 38, "612,000", "부분 체결"], [60, "09:02:00", "09:02:00", "10,200", 98, 60, 60, 38, "612,000", "부분 체결"], [75, "09:02:15", "09:03:00", "9,900", 101, 0, 0, 101, "0", "미체결"], [120, "09:03:00", "09:03:00", "9,900", 101, 0, 0, 101, "0", "미체결"], [135, "09:03:15", "09:04:00", "10,050", 99, 150, 99, 0, "994,950", "전량 체결"], [180, "09:04:00", "09:04:00", "10,050", 99, 150, 99, 0, "994,950", "전량 체결"]]) {
      l = await slide(v); const [tm, qt] = await p.locator(".lab .hbars").evaluateAll((x) => x.map((e) => e.getAttribute("aria-label")));
      check(`17편 검증값 지연 ${v}초 → ${at} ${stt} ${qty}주`, l.includes(`가상 시도 결과 ${stt} 시도 가격 ${open}원`) && tm.includes(`자료 이용 가능 ${conf}, 체결 시도 ${at}`) && qt === `수량: 희망 ${want}주, 참여 상한 ${cap}주, 가상 체결 ${qty}주, 취소 ${cancel}주` && l.includes(`가상 체결금액 ${amt}원`) && l.includes("없음(미체결)") === (qty === 0), `${l} ${tm} ${qt}`);
    }
    check("17편: 처음 값으로", await lab0("15"));
    await p.evaluate(() => sessionStorage.setItem("stockapp.view.replay", JSON.stringify({ reveal: "review" }))); p.reqs = [];
    await press("시장 다시보기에서 기준 시각의 이용 가능 자료 확인");
    check("17편 → 다시보기: 보던 날·시각·종목·기법, 이후 사건 가림", p.u().pathname === "/replay" && p.u().searchParams.get("mode") === "replay" && p.u().searchParams.get("date") === D && sid() === "builtin:orb5" && kept() && readOnly() && (await text()).includes("이후 사건은 모의훈련에서 미리 보여주지 않습니다"), p.url());
    await p.locator('main button.cb[aria-label^="신호와 가상 체결"]').click(); await p.getByRole("button", { name: "그림과 이야기로 보기" }).click(); await p.waitForTimeout(500);
    check("다시보기의 신호 설명 → 17편", p.u().pathname === "/learn/signal-vs-fill");
    await p.at(`/learn/signal-vs-fill?${S0}&sid=builtin:orb5`); p.reqs = []; await press("가상 실험의 신호·체결·미체결 결과 보기");
    check("17편 → 가상 실험: 종목·기법 유지, 실행하지 않음", p.u().pathname === "/experiment" && sid() === "builtin:orb5" && kept() && readOnly() && (await text()).includes("고르고 실행하세요"), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/signal-vs-fill?${S0}&sid=builtin:orb5`); await press("종목 장면 차트에서 신호 시점 확인");
    check("17편 → 종목 장면 차트: 고른 종목·기법·시각", p.u().pathname === "/story" && sid() === "builtin:orb5" && kept(), p.url());
    await p.at(`/learn/win-rate-net-pnl?${S0}&sid=builtin:orb5`);
    check("18편: 처음 값 45,000, 가상 표시", (await p.locator(".lab input[type=range]").inputValue()) === "45000" && (await text(".lab")).includes("교육용 가상 사례"));
    for (const [v, gross, net, lost, avg, say] of [[10000, "+60,000", "+50,000", "-22,000", "+5,000", "양수이며"], [30000, "+20,000", "+10,000", "-62,000", "+1,000", "양수이며"], [35000, "+10,000", "0", "-72,000", "0", "0원이며"], [40000, "0", "-10,000", "-82,000", "-1,000", "음수입니다"], [45000, "-10,000", "-20,000", "-92,000", "-2,000", "음수입니다"], [50000, "-20,000", "-30,000", "-102,000", "-3,000", "음수입니다"]]) {
      l = await slide(v); const bar = await p.locator(".lab .hbars").getAttribute("aria-label");
      check(`18편 검증값 손실 ${v}원 → 총 ${net}원, 승률 80%`, l.includes(`승률 80% 비용 후 이익 8건 ÷ 완료 10건 비용 후 총손익 ${net}원 비용 전 ${gross}원 - 비용 10,000원`) && bar.includes(`이익 8건 합 +72,000원, 손실 2건 합 ${lost}원, 총 순손익 ${net}원`) && l.includes(`평균 순손익 -2,000원 ${avg}원`) && l.includes("작은 표본") && l.includes(say), `${l} ${bar}`);
    }
    check("18편: 처음 값으로", await lab0("45000"));
    p.reqs = []; await press("일괄 검증의 전략 비교 보기");
    check("18편 → 일괄 검증: 실행하지 않음", p.u().pathname === "/batch" && sid() === "builtin:orb5" && kept() && readOnly() && (await text()).includes("지난 실행을 여세요"), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/win-rate-net-pnl?${S0}&sid=builtin:orb5`); await press("가상 실험의 표본과 비용 전후 성과");
    check("16~18편 연결: 실험·검증·기록을 만들지 않음", p.u().pathname === "/experiment" && kept() && (await runs()) === runs0);
    await p.getByRole("button", { name: "실험 실행" }).click(); await p.locator(".report").waitFor({ timeout: 30000 });
    check("실험 보고서: 비용은 수수료·세금, 슬리피지 중복 없음, 체결·승률 설명", (await text(".report")).includes("슬리피지는 체결가에 이미 반영") && (await p.locator('.report button.cb[aria-label^="신호와 가상 체결"]').count()) === 1);
    await p.locator('.report button.cb[aria-label^="승률과 순손익"]').click(); await p.getByRole("button", { name: "그림과 이야기로 보기" }).click(); await p.waitForTimeout(500);
    check("실험 보고서의 승률 설명 → 18편", p.u().pathname === "/learn/win-rate-net-pnl");
    // ---- 19~21편: 원고(STOCK-EDU-19-21)의 검증값 18개와 화면 연결
    const runs1 = await runs(), start = async (slug, n, v) => { await p.at(`/learn/${slug}?${S0}&sid=builtin:orb5`); check(`${n}편: 처음 값 ${v}, 가상 표시`, (await p.locator(".lab input[type=range]").inputValue()) === v && (await text(".lab")).includes("교육용 가상 사례")); };
    const help = async (label, slug) => { await p.locator(`main button.cb[aria-label^="${label}"]`).first().click(); await p.getByRole("button", { name: "그림과 이야기로 보기" }).click(); await p.waitForTimeout(500); return p.u().pathname === `/learn/${slug}`; };
    await start("planned-realized-payoff", 19, "20000");
    for (const [v, ratio, net, avg, even, say] of [[5000, "0.50", "-40,000", "-4,000", "66.67", "순손익은 음수입니다"], [10000, "1.00", "-20,000", "-2,000", "50.00", "순손익은 음수입니다"], [15000, "1.50", "0", "0", "40.00", "평균 순손익은 0원입니다"], [20000, "2.00", "+20,000", "+2,000", "33.33", "순손익이 양수입니다"], [25000, "2.50", "+40,000", "+4,000", "28.57", "순손익이 양수입니다"], [30000, "3.00", "+60,000", "+6,000", "25.00", "순손익이 양수입니다"]]) {
      l = await slide(v); const bar = await p.locator(".lab .hbars").getAttribute("aria-label");
      check(`19편 검증값 평균 순이익 ${v}원 → ${ratio}배, ${net}원, ${even}%`, l.includes(`실현 손익비 ${ratio}배 계획상 목표/손절 비율 1.5배(고정 예시)`) && l.includes(`총 순손익 ${net}원 완료 10건, 거래당 평균 ${avg}원`) && l.includes(`${even}% 예측 확률이 아님 · 이 표본의 승률 40%`) && bar.includes(`평균 순이익 +${v.toLocaleString("ko-KR")}원, 평균 순손실 -10,000원`) && l.includes(say), `${l} ${bar}`);
    }
    check("19편: 처음 값으로", await lab0("20000"));
    await p.at(`/lab?${S0}&sid=builtin:orb5`); await p.getByLabel("목표(%)").fill("4.5"); await p.waitForTimeout(600);
    await p.at(`/learn/planned-realized-payoff?${S0}&sid=builtin:orb5`); p.reqs = []; await press("기법 연구소의 청산 조건 보기");
    check("19편 → 연구소의 청산 가정: 고치던 초안 유지, 저장 없음", p.u().pathname === "/lab" && sid() === "builtin:orb5" && kept() && (await top("lab-exit")) >= 0 && (await top("lab-exit")) < 800 && (await p.getByLabel("목표(%)").inputValue()) === "4.5" && p.reqs.every((r) => /^GET |^POST \/api\/(lab\/(check|diff)|story\/)/.test(r)), `${p.url()} ${await top("lab-exit")} ${p.reqs}`);
    check("청산 가정의 손익비 설명 → 19편", await help("손익비", "planned-realized-payoff"));
    await p.at(`/learn/planned-realized-payoff?${S0}&sid=builtin:orb5`); p.reqs = []; await press("가상 실험에서 비용 후 거래 결과 확인");
    check("19편 → 가상 실험: 실행하지 않음", p.u().pathname === "/experiment" && sid() === "builtin:orb5" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await start("maximum-drawdown", 20, "0");
    for (const [v, eq, won, cap, peak] of [[0, "11만 11만 9만", "-40,000", "-40.000", "-30.769"], [5000, "11만 11.5만 9.5만", "-35,000", "-35.000", "-26.923"], [10000, "11만 12만 10만", "-30,000", "-30.000", "-23.077"], [15000, "11만 12.5만 10.5만", "-25,000", "-25.000", "-19.231"], [20000, "11만 13만 11만", "-20,000", "-20.000", "-15.385"], [25000, "11만 13.5만 11.5만", "-20,000", "-20.000", "-15.385"], [30000, "11만 14만 12만", "-20,000", "-20.000", "-15.385"]]) {
      l = await slide(v); const pts = (await p.locator(".lab svg text.strong").allTextContents()).join(" "), aria = await p.locator(".lab svg").getAttribute("aria-label");
      check(`20편 검증값 회복 ${v}원 → ${won}원, 고점 대비 ${peak}%, 투입금 대비 ${cap}%`, l.includes(`최대 낙폭 금액 ${won}원 최종 순손익은 +20,000원으로 같음 고점 대비 최대 낙폭률 ${peak}%`) && l.includes(`처음 투입금 대비 낙폭 ${cap}%`) && pts === `10만 13만 ${eq} 12만` && aria.includes(`${won}원`) && l.includes(v < 20000 ? "회복이 작아" : "가상 최대 금액 낙폭은 20,000원"), `${l} ${pts} ${aria}`);
    }
    check("20편: 처음 값으로", await lab0("0"));
    p.reqs = []; await press("일괄 검증의 자산 곡선 한계 확인");
    check("20편 → 일괄 검증: 실행하지 않음", p.u().pathname === "/batch" && sid() === "builtin:orb5" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    check("일괄 검증의 과최적화 설명 → 21편", await help("과최적화와 검증", "overfitting-validation"));
    await p.at(`/learn/maximum-drawdown?${S0}&sid=builtin:orb5`); p.reqs = []; await press("가상 실험에서 최대 손실과 자산 곡선 확인");
    check("20편 → 가상 실험: 실행하지 않음", p.u().pathname === "/experiment" && kept() && readOnly() && (await runs()) === runs1, `${p.url()} ${p.reqs}`);
    await p.getByRole("button", { name: "실험 실행" }).click(); await p.locator(".report").waitFor({ timeout: 30000 });
    check("실험 보고서의 최대 낙폭 설명 → 20편", /최대 낙폭[\s\S]*투입 금액 대비|자산 곡선·낙폭 생략/.test(await text(".report")) && await help("최대 낙폭", "maximum-drawdown"));
    const runs2 = await runs();
    await start("overfitting-validation", 21, "5");
    for (const [v, c, dev, val, dt, vt, gap] of [[1, "A", "+500", "+600", "+20,000", "+24,000", "-100"], [2, "B", "+900", "+700", "+36,000", "+28,000", "+200"], [3, "C", "+1,600", "+300", "+64,000", "+12,000", "+1,300"], [4, "D", "+2,300", "-400", "+92,000", "-16,000", "+2,700"], [5, "E", "+2,900", "-900", "+116,000", "-36,000", "+3,800"]]) {
      l = await slide(v); const bar = await p.locator(".lab .hbars").getAttribute("aria-label");
      check(`21편 검증값 조건 ${c} → 개발 ${dev}, 검증 ${val}, 차이 ${gap}`, l.includes(`가상 조건 번호(A~E) 조건 ${c}`) && l.includes(`개발 평균 ${dev}원 완료 40건, 총 ${dt}원`) && l.includes(`검증 평균 ${val}원 완료 40건, 총 ${vt}원`) && l.includes(`평균 차이(개발-검증) ${gap}원`) && bar.includes(`개발 구간 ${dev}원, 검증 구간 ${val}원`) && l.includes(v === 5 ? "이 가상 검증 구간에서는 손실입니다" : "독립성이 사라집니다"), `${l} ${bar}`);
    }
    await slide(2); check("21편: 처음 값으로", await lab0("5"));
    p.reqs = []; await press("일괄 검증의 개발·검증 구간 비교");
    check("21편 → 일괄 검증: 실행하지 않음, 분리일 안내", p.u().pathname === "/batch" && sid() === "builtin:orb5" && kept() && readOnly() && (await text()).includes("검증 구간 시작일(분리일)"), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/overfitting-validation?${S0}&sid=builtin:orb5`); p.reqs = []; await press("기법 연구소의 저장 버전 확인");
    check("21편 → 연구소의 버전 목록: 저장·복원 없음", p.u().pathname === "/lab" && sid() === "builtin:orb5" && kept() && (await top("lab-versions")) < 800 && p.reqs.every((r) => /^GET |^POST \/api\/(lab\/(check|diff)|story\/)/.test(r)), `${await top("lab-versions")} ${p.reqs}`);
    await p.at("/learn/overfitting-validation");
    check("21편: 보던 사례가 없으면 다시보기 버튼 대신 안내", (await p.getByRole("button", { name: "시장 다시보기에서 당시 자료 확인" }).count()) === 0 && (await text("#real")).includes("보던 사례가 없어"));
    await p.at(`/learn/overfitting-validation?${S0}&sid=builtin:orb5`); p.reqs = []; await press("시장 다시보기에서 당시 자료 확인");
    check("21편 → 다시보기: 보던 사례 그대로, 모의훈련", p.u().pathname === "/replay" && p.u().searchParams.get("date") === D && sid() === "builtin:orb5" && kept() && readOnly() && (await text()).includes("이후 사건은 모의훈련에서 미리 보여주지 않습니다"), p.url());
    check("19~21편 연결: 실험·검증·기록을 만들지 않음", (await runs()) === runs2);
    // ---- 22~24편: 원고(STOCK-EDU-22-24)의 검증값 23개와 화면 연결
    const runs3 = await runs(), view = () => p.evaluate(() => [sessionStorage.getItem("stockapp.view.replay"), localStorage.getItem("stockapp.replay.exposed")].join("|"));
    await start("lookahead-bias", 22, "1");
    const all = [["09:59", "10,000", 0], ["10:00", "9,800", 2], ["10:01", "10,100", 2], ["10:02", "9,900", 4], ["10:03", "10,200", 4], ["10:04", "10,300", 5]], real0 = await view();
    const radio = (name) => p.locator(".lab").getByRole("radio", { name }).click(), cells = () => p.locator(".lab-g tbody tr").allTextContents(), markup = () => p.locator(".lab").evaluate((e) => e.outerHTML);
    for (let v = 0; v <= 5; v++) {
      l = await slide(v); const now = all.filter((b) => b[2] <= v), last = now[now.length - 1], later = all.filter((b) => b[2] > v), html = await markup();
      // 이후 봉은 값·개수·이용 가능 시각이 글·속성 어디에도 없어야 한다(원고 설명은 그림 밖의 고정 글이라 체험 영역만)
      const hidden = later.every((b) => !html.includes(`${b[1]}원`)) && !html.includes("이후 자료: ") && !html.includes("(이후)") && (await p.locator(".lab svg circle").count()) === now.length;
      check(`22편 검증값 10:0${v} 모의훈련 → ${now.length}개, ${last[1]}원, 이후 비노출`, l.includes(`마지막 확인값 ${last[1]}원 ${last[0]} 종료 봉 기준 시각 10:0${v}`) && (await cells()).length === now.length && hidden && (v !== 1 || l.includes("09:59 종료 봉이 마지막 확인값입니다")) && (v !== 2 || l.includes("이용할 수 있게 되었습니다")), l);
    }
    await slide(1); await radio("전체 복기");
    for (let v = 0; v <= 5; v++) {
      l = await slide(v); const later = all.filter((b) => b[2] > v), rows = await cells();
      check(`22편 10:0${v} 전체 복기 → 이후 ${later.length}개를 따로 표시`, rows.length === 6 && rows.filter((x) => x.includes("(이후)")).join() === later.map((b) => `${b[0]} (이후)10:0${b[2]}${b[1]}원`).join() && l.includes("전체 복기: 당시 알 수 없던 자료도 별도 표시합니다"), `${rows}`);
    }
    await slide(1); await radio("모의훈련");
    check("22편: 복기 뒤 모의훈련은 이후를 다시 가리고 사전 노출 안내", (await cells()).length === 1 && !(await markup()).includes("10,300원") && (await text(".lab")).includes("사전 노출"));
    await radio("전체 복기"); check("22편: 처음 값으로(모의훈련, 10:01)", (await lab0("1")) && (await cells()).length === 1);
    check("22편 체험은 실제 다시보기의 방식·노출 기록을 바꾸지 않음", (await view()) === real0);
    await p.evaluate(() => sessionStorage.setItem("stockapp.view.replay", JSON.stringify({ reveal: "training" }))); const real1 = await view(); p.reqs = [];
    await press("시장 다시보기 보기");
    check("22편 → 다시보기: 날짜·시각·종목·기법과 재생 방식 유지, 자동 복기 없음", p.u().pathname === "/replay" && p.u().searchParams.get("date") === D && sid() === "builtin:orb5" && kept() && readOnly() && (await view()) === real1 && (await p.getByRole("radio", { name: "모의훈련" }).getAttribute("aria-checked")) === "true", `${p.url()} ${await view()}`);
    check("다시보기의 미래 정보 설명 → 22편", await help("미래 정보 참조 편향", "lookahead-bias"));
    p.reqs = []; await press("사후 선택 편향 비교 보기");
    check("22편 → 일괄 검증: 실행하지 않음", p.u().pathname === "/batch" && sid() === "builtin:orb5" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await start("win-rate-sample-size", 23, "0");
    for (let k = 0; k <= 5; k++) {
      l = await slide(k); const bar = await p.locator(".lab .hbars").getAttribute("aria-label"), pp = (x) => (x ? `-${x}` : "0");
      check(`23편 검증값 ${k}건 → A ${60 - 10 * k}%, B ${60 - k}%`, l.includes(`A 승률 ${60 - 10 * k}% 이익 ${6 - k}건 ÷ 완료 10건, 손실 ${4 + k}건 처음 대비 ${pp(10 * k)}%p`) && l.includes(`B 승률 ${60 - k}% 이익 ${60 - k}건 ÷ 완료 100건, 손실 ${40 + k}건 처음 대비 ${pp(k)}%p`) && bar.includes(`A 10건 ${60 - 10 * k}%, B 100건 ${60 - k}%`) && l.includes(k ? "분모가 작으면" : "승률은 같고"), `${l} ${bar}`);
    }
    check("23편: 처음 값으로", await lab0("0"));
    p.reqs = []; await press("일괄 검증 표본 확인");
    check("23편 → 일괄 검증: 실행하지 않음", p.u().pathname === "/batch" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/win-rate-sample-size?${S0}&sid=builtin:orb5`); p.reqs = []; await press("가상 실험 표본 확인");
    check("23편 → 가상 실험: 실행하지 않음", p.u().pathname === "/experiment" && sid() === "builtin:orb5" && kept() && readOnly() && (await runs()) === runs3, `${p.url()} ${p.reqs}`);
    await p.getByRole("button", { name: "실험 실행" }).click(); await p.locator(".report").waitFor({ timeout: 30000 });
    check("실험 보고서의 표본 설명 → 23편, 1건 이하 승률 미표시 유지", /거래 0~1건은 승률을 보여주지 않습니다|표본이 적어 승률은 참고만 합니다/.test(await text(".report")) && await help("승률과 표본 수", "win-rate-sample-size"));
    await start("market-environment-mix", 24, "70");
    const wn = (x) => `${x > 0 ? "+" : ""}${x.toLocaleString("ko-KR")}원`;
    for (let a = 0; a <= 100; a += 10) {
      l = await slide(a); const b = 100 - a, net = 3000 * a - 100000, bar = await p.locator(".lab .hbars").getAttribute("aria-label");
      check(`24편 검증값 A ${a}건 → 합 ${net}원, 평균 ${net / 100}원`, l.includes(`전체 건당 평균 ${wn(net / 100)} 전체 ${wn(net)} ÷ 완료 100건`) && l.includes(a ? `A 관측 평균 +2,000원 완료 ${a}건` : "A 관측 평균 — 완료 0건이라 계산하지 않음") && l.includes(b ? `B 관측 평균 -1,000원 완료 ${b}건` : "B 관측 평균 — 완료 0건이라 계산하지 않음") && bar.includes(`A ${wn(a * 2000)}, B ${b ? wn(-1000 * b) : "0원"}, 전체 ${wn(net)}`) && l.includes(a && b ? "거래 비중에 따라 전체 평균이" : "평균을 계산할 수 없습니다"), `${l} ${bar}`);
    }
    check("24편: 처음 값으로", await lab0("70"));
    p.reqs = []; await press("시장·시간대별 결과 보기");
    check("24편 → 일괄 검증: 실행하지 않음", p.u().pathname === "/batch" && sid() === "builtin:orb5" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/market-environment-mix?${S0}&sid=builtin:orb5`); p.reqs = []; await press("해당 사례 당시 상황 보기");
    check("24편 → 다시보기: 보던 사례, 이후 사건 가림", p.u().pathname === "/replay" && p.u().searchParams.get("date") === D && kept() && readOnly() && (await text()).includes("이후 사건은 모의훈련에서 미리 보여주지 않습니다"), p.url());
    // 결과가 있는 일괄 검증: 하루짜리 두 구간을 실제로 돌려 그룹별 표와 사후 선택 비교의 설명을 확인
    await p.at(`/batch?${S0}&sid=builtin:orb5`); await p.getByRole("button", { name: /검증 실행/ }).first().click(); await p.getByRole("tab", { name: "시장·시간대별" }).waitFor({ timeout: 90000 });
    await p.getByRole("tab", { name: "시장·시간대별" }).click();
    check("일괄 검증의 시장 환경별: 사후 분류 안내", (await text(".groups")).includes("장이 끝난 뒤의 지수로 나눈 사후 분류입니다"));
    check("시장 환경별 설명 → 24편", await help("시장 환경별 성과", "market-environment-mix"));
    await p.goBack(); await p.getByRole("tab", { name: "상세" }).click();
    check("사후 선택 편향 비교의 설명 → 22편", await help("미래 정보 참조 편향", "lookahead-bias"));
    // ---- 25~27편: 원고(STOCK-EDU-25-27)의 검증값 13개와 화면 연결
    const runs4 = await runs();
    await start("transaction-cost-net", 25, "3");
    for (const [c, bf, sf, fees, net] of [[0, "0.0", "0.0", "500.5", "+499.5"], [1, "100.0", "100.1", "700.6", "+299.4"], [2, "200.0", "200.2", "900.7", "+99.3"], [3, "300.0", "300.3", "1,100.8", "-100.8"], [4, "400.0", "400.4", "1,300.9", "-300.9"], [5, "500.0", "500.5", "1,501.0", "-501.0"]]) {
      l = await slide(c); const bar = await p.locator(".lab .hbars").getAttribute("aria-label");
      check(`25편 검증값 ${c}bp → 비용 ${fees}원, 순손익 ${net}원`, l.includes(`${c}bp(${c / 100}%)`) && l.includes(`매수 수수료 300.0원 ${bf}원`) && l.includes(`매도 수수료 300.3원 ${sf}원`) && l.includes(`비용 합 ${fees}원`) && l.includes(`비용 후 순손익 ${net}원`) && bar.includes(`비용 전 +1,000.0원, 비용 차감 -${fees}원, 비용 후 ${net}원`) && l.includes(c < 3 ? "가격 차이 손익이 비용보다 큽니다" : "순손익이 0 이하가 됩니다"), `${l} ${bar}`);
    }
    await slide(1); check("25편: 처음 값으로", await lab0("3"));
    p.reqs = []; await press("일괄 검증 비용 기준 확인");
    check("25편 → 일괄 검증: 실행하지 않음", p.u().pathname === "/batch" && sid() === "builtin:orb5" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await p.at(`/experiment?${S0}&sid=builtin:orb5`); await p.locator("details.more summary").click(); await p.getByLabel("수수료(bp, 양방향)").fill("2.5"); await p.waitForTimeout(300);
    await p.at(`/learn/transaction-cost-net?${S0}&sid=builtin:orb5`); p.reqs = []; await press("가상 실험 비용·유동성 가정 보기");
    check("25편 → 가상 실험: 고친 비용 설정 유지, 실행하지 않음", p.u().pathname === "/experiment" && sid() === "builtin:orb5" && kept() && readOnly() && (await text("details.more summary")).includes("수수료 2.5bp"), `${p.url()} ${p.reqs} ${await text("details.more summary")}`);
    await p.locator("details.more summary").click(); check("비용 가정의 설명 → 25편", await help("거래 비용과 순손익", "transaction-cost-net"));
    await start("liquidity-partial-fill", 26, "10");
    for (const [v, caps, q, sum, amt, st] of [[0, [0, 0, 0], [0, 0, 0], 0, "0", "체결 없음"], [5, [7, 17, 10], [7, 17, 10], 34, "340,000", "부분 체결"], [10, [15, 35, 20], [15, 35, 20], 70, "700,000", "부분 체결"], [15, [22, 52, 30], [22, 52, 26], 100, "1,000,000", "전량 체결"], [20, [30, 70, 40], [30, 70, 0], 100, "1,000,000", "전량 체결"]]) {
      l = await slide(v); let left = 100; const rows = await p.locator(".lab-g tbody tr").allTextContents(), want = q.map((x, i) => { left -= x; return `${i + 1}번째${[150, 350, 200][i]}주${caps[i]}주${x}주${left}주`; });
      check(`26편 검증값 ${v}% → ${st} ${sum}주, 취소 ${100 - sum}주`, rows.join() === want.join() && l.includes(`체결 수량 ${sum}주 ${st} · 주문 100주의 ${sum}%`) && l.includes(`취소 잔량 ${100 - sum}주`) && l.includes(`가상 체결 금액 ${amt}원`) && l.includes("손익은 미계산입니다") === !sum && l.includes(sum === 0 ? "체결한 수량이 없습니다" : sum < 100 ? "나머지 주문 수량은" : "모두 채웠습니다"), `${l} ${rows}`);
    }
    check("26편: 처음 값으로", await lab0("10"));
    p.reqs = []; await press("일괄 검증 부분 체결 사례 보기");
    check("26편 → 일괄 검증: 실행하지 않음", p.u().pathname === "/batch" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/liquidity-partial-fill?${S0}&sid=builtin:orb5`); p.reqs = []; await press("가상 실험 부분 체결 상세 보기");
    check("26편 → 가상 실험: 실행하지 않음", p.u().pathname === "/experiment" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await p.locator("details.more summary").click(); check("유동성 가정의 설명 → 26편", await help("유동성과 부분 체결", "liquidity-partial-fill"));
    await p.at(`/learn/intrabar-order-ambiguity?${S0}&sid=builtin:orb5`);
    const pick = (name) => p.locator(".lab").getByRole("radio", { name }).click(), lab = async () => (await text(".lab")).replace(/\s+/g, " "), charts = () => p.locator(".lab svg").evaluateAll((x) => x.map((e) => e.getAttribute("aria-label")));
    for (const [i, name, first, exit, gross] of [[0, "A: 고가 먼저", "목표", "10,300", "+30,000"], [1, "B: 저가 먼저", "손절", "9,800", "-20,000"], [0, "A: 고가 먼저", "목표", "10,300", "+30,000"]]) {
      await pick(name); l = await lab(); const c = await charts();
      check(`27편 검증값 ${name} → ${first} ${exit}원, ${gross}원`, l.includes("교육용 가상 사례") && l.includes(`먼저 닿은 가상 기준 목표 ${first}`) && l.includes(`가정 청산 가격 10,300원 ${exit}원`) && l.includes(`비용 전 가정 손익 +30,000원 ${gross}원`) && l.includes("실제 순서 알 수 없음 알 수 없음") && l.includes(i ? "가상 B에서는 손절을" : "가상 A에서는 목표를")
        && l.includes("경로 A: 고가 먼저") && l.includes("+30,000원 목표 10,300원에 먼저") && l.includes("-20,000원 손절 9,800원에 먼저") /* 두 결과를 늘 함께 */ && c.length === 3 && c[0].includes("시가 10,000원, 고가 10,400원, 저가 9,600원, 종가 10,100원") && c.slice(1).every((x) => x.includes("가로축은 순번이며 시각이 아님")), `${l} ${c}`);
    }
    await pick("B: 저가 먼저"); await p.getByRole("button", { name: "처음 값으로" }).click();
    check("27편: 처음 값으로", (await p.locator(".lab").getByRole("radio", { name: "A: 고가 먼저" }).getAttribute("aria-checked")) === "true");
    p.reqs = []; await press("일괄 검증 거래 상세 보기");
    check("27편 → 일괄 검증: 실행하지 않음", p.u().pathname === "/batch" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/intrabar-order-ambiguity?${S0}&sid=builtin:orb5`); p.reqs = []; await press("가상 실험 순서 불명 표시 보기");
    check("27편 → 가상 실험: 실행하지 않음", p.u().pathname === "/experiment" && kept() && readOnly() && (await runs()) === runs4, `${p.url()} ${p.reqs}`);
    // 합성 자료에는 순서 불명 거래가 드물어 응답에 표시만 덧붙여 화면 문구를 확인(저장된 결과는 그대로)
    await p.route("**/api/experiments", async (rt) => { const rs = await rt.fetch(), j = await rs.json(); const t0 = j.data?.trades?.[0]; if (t0) t0.flags = ["한 봉 안에서 손절·목표 모두 관측 → 순서 불명", "부분 체결 5/9주(잔량 4주 체결 창 종료로 취소)"]; await rt.fulfill({ response: rs, json: j }); });
    await p.getByRole("button", { name: "실험 실행" }).click(); await p.locator(".report").waitFor({ timeout: 30000 }); await p.locator("main tbody tr", { hasText: "순서 불명" }).first().click(); await p.waitForTimeout(300);
    check("거래 상세의 부분 체결 설명", (await p.locator('.side li button.cb[aria-label^="유동성과 부분 체결"]').count()) === 1);
    check("거래 상세의 순서 불명 설명 → 27편", await help("한 봉 안의 순서", "intrabar-order-ambiguity")); await p.unroute("**/api/experiments");
    // ---- 28~30편: 원고(STOCK-EDU-28-30)의 검증값 23개와 화면 연결
    const runs5 = await runs(), hm = (m) => `10:${String(m).padStart(2, "0")}`;
    await start("capital-allocation-overlap", 28, "5");
    for (let e = 5; e <= 15; e++) {
      l = await slide(e); const ov = Math.max(0, 11 - e), svg = await p.locator(".lab svg").getAttribute("aria-label");
      check(`28편 검증값 B ${hm(e)} → 겹침 ${ov}개, 예약 ${ov ? 160 : 80}만원`, l.includes(`겹친 봉 ${ov}개 A 10:00~10:10, B ${hm(e)}~${hm(e + 5)}`) && l.includes(ov ? "최대 예약액 1,600,000원 초기 예산보다 600,000원 많음" : "최대 예약액 800,000원 초기 예산 안") && l.includes("독립 손익 합 +20,000원 A +30,000원, B -10,000원 · 계좌 성과 아님") && l.includes("계좌 수익률 미계산 미계산") && svg.includes(`겹친 봉 ${ov}개`) && (await p.locator(".lab svg rect").count()) === (ov ? 3 : 2) && l.includes(ov ? "초기 예산을 초과합니다" : "원금 예약이 겹치지 않습니다"), `${l} ${svg}`);
    }
    check("28편: 처음 값으로", await lab0("5"));
    p.reqs = []; await press("일괄 검증 자금 배분 한계 보기");
    check("28편 → 일괄 검증: 실행하지 않음", p.u().pathname === "/batch" && sid() === "builtin:orb5" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/capital-allocation-overlap?${S0}&sid=builtin:orb5`); p.reqs = []; await press("단일 종목 가상 실험 자산 곡선 보기");
    check("28편 → 가상 실험: 실행하지 않음", p.u().pathname === "/experiment" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await start("duplicate-signal-position", 29, "3");
    for (const [h, acc, skip, iv] of [[1, "0, 2, 4, 6, 8", "1, 3, 5, 7, 9", ["1~1", "3~3", "5~5", "7~7", "9~9"]], [2, "0, 3, 6, 9", "1, 2, 4, 5, 7, 8", ["1~2", "4~5", "7~8", "10~11"]], [3, "0, 4, 8", "1, 2, 3, 5, 6, 7, 9", ["1~3", "5~7", "9~11"]], [4, "0, 5", "1, 2, 3, 4, 6, 7, 8, 9", ["1~4", "6~9"]], [5, "0, 6", "1, 2, 3, 4, 5, 7, 8, 9", ["1~5", "7~11"]], [6, "0, 7", "1, 2, 3, 4, 5, 6, 8, 9", ["1~6", "8~13"]]]) {
      l = await slide(h); const svg = await p.locator(".lab svg").getAttribute("aria-label"), a = acc.split(", ").length;
      check(`29편 검증값 ${h}봉 → 거래 ${iv.length}건, 제외 ${10 - a}개`, svg === `허용된 신호 ${acc}번 봉, 제외된 신호 ${skip}번 봉. ${iv.map((x, i) => `거래 ${i + 1} 보유 ${x}번 봉`).join(", ")}` && l.includes(`처음 찾은 신호 10개 허용 ${a}개 + 제외 ${10 - a}개`) && l.includes(`완료 거래 ${a}건 진입 시도 ${a}건, 미체결 0건`) && l.includes(`보유 중 제외 ${10 - a}개 진입을 시도하지 않아 미체결이 아님`) && l.includes(h === 1 ? "하나의 봉만 보유해도" : "모형의 보유 상태에 의해"), `${l} ${svg}`);
    }
    await slide(1); check("29편: 처음 값으로", await lab0("3"));
    const real2 = await view(); p.reqs = []; await press("시장 다시보기 신호 상태 보기");
    check("29편 → 다시보기: 날짜·기법·재생 방식 유지", p.u().pathname === "/replay" && p.u().searchParams.get("date") === D && sid() === "builtin:orb5" && kept() && readOnly() && (await view()) === real2, `${p.url()} ${p.reqs}`);
    await p.at(`/learn/duplicate-signal-position?${S0}&sid=builtin:orb5`); p.reqs = []; await press("가상 실험 표본과 거래 목록 보기");
    check("29편 → 가상 실험: 실행하지 않음", p.u().pathname === "/experiment" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await start("comparable-backtest-basis", 30, "5000");
    for (const [f, net, pct, diff] of [[1000, "+90,000", "0.900", "+30,000"], [2000, "+80,000", "0.800", "+20,000"], [3000, "+70,000", "0.700", "+10,000"], [4000, "+60,000", "0.600", "0"], [5000, "+50,000", "0.500", "-10,000"], [6000, "+40,000", "0.400", "-20,000"]]) {
      l = await slide(f); const same = f === 2000;
      check(`30편 검증값 B ${f}원 → ${net}원, ${pct}%, 차이 ${diff}원`, l.includes(`두 실험의 비용 기준 ${same ? "같음" : "다름"}`) && l.includes("A 비용 후 순손익 +60,000원 평균 거래 수익률 0.600%") && l.includes(`B 비용 후 순손익 ${net}원 평균 거래 수익률 ${pct}%`) && l.includes(`순손익 차이(B-A) -10,000원 ${diff}원`) && l.includes("계좌 수익률이 아닙니다") && l.includes(same ? "비용 가정이 일치합니다" : "가상 비용 기준이 다릅니다"), l);
    }
    await slide(1000); check("30편: 처음 값으로", await lab0("5000"));
    p.reqs = []; await press("기법 연구소의 버전·조건 확인");
    check("30편 → 연구소의 버전 목록: 저장·실행 없음", p.u().pathname === "/lab" && sid() === "builtin:orb5" && kept() && p.reqs.every((x) => /^GET |^POST \/api\/(lab\/(check|diff)|story\/)/.test(x)), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/comparable-backtest-basis?${S0}&sid=builtin:orb5`); p.reqs = []; await press("일괄 검증 전략 비교 보기");
    check("30편 → 일괄 검증: 실행하지 않음", p.u().pathname === "/batch" && kept() && readOnly() && (await runs()) === runs5, `${p.url()} ${p.reqs}`);
    // 같은 조건을 두 번 돌려 비교: 기준이 같다는 안내, 기록에 없는 항목이 있으면 같다고 하지 않음
    const again = async () => { await p.getByRole("button", { name: /검증 실행/ }).first().click(); await p.waitForTimeout(500); await p.getByRole("button", { name: "일괄 검증 실행" }).waitFor({ timeout: 90000 }); await p.getByRole("tab", { name: "전략 비교" }).click(); const box = p.getByLabel("비교할 지난 실행"); await box.selectOption({ index: 1 }); await p.locator(".compare .notice").waitFor(); return text(".compare .notice"); };
    const same1 = await again(); check("전략 비교: 기준이 같으면 그대로 안내", same1.includes("같은 기준(기간"), same1);
    await p.route("**/api/batch", async (rt) => { if (rt.request().method() !== "POST") return rt.continue(); const rs = await rt.fetch(), j = await rs.json(); delete j.data.params.calc_version; await rt.fulfill({ response: rs, json: j }); });
    const same2 = await again(); check("전략 비교: 기록에 없는 기준은 같다고 하지 않음", same2.includes("계산 규칙 항목이 없어 같은 기준인지 확인할 수 없습니다"), same2); await p.unroute("**/api/batch");
    check("전략 비교의 설명 → 30편", await help("같은 비교 기준", "comparable-backtest-basis"));
    await p.goBack(); await p.getByRole("tab", { name: "요약" }).click();
    check("일괄 검증의 자산 곡선 생략 안내 옆 설명 → 28편", (await text()).includes("자산 곡선·낙폭 생략: 여러 종목을") && await help("자금 배분과 계좌 성과", "capital-allocation-overlap"));
    await p.goBack(); check("보고서의 신호 설명 → 29편", await help("신호와 거래 건수", "duplicate-signal-position"));
    // ---- 31~33편: 원고(STOCK-EDU-31-33)의 검증값 26개와 화면 연결
    const runs6 = await runs();
    await start("market-share-vs-amount", 31, "1500");
    for (const [m, g, sh, pp, o] of [[1100, 10, "10.91", "+0.91", "980"], [1200, 20, "10.00", "0.00", "1,080"], [1300, 30, "9.23", "-0.77", "1,180"], [1400, 40, "8.57", "-1.43", "1,280"], [1500, 50, "8.00", "-2.00", "1,380"], [1600, 60, "7.50", "-2.50", "1,480"], [1700, 70, "7.06", "-2.94", "1,580"], [1800, 80, "6.67", "-3.33", "1,680"], [1900, 90, "6.32", "-3.68", "1,780"], [2000, 100, "6.00", "-4.00", "1,880"], [2100, 110, "5.71", "-4.29", "1,980"]]) {
      l = await slide(m);
      check(`31편 검증값 시장 ${m}억 → ${sh}%, ${pp}%p`, l.includes(`10:30 테마 점유율 ${sh}% 10:20의 10.00%에서 ${pp}%p`) && l.includes("테마 거래대금 증가 +20%") && l.includes(`시장 전체 증가 +${g}%`) && l.includes(`나머지 시장 누적 1,380억 원 ${o}억 원`) && l.includes(m < 1200 ? "점유율이 늘었습니다" : m === 1200 ? "그대로 10%입니다" : "점유율은 감소합니다"), l);
    }
    check("31편: 처음 값으로", await lab0("1500"));
    p.reqs = []; await press("시장 화면의 테마 순위와 점유율 확인");
    check("31편 → 시장 테마 순위", p.u().pathname === "/market" && sid() === "builtin:orb5" && kept() && readOnly() && (await top("market-themes")) < 500, `${p.url()} ${p.reqs}`);
    check("테마 순위의 점유 변화 설명 → 31편", await help("거래대금과 점유율 변화", "market-share-vs-amount"));
    await p.at(`/learn/market-share-vs-amount?${S0}&sid=builtin:orb5`); p.reqs = []; await press("테마 상세에서 거래대금 확인");
    check("31편 → 테마 상세: 테마·시각 유지", p.u().pathname === "/theme" && kept() && readOnly() && (await top("theme-numbers")) < 500, `${p.url()} ${p.reqs}`);
    await start("recent-vs-cumulative-leader", 32, "30");
    for (const [x, rec, cum, tot, conc, say] of [[0, "A", "A", 10, "100.00", "A가 최근 기준 1위이며"], [10, "공동 1위", "A", 20, "50.00", "동률이며"], [20, "B", "A", 30, "66.67", "누적 1위는 A"], [30, "B", "A", 40, "75.00", "누적 1위는 A"], [40, "B", "A", 50, "80.00", "누적 1위는 A"], [50, "B", "공동 1위", 60, "83.33", "누적은 동률"], [60, "B", "B", 70, "85.71", "최근 및 누적"], [70, "B", "B", 80, "87.50", "최근 및 누적"]]) {
      l = await slide(x);
      check(`32편 검증값 B ${x}억 → 최근 ${rec}, 누적 ${cum}, ${conc}%`, l.includes(`최근 10분 1위(대장주 기준) ${rec} 10:20에는 A`) && l.includes(`누적 1위 ${cum} 장 시작부터`) && l.includes(`최근 집중도 ${conc}%`) && l.includes(`÷ ${tot}억 원`) && l.includes(`B 누적 거래대금 90억 원 ${60 + x}억 원`) && l.includes(say), l);
    }
    check("32편: 처음 값으로", await lab0("30"));
    p.reqs = []; await press("테마 상세의 대장주 교체 이력 보기");
    const lt = (await text()).replace(/\s+/g, " "), td = (await get(`/api/themes/T04?mode=fixed&date=${D}&t=10:30`)).data;
    check("32편 → 테마 상세: 최근 10분 기준과 누적 1위를 따로 표시", p.u().pathname === "/theme" && kept() && readOnly() && lt.includes("번 바뀌었습니다") === td.leader_changes.length > 1 && lt.includes("거래대금 1위") && lt.includes(td.theme.leader_name) && lt.includes(td.roles.top_value.name), `${p.url()} ${p.reqs} ${lt.slice(0, 300)}`);
    check("테마 상세의 대장주 설명 → 32편", await help("대장주와 누적 1위", "recent-vs-cumulative-leader"));
    await p.at(`/learn/recent-vs-cumulative-leader?${S0}&sid=builtin:orb5`); p.reqs = []; await press("시장 테마 순위 보기");
    check("32편 → 시장 테마 순위", p.u().pathname === "/market" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await p.at(`/theme?mode=fixed&date=${D}&t=09:06&theme=T04&symbol=900402`); const early = (await text("#theme-numbers")).replace(/\s+/g, " ");
    check("비교할 10분 전 자료가 없으면 '—'", early.includes("(10분 —)") && !early.includes("null"), early);
    await p.route("**/api/themes/T04?**", async (rt) => { const rs = await rt.fetch(), j = await rs.json(); if (j.data?.theme) { j.data.theme.concentration_10m = null; } await rt.fulfill({ response: rs, json: j }); });
    await p.at(`/theme?${S0}`); check("최근 10분 거래가 없으면 대장주를 정하지 않음", (await text("#theme-numbers")).includes("최근 10분 거래 없음")); await p.unroute("**/api/themes/T04?**");
    await start("candidate-entry-exit", 33, "2");
    const H33 = [["10:04", "후보", "편입", "세 조건 충족"], ["10:09", "후보", "", "세 조건 충족"], ["10:14", "미선정", "탈락", "거래대금 순위 기준 밖"], ["10:19", "판단 보류", "", "상대 거래량 자료 없음(판단 보류)"], ["10:24", "후보", "재진입", "세 조건 충족"], ["10:29", "판단 보류", "탈락", "상대 거래량 자료 없음(판단 보류)"], ["10:34", "후보", "재진입", "세 조건 충족"]];
    for (let i = 0; i < 7; i++) {
      l = await slide(i); const [tm, st, ev, why] = H33[i], hid = H33.slice(i + 1).every(([x]) => !l.includes(x)), rows = await p.locator('.lab table:has(caption:has-text("까지의 판정 이력")) tbody tr').allInnerTexts();
      check(`33편 검증값 ${tm} → ${st}, ${ev || "변화 없음"}, 이후 봉 숨김`, l.includes(`${tm} 봉의 상태 ${st} ${why}`) && l.includes(`이력 변화 ${ev || "변화 없음"}`) && rows.length === i + 1 && rows.every((x, q) => x.replace(/\s+/g, " ").trim() === `${H33[q][0]} ${H33[q][1]} ${H33[q][2] || "—"} ${H33[q][3]}`) && hid && l.includes(st === "판단 보류" ? "— 자료 없음" : "✓ 충족") && (i !== 5 || l.includes("조건 미달이 아니라 자료를 확인하지 못함")), `${hid} ${rows} ${l}`);
    }
    check("33편: 처음 값으로", await lab0("2"));
    p.reqs = []; await press("종목 찾기의 후보·미선정·제외·이력 보기");
    check("33편 → 종목 찾기: 종목·필터 유지, 저장 없음", p.u().pathname === "/symbol" && sid() === "builtin:orb5" && kept() && readOnly() && (await text()).includes("적용 조건: 거래대금 15위 이내"), `${p.url()} ${p.reqs}`);
    check("종목 찾기의 설명 → 33편", await help("후보 편입·탈락·재진입", "candidate-entry-exit"));
    const real3 = await view(); await p.at(`/learn/candidate-entry-exit?${S0}&sid=builtin:orb5`); p.reqs = []; await press("시장 다시보기의 당시 후보 이력 보기");
    check("33편 → 다시보기: 날짜·재생 방식 유지", p.u().pathname === "/replay" && p.u().searchParams.get("date") === D && kept() && readOnly() && (await view()) === real3, `${p.url()} ${p.reqs}`);
    await p.evaluate(() => sessionStorage.setItem("stockapp.view.replay", JSON.stringify({ reveal: "training" }))); await p.reload(); await p.locator(".eventstrip").waitFor(); await p.waitForTimeout(1200);
    check("모의훈련: 이후 후보 사건 숨김", (await p.locator(".eventstrip .ev.future").count()) === 0 && (await p.locator(".eventstrip .ev").allInnerTexts()).every((x) => x.slice(0, 5) <= "10:30") && (await text(".eventstrip")).includes("미리 보여주지 않습니다"));
    check("다시보기의 후보 설명 → 33편", await help("후보 편입·탈락·재진입", "candidate-entry-exit"));
    check("31~33편: 실행·저장 없음", (await runs()) === runs6);
    // ---- 34~36편: 원고(STOCK-EDU-34-36)의 검증값 26개와 화면 연결
    const runs7 = await runs(), alerts = async () => (await get(`/api/monitor?mode=fixed&date=${D}&t=15:30`)).data.alerts.length, watches = async () => (await get(`/api/monitor?mode=fixed&date=${D}&t=10:30`)).data.items.length, al0 = await alerts(), wt0 = await watches();
    await start("near-is-not-probability", 34, "1");
    for (const [i, st, near, left] of [[0, "미충족", "아니오", "2개"], [1, "미충족", "예", "1개"], [2, "충족", "아니오", "0개"], [3, "알 수 없음", "판정 안 함", "—"], [4, "형성 중", "아니오", "2단계"], [5, "형성 중", "예", "1단계"], [6, "무효", "아니오", "1단계"], [7, "충족", "판정 안 함", "—"], [8, "미충족", "판정 안 함", "—"], [9, "평가 불가", "판정 안 함", "—"]]) {
      l = await slide(i);
      check(`34편 검증값 ${i} → ${st}, 근접 ${near}, 남은 ${left}`, l.includes(`평가 상태 ${st} `) && l.includes(`근접 예 ${near}`) && l.includes(`남은 조건·단계 1개 ${left}`) && l.includes("수익 확률 미계산 미계산") && !/\d%/.test(await text(".lab-g")) && l.includes(near === "예" ? "남은 조건이 하나인 구조입니다" : near === "아니오" ? "근접 조건에 해당하지 않습니다" : "근접을 판정하지 않습니다"), l);
    }
    check("34편: 처음 값으로", await lab0("1"));
    p.reqs = []; await press("관찰 화면의 진행 상태와 남은 조건 보기");
    check("34편 → 관찰: 새 관찰·알림 없음", p.u().pathname === "/watch" && sid() === "builtin:orb5" && kept() && readOnly() && (await watches()) === wt0 && (await alerts()) === al0, `${p.url()} ${p.reqs}`);
    let nearOk = false; const wrows = p.locator('table:has(caption:text-is("관찰 목록")) tbody tr');
    for (let i = 0; i < (await wrows.count()) && !nearOk; i++) { await wrows.nth(i).click(); await p.waitForTimeout(400); nearOk = (await p.locator('.side button.cb[aria-label^="근접"]').count()) === 1; }
    check("관찰 상세의 근접 설명 → 34편", nearOk && await help("근접", "near-is-not-probability"));
    await p.at(`/learn/near-is-not-probability?${S0}&sid=builtin:orb5`); p.reqs = []; await press("기법 연구소에서 조건 구조 보기");
    check("34편 → 기법 연구소: 저장·실행 없음", p.u().pathname === "/lab" && sid() === "builtin:orb5" && kept() && (await text()).includes("조건 편집") && p.reqs.every((x) => /^GET |^POST \/api\/(lab\/(check|diff)|story\/)/.test(x)), `${p.url()} ${p.reqs}`);
    await start("alert-cooldown-history", 35, "30");
    const T35 = ["10:00", "10:04", "10:12", "10:19", "10:30", "10:34", "10:42"];
    for (const [c, held] of [[0, []], [5, []], [10, []], [15, ["10:12", "10:42"]], [20, ["10:12", "10:19", "10:42"]], [25, ["10:12", "10:19", "10:42"]], [30, ["10:12", "10:19", "10:42"]], [35, ["10:12", "10:19", "10:30", "10:34"]], [40, ["10:12", "10:19", "10:30", "10:34"]]]) {
      l = await slide(c); const svg = await p.locator(".lab svg").getAttribute("aria-label"), made = T35.filter((x) => !held.includes(x));
      check(`35편 검증값 ${c}분 → 신규 ${made.length}, 억제 ${held.length}`, l.includes("상태 전환 7번") && l.includes(`신규 기록 ${made.length}건 외부 발송 0건`) && l.includes(`반복 억제 ${held.length}건`) && svg === T35.map((x, i) => `${x} ${i % 2 ? "무효" : "충족"} ${held.includes(x) ? "반복 억제" : "신규 기록"}`).join(", ") && l.includes(c ? "일부 반복이 억제될 수" : "모두 신규 기록입니다"), `${svg} ${l}`);
    }
    await slide(30); check("35편: 정확히 30분이면 신규", (await text(".lab")).replace(/\s+/g, " ").includes("10:30 충족 신규 기록 10:00 기록에서 30분 뒤"));
    await slide(0); check("35편: 처음 값으로", await lab0("30"));
    p.reqs = []; await press("관찰 목록의 전환 및 알림 이력 보기");
    check("35편 → 관찰: 읽기만, 알림 늘지 않음", p.u().pathname === "/watch" && kept() && readOnly() && (await text()).includes("실제 발송 없음") && (await alerts()) === al0, `${p.url()} ${p.reqs}`);
    check("알림 이력의 설명 → 35편", await help("알림 기록과 반복 억제", "alert-cooldown-history"));
    const real4 = await view(); await p.at(`/learn/alert-cooldown-history?${S0}&sid=builtin:orb5`); p.reqs = []; await press("시장 다시보기에서 해당 시각 상태 보기");
    check("35편 → 다시보기: 날짜·재생 방식 유지, 새 알림 없음", p.u().pathname === "/replay" && p.u().searchParams.get("date") === D && kept() && readOnly() && (await view()) === real4 && (await alerts()) === al0, `${p.url()} ${p.reqs}`);
    await start("quote-bar-data-lag", 36, "3");
    for (const [i, sb, mb, st, hold, say] of [[0, "10:09", "10:09", "정상", "보류 사유 없음", "시장 전체 수신이 정상입니다"], [1, "10:06", "10:09", "무체결", "무체결 안내", "개별 무체결 분류"], [2, "10:06", "10:09", "수신 공백", "판단 보류: 자료 수신 공백", "늦거나 비어"], [3, "10:06", "10:09", "분봉 늦음", "판단 보류: 자료 분봉 늦음", "늦거나 비어"], [4, "10:06", "10:06", "지연", "판단 보류: 자료 지연", "늦거나 비어"], [5, "10:06", "10:06", "끊김", "판단 보류: 자료 끊김", "늦거나 비어"], [6, "10:06", "10:09", "무체결", "무체결 안내", "개별 무체결 분류"]]) {
      l = await slide(i); const svg = await p.locator(".lab svg").getAttribute("aria-label");
      check(`36편 검증값 ${i} → ${st}, ${hold}`, l.includes(`자료 상태 ${st}${i === 6 ? "(추정)" : " "}`) && l.includes(`종목의 마지막 봉 ${sb} 시장 전체는 ${mb}`) && l.includes(hold) && svg.includes(`더 최근 현재가 ${i === 3 ? "있음" : "없음"}`) && l.includes(`새 충족 기록 만들지 않음 ${i ? "만들지 않음" : "자료 제한 없음"}`) && l.includes(say) && (i !== 6 || l.includes("거래정지 확정 아님")), l);
    }
    check("36편: 처음 값으로", await lab0("3"));
    p.reqs = []; await press("관찰 상세의 자료 상태와 판단 보류 보기"); check("36편 → 관찰", p.u().pathname === "/watch" && kept() && readOnly(), `${p.url()} ${p.reqs}`);
    await p.route("**/api/monitor?**", async (rt) => { const rs = await rt.fetch(), j = await rs.json(); for (const w of j.data.items) { w.data_state = { state: "분봉 늦음", cutoff: 67, reason: "시험" }; w.hold_reason = "판단 보류: 자료 분봉 늦음(시험)"; } await rt.fulfill({ response: rs, json: j }); });
    await p.at(`/watch?${S0}`); check("관찰 상세의 자료 상태 설명 → 36편", (await text(".side")).includes("10:06 마지막 분봉") && await help("현재가와 분봉의 시각", "quote-bar-data-lag")); await p.unroute("**/api/monitor?**");
    await p.at(`/learn/quote-bar-data-lag?${S0}&sid=builtin:orb5`); p.reqs = []; await press("종목과 시장의 분봉·시각 비교");
    check("36편 → 종목: 고른 종목 유지", p.u().pathname === "/symbol" && kept() && readOnly() && (await text()).includes("자료 상태"), `${p.url()} ${p.reqs}`);
    check("종목의 자료 상태 설명 → 36편", await help("현재가와 분봉의 시각", "quote-bar-data-lag"));
    await p.at(`/learn/quote-bar-data-lag?${S0}&sid=builtin:orb5`); p.reqs = []; await press("시장 다시보기에서 당시 자료 확인");
    check("36편 → 다시보기", p.u().pathname === "/replay" && p.u().searchParams.get("date") === D && kept() && readOnly() && (await view()) === real4, `${p.url()} ${p.reqs}`);
    check("34~36편: 실행·저장·알림 없음", (await runs()) === runs7 && (await alerts()) === al0 && (await watches()) === wt0);
    // ---- 37~39편: 원고(STOCK-EDU-37-39)의 검증값 28개와 화면 연결
    const runs8 = await runs();
    await start("similarity-score-percentile", 37, "0");
    for (const [i, n, parts, pct, top3] of [[0, 300, "260 · 2 · 38", "87.00", "13.00"], [1, 500, "270 · 2 · 228", "54.20", "45.80"], [2, 300, "250 · 22 · 28", "87.00", "13.00"], [3, 100, "80 · 1 · 19", "80.50", "19.50"], [4, 249, "200 · 1 · 48", "80.52", "19.48"], [5, 250, "200 · 1 · 49", "80.20", "19.80"], [6, 300, "0 · 300 · 0", "50.00", "50.00"], [7, 300, "299 · 1 · 0", "99.83", "0.17"], [8, 300, "0 · 1 · 299", "0.17", "99.83"]]) {
      l = await slide(i); const ok = n >= 250;
      check(`37편 검증값 ${i} → ${n}일, 백분위 ${pct}, ${ok ? "표시" : "보류"}`, l.includes("유사도 72점 모집단이") && l.includes(`상대 순위 ${ok ? `상위 ${top3}% 백분위 ${pct}` : "순위 판단 어려움 비교일이 250일보다 적음"}`) && l.includes(`적격 비교일 ${n}일 상대`) && l.includes(parts) && l.includes(pct) && l.includes(`${top3}%`), l);
    }
    check("37편: 처음 값으로", await lab0("0"));
    await p.evaluate(() => sessionStorage.setItem("stockapp.view.similar", JSON.stringify({ ...JSON.parse(sessionStorage.getItem("stockapp.view.similar") || "{}"), type: "us", count: 10 })));
    const simOpen = async (name) => { p.reqs = []; await press(name); await p.waitForTimeout(500); return p.u().pathname === "/stories/similar" && kept() && readOnly() && (await p.locator(".filters select").first().inputValue()) === "us"; };
    check("37편 → 과거 유사 시장: 저장된 결과·조건 유지, 분석 실행 없음", await simOpen("과거 유사 시장의 유사도와 상대 순위 보기") && /상위 \d|순위 판단 어려움/.test(await text(".sim-cases")), `${p.url()} ${p.reqs}`);
    check("유사 시장의 상대 순위 설명 → 37편", await help("유사도와 상대 순위", "similarity-score-percentile"));
    await start("similarity-data-coverage", 38, "2");
    for (const [i, have, got, comp, raw, adj, kind, why] of [[0, 100, 100, "100.00%", "80점", "80점", "적격 비교일", "없음"], [1, 80, 80, "100.00%", "80점", "80점", "적격 비교일", "없음"], [2, 80, 70, "87.50%", "80점", "76.25점", "적격 비교일", "없음"], [3, 100, 70, "70.00%", "80점", "71점", "비교 제한", "현재 지표 대비 비교 가능 비중 부족"], [4, 70, 60, "85.71%", "80점", "75.71점", "비교 제한", "최소 충족률 미달"], [5, 80, 70, "87.50%", "80점", "76.25점", "비교 제한", "핵심 지표 누락"], [6, 80, 20, "—", "—", "—", "자료 부족·점수 없음", "없음"], [7, 100, 80, "80.00%", "40점", "42점", "비교 제한", "현재 지표 대비 비교 가능 비중 부족"], [8, 80, 70, "87.50%", "50점", "50점", "적격 비교일", "없음"], [9, 0, 0, "—", "—", "—", "자료 부족·점수 없음", "없음"]]) {
      l = await slide(i); const cell = async (h) => (await p.locator(`.lab-cmp:not(:has(caption)) tr:has(th:text-is("${h}")) td, .lab tr:has(th:text-is("${h}")) td`).last().innerText()).trim();
      const got9 = [await cell("현재 자료 충족률"), await cell("사례 자료 충족률"), await cell("비교 가능 비중"), await cell("원점수"), await cell("조정 점수"), await cell("분류"), await cell("제한 이유")].join("|");
      check(`38편 검증값 ${i} → ${adj}, ${kind}`, got9 === [`${have}%`, `${got}%`, comp, raw, adj, kind, why].join("|") && l.includes("점수 없음") === (raw === "—") && l.includes("원점수와 조정 점수를 계산하지 않습니다") === (raw === "—"), `${got9} ${l}`);
    }
    check("38편: 처음 값으로", await lab0("2"));
    check("38편 → 과거 유사 시장: 충족률", await simOpen("과거 유사 시장 비교 지표·자료 충족률 보기") && /충족률 \d+%/.test(await text(".sim-cases")), `${p.url()} ${p.reqs}`);
    check("유사 시장의 충족률 설명 → 38편", await help("자료 충족률", "similarity-data-coverage"));
    await p.at(`/learn/similarity-outcome-horizon?${S0}&sid=builtin:orb5`);
    const radios = async () => (await p.locator('.lab [role=radio][aria-checked="true"]').allInnerTexts()).join();
    check("39편: 처음 값 장후·3거래일, 가상 표시", (await radios()) === "장후,3거래일" && (await text(".lab")).includes("교육용 가상 사례"), await radios());
    for (const [ph, h, a, b, c, valid, up, down, flat, ratio, mean, med] of [["장전", 1, 2.0, -1.0, 0, 3, 1, 1, 1, 33.33, 0.33, 0], ["장전", 3, 4.0, 1.0, 1.0, 3, 3, 0, 0, 100, 2.0, 1.0], ["장전", 5, 0, 5.0, null, 2, 1, 0, 1, 50, 2.5, 2.5], ["장중", 1, 2.0, -1.0, 0, 3, 1, 1, 1, 33.33, 0.33, 0], ["장중", 3, 4.0, 1.0, 1.0, 3, 3, 0, 0, 100, 2.0, 1.0], ["장중", 5, 0, 5.0, null, 2, 1, 0, 1, 50, 2.5, 2.5], ["장후", 1, 0.98, 1.01, 2.0, 3, 3, 0, 0, 100, 1.33, 1.01], ["장후", 3, -0.98, 5.05, null, 2, 1, 1, 0, 50, 2.04, 2.04], ["장후", 5, -3.92, 7.07, null, 2, 1, 1, 0, 50, 1.57, 1.57]]) {
      await p.getByRole("radio", { name: ph, exact: true }).click(); await p.getByRole("radio", { name: `${h}거래일`, exact: true }).click(); l = (await text(".lab")).replace(/\s+/g, " ");
      const sg = (x) => x === null ? "계산하지 않음" : `${x > 0 ? "+" : ""}${x.toFixed(2)}%`, f0 = ph === "장후" ? 1 : 0, dn = (k) => k ? `D+${k}` : "D", cells = await p.locator('.lab table:has(caption:text-is("사례별 이후 결과")) tbody tr td:last-child').allInnerTexts();
      check(`39편 검증값 ${ph} ${h}거래일 → 유효 ${valid}/3, ${ratio}%`, cells.join() === [a, b, c].map(sg).join() && l.includes(`유효 사례 ${valid}/3 10개 미만이라 표본이 작음`) && l.includes(`상승 비율 ${ratio.toFixed(2)}% 상승 ${up}, 하락 ${down}, 보합 ${flat}`) && l.includes(`중앙값 ${sg(med)} 평균 ${sg(mean)}`) && l.includes(`${f0 ? "D" : "D-1"} 종가에서 ${dn(h + f0 - 1)} 종가`) && l.includes("아직 없음") === (valid < 3), `${cells} ${l}`);
    }
    await p.getByRole("button", { name: "처음 값으로" }).click(); check("39편: 처음 값으로", (await radios()) === "장후,3거래일");
    check("39편 → 과거 유사 시장의 이후 움직임", await simOpen("과거 유사 시장 이후 움직임 확인") && (await top("sim-after")) < 500 && /\d+\/\d+/.test(await text("#sim-after")), `${p.url()} ${p.reqs}`);
    check("유사 시장의 이후 수익률 설명 → 39편", await help("이후 수익률의 시작점", "similarity-outcome-horizon"));
    const real5 = await view(); await p.at(`/learn/similarity-outcome-horizon?${S0}&sid=builtin:orb5`); p.reqs = []; await press("시장 다시보기의 기준 시각 확인");
    check("39편 → 다시보기: 날짜·시각·재생 방식 유지, 이후 숨김", p.u().pathname === "/replay" && p.u().searchParams.get("date") === D && kept() && readOnly() && (await view()) === real5 && (await p.locator(".eventstrip .ev.future").count()) === 0, `${p.url()} ${p.reqs}`);
    check("37~39편: 실행·저장 없음", (await runs()) === runs8);
    // ---- 40~42편: 원고(STOCK-EDU-40-42)의 검증값 31개와 화면 연결
    const runs9 = await runs(), simSet = { type: "us", count: 10, gw: { us: "55", rate: "0" }, min_gap: "7" }, simKept = async () => p.evaluate((w) => { const v = JSON.parse(sessionStorage.getItem("stockapp.view.similar") || "{}"); return Object.entries(w).every(([k, x]) => JSON.stringify(v[k]) === JSON.stringify(x)); }, simSet);
    await start("similarity-weight-ranking", 40, "70");
    for (const [us, a, b] of [[0, 40, 80], [10, 45, 77], [20, 50, 74], [30, 55, 71], [40, 60, 68], [50, 65, 65], [60, 70, 62], [70, 75, 59], [80, 80, 56], [90, 85, 53], [100, 90, 50]]) {
      l = await slide(us); const hi = a === b ? "공동(동점)" : a > b ? "A" : "B";
      check(`40편 검증값 미국 ${us}% → A ${a}, B ${b}, ${hi}`, l.includes(`과거 A ${a}점 `) && l.includes(`과거 B ${b}점 `) && l.includes(`더 높은 점수 ${hi} 비교`) && l.includes(`금리 ${100 - us}%`) && l.includes("비교에서 제외") === (us === 0 || us === 100) && l.includes(a === b ? "65점으로 같습니다" : `기준에서는 ${hi}의 종합 유사도가`), l);
    }
    check("40편: 처음 값으로", await lab0("70"));
    await p.evaluate((w) => sessionStorage.setItem("stockapp.view.similar", JSON.stringify({ ...JSON.parse(sessionStorage.getItem("stockapp.view.similar") || "{}"), ...w })), simSet);
    check("40편 → 현재와 과거 비교: 고른 비중 유지, 분석 실행 없음", await simOpen("과거 유사 시장의 지표 중요도와 비교 근거 보기") && await simKept() && (await top("sim-compare")) < 500 && /비중 \d+%/.test(await text(".sim-groups")), `${p.url()} ${p.reqs}`);
    check("유사 시장의 중요도 설명 → 40편", await help("지표 중요도와 유사 순위", "similarity-weight-ranking"));
    await start("similar-market-date-deduplication", 41, "4");
    for (const [gap, reps] of [[0, [["T00", 92, "T00", "T00", 1], ["T04", 92, "T04", "T04", 1], ["T02", 88, "T02", "T02", 1], ["T10", 85, "T10", "T10", 1], ["T08", 80, "T08", "T08", 1], ["T15", 78, "T15", "T15", 1], ["T14", 75, "T14", "T14", 1], ["T20", 70, "T20", "T20", 1], ["T22", 68, "T22", "T22", 1]]], [1, [["T00", 92, "T00", "T00", 1], ["T04", 92, "T04", "T04", 1], ["T02", 88, "T02", "T02", 1], ["T10", 85, "T10", "T10", 1], ["T08", 80, "T08", "T08", 1], ["T15", 78, "T14", "T15", 2], ["T20", 70, "T20", "T20", 1], ["T22", 68, "T22", "T22", 1]]], [2, [["T00", 92, "T00", "T02", 2], ["T04", 92, "T04", "T04", 1], ["T10", 85, "T08", "T10", 2], ["T15", 78, "T14", "T15", 2], ["T20", 70, "T20", "T22", 2]]], [3, [["T00", 92, "T00", "T02", 2], ["T04", 92, "T04", "T04", 1], ["T10", 85, "T08", "T10", 2], ["T15", 78, "T14", "T15", 2], ["T20", 70, "T20", "T22", 2]]], [4, [["T00", 92, "T00", "T04", 3], ["T10", 85, "T08", "T10", 2], ["T15", 78, "T14", "T15", 2], ["T20", 70, "T20", "T22", 2]]], [5, [["T00", 92, "T00", "T04", 3], ["T10", 85, "T08", "T15", 4], ["T20", 70, "T20", "T22", 2]]], [6, [["T00", 92, "T00", "T04", 3], ["T10", 85, "T08", "T15", 4], ["T20", 70, "T20", "T22", 2]]], [7, [["T00", 92, "T00", "T04", 3], ["T10", 85, "T08", "T15", 4], ["T20", 70, "T20", "T22", 2]]], [8, [["T00", 92, "T00", "T04", 3], ["T10", 85, "T08", "T15", 4], ["T20", 70, "T20", "T22", 2]]]]) {
      l = await slide(gap); const rows = (await p.locator('.lab table:has(caption:text-is("대표 사례와 비슷한 시기")) tbody tr').allInnerTexts()).map((x) => x.replace(/\s+/g, " ").trim());
      check(`41편 검증값 간격 ${gap} → 대표 ${reps.length}개, 적격 9일`, rows.join("|") === reps.map(([d, sc, a, b, n], i) => `${i + 1}. ${d} ${sc}점 ${n > 1 ? `${a} ~ ${b}` : d} ${n}일`).join("|") && l.includes("묶기 전 적격 비교일 9일 간격을") && l.includes(`대표 사례 ${reps.length}개 점수가`) && (await p.locator(".lab svg").getAttribute("aria-label")).split("점 대표,").length + (await p.locator(".lab svg").getAttribute("aria-label")).endsWith("점 대표") - 1 === reps.length && l.includes(gap ? "동일성을 확정하지 않습니다" : "9개 모두 대표로"), `${rows.join("|")} ${l}`);
    }
    check("41편: 처음 값으로", await lab0("4"));
    check("41편 → 과거 유사 시장: 사례 간격 유지, 분석 실행 없음", await simOpen("과거 유사 시장의 사례 간격·유사 시기 확인") && await simKept() && (await p.locator(".sim-cases li").count()) > 0 && /비교한 [\d,]+일 중/.test(await text()), `${p.url()} ${p.reqs}`);
    check("유사 시장의 날짜 묶기 설명 → 41편", await help("대표 사례와 날짜 묶기", "similar-market-date-deduplication"));
    await start("similar-outcome-mean-median", 42, "12");
    for (const [g, mean] of [[2, "-0.71"], [3, "-0.57"], [4, "-0.43"], [5, "-0.29"], [6, "-0.14"], [7, "0.00"], [8, "+0.14"], [9, "+0.29"], [10, "+0.43"], [11, "+0.57"], [12, "+0.71"]]) {
      l = await slide(g);
      check(`42편 검증값 G ${g}% → 평균 ${mean}%, 중앙값 -1%`, l.includes(`평균 ${mean}% 모두`) && l.includes("중앙값 -1.00% 크기순") && l.includes("상승 비율 42.86% 상승 3, 하락 4, 보합 0") && l.includes(`-4% ~ +${g}%`) && l.includes("7/7") && l.includes("10개보다 적어 표본이 작습니다") && l.includes(g < 7 ? "가상 평균은 음수" : g === 7 ? "가상 평균은 0%이지만" : "가상 평균은 양수지만"), l);
    }
    await slide(2); check("42편: 처음 값으로", await lab0("12"));
    check("42편 → 과거 유사 시장의 이후 결과", await simOpen("과거 유사 시장 이후 결과 분포 확인") && await simKept() && (await top("sim-after")) < 500 && /중앙값[\s\S]*평균/.test(await text("#sim-after")), `${p.url()} ${p.reqs}`);
    check("유사 시장의 평균·중앙값 설명 → 42편", await help("평균과 중앙값", "similar-outcome-mean-median"));
    check("40~42편: 실행·저장 없음", (await runs()) === runs9);
    // ---- 43~46편: 원고(STOCK-EDU-43-46)의 검증값 61개와 화면 연결
    const runs10 = await runs(), won = (x) => `${x.toLocaleString("ko-KR")}원`, dwon = (x) => `${x > 0 ? "+" : ""}${won(x)}`, pc = (x) => x === null ? "—" : `${x > 0 ? "+" : ""}${x.toFixed(2)}%`;
    const toStory = async (name, id, slug, label) => { await p.at(`/learn/${slug}?${S0}&sid=builtin:orb5`); p.reqs = []; await press(name); await p.waitForTimeout(800); const ok = p.u().pathname === "/stories" && kept() && readOnly() && (await top(id)) < 500; return ok && await help(label, slug); };
    await start("exchange-rate-stock-impact", 43, "1400");
    for (const [n, a, b, da, db] of [[1200, 220000, 160000, -60000, 20000], [1250, 250000, 150000, -30000, 10000], [1300, 280000, 140000, 0, 0], [1350, 310000, 130000, 30000, -10000], [1400, 340000, 120000, 60000, -20000], [1450, 370000, 110000, 90000, -30000], [1500, 400000, 100000, 120000, -40000]]) {
      l = await slide(n); check(`43편 검증값 ${n}원 → A ${a}, B ${b}`, l.includes(`기업 A의 변화 ${dwon(da)} 순달러 수입 +600달러`) && l.includes(`기업 B의 변화 ${dwon(db)} 순달러 수입 -200달러`) && l.includes(`A · 고른 환율 ${won(a)}`) && l.includes(`B · 고른 환율 ${won(b)}`) && l.includes(n > 1300 ? "A의 단순 차액은 증가" : n === 1300 ? "모두 0원" : "A의 단순 차액은 감소"), l);
    }
    check("43편: 처음 값으로", await lab0("1400"));
    check("43편 → 오늘의 이야기 환율, 설명으로 돌아옴", await toStory("오늘의 시장 이야기에서 원/달러 환율과 국내 지수 확인", "st-fx", "exchange-rate-stock-impact", "환율과 기업의"), `${p.url()} ${p.reqs}`);
    await start("interest-rate-present-value", 44, "4");
    for (const [n, a, b] of [[2, 980392.16, 905730.81], [3, 970873.79, 862608.78], [4, 961538.46, 821927.11], [5, 952380.95, 783526.17], [6, 943396.23, 747258.17], [7, 934579.44, 712986.18], [8, 925925.93, 680583.2], [9, 917431.19, 649931.39], [10, 909090.91, 620921.32]]) {
      l = await slide(n); const w2 = (x) => `${x.toLocaleString("ko-KR", { minimumFractionDigits: 2 })}원`;
      check(`44편 검증값 ${n}% → ${a}, ${b}`, l.includes(`1년 뒤 지급 ${w2(a)}`) && l.includes(`5년 뒤 지급 ${w2(b)}`) && l.includes("곧 +50bp입니다") && l.includes(n > 4 ? "두 현재가치가 낮습니다" : n === 4 ? "현재가치를 표시합니다" : "두 현재가치가 높습니다"), l);
    }
    check("44편: 처음 값으로", await lab0("4"));
    check("44편 → 오늘의 이야기 금리, 설명으로 돌아옴", await toStory("오늘의 시장 이야기에서 국채 시장금리 변화 확인", "st-rates", "interest-rate-present-value", "금리와 현재가치"), `${p.url()} ${p.reqs}`);
    await start("oil-gold-copper-compare", 45, "420");
    for (const [n, usd, w, g, cu, wi, gi, ci] of [[360, 3.6, 10, -3, -10.0, 110, 97, 90.0], [370, 3.7, 10, -3, -7.5, 110, 97, 92.5], [380, 3.8, 10, -3, -5.0, 110, 97, 95.0], [390, 3.9, 10, -3, -2.5, 110, 97, 97.5], [400, 4.0, 10, -3, 0.0, 110, 97, 100.0], [410, 4.1, 10, -3, 2.5, 110, 97, 102.5], [420, 4.2, 10, -3, 5.0, 110, 97, 105.0], [430, 4.3, 10, -3, 7.5, 110, 97, 107.5], [440, 4.4, 10, -3, 10.0, 110, 97, 110.0]]) {
      l = await slide(n); check(`45편 검증값 ${usd}달러 → 구리 ${ci}`, l.includes(`WTI ${pc(w)} 시작 100 → 종료 ${wi} `) && l.includes(`금 ${pc(g)} 시작 100 → 종료 ${gi} `) && l.includes(`구리 ${pc(cu)} 시작 100 → 종료 ${ci} `) && l.includes(`구리(달러/파운드) 4.00 ${usd.toFixed(2)}`) && l.includes(n > 400 ? "대비 상승했습니다" : n === 400 ? "변화는 0%입니다" : "대비 하락했습니다"), l);
    }
    check("45편: 처음 값으로", await lab0("420"));
    check("45편 → 오늘의 이야기 원자재, 설명으로 돌아옴", await toStory("시장 이야기에서 원자재 가격과 관련 사건 확인", "st-energy", "oil-gold-copper-compare", "유가·금·구리"), `${p.url()} ${p.reqs}`);
    await start("us-korea-market-timing", 46, "16");
    const later = [["D-1 102", 6], ["D 99", 30], ["D 198", 16], ["D+1 201", 40]];
    for (const [h, ud, uv, up2, kd, kv, kp] of [[5, "D-2", 100, null, "D-1", 204, 2.0], [6, "D-1", 102, 2.0, "D-1", 204, 2.0], [7, "D-1", 102, 2.0, "D-1", 204, 2.0], [8, "D-1", 102, 2.0, "D-1", 204, 2.0], [9, "D-1", 102, 2.0, "D-1", 204, 2.0], [10, "D-1", 102, 2.0, "D-1", 204, 2.0], [11, "D-1", 102, 2.0, "D-1", 204, 2.0], [12, "D-1", 102, 2.0, "D-1", 204, 2.0], [13, "D-1", 102, 2.0, "D-1", 204, 2.0], [14, "D-1", 102, 2.0, "D-1", 204, 2.0], [15, "D-1", 102, 2.0, "D-1", 204, 2.0], [16, "D-1", 102, 2.0, "D", 198, -2.94], [17, "D-1", 102, 2.0, "D", 198, -2.94], [18, "D-1", 102, 2.0, "D", 198, -2.94], [19, "D-1", 102, 2.0, "D", 198, -2.94], [20, "D-1", 102, 2.0, "D", 198, -2.94], [21, "D-1", 102, 2.0, "D", 198, -2.94], [22, "D-1", 102, 2.0, "D", 198, -2.94], [23, "D-1", 102, 2.0, "D", 198, -2.94], [24, "D-1", 102, 2.0, "D", 198, -2.94], [25, "D-1", 102, 2.0, "D", 198, -2.94], [26, "D-1", 102, 2.0, "D", 198, -2.94], [27, "D-1", 102, 2.0, "D", 198, -2.94], [28, "D-1", 102, 2.0, "D", 198, -2.94], [29, "D-1", 102, 2.0, "D", 198, -2.94], [30, "D", 99, -2.94, "D", 198, -2.94], [31, "D", 99, -2.94, "D", 198, -2.94], [32, "D", 99, -2.94, "D", 198, -2.94], [33, "D", 99, -2.94, "D", 198, -2.94], [34, "D", 99, -2.94, "D", 198, -2.94], [35, "D", 99, -2.94, "D", 198, -2.94], [36, "D", 99, -2.94, "D", 198, -2.94], [37, "D", 99, -2.94, "D", 198, -2.94], [38, "D", 99, -2.94, "D", 198, -2.94], [39, "D", 99, -2.94, "D", 198, -2.94], [40, "D", 99, -2.94, "D+1", 201, 1.52]]) {
      l = await slide(h); const svg = await p.locator(".lab svg").getAttribute("aria-label"), hh = `D${h >= 24 ? "+1" : ""} ${String(h % 24).padStart(2, "0")}:00`;
      check(`46편 검증값 ${hh} → 미국 ${ud} ${pc(up2)}, 한국 ${kd} ${pc(kp)}, 이후 값 숨김`, l.includes(`가상 기준 시각 ${hh} 이때까지`) && l.includes(`미국 변화율 ${pc(up2)} `) && l.includes(`한국 변화율 ${pc(kp)} `) && l.includes(`미국 ${ud} ${uv} D`) && l.includes(`한국 ${kd} ${kv} D`) && later.every(([x, t]) => svg.includes(x) === (h >= t)) && l.includes("고른 시각보다 뒤라 가림") === (h < 16) && (h >= 16 || !l.includes("-2.94%")), `${svg} ${l}`);
    }
    check("46편: 처음 값으로", await lab0("16"));
    check("46편 → 오늘의 이야기 간밤, 설명으로 돌아옴", await toStory("오늘의 시장 이야기에서 해외·국내 증시 비교", "st-overnight", "us-korea-market-timing", "미국과 한국 시장"), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/us-korea-market-timing?${S0}&sid=builtin:orb5`); check("46편 → 과거 유사 시장: 조건 유지", await simOpen("과거 유사 시장에서 그 당시 알 수 있었던 시장 비교") && await simKept(), `${p.url()} ${p.reqs}`);
    check("43~46편: 실행·저장 없음", (await runs()) === runs10);
    // ---- 47~50편: 원고(STOCK-EDU-47-50)의 검증값 45개와 화면 연결
    const runs11 = await runs(), al2 = await get(`/api/monitor?mode=fixed&date=${D}&t=10:30`).then((x) => x.data.items.length), z2 = (x) => `${x > 0 ? "+" : ""}${x.toFixed(2)}`, labNow = async () => (await text(".lab")).replace(/\s+/g, " ");
    await start("mixed-macro-signals", 47, "-1");
    for (const [g, zg] of [[-2.0, -2.53], [-1.5, -1.9], [-1.0, -1.26], [-0.5, -0.63], [0.0, 0.0], [0.5, 0.63], [1.0, 1.26], [1.5, 1.9], [2.0, 2.53]]) {
      l = await slide(g); check(`47편 검증값 금 ${g}% → z ${zg}, 나머지는 그대로`, (await p.locator(".lab svg").getAttribute("aria-label")) === `주가지수 z +0.63, 원/달러 z +0.95, 국채 금리 z +1.26, 금 z ${z2(zg)}` && l.includes("주가지수 +1.00% ") && l.includes("원/달러 +0.30% ") && l.includes("국채 금리 +10bp ") && l.includes(`금 ${z2(g)}% `) && l.includes(g < 0 ? "금 가격은 하락하는 반면" : g === 0 ? "변화가 없습니다" : "네 지표가 수치상"), l);
    }
    check("47편: 처음 값으로", await lab0("-1"));
    check("47편 → 오늘의 이야기 세계시장, 설명으로 돌아옴", await toStory("오늘의 시장 이야기에서 여러 시장 지표 확인", "st-world", "mixed-macro-signals", "엇갈리는 지표"), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/mixed-macro-signals?${S0}&sid=builtin:orb5`); check("47편 → 유사 시장 지표별 비교: 조건 유지", await simOpen("과거 유사 시장에서 비교 지표 확인") && await simKept() && (await top("sim-compare")) < 500, `${p.url()} ${p.reqs}`);
    await start("news-price-causality", 48, "7");
    for (let t = 0; t <= 25; t++) {
      l = await slide(t); const rel = t < 5 ? "앞" : t > 10 ? "뒤" : t === 5 || t === 10 ? "경계" : "안", tt = `T${String(t).padStart(2, "0")}`;
      check(`48편 검증값 ${tt} → ${rel}, 원인은 확정하지 않음`, l.includes("T05~T10 가격 변화 +3% 100 → 103") && l.includes(`뉴스 공개는 구간의 ${rel} `) && l.includes("원인 확정할 수 없음 시각만으로는") && (await p.locator(".lab svg").getAttribute("aria-label")).endsWith(`뉴스 공개 ${tt}, 다른 사건 T08`) && l.includes(t < 5 ? "인과는 미확정입니다" : t > 10 ? "앞의 움직임을 설명할 수 없으며" : "정확한 선후관계와 원인은 미확정"), l);
    }
    check("48편: 처음 값으로", await lab0("7"));
    const toEvents = async (name) => { p.reqs = []; await press(name); return p.u().pathname === "/stories/events" && kept() && readOnly(); };
    check("48편 → 시장 사건 기록: 계산·조사 요청 없음", await toEvents("시장 사건 기록의 사실·해석·사건 앞뒤 변화 확인"), `${p.url()} ${p.reqs}`);
    check("사건 기록의 설명 → 48편", await help("뉴스 시각과 가격 변화", "news-price-causality"));
    await p.at(`/learn/news-price-causality?${S0}&sid=builtin:orb5`); p.reqs = []; await press("오늘의 시장 이야기에서 사건과 시장을 함께 보기"); check("48편 → 오늘의 이야기 간밤 사건", p.u().pathname === "/stories" && kept() && readOnly() && (await top("st-overnight")) < 500, `${p.url()} ${p.reqs}`);
    await p.at(`/learn/ai-market-explanation-verification?${S0}&sid=builtin:orb5`);
    check("49편: 처음 사례, 가상 표시", (await radios()) === "수치는 맞지만 원인 미확인" && (await text(".lab")).includes("교육용 가상 사례"), await radios());
    for (const [name, ai, src, rec, val, fact, read, say] of [["근거 자료 없음", "가상 지수가 0.8% 올랐다.", "제공된 가격 자료 없음", null, null, "확인 불가", "판단 보류", "수치를 맞는 것으로 취급하지 않습니다."], ["숫자 불일치", "가상 지수가 1.2% 올랐다.", "가상 가격 기록 확인", "T10 기준 +0.8%", 0.8, "불일치", "판단 보류", "해설 숫자 1.2%와 자료 +0.8%가 다릅니다."], ["수치는 맞지만 원인 미확인", "정책 발표 덕분에 가상 지수가 0.8% 올랐다.", "가상 가격·정책 발표 기록 확인", "T10 기준 +0.8%; 정책 발표 기록 있음; 원인 확인 자료 없음", 0.8, "가격 사실 일치", "인과관계 미확인", "발표 사실과 가격 변화를 확인해도 인과는 검증되지 않습니다."], ["근거와 일치하는 표현", "T10 기준 가상 지수는 0.8% 올랐다. 같은 시기에 정책 발표가 있었다. 시장 변화의 원인은 확인되지 않았다.", "가상 가격·정책 발표 기록 확인", "T10 기준 +0.8%; 정책 발표 기록 있음; 원인 확인 자료 없음", 0.8, "표시된 사실 일치", "한계를 명시", "이 사례에 제공된 사실은 일치하지만 AI 전체의 정확성을 보장하지 않습니다."], ["기준 시각 이후 자료", "해설 근거가 기준 시각 이후에 제공되었다고 가정", "T10 기준 가용 자료 없음", null, null, "이 시점에서 확인 불가", "판단 보류", "기준 시각 이후 자료는 해당 시점의 사실 확인에 사용하지 않습니다."]]) {
      p.reqs = []; await p.getByRole("radio", { name, exact: true }).click(); l = await labNow();
      const g1 = (await text(".lab-g")).replace(/\s+/g, " ");
      check(`49편 검증값 ${name} → ${fact} / ${read}`, g1.includes(`“${ai}”`) && g1.includes(src) && (rec ? rec.split("; ").every((x) => g1.includes(x)) : !g1.includes("기준 +0.8%")) && g1.includes(`사실 확인 ${fact} 근거 수치 ${val === null ? "—" : "+0.8%"}`) && g1.includes(`해석 ${read} `) && l.includes(say) && p.reqs.length === 0, l);
    }
    await p.getByRole("button", { name: "처음 값으로" }).click(); check("49편: 처음 값으로", (await radios()) === "수치는 맞지만 원인 미확인");
    check("49편 → 오늘의 이야기 첫 구역, 설명으로 돌아옴", await toStory("오늘의 시장 이야기에서 바탕이 된 문장과 근거 보기", "st-summary", "ai-market-explanation-verification", "AI 해설과 근거"), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/ai-market-explanation-verification?${S0}&sid=builtin:orb5`); check("49편 → 시장 사건 기록", await toEvents("시장 사건 기록의 출처·불확실성 확인"), `${p.url()} ${p.reqs}`);
    await p.at(`/learn/market-to-validation-workflow?${S0}&sid=builtin:orb5`);
    check("50편: 처음 단계, 가상 표시", (await radios()) === "시장 살펴보기" && (await text(".lab")).includes("교육용 가상 사례"), await radios());
    const flow = [["시장 살펴보기", "T00", ["가상 지수 +0.5%", "가상 테마 거래대금 점유율 5%→7% (+2%p)"], "무엇이 달라졌으며 기준 시각과 근거는 무엇인가?", "시장 변화만으로 특정 종목의 성과를 확정할 수 없음."], ["후보 발견 근거 확인", "T10", ["가상 종목 A 거래대금 순위 12위(조건 ≤20)", "15분 상대 거래량 1.8배(조건 ≥1.5배)", "시장 대비 +1.2%p(조건 ≥1.0%p)"], "어떤 조건이 이 가상 후보를 포함시키는가?", "후보 충족은 매수 신호나 수익 가능성 보장이 아님."], ["조건과 상태 관찰", "T15", ["가상 기법 조건: 가격 ≥100, 상대 거래량 ≥1.5배; 무효 조건: 가격 <98", "T10: 가격 99, 상대 거래량 1.8배(1개 미충족)", "T15: 가격 101, 상대 거래량 1.6배(두 조건 충족)"], "무엇이 충족되었고 어떤 조건이 무효를 만들 수 있는가?", "이것은 가상 규칙이며 실제 서비스의 근접 조건·신호·체결 판정 아님."], ["그 시점의 자료로 재생", "T20", ["T10 가격 99 / 상대 거래량 1.8배", "T15 가격 101 / 상대 거래량 1.6배", "T20 가격 97 / 상대 거래량 1.5배 → 가상 무효 조건 성립"], "T10 또는 T15에 T20의 가격을 사용할 수 있었는가?", "재생 시각까지 공개된 관측만 표시; 충족과 체결은 별개."], ["가상 실험과 한계 확인", "별도 가상 완료 실험", ["별도 동일 명목 100만원의 가상 거래 4건, 비용 전 개별 손익률 +3%, -1%, +1%, -2%", "각 건 3000원 고정 비용 가정, 비용 후 +2.7%, -1.3%, +0.7%, -2.3%", "비용 전 평균 +0.25%; 비용 후 평균 -0.05%"], "거래 표본·비용·손실·가정이 결과를 어떻게 바꾸는가?", "4건의 산술 평균이며 계좌 수익률, 미래 수익, 실제 가상 실험의 결과가 아님."]];
    for (const [name, tm, facts, q, lim] of flow) {
      p.reqs = []; await p.getByRole("radio", { name, exact: true }).click(); const g1 = (await text(".lab-g")).replace(/\s+/g, " "), k = flow.findIndex((x) => x[0] === name), hidden = flow.slice(k + 1).flatMap((x) => x[2]).filter((x) => !facts.includes(x)); l = await labNow();
      check(`50편 검증값 ${name}(${tm}): 이 단계의 내용만`, g1.includes(`가상 사례 · ${tm} `) && facts.every((x) => g1.includes(x)) && g1.includes(q) && l.includes(lim) && hidden.every((x) => !l.includes(x)) && g1.includes("평균 +0.25% -0.05%") === (k === 4) && g1.includes("가상 상태:") === (k > 0 && k < 4) && (k === 3 || !l.includes("가격 97")) && p.reqs.length === 0, `${hidden.filter((x) => l.includes(x))} ${l}`);
    }
    await p.getByRole("button", { name: "처음 값으로" }).click(); check("50편: 처음 값으로", (await radios()) === "시장 살펴보기");
    for (const [name, to] of [["시장과 거시지표 이야기", "/stories"], ["테마 분석", "/theme"], ["종목 찾기", "/symbol"], ["실시간 관찰", "/watch"], ["기법 연구소", "/lab"], ["재생", "/replay"], ["가상 실험", "/experiment"], ["과거 유사 시장", "/stories/similar"]]) {
      await p.at(`/learn/market-to-validation-workflow?${S0}&sid=builtin:orb5`); p.reqs = []; await press(name);
      check(`50편 → ${name}: 보던 것 유지, 실행·저장 없음`, p.u().pathname === to && kept() && p.reqs.every((x) => /^GET |^POST \/api\/(lab\/(check|diff)|story\/)/.test(x)), `${p.url()} ${p.reqs}`);
    }
    check("47~50편: 실행·저장·관찰 추가 없음", (await runs()) === runs11 && (await get(`/api/monitor?mode=fixed&date=${D}&t=10:30`)).data.items.length === al2);
    const learnText = await (async () => { let s = ""; for (const u of ["", "/index-and-my-stock", "/vwap-and-volume", "/after-first-range", "/theme-value-share", "/relative-volume", "/foreign-net-buy", "/rsi", "/atr", "/market-relative-strength", "/execution-strength", "/pullback-rebound", "/failed-breakout", "/trading-value-rank", "/theme-value-ratio", "/theme-breadth", "/similar-market-score", "/signal-vs-fill", "/win-rate-net-pnl", "/planned-realized-payoff", "/maximum-drawdown", "/overfitting-validation", "/lookahead-bias", "/win-rate-sample-size", "/market-environment-mix", "/transaction-cost-net", "/liquidity-partial-fill", "/intrabar-order-ambiguity", "/capital-allocation-overlap", "/duplicate-signal-position", "/comparable-backtest-basis", "/market-share-vs-amount", "/recent-vs-cumulative-leader", "/candidate-entry-exit", "/near-is-not-probability", "/alert-cooldown-history", "/quote-bar-data-lag", "/similarity-score-percentile", "/similarity-data-coverage", "/similarity-outcome-horizon", "/similarity-weight-ranking", "/similar-market-date-deduplication", "/similar-outcome-mean-median", "/exchange-rate-stock-impact", "/interest-rate-present-value", "/oil-gold-copper-compare", "/us-korea-market-timing", "/mixed-macro-signals", "/news-price-causality", "/ai-market-explanation-verification", "/market-to-validation-workflow"]) { await p.at("/learn" + u); s += (await p.locator("main").textContent()).replace(/유사도 점수|보정 점수|원점수/g, "").replace(/^\/similar/.test(u) ? /점수/g : /$^/, ""); /* 유사도 점수는 학습 점수가 아니라 지표 이름 */ }  /* 접힌 대본까지 */ return s; })();
    check("문제 풀이·점수·진도·수료 문구 없음", !/정답|오답|퀴즈|점수|진도|(?<!수)수료|이어서 학습/.test(learnText.replace(/움직임을 예고하는 정답은 아닙니다|매매의 정답이 아닙니다|미래 방향의 정답처럼 보지 않습니다|정답·최적 기법·자동 선택으로 표시하지 않습니다|퀴즈나 정답 선택이 아닙니다|어느 쪽이 시장의 정답인지|단일 시장 점수로 정리하지 않습니다|종합 시장 점수는 계산하지 않습니다|미래 성과 점수가 아닙니다|채점·신뢰도 점수도 없음|정답이나 신뢰 등급이 아닙니다|매매 정답을 주는 것은 아니며/g, "")));
    check("정식 등장인물만 나옴", ["지우", "도현", "서연"].every((x) => learnText.includes(x)) && !/하나\n|두리|세찬/.test(learnText));

    // ---- 6. 시간·자료 상태(합성 시계)
    const at = async (t) => { await post("/api/clock", { action: "set", t }); await post("/api/clock", { action: "pause" }); };
    await p.at(`/home?mode=fixed&date=${D}&t=08:40`); let h = await text();
    check("장전: 그날 장전 해설과 전일 종가 기준일, 자료 부족 안내", h.includes("장전 해설") && h.includes("12월 16일 종가") && h.includes("자료가 부족해"));
    await p.at(`/home?mode=fixed&date=${D}&t=10:00`); h = await text();
    check("장중 고정: 그 시각 집계가 먼저, 장후 해설은 나오지 않음", h.includes("장중") && !h.includes("장후 해설"));
    await at("19:10");   // 장후 해설(18:30 기준)이 이미 저장된 저녁: 앞 시각을 고정하면 보이지 않아야 한다
    await p.at(`/home?mode=fixed&date=${D}&t=15:40`); h = await text();
    check("장후: 18:30 해설은 15:40 에 나오지 않고 다시보기 제공", h.includes("장 마감 뒤") && !h.includes("장후 해설") && h.includes("이날 다시 보기"));
    await p.at(`/home?mode=fixed&date=${D}&t=19:00`); check("장후 해설이 나온 뒤에는 해설이 먼저", (await text()).includes("장후 해설"));
    await at("10:30");
    await p.at(`/home?mode=fixed&date=2026-12-16&t=11:00`); check("해설 없는 날도 나머지는 표시", (await p.locator('ul[aria-label="주도 테마"] li').count()) > 0);
    const env = async (body, base = "/api/home") => { await p.route(`**${base}*`, async (r) => { const x = await (await r.fetch()).json(); body(x); await r.fulfill({ json: x }); }); };
    // 6편: 수급이 있는 이야기에서는 방향·연속일만 보이고 옆 설명이 6편으로 이어진다
    await env((x) => { x.data.scenes.korea.flows = [{ series_id: "FLOW.KR.KOSPI.FOREIGN_NET", name: "외국인", direction: "순매수", streak: 3, obs_date: "2026-12-16" }]; }, "/api/market-stories/story");
    await p.at("/learn/foreign-net-buy"); await p.getByRole("button", { name: "오늘의 시장 이야기에서 수급 확인하기" }).click(); await p.waitForTimeout(1500);
    const kr = (await text("#st-korea")).replace(/\s+/g, " "), krTop = await top("st-korea");
    await p.locator("#st-korea .cb").click(); const nb = await text(".cp");
    check("6편 → 우리 시장 구역: 방향·연속일과 설명 버튼", krTop >= 0 && krTop < 500 && kr.includes("외국인(코스피) 순매수 3거래일 연속") && !/억 ?원/.test(kr) && nb.includes("매수 거래대금에서 매도 거래대금을 뺀 값"), `${krTop} ${kr.slice(0, 200)}`);
    await p.unroute("**/api/market-stories/story*");
    await env((x) => { Object.assign(x.data.session, { today: "2026-12-19", phase: "closed", label: "휴장", calendar: "closed", waiting: false }); });
    await p.at("/home"); h = await text(); check("휴장: 휴장과 최근 거래일을 함께 표시", h.includes("최근 거래일의 시장 흐름") && h.includes("12월 19일 휴장") && h.includes("최근 거래일 12월 17일"));
    await p.unroute("**/api/home*");
    await env((x) => { x.data.divergence = { flag: "index_up_breadth_weak", text: "" }; }, "/api/market");
    await p.at("/home"); check("상황이 정확히 맞으면 관련 이야기 한 줄", (await p.locator(".home-learn").count()) === 1);
    await post("/api/feed", { scenario: "delayed" }); await p.at("/home"); h = await text();
    const st = (await get("/api/context")).context.feed.state;
    check(`${st}: 마지막 값은 두고 새 포착 판단과 이야기 연결은 보류`, ["지연", "끊김"].includes(st) && h.includes("코스피") && h.includes("새 포착 판단을 미루고") && (await p.locator(".home-learn").count()) === 0);
    await post("/api/feed", { scenario: "normal" }); await p.unroute("**/api/market*");
    await p.at("/home"); check("상황이 다르면 관련 이야기 생략", (await p.locator(".home-learn").count()) === 0);
    for (const [u, keep] of [["/api/market?", "관찰 목록"], ["/api/home?", "거래대금이 모이는 테마"], ["/api/market-stories/story", "관찰 목록"], ["/api/discovery?", "관찰 목록"]]) {
      await p.route((x) => (x.pathname + "?").startsWith(u.replace("?", "") + "?"), (r) => r.fulfill({ status: 500, json: { error: "x" } })); await p.at("/home");
      check(`${u.replace("?", "")} 실패에도 나머지 유지`, (await text()).includes(keep) && (await p.locator(".home-rows").count()) > 0); await p.unrouteAll();
    }

    // ---- 7. 화면 크기
    await Promise.all([[1440, 900], [1366, 768], [390, 844], [360, 800]].map(async ([w, hh]) => {
      const q = await open({ viewport: { width: w, height: hh }, deviceScaleFactor: 2, hasTouch: w < 600 });
      const bad = [];
      for (const u of ["/home", `/home?mode=fixed&date=${D}&t=10:00`, "/learn", "/learn/index-and-my-stock", "/learn/vwap-and-volume", "/learn/after-first-range", "/learn/theme-value-share", "/learn/relative-volume", "/learn/foreign-net-buy", "/learn/rsi", "/learn/atr", "/learn/market-relative-strength", "/learn/execution-strength", "/learn/pullback-rebound", "/learn/failed-breakout", "/learn/trading-value-rank", "/learn/theme-value-ratio", "/learn/theme-breadth", "/learn/similar-market-score", "/learn/signal-vs-fill", "/learn/win-rate-net-pnl", "/learn/planned-realized-payoff", "/learn/maximum-drawdown", "/learn/overfitting-validation", "/learn/lookahead-bias", "/learn/win-rate-sample-size", "/learn/market-environment-mix", "/learn/transaction-cost-net", "/learn/liquidity-partial-fill", "/learn/intrabar-order-ambiguity", "/learn/capital-allocation-overlap", "/learn/duplicate-signal-position", "/learn/comparable-backtest-basis", "/learn/market-share-vs-amount", "/learn/recent-vs-cumulative-leader", "/learn/candidate-entry-exit", "/learn/near-is-not-probability", "/learn/alert-cooldown-history", "/learn/quote-bar-data-lag", "/learn/similarity-score-percentile", "/learn/similarity-data-coverage", "/learn/similarity-outcome-horizon", "/learn/similarity-weight-ranking", "/learn/similar-market-date-deduplication", "/learn/similar-outcome-mean-median", "/learn/exchange-rate-stock-impact", "/learn/interest-rate-present-value", "/learn/oil-gold-copper-compare", "/learn/us-korea-market-timing", "/learn/mixed-macro-signals", "/learn/news-price-causality", "/learn/ai-market-explanation-verification", "/learn/market-to-validation-workflow", "/symbol?symbol=900402", "/lab?sid=builtin:orb5", "/market"]) {
        await q.at(u);
        if (await q.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1)) bad.push(u);
        if (u !== "/market" && !/^\/(lab|symbol)/.test(u) && !(await q.locator("nav.areas").evaluate((e) => e.scrollWidth <= e.clientWidth + 1 && e.clientHeight > 0))) bad.push(`${u} 메뉴 잘림`);
      }
      check(`${w}×${hh} 가로 넘침·메뉴 잘림 없음`, !bad.length, bad.join(", "));
      await q.at("/home");
      const box = async (s) => (await q.locator(s).first().boundingBox());
      if (w > 860) check(`${w}×${hh} 첫 화면에 요약·숫자·변화·테마 첫 항목`, (await box('ul[aria-label="최근 변화"] li')).y + 50 < hh && (await box('ul[aria-label="주도 테마"] li')).y + 50 < hh);
      else {
        await q.at("/learn/index-and-my-stock");
        const cut = await q.locator(".comic-cut").evaluateAll((x) => x.map((e) => ({ w: e.clientWidth, y: e.getBoundingClientRect().y, alt: e.firstChild.alt, iw: e.firstChild.clientWidth, ok: e.firstChild.naturalWidth === 1200 })));
        check(`${w}×${hh} 만화 네 컷이 순서대로 화면 너비로`, cut.length === 4 && cut.every((k, i) => k.ok && k.alt && k.w >= w - 40 && Math.abs(k.iw - k.w * 2) < 2 && (!i || k.y > cut[i - 1].y)), JSON.stringify(cut));
        await q.locator(".comic").screenshot({ path: path.join(SHOTS, `comic-${w}.png`) });
        await q.getByRole("button", { name: "한 장으로 보기" }).tap(); const one = await q.locator(".comic-all").count();
        await q.getByRole("button", { name: "한 컷씩 크게 보기" }).tap(); check(`${w}×${hh} 한 장·컷별 보기 전환`, one === 1 && (await q.locator(".comic-cut").count()) === 4);
        await q.at("/home");
        const ys = []; for (const s of [".home-sum", ".home-nums", 'ul[aria-label="최근 변화"]', 'ul[aria-label="주도 테마"]', ".home-m-watch", ".home-m-cands", ".home-m-sim"]) ys.push((await box(s)).y);
        check(`${w}×${hh} 순서: 요약·수치·변화·테마·관찰·포착·과거`, ys.every((v, i) => !i || v > ys[i - 1]), ys.join(","));
        await q.locator('ul[aria-label="최근 관찰"] li button').first().tap(); await q.waitForTimeout(900);
        check(`${w}×${hh} 관찰 행은 상세 시트까지 열림`, await q.locator(".sheet").isVisible());
        await q.locator(".sheet button.cb").first().tap(); const both = (await q.locator(".cp-sheet").isVisible());
        if (w === 390) await q.screenshot({ path: path.join(SHOTS, "concept-mobile.png") });
        await q.keyboard.press("Escape"); check(`${w}×${hh} 설명만 닫히고 관찰 시트는 유지`, both && (await q.locator(".cp").count()) === 0 && (await q.locator(".sheet").isVisible()));
        await q.at("/home");
      }
      if (w === 1440 || w === 390) await q.screenshot({ path: path.join(SHOTS, `home-${w}.png`), fullPage: true });
      if (w === 1440) {
        await q.at("/market"); await q.locator("button.cb").first().click(); await q.screenshot({ path: path.join(SHOTS, "concept-desktop.png") });
        for (const [s, f] of [["index-and-my-stock", "lab-breadth"], ["vwap-and-volume", "lab-vwap"], ["after-first-range", "lab-breakout"], ["theme-value-share", "lab-share"], ["relative-volume", "lab-relvol"], ["foreign-net-buy", "lab-netbuy"], ["rsi", "lab-rsi"], ["atr", "lab-atr"], ["market-relative-strength", "lab-relstrength"], ["execution-strength", "lab-exec"], ["pullback-rebound", "lab-pullback"], ["failed-breakout", "lab-failed"], ["trading-value-rank", "lab-valuerank"], ["theme-value-ratio", "lab-valueratio"], ["theme-breadth", "lab-themebreadth"], ["similar-market-score", "lab-similar"], ["signal-vs-fill", "lab-fill"], ["win-rate-net-pnl", "lab-winrate"], ["planned-realized-payoff", "lab-payoff"], ["maximum-drawdown", "lab-drawdown"], ["overfitting-validation", "lab-overfit"], ["lookahead-bias", "lab-lookahead"], ["win-rate-sample-size", "lab-sample"], ["market-environment-mix", "lab-envmix"], ["transaction-cost-net", "lab-cost"], ["liquidity-partial-fill", "lab-partial"], ["intrabar-order-ambiguity", "lab-intrabar"], ["capital-allocation-overlap", "lab-alloc"], ["duplicate-signal-position", "lab-dupsignal"], ["comparable-backtest-basis", "lab-basis"], ["market-share-vs-amount", "lab-sharebase"], ["recent-vs-cumulative-leader", "lab-leader"], ["candidate-entry-exit", "lab-candidate"], ["near-is-not-probability", "lab-near"], ["alert-cooldown-history", "lab-alertlog"], ["quote-bar-data-lag", "lab-quotelag"], ["similarity-score-percentile", "lab-simrank"], ["similarity-data-coverage", "lab-simcover"], ["similarity-outcome-horizon", "lab-simafter"], ["similarity-weight-ranking", "lab-simweight"], ["similar-market-date-deduplication", "lab-simgap"], ["similar-outcome-mean-median", "lab-simmean"], ["exchange-rate-stock-impact", "lab-fxexpo"], ["interest-rate-present-value", "lab-pvrate"], ["oil-gold-copper-compare", "lab-commod"], ["us-korea-market-timing", "lab-uskr"], ["mixed-macro-signals", "lab-macromix"], ["news-price-causality", "lab-newscause"], ["ai-market-explanation-verification", "lab-aicheck"], ["market-to-validation-workflow", "lab-workflow"], ["expiry-day-closing-orders", "lab-expiryday"]]) { await q.at(`/learn/${s}`); await q.screenshot({ path: path.join(SHOTS, `${f}.png`), fullPage: true }); }
      }
      await q.context().close();
    }));

    // ---- 8. 권한별 실제 요청(로그인 켜진 서버)
    const cookie = (sub) => execFileSync(PY, ["-c", "import sys,os;from stockapp import auth;c=auth.config(dict(os.environ));print(auth.SESSION_COOKIE);print(auth.new_session(sys.argv[1],'시험',c))", sub], { env: authEnv }).toString().trim().split("\n");
    const as = async (sub) => { const q = await open({}, AUTH); if (sub) { const [k, v] = cookie(sub); await q.context().addCookies([{ name: k, value: v, url: AUTH }]); } await q.at("/"); return q; };
    const g = await as(null), gt = await g.locator("main").innerText();
    check("손님: 회원 해설·관리자 요청 없음, 관찰은 안내만", g.u().pathname === "/home" && !g.reqs.some((r) => /market-stories|\/api\/(data|monitor|ops)/.test(r)) && gt.includes("로그인하면 관찰 상태를"), [...new Set(g.reqs)].join(","));
    check("손님 메뉴에 데이터 관리 없음", !(await g.locator("nav.areas").innerText()).includes("데이터 관리"));
    const mm = await as("11111111-1111-4111-8111-111111111111");
    check("회원: 해설은 부르고 관리자 요청·메뉴 없음", mm.reqs.includes("GET /api/market-stories/story") && !mm.reqs.some((r) => /\/api\/(data|monitor|ops)/.test(r)) && !(await mm.locator("nav.areas").innerText()).includes("데이터 관리") && (await mm.locator(".btn-settings").count()) === 1, [...new Set(mm.reqs)].join(","));
    await mm.at("/learn"); await mm.locator(".learn-list .fav").first().click();
    const keys = await mm.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith("stockapp.learn")));
    check("회원 기록은 계정별 칸(회원 ID 원문 없음)", keys.length === 1 && !keys[0].includes("1111") && (await mm.locator("main").innerText()).includes("이 기기에서만"));
    await mm.context().clearCookies(); await mm.at("/learn");
    check("로그아웃하면 앞 계정 기록이 보이지 않음", (await mm.locator('.learn-list .fav[aria-pressed="true"]').count()) === 0);
    const ad = await as("22222222-2222-4222-8222-222222222222");
    check("관리자: 데이터 관리 메뉴가 있고 홈은 관리자 요청 없음", (await ad.locator("nav.areas").innerText()).includes("데이터 관리") && !ad.reqs.some((r) => /\/api\/(data|ops)/.test(r)), [...new Set(ad.reqs)].join(","));
    check("화면 오류 없음", errors.length === 0, errors.slice(0, 3).join(" | "));
  } finally {
    await browser?.close(); srv.forEach((s) => s.kill());
    dirs.forEach((d) => fs.rmSync(d, { recursive: true, force: true }));
  }
  console.log(`\n${n - fails}/${n} 통과 · 화면 사진 ${SHOTS}`);
  process.exit(fails ? 1 : 0);
}
main().catch((e) => { console.error(e); process.exit(1); });
