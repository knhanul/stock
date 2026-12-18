import { Route, Routes } from "react-router-dom";
import { SelProvider, useSel } from "./ctx";
import { Batch } from "./pages/Batch";
import { Experiment } from "./pages/Experiment";
import { Lab } from "./pages/Lab";
import { TrendLab } from "./pages/TrendLab";
import { Market } from "./pages/Market";
import { Ops } from "./pages/Ops";
import { Replay } from "./pages/Replay";
import { Story } from "./pages/Story";
import { Symbol } from "./pages/Symbol";
import { Theme } from "./pages/Theme";
import { Watch } from "./pages/Watch";
import { SectionTabs, TopBar } from "./TopBar";

export function App() {
  return (
    <SelProvider>
      <a className="skip" href="#main">본문으로 건너뛰기</a>
      <TopBar />
      <main className="page" id="main" tabIndex={-1}>
        <SectionTabs />
        <Routes>
          <Route path="/" element={<Market />} />
          <Route path="/theme" element={<Theme />} />
          <Route path="/symbol" element={<Symbol />} />
          <Route path="/watch" element={<Watch />} />
          <Route path="/story" element={<Story />} />
          <Route path="/lab" element={<Lab />} />
          <Route path="/trend-lab" element={<TrendLab />} />
          <Route path="/experiment" element={<Experiment />} />
          <Route path="/replay" element={<Replay />} />
          <Route path="/batch" element={<Batch />} />
          <Route path="/ops" element={<Ops />} />
          <Route path="*" element={<div className="empty">없는 화면입니다</div>} />
        </Routes>
      </main>
      <AppFooter />
    </SelProvider>
  );
}

function AppFooter() {
  const { origin, isLive } = useSel();
  if (isLive) {
    return (
      <footer className="foot">
        <span className="badge-live">실시세</span> 실시세 조회 전용입니다. 주문·알림·외부 AI 연결 없음. 투자 판단 근거가 아닙니다.
      </footer>
    );
  }
  if (origin === "synthetic") {
    return (
      <footer className="foot">
        <span className="badge-syn">합성 자료</span> 합성 자료로 동작하는 시험판입니다. 실제 시세·주문·알림·외부 AI 연결 없음. 투자 판단 근거가 아닙니다.
      </footer>
    );
  }
  return <footer className="foot">투자 판단 근거가 아닙니다.</footer>;
}
