import { useEffect, useRef, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { api, logout, qs } from "./api";
import { loginNext } from "./loginContext";
import logo from "./logo.svg";
import { themeSwitch, useSel } from "./ctx";
import { useApi, useMeta } from "./hooks";
import { Icon } from "./icons";
import { AREAS, MENU, areaOf, areaTarget, itemOf, menuTabs, screenTitle } from "./menu";
import { AreaTabs, useLayout, useRememberPath, useViewer } from "./SideNav";
import { Pill } from "./ui";
import { bySlug } from "./learn/articles";
import { AlertBell } from "./live";
import { DayOptions } from "./DayOptions";
import { asOf, intradayOr, kstToday, MarketClock } from "./marketclock";
import { josa } from "./words";
import { day } from "./storyparts";

/** 이전 버전 호환: 직접 주소 목록(화면 이름). 메뉴 정의는 menu.ts 한 곳에서 관리한다. */
export const NAV: [string, string][] = MENU.filter((m) => m.status !== "planned").flatMap((m) => menuTabs(m));

const FEED_HELP: Record<string, { cls: string; text: (f: any) => string; action?: "reload" | "now" }> = {
  지연: { cls: "warn", text: (f) => `자료가 ${f.age_s ?? "?"}초 늦게 들어오고 있습니다(허용 ${f.stale_after_s ?? 90}초). 이 동안 판단은 '알 수 없음'으로 두고 새 충족 알림을 보류합니다.`, action: "reload" },
  끊김: { cls: "bad", text: (f) => `수신이 끊겼습니다${f.last_data_kst ? `(마지막 자료 ${f.last_data_kst.slice(11, 16)})` : ""}. 끊긴 뒤의 값은 채우지 않고 비워 둡니다.`, action: "reload" },
  "데이터 없음": { cls: "muted", text: () => "이 날짜·시각에 받은 자료가 없습니다. 값을 0으로 채우지 않습니다.", action: "now" },
  "장 시작 전": { cls: "muted", text: () => "아직 첫 분봉이 완성되지 않았습니다. 09:01 이후 첫 자료가 도착하면 표시합니다.", action: "now" },
};

export function TopBar() {
  const { sel, set, go, link, timeParams, origin, isLive } = useSel();
  const loc = useLocation();
  const v = useViewer();
  const me = v.me;
  const area = areaOf(loc.pathname, v);
  const home = area === "home";
  const solo = !!AREAS.find((a) => a.key === area)?.solo;   // 하위 메뉴가 없는 영역: 메뉴 버튼 대신 대분류를 좁은 화면에서도 바로 보여 준다
  // 신규 데이터 관리 화면(/data/*)만 운영 시각 줄을 쓴다. 기존 운영·설정(/ops)은 시험용 장애 설정·AI 모의가 시장 기준 시각과 상단 수신 상태를 쓰므로 기존 줄을 그대로 둔다.
  const dataArea = (area === "data" && loc.pathname !== "/ops") || loc.pathname === "/data" || loc.pathname.startsWith("/data/");
  const learn = area === "learn";   // 개념 배우기: 시장 자료와 무관하므로 기준 시각을 묻지 않고, 분석에서 들어왔을 때만 출발 시점을 보여 준다
  // 데이터 관리 화면은 시장 기준 시각을 쓰지 않으므로 /api/context 를 부르지 않는다(불필요한 반복 호출 방지)
  const ctxQ = useApi<any>(dataArea || learn ? null : `/api/context${qs(timeParams)}`, { poll: sel.mode === "live" ? 3000 : undefined });
  const c = ctxQ.env?.context;
  const d = ctxQ.data;
  const { drawer, setDrawer } = useLayout();
  useRememberPath();
  // 브라우저 탭 제목: 화면 이름 · 서비스 이름, 합성 자료일 때만 (합성)
  useEffect(() => {
    const screen = screenTitle(loc.pathname) || bySlug(loc.pathname.split("/learn/")[1])?.title || (loc.pathname.startsWith("/stories") ? "시장 이야기" : loc.pathname.startsWith("/data") ? "데이터 관리" : "");
    const syn = origin === "synthetic" ? " (합성)" : "";
    document.title = `${screen ? screen + " · " : ""}이야기가 있는 스톡${syn}`;
  }, [loc.pathname, origin]);
  const [dev, setDev] = useState(() => localStorage.getItem("stockapp.dev") === "1");
  // 펼친 상세(선택 상세 등)는 Esc로 닫고 요약으로 포커스 복귀
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const open = document.querySelector("details.crumb-detail[open]") as HTMLDetailsElement | null;
      if (open) { open.open = false; (open.querySelector("summary") as HTMLElement | null)?.focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  function toggleDev() {
    localStorage.setItem("stockapp.dev", dev ? "0" : "1");
    setDev(!dev);
  }

  const hhmm = c?.as_of_kst?.slice(11, 16) || "09:30";
  const fs = c?.feed;
  const a = asOf(c, sel.mode === "live", origin === "synthetic");
  const adminArea = AREAS.find((x) => x.aside)!;
  const help = fs ? FEED_HELP[fs.state] : null;
  return (
    <header className={`topbar ${solo ? "tb-solo" : ""}`}>
      <div className="tb-row tb-main">
        <div className="brand">
          <NavLink to={link("/home")} className="logo" aria-label="이야기가 있는 스톡 홈"><img src={logo} alt="" width={30} height={30} />이야기가 있는 스톡</NavLink>
          {origin === "synthetic" && (
            <span className="badge-syn" title="모든 자료는 합성(가상)입니다. 실제 시장·실제 종목이 아닙니다.">합성<span className="long"> 자료 · 실제 시장 아님</span></span>
          )}
          {isLive && (
            <span className="badge-live" title="키움 주력·한투 보조 실시세(조회 전용)">실시세</span>
          )}
        </div>
        <AreaTabs className="areas" />
        {!solo && <button id="menu-btn" className="ghost menu-btn" aria-expanded={drawer} aria-controls="side-nav" onClick={() => setDrawer(!drawer)}>
          <Icon name={drawer ? "close" : "menu"} size={16} /> {drawer ? "닫기" : "메뉴"}
        </button>}
        <div className="tb-tools">
          <AlertBell />
          {origin === "synthetic" && (
            <button className={`ghost small-btn ${dev ? "on" : ""}`} aria-pressed={dev} onClick={toggleDev} title="합성 시계·장애 주입(시험용)">개발자 도구</button>
          )}
          {me?.mode === "nuni_id" && me.user && (
            <span className="tb-user" title={`누니 회원 ID ${me.user.sub}`}>
              <span className="lbl">{me.user.nickname}</span>
              <button className="ghost small-btn logout-btn" onClick={() => void logout()}>로그아웃</button>
            </span>
          )}
          {me?.guest && (
            <span className="tb-user" title="로그인 없이 보기: 화면 조회·재생·조건 검사·추세 백테스트는 됩니다. 저장·실험 실행·일괄 검증·운영은 로그인 뒤에 쓸 수 있어요.">
              <span className="pill pill-info">읽기 전용</span>
              <span className="lbl small muted">카카오로 로그인하면 저장·실험 가능</span>
              <a className="ghost small-btn" href={`${me.login_url || "/auth/nuni/login"}?next=${encodeURIComponent(loginNext(loc.pathname + loc.search))}`}>로그인</a>
            </span>
          )}
          {v.admin && <NavLink to={link(areaTarget(adminArea, v))} aria-label={adminArea.label} title="자료 수집·저장·운영 설정(관리자)" className={`btn-settings ${area === adminArea.key ? "on" : ""}`}><Icon name={adminArea.icon} size={16} /><span className="lbl"> {adminArea.label}</span></NavLink>}
          {v.member && !v.admin && <NavLink to={link("/ops")} aria-label="운영·설정" title="운영·설정" className={({ isActive }) => `btn-settings ${isActive ? "on" : ""}`}><Icon name="settings" size={16} /><span className="lbl"> 운영·설정</span></NavLink>}
        </div>
      </div>
      {dataArea ? <OpsTimeRow /> : learn ? <LearnTimeRow /> : <div className="tb-row tb-ctx" aria-label="기준 시각과 자료 상태">
        <div className="timebox">
          {!home && <div className="seg" role="radiogroup" aria-label="기준 시각 모드">
            {([["live", a && !a.open ? "최신" : "실시간"], ["fixed", "시각 고정"], ["replay", "재생"]] as const).map(([m, l]) => (
              <button key={m} role="radio" aria-checked={sel.mode === m} className={sel.mode === m ? "on" : ""}
                onClick={() => {
                  if (m === sel.mode) return;
                  if (m === "live") set({ mode: "live", date: undefined, t: undefined });
                  else if (m === "replay") go("/replay", { mode: "replay", date: sel.date || c?.date || d?.live_date, t: intradayOr(sel.t || hhmm) });
                  else set({ mode: "fixed", date: sel.date || c?.date || d?.live_date, t: sel.t || a?.time || hhmm });
                }}>{l}</button>
            ))}
          </div>}
          <span className="asof" aria-label="기준 시각">
            <span className={`asof-d ${sel.mode !== "live" ? "past" : ""}`}>{a ? day(a.date) : "—"}</span> <b className="asof-t">{a?.time || "—"}</b> <span>{a?.suffix}</span>
            {a && <span className={`pill pill-${a.open ? "info" : "muted"}`} title="장의 어느 때인지 알려 주는 표시입니다">{a.phase}</span>}
            {a?.asked && <span className="small muted">조회 {a.asked}</span>}
            {sel.mode !== "live" && <span className="pill pill-warn" title="과거 시점 화면입니다. 지금 시세가 아닙니다.">{sel.mode === "replay" ? "재생" : "시각 고정"} · 지금 시세 아님</span>}
            {sel.mode === "live" && c?.date && d?.live_date && c.date !== kstToday() && <span className="pill pill-warn" title="오늘 자료가 아직 없어 마지막 거래일을 보여 줍니다">마지막 거래일</span>}
            {!isLive && sel.mode === "live" && d?.clock?.paused && <span className="pill pill-warn" title="개발자 도구에서 합성 시계를 멈춤">시계 멈춤</span>}
          </span>
          {a && <MarketClock a={a} />}
          {!home && sel.mode === "fixed" && (
            <span className="fixed-ctrl">
              <select aria-label="날짜" value={sel.date || ""} onChange={(e) => set({ date: e.target.value })}>
                <DayOptions days={d?.days} past={d?.past_days} />
              </select>
              <input aria-label="시각" type="time" step={60} min="09:00" max="15:40" value={(sel.t || "09:30").slice(0, 5)} onChange={(e) => e.target.value && set({ t: e.target.value })} />
            </span>
          )}
          {sel.mode === "replay" && loc.pathname !== "/replay" && <NavLink to={link("/replay")} className="small">재생 조작은 시장 다시보기에서</NavLink>}
          {sel.mode !== "live" && (
            <button className="btn-now" onClick={() => set({ mode: "live", date: undefined, t: undefined })}>현재 시점으로 돌아가기</button>
          )}
        </div>
        <span className="feedbox">
          <span className="feed-lbl">{sel.mode === "live" ? "수신" : "그 시점 자료"}</span> <Pill s={fs?.state} title={fs?.reason} />
          {fs?.last_data_kst && <span className="muted small feed-more"> 마지막 자료 {fs.last_data_kst.slice(11, 16)} 봉까지{fs.state === "지연" || fs.state === "끊김" ? ` · ${fs.age_s}초 늦음` : ""}</span>}
        </span>
        <span className={`small ${c?.scope === "full" ? "muted scope-note" : "warn-text"}`}>관측 범위: {c?.scope_label || "—"}</span>
        {!home && <Breadcrumb />}
      </div>}
      {ctxQ.error && (
        <div className="notice notice-bad" role="alert">
          서버에 연결할 수 없습니다({ctxQ.error.message}). 서버가 켜져 있는지 확인하세요. <button className="ghost" onClick={ctxQ.reload}>다시 시도</button>
        </div>
      )}
      {help && fs && (
        <div className={`notice notice-${help.cls}`} role="status">
          <b>{fs.state}</b> — {help.text(fs)}{" "}
          {help.action === "reload" && <button className="ghost" onClick={() => window.dispatchEvent(new Event("stockapp:refresh"))}>다시 확인</button>}
          {help.action === "now" && sel.mode !== "live" && <button className="ghost" onClick={() => set({ mode: "live", date: undefined, t: undefined })}>현재 시점으로</button>}
        </div>
      )}
      {origin === "synthetic" && dev && <DevTools d={d} c={c} reload={ctxQ.reload} />}
    </header>
  );
}

/** 개념 배우기: 과거 시점을 보다가 들어왔으면 그 시점을 알려 준다. 돌아가기 버튼은 공통 줄(SectionTabs)에 있다. */
function LearnTimeRow() {
  const { sel } = useSel();
  if (sel.mode === "live") return null;
  return <div className="tb-row tb-ctx small muted" aria-label="출발 시점">분석 화면은 {sel.date} {sel.t} {sel.mode === "replay" ? "재생" : "시각 고정"} 상태로 두었습니다. 돌아가면 그 시점에서 이어집니다.</div>;
}

/** 데이터 관리 영역의 상태 줄: 시장 기준 시각 대신 실제 현재 시각(운영 시각). 투자 분석의 재생·시각 고정 상태는 주소에 그대로 남아 돌아가면 이어진다. */
/** 운영 시각: 서버 시각을 처음과 5분마다 한 번 받아(관리자만) 그 사이는 브라우저에서 흘려 보낸다(매초 서버 요청 안 함).
 *  서버 시각을 받지 못하면 브라우저 시계로 표시하고 그렇다고 밝힌다. */
const CLOCK_SYNC_MS = 5 * 60 * 1000;
function OpsTimeRow() {
  const { sel } = useSel();
  const v = useViewer();
  const [now, setNow] = useState(() => Date.now());
  const [off, setOff] = useState<{ ms: number; at: number } | null>(null);
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 15000);
    return () => window.clearInterval(id);
  }, []);
  useEffect(() => {
    if (!v.admin) return;
    let alive = true;
    const sync = () => {
      const t0 = Date.now();
      api<any>("/api/data/clock").then((r) => {
        if (!alive) return;
        const t1 = Date.now();
        setOff({ ms: r.data.now_ms - (t0 + t1) / 2, at: t1 });
        setNow(t1);
      }).catch(() => { if (alive) setOff(null); });
    };
    sync();
    const id = window.setInterval(sync, CLOCK_SYNC_MS);
    return () => { alive = false; window.clearInterval(id); };
  }, [v.admin]);
  const t = now + (off?.ms || 0);
  const k = new Date(t + 9 * 3600e3).toISOString();
  const drift = off ? Math.round(off.ms / 1000) : null;
  return (
    <div className="tb-row tb-ctx tb-ops" aria-label="운영 시각">
      <span className="asof"><span className="feed-lbl">운영 시각</span> <span className="asof-d">{k.slice(0, 10)}</span> <b className="asof-t">{k.slice(11, 16)}</b>{" "}
        <span className="muted small" title={off ? `브라우저 시계와 차이 ${drift}초 · 5분마다 서버 시각에 맞춤` : "서버 시각을 받지 못해 브라우저 시계로 표시"}>
          KST · {off ? `서버 시각${drift && Math.abs(drift) >= 5 ? `(브라우저와 ${drift > 0 ? "+" : ""}${drift}초)` : ""}` : "브라우저 시계"}</span></span>
      <span className="small muted">데이터 관리는 실제 현재 시각 기준입니다. 시장 다시보기·시각 고정을 적용하지 않습니다.</span>
      {sel.mode !== "live" && (
        <span className="pill pill-info" title="투자 분석으로 돌아가면 이어집니다">투자 분석 {sel.mode === "replay" ? "재생" : "시각 고정"} {sel.date || ""} {sel.t || ""} 유지 중</span>
      )}
    </div>
  );
}

/** 테마명 › 종목명 › 전략명 v2. 코드·전체 ID는 상세(펼침)에서. 이름이 길면 줄임표로 줄여 다른 정보를 가리지 않는다. */
/** 선택 이름표 기억: 이름 목록(/api/meta)이 늦게 오거나 그 날짜 목록에 없을 때 코드(550, 000660) 대신 마지막으로 본 이름을 쓴다 */
const NAMES_KEY = "stockapp.names";
function readNames(): Record<string, string> {
  try { return JSON.parse(localStorage.getItem(NAMES_KEY) || "{}"); } catch { return {}; }
}
function keepNames(add: Record<string, string>) {
  try {
    const cur = readNames(), next = { ...cur, ...add };
    if (Object.keys(add).some((k) => cur[k] !== add[k])) localStorage.setItem(NAMES_KEY, JSON.stringify(Object.fromEntries(Object.entries(next).slice(-200))));
  } catch { /* 저장 안 되는 브라우저는 그냥 넘어간다 */ }
}

function Breadcrumb() {
  const { sel, set, go } = useSel();
  const mq = useMeta();
  const meta = mq.data;
  const metaTh = sel.theme ? meta?.themes?.[sel.theme] : undefined;
  const metaSy = sel.symbol ? meta?.symbols?.[sel.symbol]?.name : undefined;
  useEffect(() => { keepNames({ ...(metaTh ? { [`t:${sel.theme}`]: metaTh } : {}), ...(metaSy ? { [`s:${sel.symbol}`]: metaSy } : {}) }); }, [metaTh, metaSy]);
  const known = readNames();
  const wait = !meta && !mq.error;
  const th = sel.theme ? metaTh || known[`t:${sel.theme}`] || (wait ? "테마 이름 불러오는 중" : `테마(${sel.theme})`) : null;
  const sy = sel.symbol ? metaSy || known[`s:${sel.symbol}`] || (wait ? "종목 이름 불러오는 중" : `종목(${sel.symbol})`) : null;
  const st = sel.sid ? meta?.strategies?.find((x: any) => x.strategy_id === sel.sid) : null;
  const stName = sel.sid ? `${st?.name || "전략"}${sel.v ? ` v${sel.v}` : st ? ` (최신 v${st.latest})` : ""}` : null;
  if (!th && !sy && !stName) return <span className="crumbs muted small">선택 없음 · 테마나 종목을 고르면 여기에 이어집니다</span>;
  return (
    <span className="crumbs" aria-label="현재 선택">
      {th && <Crumb label={th} onGo={() => go("/theme")} onX={() => set(themeSwitch(sel, undefined))} kind="테마" />}
      {th && sy && <span className="sep" aria-hidden>›</span>}
      {sy && <Crumb label={sy} onGo={() => go("/symbol")} onX={() => set({ symbol: undefined })} kind="종목" />}
      {(th || sy) && stName && <span className="sep" aria-hidden>›</span>}
      {stName && <Crumb label={stName} onGo={() => go("/lab")} onX={() => set({ sid: undefined, v: undefined })} kind="전략" />}
      <details className="crumb-detail">
        <summary aria-label="선택 상세(코드·ID)">ⓘ</summary>
        <div className="small">
          {sel.theme && <div>테마 ID {sel.theme}</div>}
          {sel.symbol && <div>종목 코드 {sel.symbol}</div>}
          {sel.sid && <div>전략 ID {sel.sid}{sel.v ? ` · 버전 ${sel.v}` : " · 버전 미고정(최신)"}</div>}
          <div className="muted">{meta?.selection_rule}</div>
        </div>
      </details>
    </span>
  );
}

function Crumb({ label, onGo, onX, kind }: { label: string; onGo: () => void; onX: () => void; kind: string }) {
  return (
    <span className="crumb" title={`${kind}: ${label}`}>
      <button className="crumb-l" onClick={onGo}>{label}</button>
      <button className="crumb-x" aria-label={`${kind} ${label} 선택 해제`} title="선택 해제" onClick={onX}>×<span className="long"> 해제</span></button>
    </span>
  );
}

function DevTools({ d, c, reload }: { d: any; c: any; reload: () => void }) {
  const [busy, setBusy] = useState(false);
  async function clock(body: any) {
    setBusy(true);
    try {
      await api("/api/clock", { method: "POST", body });
      reload();
      window.dispatchEvent(new Event("stockapp:refresh"));
    } finally {
      setBusy(false);
    }
  }
  async function feed(scenario: string) {
    await api("/api/feed", { method: "POST", body: { scenario } });
    reload();
    window.dispatchEvent(new Event("stockapp:refresh"));
  }
  return (
    <div className="devtools" role="region" aria-label="개발자 도구">
      <b>개발자 도구</b> <span className="muted small">시험용(합성 시계·장애 주입). 일반 사용에는 필요 없습니다.</span>
      <span className="dt-group">
        합성 시계 <span className="clock">{d?.clock?.now_kst?.slice(11) || "—"}</span>
        {d?.clock?.paused ? (
          <button disabled={busy} onClick={() => clock({ action: "resume" })}>▶ 계속</button>
        ) : (
          <button disabled={busy} onClick={() => clock({ action: "pause" })}>❚❚ 멈춤</button>
        )}
        <label>시험 배속
          <select aria-label="배속" value={String(d?.clock?.speed ?? 1)} onChange={(e) => clock({ action: "speed", speed: Number(e.target.value) })}>
            {[1, 5, 30, 60].map((s) => <option key={s} value={s}>{s}배속</option>)}
          </select>
        </label>
        <label>시계 이동 <input aria-label="합성 시계 이동" type="time" step={60} defaultValue="" onChange={(e) => e.target.value && clock({ action: "set", t: e.target.value })} /></label>
      </span>
      <span className="dt-group">
        <label>장애 주입(피드 장면)
          <select aria-label="피드 장면" value={c?.feed_scenario || "normal"} onChange={(e) => feed(e.target.value)}>
            {Object.entries(d?.feed_scenarios || { normal: "정상" }).map(([k, v]) => <option key={k} value={k}>{String(v)}</option>)}
          </select>
        </label>
      </span>
    </div>
  );
}

export function stepT(t: string, d: number): string {
  const [h, m] = t.split(":").map(Number);
  let x = h * 60 + m + d;
  x = Math.max(9 * 60, Math.min(15 * 60 + 40, x));
  return `${String(Math.floor(x / 60)).padStart(2, "0")}:${String(x % 60).padStart(2, "0")}`;
}

/** 현재 묶음의 하위 화면 탭(같은 맥락 유지) + 돌아가기. 스크롤해도 상단 공통 패널 바로 아래에 붙어 있다. */
export function SectionTabs() {
  const { link, returnTo, goBack, isLive } = useSel();
  const loc = useLocation();
  const m = itemOf(loc.pathname);
  const tabs = m && m.status !== "planned" ? menuTabs(m) : [];
  const barRef = useRef<HTMLDivElement>(null);
  // 상단 공통 패널 높이(--tb-h)와 탭 줄까지 합친 높이(--sticky-top)를 재서 CSS 변수로 둔다.
  // 탭 줄은 --tb-h 아래에 붙고, 테마 목록·앵커 이동(#ops-…)은 --sticky-top 아래로 맞춘다.
  useEffect(() => {
    const head = document.querySelector<HTMLElement>("header.topbar");
    const bar = barRef.current;
    const root = document.documentElement;
    const measure = () => {
      const tb = head ? Math.round(head.getBoundingClientRect().height) : 0;
      const bh = bar ? Math.round(bar.getBoundingClientRect().height) : 0;
      root.style.setProperty("--tb-h", `${tb}px`);
      const mobile = window.matchMedia("(max-width: 768px)").matches;
      root.style.setProperty("--sticky-top", (mobile ? 12 : tb + bh + 12) + "px");
    };
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    if (ro) { if (head) ro.observe(head); if (bar) ro.observe(bar); }
    window.addEventListener("resize", measure);
    return () => { ro?.disconnect(); window.removeEventListener("resize", measure); };
  }, [loc.pathname]);
  return (
    <div className="section-bar" ref={barRef}>
      {m && tabs.length > 1 && (
        <nav className="subtabs" aria-label={`${m.label} 하위 화면`}>
          {tabs.map(([p, l]) => (
            <NavLink key={p} to={link(p)} end className={({ isActive }) => (isActive ? "on" : "")}>{l}</NavLink>
          ))}
        </nav>
      )}
      {m && tabs.length === 1 && m.id !== "ops" && m.id !== "home" && <h1 className="section-title">{tabs[0][1]}</h1>}
      {(!m || m.status === "planned") && /^\/(stories|data)(\/|$)/.test(loc.pathname) && (
        <h1 className="section-title">{m ? m.label : loc.pathname.startsWith("/data") ? "데이터 대시보드" : "시장 이야기 안내"}</h1>
      )}
      {m?.lead && m.status !== "planned" && <p className="section-lead">{m.lead}</p>}
      {loc.pathname === "/ops" && <h1 className="section-title">운영·설정</h1>}
      {loc.pathname === "/ops" && (
        <nav className="ops-nav" aria-label="운영·설정 구역">
          <a href="#ops-general">일반 설정</a>
          <a href="#ops-diag">진단</a>
          <a href="#ops-providers">데이터 공급처 연결</a>
          <a href="#ops-macro">매크로 데이터 연결·추출</a>
          <a href="#ops-yahoo">야후 파이낸스 원자재</a>
          <a href="#ops-db">DB 보기</a>
          <a href="#ops-backup">백업·복원</a>
          {!isLive && <a href="#ops-fault">시험용 장애 설정</a>}
        </nav>
      )}
      {returnTo && <button className="ghost back" onClick={goBack}>← {josa(returnTo.label, "으로", "로")} 돌아가기</button>}
    </div>
  );
}
