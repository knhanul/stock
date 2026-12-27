// 스마트폰 전용 화면(/m). 서버·로그인·계산·원고는 기존 것을 그대로 쓰고 화면만 휴대폰에 맞는 카드로 새로 배치한다.
// - 아래 다섯 탭: 홈 · 시장 이야기 · 종목 찾기 · 관찰 · 개념 배우기. 나머지 분석 화면은 '더보기'와 관련 화면에서 연다. 데이터 관리·운영 설정만 기존 화면으로 연다.
// - PathMap 이 기존 조각 안의 이동(/learn, /symbol …)을 짝이 되는 스마트폰 화면으로 바꾼다.
import { useEffect, useState, type ReactNode } from "react";
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate, useParams } from "react-router-dom";
import { qs, type Json } from "../api";
import { PathMap, useSel } from "../ctx";
import { DayOptions } from "../DayOptions";
import { useApi } from "../hooks";
import { useNewAlerts } from "../live";
import { Icon } from "../icons";
import logo from "../logo.svg";
import { bySlug } from "../learn/articles";
import { MENU } from "../menu";
import { ConceptProvider } from "../learn/Concept";
import { LearnDetail, LearnList } from "../pages/Learn";
import { StoryArchive } from "../pages/StoryArchive";
import { StoryEvents } from "../pages/StoryEvents";
import { StoryCalendar } from "../pages/StoryCalendar";
import { TrendLab } from "../pages/TrendLab";
import { MChart } from "./MChart";
import { MFind, MSymbol } from "./MFind";
import { MHome } from "./MHome";
import { MLab } from "./MLab";
import { MMarket, MTheme } from "./MMarket";
import { MMore } from "./MMore";
import { MReplay } from "./MReplay";
import { MBatch, MExperiment } from "./MSim";
import { MSimilar } from "./MSimilar";
import { MStory } from "./MStory";
import { MWatch, MWatchOne } from "./MWatch";
import { Recap } from "../pages/Recap";
import { asOf, asOfText, MarketClock } from "../marketclock";
import { ContextLine } from "../why";
import { Sheet } from "./parts";
import { toPhone } from "./path";
import "./m.css";

const TABS = [["/m", "홈", "home"], ["/m/story", "시장 이야기", "book"], ["/m/find", "종목 찾기", "search"], ["/m/watch", "관찰", "eye"], ["/m/learn", "개념 배우기", "bulb"]] as const;
/** 탭 첫 화면의 역할 한 줄 */
const LEAD: Record<string, string> = Object.fromEntries([["/m/story", "stories-today"], ["/m/market", "market"], ["/m/find", "symbol"], ["/m/theme", "theme"], ["/m/watch", "watch"], ["/m/replay", "replay"]].map(([p, id]) => [p, MENU.find((x) => x.id === id)?.lead || ""]));
/** 탭이 아닌 화면: 제목과 (바로 들어왔을 때) 돌아갈 곳, 켜 둘 탭 */
const SUB: [RegExp, string, string, string][] = [
  [/^\/m\/market$/, "시장 현황", "/m", "/m"], [/^\/m\/theme$/, "테마", "/m/market", "/m"], [/^\/m\/symbol$/, "종목", "/m/find", "/m/find"],
  [/^\/m\/watch\/.+/, "관찰 상세", "/m/watch", "/m/watch"], [/^\/m\/learn\/.+/, "개념 배우기", "/m/learn", "/m/learn"], [/^\/m\/more$/, "더보기", "/m", ""],
  [/^\/m\/calendar$/, "시장 일정", "/m/story", "/m/story"],
  [/^\/m\/similar$/, "과거 유사 시장", "/m/story", "/m/story"], [/^\/m\/events$/, "시장 사건 기록", "/m/story", "/m/story"], [/^\/m\/archive$/, "지난 이야기", "/m/story", "/m/story"],
  [/^\/m\/chart$/, "종목 장면 차트", "/m/find", "/m/find"], [/^\/m\/lab$/, "기법 연구소", "/m/more", ""], [/^\/m\/trend-lab$/, "추세 백테스트", "/m/lab", ""],
  [/^\/m\/(experiment|batch)$/, "시뮬레이션", "/m/more", ""], [/^\/m\/record$/, "내 기록", "/m/more", ""], [/^\/m\/replay$/, "시장 다시보기", "/m/more", ""],
];

export function MobileApp({ foot }: { foot: ReactNode }) {
  const { pathname } = useLocation();
  useEffect(() => { document.documentElement.style.setProperty("--sticky-top", window.matchMedia("(max-width: 768px)").matches ? "12px" : "112px"); }, [pathname]);
  return (
    <PathMap map={toPhone}>
      <div className="m">
        <a className="skip" href="#main">본문으로 건너뛰기</a>
        <ConceptProvider>
          <Head />
          <main id="main" className="m-main" tabIndex={-1}>
            {LEAD[pathname] && <p className="small muted m-lead">{LEAD[pathname]}</p>}
            <ContextLine />
            <Routes>
              <Route path="/m" element={<MHome />} />
              <Route path="/m/story" element={<MStory />} />
              <Route path="/m/market" element={<MMarket />} />
              <Route path="/m/theme" element={<MTheme />} />
              <Route path="/m/find" element={<MFind />} />
              <Route path="/m/symbol" element={<MSymbol />} />
              <Route path="/m/watch" element={<MWatch />} />
              <Route path="/m/watch/:id" element={<MWatchOne />} />
              <Route path="/m/learn" element={<LearnList />} />
              <Route path="/m/learn/:slug" element={<Article />} />
              <Route path="/m/more" element={<MMore />} />
              <Route path="/m/similar" element={<MSimilar />} />
              <Route path="/m/calendar" element={<div className="m-stack"><StoryCalendar /></div>} />
              <Route path="/m/events" element={<div className="m-stack"><StoryEvents /></div>} />
              <Route path="/m/archive" element={<div className="m-stack"><StoryArchive /></div>} />
              <Route path="/m/chart" element={<MChart />} />
              <Route path="/m/replay" element={<MReplay />} />
              <Route path="/m/lab" element={<MLab />} />
              <Route path="/m/trend-lab" element={<div className="m-stack"><TrendLab /></div>} />
              <Route path="/m/experiment" element={<MExperiment />} />
              <Route path="/m/batch" element={<MBatch />} />
              <Route path="/m/record" element={<div className="m-stack"><Recap /></div>} />
              <Route path="*" element={<Navigate to="/m" replace />} />
            </Routes>
          </main>
        </ConceptProvider>
        {foot}
        <TabBar />
      </div>
    </PathMap>
  );
}

function Article() {
  const { slug } = useParams();
  return <LearnDetail key={slug} />;
}

/** 짝이 없는 기존 화면(데이터 관리 등)을 휴대폰에서 열 때도 App.tsx 가 이 줄을 붙인다 */
export function TabBar() {
  const { pathname } = useLocation();
  const { link } = useSel();
  const fresh = useNewAlerts().length;
  const on = SUB.find(([re]) => re.test(pathname))?.[3] ?? pathname;
  return (
    <nav className="m-tabs" aria-label="주요 화면">{TABS.map(([p, l, i]) => (
      <NavLink key={p} to={link(p)} className={on === p ? "on" : ""} aria-current={pathname === p ? "page" : undefined}
        onClick={(e) => { if (pathname === p) { e.preventDefault(); window.scrollTo({ top: 0, behavior: "smooth" }); } }}><span className="m-tab-i"><Icon name={i} size={22} />{p === "/m/watch" && fresh > 0 && <b className="m-badge" aria-label={`새 알림 ${fresh}건`}>{fresh > 9 ? "9+" : fresh}</b>}</span><span>{l}</span></NavLink>))}</nav>
  );
}

function Head() {
  const { pathname, state } = useLocation();
  const nav = useNavigate();
  const { link, origin } = useSel();
  const sub = SUB.find(([re]) => re.test(pathname));
  const title = sub?.[1] || (pathname === "/m" ? "이야기가 있는 스톡" : TABS.find(([p]) => p === pathname)?.[1]) || "이야기가 있는 스톡";
  useEffect(() => {
    const name = pathname === "/m" ? "" : bySlug(pathname.split("/learn/")[1])?.title || title;
    document.title = `${name ? `${name} · ` : ""}이야기가 있는 스톡${origin === "synthetic" ? " (합성)" : ""}`;
  }, [pathname, title, origin]);
  // 앱 안에서 옮겨 왔으면 직전 화면으로, 주소로 바로 들어왔거나 PC 화면에서 돌아온 뒤(y 가 있음)면 윗단계 화면으로
  const back = () => ((window.history.state?.idx ?? 0) > 0 && typeof state?.y !== "number" ? nav(-1) : nav(link(sub![2]), { replace: true }));
  // 기준 시각을 쓰지 않거나(글·지난 실행) 화면 안에서 따로 고르는(다시보기) 화면에는 시각 줄을 두지 않는다
  const timed = !/^\/m\/(learn|more|events|archive|replay|trend-lab|experiment|batch|record)/.test(pathname);
  return (
    <header className="m-head">
      <div className="m-bar">
        {sub && <button type="button" className="m-ib" aria-label="뒤로" onClick={back}><Icon name="chevL" size={24} /></button>}
        {!sub && <img className="m-logo" src={logo} alt="" width={30} height={30} />}
        <div className="m-title">{title}</div>
        {origin === "synthetic" && <span className="badge-syn" title="모든 자료는 합성(가상)입니다">합성</span>}
        {pathname !== "/m/more" && <NavLink to={link("/m/more")} className="m-ib" aria-label="더보기"><Icon name="menu" size={22} /></NavLink>}
      </div>
      {timed && <TimeRow />}
    </header>
  );
}

/** 기준 시각과 수신 상태 한 줄. 누르면 지난 시점을 고를 수 있다 */
function TimeRow() {
  const { sel, set, timeParams, origin } = useSel();
  const q = useApi<Json>(`/api/context${qs(timeParams)}`, { poll: sel.mode === "live" ? 5000 : undefined });
  const [open, setOpen] = useState(false);
  const c = q.env?.context, live = sel.mode === "live";
  const st = c?.feed.state;
  const a = asOf(c, live, origin === "synthetic");
  return (
    <div className={`m-time ${live ? "" : "past"}`}>
      <button type="button" className="m-time-b" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        <Icon name="clock" size={15} /> {a ? <><b>{asOfText(a)}</b> <span className="m-phase">{a.phase}</span>{live ? a.asked && ` 조회 ${a.asked}` : ""}</> : q.error ? "기준 시각을 받지 못했습니다" : "불러오는 중"}
        {st && <span className={`m-feed ${st === "정상" ? "ok" : "warn"}`}>자료 {st}</span>}
      </button>
      {!live && <button type="button" className="ghost small-btn" onClick={() => set({ mode: "live", date: undefined, t: undefined })}>지금으로</button>}
      {open && c && a && <TimeSheet clock={<MarketClock a={a} onPick={() => setOpen(false)} />} days={q.data?.days} past={q.data?.past_days} date={c.date} t={a.time} close={() => setOpen(false)} />}
    </div>
  );
}

function TimeSheet({ clock, days, past, date, t, close }: { clock: ReactNode; days?: string[]; past?: string[]; date: string; t: string; close: () => void }) {
  const { sel, set } = useSel();
  const [d, setD] = useState(date), [hm, setHm] = useState(t);
  return (
    <Sheet title="언제의 시장을 볼까요?" close={close}>
      <div className="m-form">
        <label>날짜 <select value={d} onChange={(e) => setD(e.target.value)}>{!days?.includes(d) && !past?.includes(d) && <option value={d}>{d}</option>}<DayOptions days={days} past={past} /></select></label>
        <label>시각 <input type="time" min="09:00" max="15:40" value={hm} onChange={(e) => setHm(e.target.value)} /></label>
      </div>
      {clock}
      <p className="small muted">막대를 누르면 그 시각으로 바로 갑니다. 고른 시각까지 알 수 있었던 자료만 보여 드립니다.</p>
      <div className="m-acts">
        <button type="button" className="primary" disabled={!d || !hm} onClick={() => { close(); set({ mode: "fixed", date: d, t: hm }); }}>이 시점으로 보기</button>
        {sel.mode !== "live" && <button type="button" className="ghost" onClick={() => { close(); set({ mode: "live", date: undefined, t: undefined }); }}>최신으로</button>}
      </div>
    </Sheet>
  );
}
