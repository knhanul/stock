import { josaOf } from "./words";
import type React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { SelProvider, useSel } from "./ctx";
import { Batch } from "./pages/Batch";
import { Experiment } from "./pages/Experiment";
import { Home } from "./pages/Home";
import { LearnDetail, LearnList } from "./pages/Learn";
import { ConceptProvider } from "./learn/Concept";
import { Lab } from "./pages/Lab";
import { TrendLab } from "./pages/TrendLab";
import { Market } from "./pages/Market";
import { Ops } from "./pages/Ops";
import { Replay } from "./pages/Replay";
import { Story } from "./pages/Story";
import { Symbol } from "./pages/Symbol";
import { Theme } from "./pages/Theme";
import { Watch } from "./pages/Watch";
import { Flows } from "./pages/Flows";
import { Recap } from "./pages/Recap";
import { ContextLine } from "./why";
import { SectionTabs, TopBar } from "./TopBar";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { AREAS, areaOf, itemOf } from "./menu";
import { LayoutProvider, SideNav, useLayout, useViewer } from "./SideNav";
import { SimilarMarket } from "./pages/SimilarMarket";
import { StoryToday } from "./pages/StoryToday";
import { StoryArchive } from "./pages/StoryArchive";
import { StoryEvents } from "./pages/StoryEvents";
import { StoryCalendar } from "./pages/StoryCalendar";
import { DataCatalog } from "./pages/DataCatalog";
import { DataBrowse, DataCollect, DataGate, DataHome } from "./pages/Data";
import { DataProviders } from "./pages/DataProviders";
import { DataSystem } from "./pages/DataSystem";
import { DataStorage } from "./pages/DataStorage";
import { DataBackfill } from "./pages/DataBackfill";
import { DataSchedule } from "./pages/DataSchedule";
import { DataGaps } from "./pages/DataGaps";
import { DataExtract } from "./pages/DataExtract";
import { DataAi } from "./pages/DataAi";
import { MobileApp, TabBar } from "./m/MobileApp";
import { phoneOf, preferPhone, setPhoneUi } from "./m/path";

/** 옛 주소 / 처리. 마지막 선택을 주소에 되살리는 SelProvider 보다 먼저, 처음 받은 주소만 보고 판단한다(저장된 종목 때문에 시장 화면으로 새지 않게).
 *  분석 조건이 붙은 주소(예전 링크·북마크)는 검색 문자열과 해시를 그대로 둔 채 /market 으로, 그 밖에는 홈으로 바꿔치기한다. 휴대폰이면 홈 대신 스마트폰 화면(/m)으로 간다(사용자가 PC 화면을 고르면 그대로 홈). */
const ANALYSIS_KEYS = ["mode", "date", "t", "theme", "symbol", "sid", "v"];

export function App() {
  const loc = useLocation();
  const [sp] = useSearchParams();
  if (loc.pathname === "/") return ANALYSIS_KEYS.some((k) => sp.get(k)) ? <Navigate to={{ pathname: "/market", search: loc.search, hash: loc.hash }} replace /> : <Navigate to={preferPhone() ? "/m" : "/home"} replace />;
  if (loc.pathname === "/m" || loc.pathname.startsWith("/m/")) return <SelProvider><MobileApp foot={<FootNote />} /></SelProvider>;
  // 휴대폰에서는 짝이 있는 기존 주소도 스마트폰 화면으로 연다(고른 종목·시점·구역은 그대로)
  const phone = preferPhone() ? phoneOf(loc) : null;
  if (phone) return <Navigate to={phone} state={loc.state} replace />;
  return <Main />;
}

function Main() {
  return (
    <SelProvider>
      <LayoutProvider>
        <a className="skip" href="#main">본문으로 건너뛰기</a>
        <TopBar />
        <ConceptProvider>
        <Shell>
          <SectionTabs />
          <ContextLine />
        <Routes>
          <Route path="/home" element={<Home />} />
          <Route path="/learn" element={<LearnList />} />
          <Route path="/learn/:slug" element={<LearnDetail />} />
          <Route path="/market" element={<Market />} />
          <Route path="/theme" element={<Theme />} />
          <Route path="/symbol" element={<Symbol />} />
          <Route path="/watch" element={<Watch />} />
          <Route path="/flows" element={<Flows />} />
          <Route path="/performance" element={<Recap />} />
          <Route path="/story" element={<Story />} />
          <Route path="/lab" element={<Lab />} />
          <Route path="/trend-lab" element={<TrendLab />} />
          <Route path="/experiment" element={<Experiment />} />
          <Route path="/replay" element={<Replay />} />
          <Route path="/batch" element={<Batch />} />
          <Route path="/ops" element={<Ops />} />
          <Route path="/stories/similar" element={<SimilarMarket />} />
          <Route path="/stories" element={<StoryToday />} />
          <Route path="/stories/calendar" element={<StoryCalendar />} />
          <Route path="/stories/events" element={<StoryEvents />} />
          <Route path="/stories/archive" element={<StoryArchive />} />
          <Route path="/stories/*" element={<Navigate to="/stories" replace />} />
          <Route path="/data" element={<DataGate><DataHome /></DataGate>} />
          <Route path="/data/providers" element={<DataGate><DataProviders /></DataGate>} />
          <Route path="/data/collect" element={<DataGate><DataCollect /></DataGate>} />
          <Route path="/data/browse" element={<DataGate><DataBrowse /></DataGate>} />
          <Route path="/data/system" element={<DataGate><DataSystem /></DataGate>} />
          <Route path="/data/storage" element={<DataGate><DataStorage /></DataGate>} />
          <Route path="/data/extract" element={<DataGate><DataExtract /></DataGate>} />
          <Route path="/data/backfill" element={<DataGate><DataBackfill /></DataGate>} />
          <Route path="/data/schedule" element={<DataGate><DataSchedule /></DataGate>} />
          <Route path="/data/schedules" element={<Navigate to="/data/schedule" replace />} />
          <Route path="/data/gaps" element={<DataGate><DataGaps /></DataGate>} />
          <Route path="/data/ai" element={<DataGate><DataAi /></DataGate>} />
          <Route path="/data/catalog" element={<DataGate><DataCatalog /></DataGate>} />
          <Route path="/data/dictionary" element={<Navigate to="/data/catalog" replace />} />
          <Route path="/data/retention" element={<DataGate><DataStorage initial="retention" /></DataGate>} />
          <Route path="/data/*" element={<DataGate><DataHome /></DataGate>} />
          <Route path="*" element={<NotFound />} />
        </Routes>
        </Shell>
        </ConceptProvider>
        <AppFooter />
        {preferPhone() && <div className="m-tabs-pc"><TabBar /></div>}
      </LayoutProvider>
    </SelProvider>
  );
}

/** 공통 화면 틀: 좌측 영역별 메뉴 + 중앙 콘텐츠. 사이드바를 접으면 콘텐츠가 그만큼 넓어진다. */
function Shell({ children }: { children: React.ReactNode }) {
  const { collapsed } = useLayout();
  const loc = useLocation();
  const v = useViewer();
  const area = areaOf(loc.pathname, v);
  return (
    <div className={`shell ${collapsed ? "side-collapsed" : ""} area-${area} ${AREAS.find((a) => a.key === area)?.solo ? "solo" : ""}`}>
      <SideNav />
      <main className="page" id="main" tabIndex={-1}>{children}</main>
    </div>
  );
}

/** 없는 주소. 준비 중인 메뉴 주소면 '준비 중'이라고 알리고 영역 첫 화면으로 안내한다(빈 준비 중 페이지를 따로 만들지 않음). */
function NotFound() {
  const loc = useLocation();
  const { link } = useSel();
  const m = itemOf(loc.pathname);
  if (m && m.status === "planned") {
    const a = AREAS.find((x) => x.key === m.area)!;
    return <div className="empty"><b>{m.label}</b>{josaOf(m.label, "은", "는")} 아직 준비 중인 메뉴입니다. {m.desc}.<div className="act"><Link to={link(a.home)}>{a.label} 첫 화면으로</Link></div></div>;
  }
  return <div className="empty">없는 화면입니다<div className="act"><Link to={link("/home")}>홈으로</Link></div></div>;
}

/** 휴대폰에서 기존(PC) 화면을 열었을 때 스마트폰 화면으로 돌아가는 길(좁은 화면에서만 보인다) */
function AppFooter() {
  const { link } = useSel();
  return <><Link className="to-m" to={link("/m")} onClick={() => setPhoneUi("phone")}>스마트폰 화면으로 보기</Link><FootNote /></>;
}

function FootNote() {
  const { origin, isLive } = useSel();
  if (isLive) {
    return (
      <footer className="foot">
        <span className="badge-live">실시세</span> 실시세 조회 전용입니다. 주문·알림·외부 AI 직접 호출 없음. 투자 판단 근거가 아닙니다.
      </footer>
    );
  }
  if (origin === "synthetic") {
    return (
      <footer className="foot">
        <span className="badge-syn">합성 자료</span> 합성 자료로 동작하는 시험판입니다. 실제 시세·주문·알림·외부 AI 직접 호출 없음. 투자 판단 근거가 아닙니다.
      </footer>
    );
  }
  return <footer className="foot">투자 판단 근거가 아닙니다.</footer>;
}
