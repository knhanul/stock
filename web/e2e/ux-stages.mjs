// UX 단계별 완료 기준 시나리오. ux.mjs가 차례로 실행한다.
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const overlap = (a, b) => a && b && !(a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y);

export const STAGES = [];
const S = (name, fn) => STAGES.push([name, fn]);

// ------------------------------------------------------------------ UX-01
S("UX-01", async ({ page, BASE, check, shot, post, url }) => {
  const paths = ["/market", "/theme", "/symbol", "/watch", "/story", "/lab", "/experiment", "/replay", "/batch", "/ops"];
  const q = "?theme=T04&symbol=900402&sid=builtin%3Aorb5&v=1";
  for (const p of paths) {
    await page.goto(BASE + p + q);
    await page.waitForLoadState("networkidle");
    await page.reload();
    await page.waitForLoadState("networkidle");
    const u = url();
    const keep = p === "/replay" ? u.searchParams.get("sid") === "builtin:orb5" : u.search.includes("symbol=900402") && u.search.includes("sid=builtin");
    const active = await page.locator("nav.snav a.on, .btn-settings.on").count();
    check(`직접 진입·새로고침 ${p}`, u.pathname === p && keep && active === 1 && (await page.locator(".errorbox").count()) === 0, u.pathname + u.search);
  }
  // 선택 요약: 이름으로 표시, 코드는 상세에서
  await page.goto(BASE + "/symbol" + q);
  await page.locator(".crumbs .crumb").nth(2).waitFor();
  await page.waitForFunction(() => /조선/.test(document.querySelector(".crumbs")?.textContent || ""), null, { timeout: 10000 }).catch(() => {});
  const crumbs = await page.locator(".crumbs").innerText();
  check("선택 요약 '테마 › 종목 › 전략 v1'(이름 표시)", crumbs.includes("조선") && crumbs.includes("합성조선B") && /v1/.test(crumbs) && !crumbs.includes("900402"), crumbs.replace(/\n/g, " "));
  // 테마 전환 시 관련 없는 종목 해제
  await page.goto(BASE + "/theme" + q);
  await page.locator(".picker button", { hasText: "바이오" }).click();
  await sleep(300);
  check("테마 전환 시 그 테마에 없는 종목 선택 해제", url().searchParams.get("theme") !== "T04" && !url().searchParams.get("symbol"), url().search);
  // 긴 전략명
  const long = await post("/api/strategy", { name: "아주 긴 이름의 사용자 전략 — 장 초반 범위 돌파 후 거래량 확인과 VWAP 지지 확인까지 포함한 시험용 조합", spec: (await (await fetch(BASE + "/api/strategy?sid=builtin:orb5")).json()).data.spec });
  await page.goto(BASE + `/watch?theme=T04&symbol=900402&sid=${encodeURIComponent(long.data.strategy_id)}&v=1`);
  await page.locator(".crumbs .crumb").nth(2).waitFor();
  const box = async (sel) => page.locator(sel).first().boundingBox();
  const [tb, cr, nav, seg] = [await box(".timebox"), await box(".crumbs"), await box("nav.areas"), await box(".seg")];
  const navVisible = await page.locator("nav.snav a", { hasText: "시뮬레이션" }).isVisible();
  check("긴 전략명이 모드·시각·메뉴를 가리지 않음", !overlap(tb, cr) && !overlap(nav, cr) && seg && navVisible && (await page.locator(".asof-t").isVisible()), JSON.stringify({ tb, cr }));
  await shot("ux01-long-name", false);
  // 자동 재생 20회 후 뒤로 가기 한 번 → 직전 화면
  await page.goto(BASE + "/experiment?sid=builtin%3Aorb5");
  await page.locator("nav.snav a", { hasText: "시뮬레이션" }).waitFor();
  await page.locator("nav.snav a", { hasText: "시장 다시보기" }).click();  // STOCK-02: 시장 다시보기는 투자 분석 > 시장 다시보기
  await page.waitForURL(/\/replay/);
  await page.waitForFunction(() => new URL(location.href).searchParams.get("t"));
  const t0 = url().searchParams.get("t");
  await page.getByRole("button", { name: /▶ 재생/ }).click();
  let n = 0;
  let last = t0;
  for (let i = 0; i < 80 && n < 20; i++) {
    await sleep(250);
    const t = url().searchParams.get("t");
    if (t !== last) { n++; last = t; }
  }
  await page.getByRole("button", { name: /멈춤/ }).click();
  check("자동 재생 20틱 진행", n >= 20, `${t0} → ${last} (${n}틱)`);
  await page.goBack();
  await page.waitForLoadState("networkidle");
  check("뒤로 가기 한 번으로 직전 화면(종목 실험)", url().pathname === "/experiment", url().pathname + url().search);
  // 고정 시각 → 현재 시점으로 돌아가기
  await page.goto(BASE + "/market?mode=fixed&date=2026-12-16&t=10:00");
  await page.getByRole("button", { name: "현재 시점으로 돌아가기" }).click();
  await sleep(300);
  check("'현재 시점으로 돌아가기' → 실시간", !url().searchParams.get("mode") && (await page.locator(".seg [aria-checked=true]").innerText()) === "실시간");
  // 개발자 도구 분리
  check("장애 주입은 기본 화면에 없음(개발자 도구 안)", (await page.getByLabel("피드 장면").count()) === 0);
  await page.getByRole("button", { name: "개발자 도구" }).click();
  check("개발자 도구 열면 장애 주입·시험 배속", (await page.getByLabel("피드 장면").count()) === 1 && (await page.getByLabel("배속").count()) === 1);
  await page.getByRole("button", { name: "개발자 도구" }).click();
  // 상태별 안내: 빈 자료(장 시작 전)
  await page.goto(BASE + "/market?mode=fixed&date=2026-12-17&t=09:00");
  await page.locator(".notice", { hasText: "장 시작 전" }).first().waitFor({ timeout: 10000 }).catch(() => {});
  check("장 시작 전: 원인과 복구 행동 안내", (await page.locator(".notice", { hasText: "장 시작 전" }).count()) === 1 && (await page.locator(".notice button", { hasText: "현재 시점으로" }).count()) === 1);
  await post("/api/feed", { scenario: "disconnected" });
  await page.goto(BASE + "/market");
  await page.locator(".notice", { hasText: "끊김" }).waitFor();
  check("끊김: 원인과 '다시 확인'", (await page.locator(".notice button", { hasText: "다시 확인" }).count()) === 1);
  await post("/api/feed", { scenario: "normal" });
  await shot("ux01-top", false);
});

// ------------------------------------------------------------------ UX-02
S("UX-02", async ({ page, BASE, check, shot, url, get }) => {
  await page.goto(BASE + "/market");
  await page.locator(".hero .lede").waitFor();
  const lede = await page.locator(".hero .lede").innerText();
  const why = await page.locator(".hero .why li").count();
  check("첫 화면: 핵심 문장 1줄 + 근거 2줄", lede.length > 10 && why === 2, lede);
  const meta = await page.locator(".hero .meta-line").innerText();
  check("기준 시각·관측 범위 표시", meta.includes("기준 2026-12-17 10:30") && meta.includes("종목"), meta);
  const api = (await get("/api/market")).data;
  check("문장 숫자 = 원자료", (await page.locator(".hero .why li").first().innerText()).includes(`오른 종목 ${api.breadth.up}개`));
  const ratioCard = await page.locator(".stat", { hasText: "상승 종목 비율" }).locator(".stat-v").innerText();
  check("문장 상승 비율 = 숫자 카드", (await page.locator(".hero .why li").first().innerText()).includes(`상승 비율 ${ratioCard}`), ratioCard);
  await page.locator(".hero .why .evchip").first().click();
  check("근거 펼침", await page.locator(".hero .evidence").isVisible());
  await shot("ux02-market");
  await page.locator(".hero .actions button").first().click();
  await page.waitForURL(/\/theme/);
  check("관련 테마 보기 → 테마 화면(선택 유지)", !!url().searchParams.get("theme"), url().search);
  await page.locator(".stagepath").waitFor();
  check("테마 단계 경로·현재 단계 표시", (await page.locator(".stagepath .stg.cur").count()) === 1);
  check("먼저 움직인 종목·거래대금 1위·상승률 1위 구분", (await page.locator(".role").count()) === 3);
  check("돌아가기 버튼 표시", await page.getByRole("button", { name: /시장 현황\(으\)로 돌아가기/ }).isVisible());
  await shot("ux02-theme");
  await page.locator(".roles .role button").nth(1).click();
  await page.waitForURL(/\/symbol/);
  check("구성 종목 선택 → 같은 기준 시각의 종목 화면", !!url().searchParams.get("symbol") && !url().searchParams.get("mode"), url().search);
  await page.goto(BASE + "/market");
  await page.locator(".tl li button").first().click();
  await page.waitForTimeout(400);
  check("시간표 항목 → 그 시각으로 고정", url().searchParams.get("mode") === "fixed" && /\d\d:\d\d:\d\d/.test(url().searchParams.get("t") || ""), url().search);
  await page.locator(".hero .lede").waitFor();
  await page.getByRole("button", { name: "현재 시점으로 돌아가기" }).click();
  await page.waitForTimeout(300);
  check("현재로 복귀", !url().searchParams.get("mode"));
  check("기존 순위표·정렬 유지", (await page.getByLabel("테마 정렬").count()) === 1 && (await page.locator("table caption", { hasText: "테마 순위" }).count()) === 1);
});

// ------------------------------------------------------------------ UX-03
S("UX-03", async ({ page, BASE, check, shot, post, get, url }) => {
  const WL = () => page.locator("table.tbl:has(caption:text-is('관찰 목록'))");
  const clock = (t) => post("/api/clock", { action: "set", t });
  await post("/api/feed", { scenario: "normal" });
  await clock("09:15");
  // 관찰 0개
  const before = await get("/api/monitor");
  for (const w of before.data.items) await fetch(BASE + `/api/watch/${w.watch_id}`, { method: "DELETE" });
  await page.goto(BASE + "/watch");
  await page.getByText("관찰 중인 종목이 없습니다").waitFor();
  check("관찰 0개: 빈 안내와 다음 행동(종목 찾기로 가기)", await page.getByRole("button", { name: "종목 찾기로 가기" }).isVisible());
  // 종목: 직접 선택 / 발견 이야기
  await clock("10:30");
  await page.goto(BASE + "/symbol?symbol=900402&sid=builtin%3Aorb5&v=1");
  await page.getByRole("button", { name: /관찰 등록 ·/ }).waitFor();
  await page.locator(".found").waitFor();
  const hero = await page.locator(".found").innerText();
  const disc = await get("/api/discovery");
  const quickOn = Object.entries(disc.data.quick).filter(([, q]) => q.available);
  check("발견 이력 없는 종목은 '직접 선택'", hero.includes("직접 선택"), hero.slice(0, 80));
  // 빠른 필터: 개수 표시, 비활성 사유
  const chipTxt = await page.locator(".chips").first().innerText();
  const disabled = await page.locator(".chips .chip:disabled").count();
  check("빠른 필터 5개 + 계산 불가 1개 비활성", quickOn.length === 5 && disabled === 1 && chipTxt.includes("거래대금"), chipTxt.replace(/\n/g, " "));
  await page.locator(".chips .chip", { hasText: "상승 확산" }).click();
  await page.waitForTimeout(200);
  const nRows1 = await page.locator("table.tbl tbody tr").first().locator("..").locator("tr").count();
  await page.locator("nav.snav a", { hasText: "실시간 관찰" }).click();
  await page.waitForURL(/\/watch/);
  await page.goBack();
  await page.getByRole("button", { name: /관찰 등록 ·/ }).waitFor();
  const pressed = await page.locator(".chips .chip[aria-pressed=true]").innerText().catch(() => "");
  const nRows2 = await page.locator("table.tbl tbody tr").first().locator("..").locator("tr").count();
  check("빠른 필터·목록이 다른 화면 다녀와도 복원", pressed.includes("상승 확산") && nRows1 === nRows2, `${pressed} ${nRows1}/${nRows2}`);
  // 발굴된 종목의 발견 이야기
  const sym = disc.data.candidates[0]?.symbol;
  if (sym) {
    await page.goto(BASE + `/symbol?symbol=${sym}&sid=builtin%3Aorb5&v=1`);
    await page.getByRole("button", { name: /관찰 등록 ·/ }).waitFor();
    await page.locator(".found").waitFor();
    const h = await page.locator(".found").innerText();
    check("발굴 종목: 처음 발견 시각·그때 근거·지금·탈락 조건", /처음 발견/.test(h) && /탈락|무효/.test(h), h.slice(0, 120).replace(/\n/g, " "));
  }
  // 관찰 등록 → 등록 표시
  await clock("09:15");
  await page.goto(BASE + "/symbol?symbol=900402&sid=builtin%3Aorb5&v=1");
  await page.getByRole("button", { name: /관찰 등록 ·/ }).click();
  await page.getByText(/관찰 등록:|이미 관찰 중/).first().waitFor();
  await page.reload();
  await page.getByText("이미 관찰 중").first().waitFor({ timeout: 5000 }).catch(() => {});
  check("등록 후 '이미 관찰 중' 표시", (await page.getByText("이미 관찰 중").count()) > 0);
  // 같은 종목 다른 전략
  await post("/api/watch", { symbol: "900402", sid: "builtin:orb_story", version: 1 });
  await clock("09:20");
  await page.goto(BASE + "/watch");
  await WL().waitFor();
  const rows = await WL().locator("tbody tr").count();
  check("같은 종목 다른 전략 2행", rows === 2, String(rows));
  await shot("ux03-watch-0920");
  // 요약 합계 = 전체, 근접·충족 같이 보임
  const chips = await page.locator("[aria-label='관찰 상태 필터'] .chip").allInnerTexts();
  const num = (s) => Number((s.match(/(\d+)\s*$/) || [0, 0])[1]);
  const total = num(chips[0]);
  const parts = chips.slice(1).reduce((a, s) => a + num(s), 0);
  check("요약: 칸 합 = 전체(한 관찰은 한 칸)", total === 2 && parts === total && chips.some((c) => c.startsWith("근접") && num(c) === 1) && chips.some((c) => c.startsWith("충족") && num(c) === 1), chips.join(" / "));
  await page.locator("summary", { hasText: "집계 기준" }).click();
  check("집계 기준(우선순위·근접 정의) 설명", (await page.getByText(/우선순위/).count()) > 0 && (await page.getByText(/추정하지 않음/).count()) > 0);
  // 필터
  await page.locator("[aria-label='관찰 상태 필터'] .chip", { hasText: "근접" }).click();
  const fr = await WL().locator("tbody tr").innerText();
  check("근접 필터: 형성 중 행만", fr.includes("형성 중") && (await WL().locator("tbody tr").count()) === 1, fr.replace(/\s+/g, " ").slice(0, 100));
  // 목록 열: 기법·진행·상태·남은 조건·변화 시각
  const head = await WL().locator("thead").innerText();
  check("목록 열(종목·기법·상태·진행·남은 조건·변화 시각)", ["종목", "기법", "상태", "진행", "남은 조건", "변화 시각"].every((h) => head.includes(h)), head.replace(/\s+/g, " "));
  await page.locator("[aria-label='관찰 상태 필터'] .chip", { hasText: "전체" }).click();
  // 상세: 조건표·상태 이력·이 관찰의 알림·차트
  await WL().locator("tbody tr", { hasText: "결과 추적" }).locator(".rowlink").click();
  const det = page.locator(".side .card").first();
  await det.locator("svg").first().waitFor();
  const dt = await det.innerText();
  check("상세: 차트·조건표·상태 이력·이 관찰의 알림", /상태 이력/.test(dt) && /이 관찰의 알림/.test(dt) && (await det.locator("svg").count()) > 0 && (await det.locator("table").count()) > 0, dt.slice(0, 80).replace(/\n/g, " "));
  // 알림 → 그 날짜·시각으로 이동
  await det.getByRole("button", { name: /시각으로 이동/ }).first().click();
  await page.waitForFunction(() => new URL(location.href).searchParams.get("mode") === "fixed");
  check("알림 누르면 그 날짜·시각(고정 조회)으로 이동", url().searchParams.get("date") === "2026-12-17" && /^09:/.test(url().searchParams.get("t") || ""), url().search);
  await page.goBack();
  await page.waitForFunction(() => !new URL(location.href).searchParams.get("mode"));
  // 종목 장면 차트로 이동 후 돌아오면 같은 행 선택
  await WL().locator("tbody tr", { hasText: "형성 중" }).locator(".rowlink").click();
  const wid = await WL().locator("tbody tr[aria-selected=true]").innerText();
  await page.locator(".side .card").first().getByRole("button", { name: "종목 장면 차트" }).click();
  await page.waitForURL(/\/story/);
  check("종목 장면 차트로 같은 종목·전략 전달", url().searchParams.get("sid") === "builtin:orb_story" && url().searchParams.get("symbol") === "900402", url().search);
  await page.getByRole("button", { name: /돌아가기/ }).first().click();
  await page.waitForURL(/\/watch/);
  await WL().waitFor();
  const back = await WL().locator("tbody tr[aria-selected=true]").innerText().catch(() => "");
  check("돌아오면 원래 관찰 행 다시 선택", back && back === wid, back.replace(/\s+/g, " ").slice(0, 60));
  // 해제 확인 → 되돌리기
  await page.locator(".side .card").first().getByRole("button", { name: "관찰 해제" }).click();
  await page.locator(".side .card").first().getByRole("button", { name: "해제", exact: true }).click();
  await page.getByText(/관찰을 해제했습니다/).waitFor();
  const afterDel = await WL().locator("tbody tr").count();
  await page.getByRole("button", { name: "되돌리기" }).click();
  await page.getByText(/되살렸습니다/).waitFor();
  await page.waitForTimeout(300);
  check("관찰 해제는 확인 후, 되돌리기로 복원", afterDel === 1 && (await WL().locator("tbody tr").count()) === 2);
  // 새로고침 없이 새 알림: 시계를 09:30으로 → 5초 갱신에서 orb_story 충족 알림(09:23)
  await clock("09:30");
  await page.locator(".badge-new").first().waitFor({ timeout: 12000 }).catch(() => {});
  const live = await page.locator("[aria-live=polite]").innerText();
  check("새로고침 없이 새 알림 표시(읽던 행 유지)", (await page.locator(".badge-new").count()) > 0 && live.includes("새 알림") && (await WL().locator("tbody tr[aria-selected=true]").count()) === 1, live);
  // 지연 중 새 충족 알림 없음
  const fulfilled = async () => (await get("/api/alerts")).data.alerts.filter((a) => a.state === "충족").length;
  const nAlerts = await fulfilled();
  const meta0 = await get("/api/meta");
  const other = Object.entries(meta0.data.symbols).find(([k, s]) => s.kind === "stock" && k !== "900402")[0];
  await post("/api/watch", { symbol: other, sid: "builtin:orb5", version: 1 });
  await post("/api/feed", { scenario: "delayed", delay_s: 900 });
  await clock("09:40");
  await page.waitForTimeout(6000);
  const chips2 = await page.locator("[aria-label='관찰 상태 필터'] .chip").allInnerTexts();
  const nAlerts2 = await fulfilled();
  const delayed = chips2.find((c) => c.startsWith("지연"));
  check("지연 중: 지연 칸에 모이고 새 충족 알림 없음", num(delayed || "") === 3 && nAlerts2 === nAlerts, `${chips2.join(" / ")} 알림 ${nAlerts}→${nAlerts2}`);
  await shot("ux03-watch-delayed");
  await post("/api/feed", { scenario: "normal" });
  // 관찰 12개
  const meta = await get("/api/meta");
  const stocks = Object.entries(meta.data.symbols).filter(([, s]) => s.kind === "stock").map(([k]) => k);
  for (const s of stocks.slice(0, 12)) await post("/api/watch", { symbol: s, sid: "builtin:orb5", version: 1 });
  await page.reload();
  await WL().waitFor();
  const t0 = Date.now();
  const c12 = await WL().locator("tbody tr").count();
  const chips3 = await page.locator("[aria-label='관찰 상태 필터'] .chip").allInnerTexts();
  check("관찰 12개 이상: 목록·요약 합계 일치", c12 >= 12 && num(chips3[0]) === c12 && chips3.slice(1).reduce((a, s) => a + num(s), 0) === c12, `${c12}행 ${Date.now() - t0}ms ${chips3.join(" / ")}`);
  await shot("ux03-watch-12");
  await clock("10:30");
});

// ------------------------------------------------------------------ UX-04
S("UX-04", async ({ page, BASE, check, shot, post, get, url }) => {
  await post("/api/clock", { action: "set", t: "10:30" });
  await page.goto(BASE + "/market");
  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  const title = () => page.locator(".card.hero h3, .card.hero .card-title, .card.hero").first().innerText();
  // 선택 없음 → 예시 명시
  await page.goto(BASE + "/story");
  await page.locator(".scenes").waitFor();
  check("선택이 없을 때만 예시를 명시", (await page.getByText("선택한 종목·기법이 없어 예시").count()) === 1);
  // ORB(orb5): 다섯 장면, 현재 판단 = 관찰 판정
  await page.goto(BASE + "/story?symbol=900402&sid=builtin%3Aorb5&v=1");
  await page.locator(".scenes").waitFor();
  const t1 = await title();
  check("요청한 전략으로 그림(ORB 고정 아님): 5분 ORB", t1.includes("5분 ORB") && (await page.getByText("예시").count()) === 0, t1.slice(0, 60));
  const tabs = await page.locator(".scenes [role=tab]").allInnerTexts();
  const sentences = await page.locator(".sentences li").allInnerTexts();
  check("장면 순서: 가격과 기준 → 거래량 → 조건 발생 → 유지·무효화 → 현재 판단", tabs.length === 6 && ["가격과 기준 범위", "거래량 변화", "조건 발생", "유지·무효화", "현재 판단"].every((x, i) => sentences[i]?.startsWith(x)), sentences.map((x) => x.slice(0, 8)).join(" / "));
  const t0 = url().searchParams.get("t");
  await page.getByRole("button", { name: "다음 장면 ▶" }).click();
  const s1 = await page.locator(".scene").innerText();
  check("장면 1: 제목·시각·설명(처음 5분…)", s1.includes("1. 가격과 기준 범위") && s1.includes("처음 5분 동안 10,000원에서 10,300원 사이") && /09:00/.test(s1), s1.slice(0, 90).replace(/\n/g, " "));
  for (let i = 0; i < 4; i++) await page.getByRole("button", { name: "다음 장면 ▶" }).click();
  const s5 = await page.locator(".scene").innerText();
  check("장면 이동은 시장 시계를 바꾸지 않음", url().searchParams.get("t") === t0 && !url().searchParams.get("mode"), url().search);
  await post("/api/watch", { symbol: "900402", sid: "builtin:orb5", version: 1 });
  const mon = await get("/api/monitor");
  const w = mon.data.items.find((x) => x.strategy_id === "builtin:orb5" && x.symbol === "900402");
  check("관찰과 차트의 판정 일치", s5.includes(`'${w.evaluation.status}'`), `차트: ${s5.slice(0, 60).replace(/\n/g, " ")} / 관찰: ${w.evaluation.status}`);
  // 전체 보기에서 수동 층 복원
  await page.getByRole("button", { name: "전체 보기" }).click();
  await page.locator(".layers label", { hasText: "VWAP" }).locator("input").check();
  await page.locator(".layers label", { hasText: "거래량" }).first().locator("input").uncheck();
  await page.locator(".scenes [role=tab]", { hasText: "2" }).click();
  const volOnScene = await page.locator(".layers label", { hasText: "거래량" }).first().locator("input").isChecked();
  await page.getByRole("button", { name: "전체 보기" }).click();
  const restored = (await page.locator(".layers label", { hasText: "VWAP" }).locator("input").isChecked()) && !(await page.locator(".layers label", { hasText: "거래량" }).first().locator("input").isChecked());
  check("장면은 필요한 층만, 전체 보기에서 직접 고른 층 복원", volOnScene && restored);
  await page.locator(".layers label", { hasText: "거래량" }).first().locator("input").check();
  // 시장 시계 이동은 별도
  await page.getByRole("button", { name: "−1분" }).click();
  await page.waitForFunction(() => new URL(location.href).searchParams.get("mode") === "fixed");
  check("시장 시계 이동 = 고정 조회로 기준 시각 변경", url().searchParams.get("t") === "10:29", url().search);
  await page.goto(BASE + "/story?symbol=900402&sid=builtin%3Aorb5&v=1");
  // 표 보기
  await page.getByRole("button", { name: "표로 보기" }).click();
  check("표 보기(차트 대체 표)", (await page.locator("table.tbl:has(caption:text-is('분봉 표')) tbody tr").count()) > 50);
  await page.getByRole("button", { name: "차트로 보기" }).click();
  // 자동 설명
  await page.locator(".story-ctrl select").selectOption("2");
  await page.getByRole("button", { name: "▶ 자동 설명" }).click();
  await page.waitForTimeout(4000);
  const autoScene = await page.locator(".scenes [role=tab][aria-selected=true]").innerText();
  await page.getByRole("button", { name: "■ 정지" }).click();
  check("자동 설명·정지·배속", Number(autoScene) >= 2, `장면 ${autoScene}`);
  await shot("ux04-orb5");
  // 다른 지원 전략
  await page.goto(BASE + "/story?symbol=900402&sid=builtin%3Avwap_cross&v=1");
  await page.locator(".sentences").waitFor();
  const vs = await page.locator(".sentences").innerText();
  check("다른 지원 전략(VWAP 돌파): 자기 조건으로 설명, 없는 단계는 사유", vs.includes("VWAP") && vs.includes("거래량 조건이 없습니다") && !vs.includes("처음 5분"), vs.slice(0, 120).replace(/\n/g, " "));
  // 미지원 전략
  await page.goto(BASE + "/story?symbol=900402&sid=builtin%3Aexec_strength&v=1");
  await page.locator("[role=alert]").first().waitFor();
  const ua = await page.locator("[role=alert]").first().innerText();
  check("미지원 전략: 이유 표시, 예시로 대체하지 않음", ua.includes("예시로 대체하지 않습니다") && (await title()).includes("체결강도"), ua.slice(0, 80));
  await shot("ux04-unsupported", false);
  // 초안: 5분→15분, 2배→2.5배 → 연구소 반영 → 새로고침 유지 → 복원
  await page.goto(BASE + "/story?symbol=900402&sid=builtin%3Aorb5&v=1");
  await page.locator(".filters select").first().waitFor();
  await page.locator(".filters select").first().selectOption("15");
  const rv = page.locator(".filters label", { hasText: "거래량" }).locator("input");
  await rv.fill("2.5");
  await rv.press("Enter");
  await page.getByText("편집 초안").first().waitFor();
  await page.waitForFunction(() => document.querySelector(".sentences")?.textContent?.includes("처음 15분"), null, { timeout: 8000 }).catch(() => {});
  const dn = await page.locator(".notice-warn").first().innerText();
  check("차트에서 바꾸면 초안으로 다시 계산(15분·2.5배)", (await page.locator(".sentences").innerText()).includes("처음 15분") && dn.includes("2→2.5") && dn.includes("5→15"), dn.slice(0, 120));
  await page.getByRole("button", { name: "연구소에서 이 조건으로 수정" }).first().click();
  await page.waitForURL(/\/lab/);
  await page.getByText("종목 장면 차트에서 바꾼 조건").waitFor();
  const labVals = async () => ({
    w: await page.getByLabel("c1 기간(분)").inputValue(),
    v: await page.getByLabel("c2 기준값").inputValue(),
  });
  const lv1 = await labVals();
  check("연구소에 초안 반영(기간 15, 배수 2.5)", lv1.w === "15" && lv1.v === "2.5", JSON.stringify(lv1));
  await page.reload();
  await page.getByText("종목 장면 차트에서 바꾼 조건").waitFor();
  const lv2 = await labVals();
  check("새로고침해도 초안 유지", lv2.w === "15" && lv2.v === "2.5", JSON.stringify(lv2));
  await page.getByRole("button", { name: /돌아가기/ }).first().click().catch(() => page.goBack());
  await page.waitForURL(/\/story/);
  await page.getByText("편집 초안").first().waitFor();
  check("창을 오가도 초안 유실 없음", (await page.locator(".sentences").innerText()).includes("처음 15분"));
  await page.getByRole("button", { name: /저장한 버전으로 복원/ }).first().click();
  await page.waitForFunction(() => document.querySelector(".sentences")?.textContent?.includes("처음 5분"), null, { timeout: 8000 }).catch(() => {});
  check("'저장한 버전으로 복원'은 초안만 지움", (await page.getByText("편집 초안").count()) === 0 && (await page.locator(".sentences").innerText()).includes("처음 5분"));
  // 사용자 전략 v2: 차트 초안 → 연구소 저장 → v2 차트
  const base = (await get("/api/strategy?sid=builtin:orb5")).data.spec;
  const mine = await post("/api/strategy", { name: "내 ORB 시험", spec: base });
  const usid = mine.data.strategy_id;
  await page.goto(BASE + `/story?symbol=900402&sid=${encodeURIComponent(usid)}&v=1`);
  await page.locator(".filters select").first().selectOption("15");
  await page.getByText("편집 초안").first().waitFor();
  await page.getByRole("button", { name: "연구소에서 이 조건으로 수정" }).first().click();
  await page.waitForURL(/\/lab/);
  await page.getByRole("button", { name: /새 버전 저장/ }).click();
  await page.waitForURL(/v=2/);
  await page.getByRole("button", { name: "차트로 확인" }).click();
  await page.waitForURL(/\/story/);
  await page.locator(".sentences").waitFor();
  const v2 = await page.locator(".sentences").innerText();
  check("사용자 전략 v2: 저장 후 차트가 v2·15분, 초안 없음", url().searchParams.get("v") === "2" && v2.includes("처음 15분") && (await page.getByText("편집 초안").count()) === 0, url().search);
  await shot("ux04-user-v2");
});

// ------------------------------------------------------------------ UX-05
S("UX-05", async ({ page, BASE, check, shot, post, get, url }) => {
  await post("/api/clock", { action: "set", t: "10:30" });
  await page.goto(BASE + "/market");
  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  const expertText = async () => {
    await page.getByRole("tab", { name: "직접 입력(JSON)" }).click();   // c08dc13 에서 '전문가(JSON)' → '직접 입력(JSON)'으로 이름 변경
    return JSON.parse(await page.getByLabel("전략 JSON").inputValue());
  };
  // 기법 안내
  await page.goto(BASE + "/lab?sid=builtin%3Aorb5");
  await page.locator(".guide").waitFor();
  const gd = await page.locator(".card.hero").innerText();
  check("안내: 목적·필요 자료·성립 예시·무효 예시·차트로 배우기", ["필요 자료", "성립 예시", "무효 예시"].every((x) => gd.includes(x)) && (await page.getByRole("button", { name: "차트로 배우기" }).count()) === 1, gd.slice(0, 100).replace(/\n/g, " "));
  const main = await page.locator("main").innerText();
  check("검증되지 않은 수익률 표시 없음", !/승률|평균 수익|누적 수익/.test(main) && gd.includes("검증되지 않은 수익률은 표시하지 않습니다"));
  // 기본: 문장 속 입력 → 요약·변경표 실시간
  await page.getByLabel("c2 기준값").fill("2.5");
  await page.locator("ol.summary", { hasText: "2.5배 이상" }).waitFor();
  await page.locator("table:has(caption:text-is('변경표'))").waitFor();
  const dt = await page.locator("table:has(caption:text-is('변경표'))").innerText();
  check("기본 편집 → 자연어 요약·변경표 동시 갱신", dt.includes("조건 c2") && dt.includes("2.5배"), dt.replace(/\s+/g, " ").slice(0, 120));
  await page.locator(".preview svg").first().waitFor();
  check("같은 시점 차트 미리보기", (await page.locator(".preview").innerText()).includes("기준 판단"));
  // 기본 전략은 복사로만 저장
  check("기본 전략: '새 버전 저장' 없음, 복사로 저장", (await page.getByRole("button", { name: /새 버전 저장/ }).count()) === 0 && (await page.getByRole("button", { name: "복사해서 내 전략으로 저장" }).count()) === 1);
  // 고급 → 기본 → 고급: 의미 보존
  await page.getByRole("tab", { name: "고급(구조)" }).click();
  await page.locator(".group-h").first().getByRole("button", { name: "+ 조건" }).click();
  const s1 = await expertText();
  await page.getByRole("tab", { name: "기본(문장)" }).click();
  const basicSents = await page.locator(".basic .sent").count();
  await page.getByRole("tab", { name: "고급(구조)" }).click();
  const s2 = await expertText();
  check("고급→기본→고급 전환 후 초안 동일(추가한 조건 포함)", JSON.stringify(s1) === JSON.stringify(s2) && s1.root.args.length === 3 && basicSents === 3, `조건 ${s1.root.args.length}개, 문장 ${basicSents}개`);
  // 표현할 수 없는 조건(NOT)은 지우지 않음
  const withNot = { ...s2, root: { ...s2.root, args: [...s2.root.args, { op: "NOT", id: "n1", arg: { op: "CMP", id: "n1a", ind: "change_pct", cmp: ">=", value: 10 } }] } };
  await page.getByLabel("전략 JSON").fill(JSON.stringify(withNot, null, 2));
  await page.getByRole("button", { name: "JSON 적용" }).click();
  await page.getByRole("tab", { name: "기본(문장)" }).click();
  const ro = await page.locator(".basic .readonly").count();
  await page.getByRole("tab", { name: "고급(구조)" }).click();
  const s3 = await expertText();
  check("기본에서 표현 못 하는 조건(NOT)은 읽기 전용으로 남고 삭제되지 않음", ro === 1 && JSON.stringify(s3).includes('"op":"NOT"'), `읽기 전용 ${ro}`);
  // 잘못된 JSON은 적용하지 않음
  await page.getByLabel("전략 JSON").fill("{ \"root\": ");
  await page.getByRole("button", { name: "JSON 적용" }).click();
  const je = await page.locator(".fielderr").first().innerText();
  const s4 = JSON.parse(await page.evaluate(() => localStorage.getItem("stockapp.draft.builtin:orb5") || "{}")).spec;
  check("JSON 오류: 위치 안내, 초안 유지", je.includes("적용하지 않았습니다") && JSON.stringify(s4) === JSON.stringify(s3), je.slice(0, 80));
  await page.getByRole("tab", { name: "기본(문장)" }).click();
  await page.getByRole("button", { name: "저장한 버전으로 되돌리기" }).click();
  // 잘못된 단위 → 입력 옆 오류·실행 차단
  const bad = await expertText();
  bad.root.args[1].unit = "%";
  await page.getByLabel("전략 JSON").fill(JSON.stringify(bad, null, 2));
  await page.getByRole("button", { name: "JSON 적용" }).click();
  await page.getByRole("tab", { name: "기본(문장)" }).click();
  await page.locator("#cond-c2 .fielderr").waitFor();
  const fe = await page.locator("#cond-c2 .fielderr").innerText();
  check("잘못된 단위: 입력 옆 오류 + 실행 차단", fe.includes("단위 불일치") && (await page.getByText("실행이 차단됩니다").count()) === 1, fe);
  await page.getByRole("button", { name: "저장한 버전으로 되돌리기" }).click();
  // 논리 모순 vs 데이터 부족 구분, 위치로 이동
  await page.getByRole("tab", { name: "고급(구조)" }).click();
  await page.locator("select", { has: page.locator("option", { hasText: "고르기…" }) }).selectOption({ label: "충돌: 등락 >3% ∧ ≤3%" });
  await page.locator(".issues", { hasText: "논리 모순" }).waitFor();
  const it = await page.locator(".issues").innerText();
  await page.locator(".issues").getByRole("button", { name: "위치로 이동" }).first().click();
  await page.waitForTimeout(300);
  const focusIn = await page.evaluate(() => document.activeElement?.closest("[id^=cond-]")?.id || `${document.activeElement?.tagName}:${document.activeElement?.textContent?.slice(0, 20)}`);
  const runDisabled = await page.getByRole("button", { name: "가상 실험", exact: true }).isDisabled();
  check("논리 모순: 위치 안내·이동·실행 차단", it.includes("논리 모순") && focusIn === "cond-a" && runDisabled, `${focusIn} ${it.replace(/\n/g, " ")} ids=${await page.evaluate(() => [...document.querySelectorAll("[id^=cond-]")].map((e) => e.id).join(","))}`);
  await page.locator("select", { has: page.locator("option", { hasText: "고르기…" }) }).selectOption({ label: "체결강도(실시세만) ∧ 거래 2배" });   // acd0252 에서 예시 이름 변경(합성 모드에는 체결강도 자료 없음)
  await page.locator(".issues", { hasText: "데이터 부족" }).waitFor();
  const it2 = await page.locator(".issues").innerText();
  check("데이터 부족은 논리 모순과 구분해 표시", it2.includes("데이터 부족") && !it2.includes("논리 모순"), it2.replace(/\n/g, " ").slice(0, 100));
  await shot("ux05-lab-issues");
  await page.getByRole("button", { name: "저장한 버전으로 되돌리기" }).click();
  await page.getByRole("tab", { name: "기본(문장)" }).click();
  // 차트에서 넘어온 값 → 저장 → 새로고침 → 복원
  const base = (await get("/api/strategy?sid=builtin:orb5")).data.spec;
  const mine = await post("/api/strategy", { name: "연구소 시험", spec: base });
  const usid = encodeURIComponent(mine.data.strategy_id);
  await page.goto(BASE + `/story?symbol=900402&sid=${usid}&v=1`);
  await page.locator(".filters select").first().selectOption("15");
  await page.getByText("편집 초안").first().waitFor();
  await page.getByRole("button", { name: "연구소에서 이 조건으로 수정" }).first().click();
  await page.waitForURL(/\/lab/);
  await page.getByLabel("c1 기간(분)").waitFor();
  check("차트에서 넘어온 값(15분) 표시", (await page.getByLabel("c1 기간(분)").inputValue()) === "15");
  await page.getByRole("button", { name: "새 버전 저장(v2)" }).click();
  await page.waitForURL(/v=2/);
  await page.getByText("새 버전 v2").waitFor();
  await page.waitForFunction(() => { const b = [...document.querySelectorAll("button")].find((x) => x.textContent === "가상 실험"); return b && !b.disabled; }, null, { timeout: 8000 }).catch(() => {});
  check("저장 후 실험·일괄 검증·관찰로 이어짐", !(await page.getByRole("button", { name: "가상 실험", exact: true }).isDisabled()) && !(await page.getByRole("button", { name: "종목에 관찰 등록" }).isDisabled()));
  await page.reload();
  await page.getByLabel("c1 기간(분)").waitFor();
  const afterReload = await page.getByLabel("c1 기간(분)").inputValue();
  await page.locator("table:has(caption:text-is('버전 목록')) tr", { hasText: "v1" }).getByRole("button", { name: "복원" }).click();
  await page.waitForURL(/v=3/);
  await page.getByLabel("c1 기간(분)").waitFor();
  const v3 = await page.getByLabel("c1 기간(분)").inputValue();
  await page.locator("table:has(caption:text-is('버전 목록')) tr", { hasText: "v2" }).getByRole("button", { name: "열기" }).click();
  await page.waitForURL(/v=2/);
  await page.waitForFunction(() => document.querySelector("[aria-label='c1 기간(분)']")?.value === "15", null, { timeout: 5000 }).catch(() => {});
  const v2 = await page.getByLabel("c1 기간(분)").inputValue();
  check("저장·새로고침·복원 후에도 값 유지(v2=15, 복원 v3=5)", afterReload === "15" && v3 === "5" && v2 === "15", `${afterReload}/${v3}/${v2}`);
  // 동시 편집 충돌: 다른 창에서 먼저 저장 → 이 창 저장 거부, 초안 보존
  await page.goto(BASE + `/lab?sid=${usid}&v=3`);
  await page.getByLabel("c2 기준값").fill("3");
  await post("/api/strategy/version", { sid: mine.data.strategy_id, spec: { ...base, exit: { ...base.exit, stop_pct: -1.5 } }, base_version: 3 });
  await page.getByRole("button", { name: /새 버전 저장/ }).click();
  await page.getByText(/동시 편집 충돌/).waitFor();
  const kept = JSON.parse(await page.evaluate((k) => localStorage.getItem(k) || "{}", `stockapp.draft.${mine.data.strategy_id}`));
  check("동시 편집 충돌: 저장 거부·안내, 초안 보존", kept?.spec?.root?.args?.[1]?.value === 3 && (await page.getByRole("button", { name: "최신 버전 열기" }).count()) === 1);
  await shot("ux05-conflict", false);
  // 미저장 이탈 후 복귀: 초안 유지
  await page.goto(BASE + "/market");
  await page.goto(BASE + `/lab?sid=${usid}&v=3`);
  await page.getByText("저장하지 않은 편집 초안").waitFor();
  check("미저장 상태로 화면을 떠났다 돌아와도 초안 유지", (await page.getByLabel("c2 기준값").inputValue()) === "3");
  await page.getByRole("button", { name: "저장한 버전으로 되돌리기" }).click();
  await shot("ux05-lab");
});

// ------------------------------------------------------------------ UX-06
S("UX-06", async ({ page, BASE, check, shot, post, get, url }) => {
  await post("/api/clock", { action: "set", t: "10:30" });
  await page.goto(BASE + "/market");
  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  const TT = () => page.locator("table.tbl:has(caption:text-is('거래 내역'))");
  // 설정: 종목·기법·기간·자금 먼저, 비용·유동성은 펼침
  await page.goto(BASE + "/experiment?sid=builtin%3Avwap_cross&v=1&symbol=900402");
  await page.getByRole("button", { name: "실험 실행" }).waitFor();
  const open0 = await page.locator("details.more").evaluate((d) => d.open);
  const sum0 = await page.locator("details.more summary").innerText();
  check("설정: 종목·기법·기간·자금 먼저, 비용·유동성은 펼치는 설정", !open0 && sum0.includes("수수료") && (await page.getByLabel(/거래당 투입 금액/).isVisible()), sum0);
  // 결과 순서
  await page.getByRole("button", { name: "실험 실행" }).click();
  await page.getByText("1. 표본").waitFor({ timeout: 30000 });
  const heads = await page.locator(".report h4").allInnerTexts();
  check("결과 순서: 표본 → 비용 전후 → 최대 손실 → 한계와 근거", heads.join("|") === "1. 표본|2. 비용 전후 성과|3. 최대 손실|4. 한계와 근거", heads.join(" / "));
  const rep = await page.locator(".report").innerText();
  check("신호·체결·미체결 표시, 자본 배분 정의 시 자산 곡선", /신호\s*31건/.test(rep) && rep.includes("미체결") && (await page.locator("figure.eq svg").count()) === 1, rep.slice(0, 80).replace(/\n/g, " "));
  await shot("ux06-experiment");
  // 중간 거래 → 신호 차트 → 돌아오면 같은 행
  const rows = TT().locator("tbody tr");
  await rows.nth(9).locator(".rowlink").click();
  const keyText = await rows.nth(9).innerText();
  await page.getByRole("button", { name: /신호 확정 .* 시점 차트/ }).click();
  await page.waitForURL(/\/story/);
  await page.locator(".scenes").waitFor();
  const st = url().searchParams;
  check("중간 거래 → 신호 시점 차트(그 날짜·시각 고정)", st.get("mode") === "fixed" && st.get("date") === "2026-12-04" && (st.get("t") || "").startsWith("13:4") && st.get("sid") === "builtin:vwap_cross", url().search);
  await page.getByRole("button", { name: /\(으\)로 돌아가기/ }).first().click();
  await page.waitForURL(/\/experiment/);
  await TT().waitFor();
  const back1 = await TT().locator("tbody tr[aria-selected=true]").innerText().catch(() => "");
  check("돌아오면 같은 실험·같은 행 선택", back1 === keyText, back1.replace(/\s+/g, " ").slice(0, 60));
  // 신호 시점 재생: 모의훈련은 미래 숨김, 전체 복기는 구분 표시, 사전 노출 표시
  await page.getByRole("button", { name: /신호 확정 .* 시점 재생/ }).click();
  await page.waitForURL(/\/replay/);
  await page.getByText("그 시점 후보").waitFor();
  const futT = await page.locator(".eventstrip .ev.future").count();
  const tr = await page.locator(".seg-r [aria-checked=true]").innerText();
  check("재생 기본=모의훈련, 이후 사건 숨김", tr === "모의훈련" && futT === 0 && url().searchParams.get("mode") === "replay", `미래 ${futT}`);
  await page.getByRole("radio", { name: "전체 복기" }).click();
  await page.locator(".eventstrip .ev.future").first().waitFor({ timeout: 8000 }).catch(() => {});
  const futR = await page.locator(".eventstrip .ev.future").count();
  check("전체 복기: 이후 사건을 '이후'로 구분 표시", futR > 0 && (await page.getByText("이 시각 이후 사건도 보입니다").count()) === 1, `이후 ${futR}`);
  await page.getByRole("radio", { name: "모의훈련" }).click();
  await page.getByText("사전 노출").waitFor();
  check("모의훈련으로 돌아오면 사전 노출 사실 표시·미래 다시 숨김", (await page.locator(".eventstrip .ev.future").count()) === 0);
  await shot("ux06-replay-exposed", false);
  await page.getByRole("button", { name: /\(으\)로 돌아가기/ }).first().click();
  await page.waitForURL(/\/experiment/);
  await TT().waitFor();
  check("재생에서 돌아와도 같은 행", (await TT().locator("tbody tr[aria-selected=true]").innerText().catch(() => "")) === keyText);
  // 거래 1건: 승률 강조 안 함 / 거래 없음
  await page.goto(BASE + "/experiment?sid=builtin%3Aorb5&v=1&symbol=900402");
  await page.getByRole("button", { name: "실험 실행" }).click();
  await page.locator(".card.hero", { hasText: "builtin:orb5" }).waitFor({ timeout: 30000 });
  const r1 = await page.locator(".report").innerText();
  check("거래 1건: 승률 표시 안 함·결론 없음 안내", r1.includes("거래 0~1건은 승률을 보여주지 않습니다") && r1.includes("결론 없음"), r1.slice(0, 100).replace(/\n/g, " "));
  await page.getByLabel("시작일").selectOption("2026-12-01");
  await page.getByLabel("종료일").selectOption("2026-12-01");
  await page.getByRole("button", { name: "실험 실행" }).click();
  await page.getByText("체결된 거래가 없어 성과가 없습니다").waitFor({ timeout: 30000 });
  check("거래 없음: 성과 대신 안내", (await page.getByText("거래 없음 — 이 기간에 신호가 없었습니다").count()) === 1);
  // 일괄 검증: 탭, 버전 비교(조건 차이·같은 기준), 기준 다른 비교, 사례→차트→복귀
  const base = (await get("/api/strategy?sid=builtin:orb5")).data.spec;
  const mine = await post("/api/strategy", { name: "비교 시험", spec: base });
  const usid = mine.data.strategy_id;
  const s2 = JSON.parse(JSON.stringify(base));
  s2.root.args[1].value = 1.5;
  await post("/api/strategy/version", { sid: usid, spec: s2, base_version: 1 });
  await page.goto(BASE + `/batch?sid=${encodeURIComponent(usid)}&v=2`);
  await page.getByRole("button", { name: "일괄 검증 실행" }).click();
  await page.getByRole("tab", { name: "전략 비교" }).waitFor({ timeout: 60000 });
  const tabs = await page.locator("[aria-label='일괄 검증 보기'] [role=tab]").allInnerTexts();
  check("일괄 검증 탭: 요약·전략 비교·시장·시간대별·사례·상세", tabs.join("|") === "요약|전략 비교|시장·시간대별|사례|상세", tabs.join(" / "));
  check("요약: 개발·검증 구간 분리, 표본 부족 안내", (await page.getByRole("heading", { name: "개발 구간" }).count()) === 1 && (await page.getByText(/결론을 내리지 않습니다|승률을 계산하지 않습니다|성과를 말할 수 없습니다/).count()) > 0);
  await page.getByRole("tab", { name: "전략 비교" }).click();
  await page.getByLabel("비교할 버전").selectOption("1");
  await page.locator(".compare").waitFor({ timeout: 60000 });
  const cv = await page.locator(".compare").innerText();
  check("두 버전 비교: 같은 기준·조건 차이(배수 1.5↔2.0)·개발/검증 분리", cv.includes("같은 기준") && cv.includes("조건 c2") && cv.includes("1.5배") && /2(\.0)?배/.test(cv) && cv.includes("개발") && cv.includes("검증"), cv.replace(/\s+/g, " ").slice(80, 400));
  // 기준이 다른 실행
  const other = await post("/api/batch", { sid: usid, version: 1, date_from: "2026-12-05", date_to: "2026-12-17", split_date: "2026-12-12" });
  await page.reload();
  await page.getByRole("tab", { name: "전략 비교" }).click();
  await page.getByLabel("비교할 지난 실행").selectOption(String(other.data.run_id));
  await page.getByText("기준이 달라").waitFor({ timeout: 30000 });
  const bd = await page.locator("table.tbl:has(caption:text-is('기준 차이'))").innerText();
  check("기준이 다른 비교: 경고와 기준 차이 표", bd.includes("date_from") && bd.includes("split_date"), bd.replace(/\s+/g, " ").slice(0, 100));
  await shot("ux06-batch-compare");
  await page.getByRole("tab", { name: "사례" }).click();
  const caseRow = page.locator("table.tbl:has(caption:text-is('비용 후 상위')) tbody tr").first();
  await caseRow.locator(".rowlink").click();
  const ck = await caseRow.innerText();
  await page.getByRole("button", { name: /신호 확정 .* 시점 차트/ }).click();
  await page.waitForURL(/\/story/);
  await page.getByRole("button", { name: /\(으\)로 돌아가기/ }).first().click();
  await page.waitForURL(/\/batch/);
  await page.locator("table.tbl:has(caption:text-is('비용 후 상위'))").waitFor();
  const sel2 = await page.locator("table.tbl:has(caption:text-is('비용 후 상위')) tbody tr[aria-selected=true]").innerText().catch(() => "");
  check("일괄 사례 → 차트 → 돌아오면 같은 탭·같은 행", sel2 === ck && (await page.locator("[aria-label='일괄 검증 보기'] [aria-selected=true]").innerText()) === "사례", sel2.replace(/\s+/g, " ").slice(0, 60));
  await shot("ux06-batch-cases");
});

// ------------------------------------------------------------------ UX-07
S("UX-07", async ({ page, BASE, check, shot, post, get, url }) => {
  await post("/api/feed", { scenario: "normal" });
  await post("/api/clock", { action: "set", t: "10:30" });
  const q = "?theme=T04&symbol=900402&sid=builtin%3Aorb5&v=1";
  const pages = ["/market", "/theme", "/symbol", "/watch", "/story", "/lab", "/experiment", "/replay", "/batch", "/ops"];
  // 관찰 하나 준비(모바일 목록 확인용)
  const mon = await get("/api/monitor");
  if (!mon.data.items.length) await post("/api/watch", { symbol: "900402", sid: "builtin:orb5", version: 1 });

  // 1. 폭 360/390/768/1440: 페이지 가로 넘침 없음, 고정 상단 높이, 메뉴 접근
  for (const w of [360, 390, 768, 1440]) {
    await page.setViewportSize({ width: w, height: w < 800 ? 780 : 900 });
    const bad = [];
    let topMax = 0;
    for (const p of pages) {
      await page.goto(BASE + p + q);
      await page.waitForLoadState("networkidle");
      const m = await page.evaluate(() => ({
        sw: document.documentElement.scrollWidth, iw: window.innerWidth,
        top: document.querySelector(".topbar")?.getBoundingClientRect().height || 0,
        wide: [...document.querySelectorAll("body *")].filter((e) => e.getBoundingClientRect().right > innerWidth + 1 && !e.closest(".tablewrap") && getComputedStyle(e.parentElement).overflowX === "visible")
          .slice(0, 3).map((e) => `${e.tagName}.${e.className}`.slice(0, 50)),
      }));
      topMax = Math.max(topMax, m.top);
      if (m.sw > m.iw + 1) bad.push(`${p}(${m.sw}) ${m.wide.join(" ")}`);
      const navOk = w <= 860 ? await page.locator(".menu-btn").isVisible() : (await page.locator("nav.areas").isVisible()) && (await page.locator("nav.snav").isVisible());
      if (!navOk) bad.push(`${p}:메뉴`);
    }
    const vh = w < 800 ? 780 : 900;
    check(`폭 ${w}: 10개 화면 가로 넘침 없음·메뉴 접근 가능`, bad.length === 0, bad.join(", "));
    check(`폭 ${w}: 고정 상단 높이가 화면의 35% 이하`, topMax <= vh * 0.35, `${Math.round(topMax)}px`);
  }

  // 2. 표 가로 스크롤은 표 내부로 한정(360)
  await page.setViewportSize({ width: 360, height: 780 });
  await page.goto(BASE + "/theme" + q);
  await page.getByRole("heading", { name: "구성 종목", exact: true }).waitFor();
  const tw = await page.evaluate(() => [...document.querySelectorAll("table.tbl")].map((t) => {
    const p = t.parentElement; const cs = getComputedStyle(p);
    return { wide: t.scrollWidth > p.clientWidth + 1, ox: cs.overflowX };
  }));
  check("360: 넓은 표는 표 상자 안에서만 가로 스크롤", tw.every((t) => !t.wide || t.ox === "auto" || t.ox === "scroll") && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), JSON.stringify(tw.slice(0, 4)));
  await shot("ux07-360-theme");

  // 3. 메뉴 드로어: 열면 첫 링크 포커스, Esc 닫기, 메뉴 버튼으로 포커스 복귀
  await page.setViewportSize({ width: 390, height: 780 });
  await page.goto(BASE + "/market" + q);
  await page.locator(".menu-btn").click();
  await page.locator("nav.snav.drawer").waitFor();
  const f1 = await page.evaluate(() => document.activeElement?.closest("nav.snav") !== null);
  await shot("ux07-390-drawer", false);
  await page.keyboard.press("Escape");
  await page.waitForTimeout(150);
  const closed = (await page.locator("nav.snav.drawer").count()) === 0;
  const back = await page.evaluate(() => document.activeElement?.classList.contains("menu-btn"));
  check("모바일 메뉴: 열면 메뉴 안으로 포커스, Esc로 닫고 메뉴 버튼으로 복귀", f1 && closed && back, JSON.stringify({ f1, closed, back }));
  await page.locator(".menu-btn").click();
  await page.locator("nav.snav.drawer a", { hasText: "실시간 관찰" }).click();
  await page.waitForURL(/\/watch/);
  await page.waitForTimeout(200);
  check("모바일 메뉴: 이동하면 자동으로 닫힘", (await page.locator("nav.snav.drawer").count()) === 0);

  // 4. 모바일 관찰 목록: 상태·다음 조건 먼저, 상세는 별도 패널(시트)
  await page.locator("ul.wlist button").first().waitFor();
  const item = await page.locator("ul.wlist button").first().innerText();
  const tableHidden = (await page.locator("table.tbl:has(caption:text-is('관찰 목록'))").count()) === 0;
  check("390 관찰: 표 대신 목록, 항목에 상태와 '다음:' 조건", tableHidden && /다음:/.test(item), item.replace(/\n/g, " / "));
  await shot("ux07-390-watch", false);
  await page.locator("ul.wlist button").first().click();
  const sheet = page.locator(".sheet[role=dialog]");
  await sheet.waitFor();
  const modal = await sheet.getAttribute("aria-modal");
  await shot("ux07-390-watch-sheet", false);
  await page.keyboard.press("Escape");
  await page.waitForTimeout(150);
  const sheetGone = (await sheet.count()) === 0;
  const fb = await page.evaluate(() => !!document.activeElement?.closest("ul.wlist"));
  check("관찰 상세 시트: 대화상자(aria-modal), Esc로 닫고 누른 항목으로 포커스 복귀", modal === "true" && sheetGone && fb, JSON.stringify({ modal, sheetGone, fb }));

  // 5. 입력 포커스가 고정 상단에 가리지 않음(390, 연구소)
  await page.goto(BASE + "/lab?sid=builtin%3Aorb_story&v=1");
  const inp = page.getByLabel("2단계 유지(분)");
  await inp.waitFor();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await inp.focus();
  await page.waitForTimeout(200);
  const hid = await page.evaluate(() => {
    const el = document.activeElement; const top = document.querySelector(".topbar").getBoundingClientRect().bottom;
    const r = el.getBoundingClientRect(); return { top: r.top, bar: top, ok: r.top >= top - 1 && r.bottom <= innerHeight };
  });
  check("390 연구소: 포커스한 입력이 고정 상단에 가리지 않음", hid.ok, JSON.stringify(hid));

  // 6. 데스크톱: 클릭 가능한 행은 버튼, 상태는 글자로도 구분, 차트 대체 표
  await page.setViewportSize({ width: 1440, height: 900 });
  const noBtn = [];
  for (const p of ["/market", "/theme", "/symbol", "/watch", "/batch"]) {
    await page.goto(BASE + p + q);
    await page.waitForLoadState("networkidle");
    const n = await page.evaluate(() => [...document.querySelectorAll("tr.click")].filter((tr) => !tr.querySelector("button, a")).length);
    if (n) noBtn.push(`${p}:${n}`);
  }
  check("클릭 가능한 행마다 실제 버튼(키보드로 선택 가능)", noBtn.length === 0, noBtn.join(", "));
  await page.goto(BASE + "/watch" + q);
  await page.locator("table.tbl:has(caption:text-is('관찰 목록')) .rowlink").first().click();
  const pills = await page.evaluate(() => [...document.querySelectorAll(".pill")].filter((p) => !p.textContent.trim()).length);
  check("상태 표시(.pill)는 모두 글자를 가짐(색만으로 구분하지 않음)", pills === 0, `빈 표시 ${pills}`);
  const alt = page.locator("details.chart-table").first();
  if (await alt.count()) {
    await alt.locator("summary").click();
    const rows = await alt.locator("tbody tr").count();
    check("차트 대체 표: '표로 보기'로 같은 값을 표로 확인", rows > 0, `${rows}행`);
  } else check("차트 대체 표: '표로 보기'로 같은 값을 표로 확인", false, "대체 표 없음");
  // 자동 갱신이 읽던 위치를 빼앗지 않음
  await post("/api/clock", { action: "resume" });
  await page.evaluate(() => window.scrollTo(0, 600));
  const y0 = await page.evaluate(() => scrollY);
  await page.waitForTimeout(6500);
  const y1 = await page.evaluate(() => scrollY);
  await post("/api/clock", { action: "pause" });
  check("자동 갱신 중에도 스크롤 위치 유지", y0 > 0 && Math.abs(y1 - y0) < 4, `${y0} → ${y1}`);
  await post("/api/clock", { action: "set", t: "10:30" });

  // 7. 전체 흐름: 시장→테마→종목→관찰→차트→기법 수정·저장→실험→거래 재생→일괄 비교→복귀
  await page.goto(BASE + "/market");
  await page.locator("tr.click", { hasText: "조선" }).first().locator(".rowlink").click();
  await page.waitForURL(/\/theme/);
  await page.locator("tr.click", { hasText: "합성조선B" }).first().locator(".rowlink").click();
  await page.waitForURL(/symbol=900402/);
  await page.getByRole("button", { name: /관찰 등록 ·/ }).click();
  await page.getByText(/관찰 등록:|이미 관찰 중입니다/).first().waitFor();
  await page.locator("nav.snav a", { hasText: "실시간 관찰" }).click();
  await page.waitForURL(/\/watch/);
  const flow = ["시장", "테마", "종목", "관찰"];
  await page.goto(BASE + "/story" + url().search.replace(/sid=[^&]*/, "sid=builtin%3Aorb_story"));
  await page.getByText("한 장면씩 보기").waitFor();
  flow.push("차트");
  await page.getByRole("button", { name: /^연구소에서/ }).first().click();
  await page.waitForURL(/\/lab/);
  await page.getByLabel("2단계 유지(분)").fill("7");
  await page.getByRole("button", { name: "복사해서 내 전략으로 저장" }).click();
  await page.waitForURL(/sid=user/);
  const sid = url().searchParams.get("sid");
  flow.push("기법 저장");
  await page.getByLabel("2단계 유지(분)").fill("6");
  await page.getByRole("button", { name: /새 버전 저장/ }).click();
  await page.waitForURL(/v=2/);
  await page.getByRole("button", { name: "가상 실험", exact: true }).click();
  await page.waitForURL(/\/experiment/);
  await page.getByRole("button", { name: "실험 실행" }).click();
  await page.getByText("1. 표본").waitFor({ timeout: 60000 });
  flow.push("실험");
  // 새로고침해도 결과·맥락 유지
  await page.reload();
  await page.getByText("1. 표본").waitFor({ timeout: 30000 });
  check("실험 결과 화면 새로고침 후 같은 전략·결과 유지", url().searchParams.get("sid") === sid && (await page.locator(".card.hero").first().innerText()).includes(sid), page.url());
  const tr = page.locator("table:has(caption:text-is('거래 내역')) .rowlink").first();
  if (await tr.count()) {
    await tr.click();
    await page.getByRole("button", { name: /시점 재생/ }).first().click();
    await page.waitForURL(/\/replay/);
    await page.getByText("그 시점 후보").waitFor();
    flow.push("거래 재생");
    // 뒤로 가기 → 실험 결과 복귀
    await page.goBack();
    await page.waitForURL(/\/experiment/);
    await page.getByText("1. 표본").waitFor({ timeout: 30000 });
    check("브라우저 뒤로 가기: 재생 → 실험 결과로 복귀", true);
  } else flow.push("거래 없음(재생 생략)");
  await page.goto(BASE + `/batch?sid=${encodeURIComponent(sid)}&v=2`);
  await page.getByRole("button", { name: "일괄 검증 실행" }).click();
  await page.locator("[aria-label='일괄 검증 보기']").waitFor({ timeout: 120000 });
  await page.getByRole("tab", { name: "전략 비교" }).click();
  await page.getByLabel("비교할 버전").selectOption("1");
  await page.locator(".compare").waitFor({ timeout: 120000 });
  flow.push("일괄 비교");
  await page.locator("nav.snav a", { hasText: "시장 현황" }).first().click();
  await page.waitForURL((u) => u.pathname === "/market");
  await page.goBack();
  await page.waitForURL(/\/batch/);
  await page.locator("[aria-label='일괄 검증 보기'] [aria-selected=true]").waitFor({ timeout: 30000 });
  const tabNow = await page.locator("[aria-label='일괄 검증 보기'] [aria-selected=true]").innerText();
  flow.push("복귀");
  check("전체 흐름 시장→…→일괄 비교→복귀(같은 탭 유지)", tabNow === "전략 비교" && flow.includes("일괄 비교"), flow.join("→") + ` / 탭 ${tabNow}`);
  await shot("ux07-flow-batch");

  // 8. 느린 응답·오류·빈 자료
  await page.route("**/api/market?**", async (r) => { await sleep(2500); await r.continue(); });
  await page.goto(BASE + "/market");
  const loadingShown = await page.getByText("불러오는 중…").first().isVisible().catch(() => false);
  await page.locator(".lede").first().waitFor({ timeout: 15000 });
  check("느린 응답: '불러오는 중…' 표시 뒤 내용 표시", loadingShown);
  await page.unroute("**/api/market?**");
  let fail = true;
  globalThis.__uxExpect500 = true;
  await page.route("**/api/market?**", (r) => (fail ? r.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "시험용 오류" }) }) : r.continue()));
  await page.goto(BASE + "/market");
  await page.locator(".errorbox").waitFor();
  const eb = await page.locator(".errorbox").innerText();
  await shot("ux07-error", false);
  fail = false;
  await page.locator(".errorbox").getByRole("button", { name: "다시 시도" }).click();
  await page.locator(".lede").first().waitFor({ timeout: 15000 });
  check("오류: 오류 내용·'다시 시도' 표시, 다시 시도하면 복구", eb.includes("서버 오류") || eb.includes("500"), eb.replace(/\n/g, " ").slice(0, 120));
  await page.unroute("**/api/market?**");
  globalThis.__uxExpect500 = false;
  await post("/api/feed", { scenario: "empty" });
  await page.goto(BASE + "/market");
  await page.getByText(/값을 0으로 채우지 않/).first().waitFor({ timeout: 15000 });
  check("빈 자료: 0으로 채우지 않고 빈 안내", true);
  await shot("ux07-empty", false);

  // 9. 지연·끊김·재연결
  const feedState = async () => (await page.locator(".feedbox .pill").first().innerText()).trim();
  await post("/api/feed", { scenario: "delayed" });
  await page.goto(BASE + "/watch");
  await page.waitForFunction(() => /지연/.test(document.querySelector(".feedbox .pill")?.textContent || ""), null, { timeout: 15000 });
  const helpD = await page.locator(".topbar").innerText();
  check("지연: 상단에 '지연'과 판단 보류 안내", helpD.includes("보류"), (await feedState()));
  await post("/api/feed", { scenario: "disconnected" });
  await page.waitForFunction(() => /끊김/.test(document.querySelector(".feedbox .pill")?.textContent || ""), null, { timeout: 20000 });
  check("끊김: 상단에 '끊김'과 채우지 않음 안내", (await page.locator(".topbar").innerText()).includes("채우지 않고"), await feedState());
  await shot("ux07-disconnected", false);
  await post("/api/feed", { scenario: "normal" });
  await page.waitForFunction(() => /정상/.test(document.querySelector(".feedbox .pill")?.textContent || ""), null, { timeout: 20000 });
  check("재연결: 정상으로 돌아오고 경고 사라짐", !(await page.locator(".topbar").innerText()).includes("채우지 않고"), await feedState());

  // 10. 운영·설정: 일반/진단/백업·복원/시험용 장애 분리
  await page.goto(BASE + "/ops");
  await page.locator("#ops-fault").waitFor();
  const hs = await page.locator("h2.ops-h").allInnerTexts();
  const faultTxt = await page.locator("#ops-fault").innerText();
  const genTxt = await page.locator("#ops-general").innerText();
  // 이후 단계에서 데이터 공급처·매크로·야후·DB 보기 구역이 추가됐다(구역 수 4 고정 대신 필수 구역이 각각 따로 있고 시험용 장애가 맨 끝인지 본다)
  const ids = await page.locator("section[id^='ops-'] > h2.ops-h").evaluateAll((els) => els.map((e) => e.parentElement.id));
  const need = ["ops-general", "ops-diag", "ops-backup", "ops-fault"];
  check("운영·설정: 일반 설정·진단·백업·복원·시험용 장애 설정 구역 분리",
    need.every((x) => ids.filter((i) => i === x).length === 1) && ids[ids.length - 1] === "ops-fault" && hs[hs.length - 1].startsWith("시험용 장애 설정")
      && ids.indexOf("ops-general") < ids.indexOf("ops-diag") && faultTxt.includes("숫자 바꿈") && !genTxt.includes("피드 장면"), ids.join(" / "));
  await page.getByLabel("시험용 피드 장면").selectOption("delayed");
  await page.waitForFunction(() => /지연/.test(document.querySelector(".feedbox .pill")?.textContent || ""), null, { timeout: 15000 });
  await page.getByLabel("시험용 피드 장면").selectOption("normal");
  check("시험용 장애 설정에서 피드 장면 바꾸면 상단 상태 반영", true);
  await page.getByRole("button", { name: "지금 백업" }).click();
  await page.getByText(/sha256/).waitFor();
  check("백업 실행·복원 명령 안내 유지", (await page.locator("#ops-backup").innerText()).includes("stockapp restore"));
  await shot("ux07-ops");
  // 모바일·데스크톱 대표 화면
  for (const [w, h, n] of [[390, 780, "m"], [1440, 900, "d"]]) {
    await page.setViewportSize({ width: w, height: h });
    for (const p of ["/market", "/symbol", "/story", "/lab"]) {
      await page.goto(BASE + p + q);
      await page.waitForLoadState("networkidle");
      await shot(`ux07-${n}${p === "/market" ? "-market" : p.replace("/", "-")}`, false);
    }
  }
});
