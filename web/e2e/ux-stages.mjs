// UX 단계별 완료 기준 시나리오. ux.mjs가 차례로 실행한다.
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const overlap = (a, b) => a && b && !(a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y);

export const STAGES = [];
const S = (name, fn) => STAGES.push([name, fn]);

// ------------------------------------------------------------------ UX-01
S("UX-01", async ({ page, BASE, check, shot, post, url }) => {
  const paths = ["/", "/theme", "/symbol", "/watch", "/story", "/lab", "/experiment", "/replay", "/batch", "/ops"];
  const q = "?theme=T04&symbol=900402&sid=builtin%3Aorb5&v=1";
  for (const p of paths) {
    await page.goto(BASE + p + q);
    await page.waitForLoadState("networkidle");
    await page.reload();
    await page.waitForLoadState("networkidle");
    const u = url();
    const keep = p === "/replay" ? u.searchParams.get("sid") === "builtin:orb5" : u.search.includes("symbol=900402") && u.search.includes("sid=builtin");
    const active = await page.locator("nav.nav a.on, .btn-settings.on").count();
    check(`직접 진입·새로고침 ${p}`, u.pathname === p && keep && active === 1 && (await page.locator(".errorbox").count()) === 0, u.pathname + u.search);
  }
  // 선택 요약: 이름으로 표시, 코드는 상세에서
  await page.goto(BASE + "/symbol" + q);
  await page.locator(".crumbs .crumb").nth(2).waitFor();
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
  const [tb, cr, nav, seg] = [await box(".timebox"), await box(".crumbs"), await box("nav.nav"), await box(".seg")];
  const navVisible = await page.locator("nav.nav a", { hasText: "시뮬레이션" }).isVisible();
  check("긴 전략명이 모드·시각·메뉴를 가리지 않음", !overlap(tb, cr) && !overlap(nav, cr) && seg && navVisible && (await page.locator(".asof-t").isVisible()), JSON.stringify({ tb, cr }));
  await shot("ux01-long-name", false);
  // 자동 재생 20회 후 뒤로 가기 한 번 → 직전 화면
  await page.goto(BASE + "/experiment?sid=builtin%3Aorb5");
  await page.locator("nav.nav a", { hasText: "시뮬레이션" }).waitFor();
  await page.locator("nav.subtabs a", { hasText: "시장 재생" }).click();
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
  await page.goto(BASE + "/?mode=fixed&date=2026-12-16&t=10:00");
  await page.getByRole("button", { name: "현재 시점으로 돌아가기" }).click();
  await sleep(300);
  check("'현재 시점으로 돌아가기' → 실시간", !url().searchParams.get("mode") && (await page.locator(".seg [aria-checked=true]").innerText()) === "실시간");
  // 개발자 도구 분리
  check("장애 주입은 기본 화면에 없음(개발자 도구 안)", (await page.getByLabel("피드 장면").count()) === 0);
  await page.getByRole("button", { name: "개발자 도구" }).click();
  check("개발자 도구 열면 장애 주입·시험 배속", (await page.getByLabel("피드 장면").count()) === 1 && (await page.getByLabel("배속").count()) === 1);
  await page.getByRole("button", { name: "개발자 도구" }).click();
  // 상태별 안내: 빈 자료(장 시작 전)
  await page.goto(BASE + "/?mode=fixed&date=2026-12-17&t=09:00");
  check("장 시작 전: 원인과 복구 행동 안내", (await page.locator(".notice", { hasText: "장 시작 전" }).count()) === 1 && (await page.locator(".notice button", { hasText: "현재 시점으로" }).count()) === 1);
  await post("/api/feed", { scenario: "disconnected" });
  await page.goto(BASE + "/");
  await page.locator(".notice", { hasText: "끊김" }).waitFor();
  check("끊김: 원인과 '다시 확인'", (await page.locator(".notice button", { hasText: "다시 확인" }).count()) === 1);
  await post("/api/feed", { scenario: "normal" });
  await shot("ux01-top", false);
});

// ------------------------------------------------------------------ UX-02
S("UX-02", async ({ page, BASE, check, shot, url, get }) => {
  await page.goto(BASE + "/");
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
  check("돌아가기 버튼 표시", await page.getByRole("button", { name: /오늘의 시장\(으\)로 돌아가기/ }).isVisible());
  await shot("ux02-theme");
  await page.locator(".roles .role button").nth(1).click();
  await page.waitForURL(/\/symbol/);
  check("구성 종목 선택 → 같은 기준 시각의 종목 화면", !!url().searchParams.get("symbol") && !url().searchParams.get("mode"), url().search);
  await page.goto(BASE + "/");
  await page.locator(".tl li button").first().click();
  await page.waitForTimeout(400);
  check("시간표 항목 → 그 시각으로 고정", url().searchParams.get("mode") === "fixed" && /\d\d:\d\d:\d\d/.test(url().searchParams.get("t") || ""), url().search);
  await page.locator(".hero .lede").waitFor();
  await page.getByRole("button", { name: "현재 시점으로 돌아가기" }).click();
  await page.waitForTimeout(300);
  check("현재로 복귀", !url().searchParams.get("mode"));
  check("기존 순위표·정렬 유지", (await page.getByLabel("테마 정렬").count()) === 1 && (await page.locator("table caption", { hasText: "테마 순위" }).count()) === 1);
});
