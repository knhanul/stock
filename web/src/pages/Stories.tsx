// 시장 이야기(/stories/*) 초기 안내 화면. 실제 수집 자료가 없으므로 시세·변동률·뉴스·분석 결과를 만들어 보여 주지 않는다.
// 아직 준비 중인 하위 메뉴 주소(/stories/world 등)로 들어와도 같은 안내 화면에서 '준비 중'이라고만 알린다(메뉴마다 빈 페이지를 만들지 않음).
import { Link, useLocation } from "react-router-dom";
import { useSel } from "../ctx";
import { Icon } from "../icons";
import { areaItems, itemOf } from "../menu";
import { Card } from "../ui";

const RELATED: { path: string; label: string; desc: string }[] = [
  { path: "/", label: "오늘의 시장", desc: "지금 시장 종합과 주도 테마, 근거 숫자가 붙은 시장 한 줄 요약" },
  { path: "/theme", label: "주도주 및 테마", desc: "테마 순위와 구성 종목의 흐름" },
  { path: "/story", label: "이야기 차트", desc: "종목 하루 1분봉 위에 사건·신호를 이야기처럼 표시" },
  { path: "/replay", label: "시장 다시보기", desc: "과거 하루를 분 단위로 재생" },
];

export function Stories() {
  const loc = useLocation();
  const { link } = useSel();
  const here = itemOf(loc.pathname);
  const planned = areaItems("stories").filter((m) => m.status === "planned");
  const pending = here && here.status === "planned" ? here : null;
  const unknown = !here && loc.pathname !== "/stories";
  return (
    <div className="area-intro">
      {pending && (
        <div className="notice notice-muted area-note" role="status">
          <b>{pending.label}</b> 화면은 아직 준비 중입니다. 아래에서 앞으로 제공될 내용과 지금 쓸 수 있는 기능을 확인하세요.
        </div>
      )}
      {unknown && <div className="notice notice-warn area-note" role="status">없는 시장 이야기 주소입니다. 안내 화면을 보여 드립니다.</div>}
      <div className="grid g-main">
        <Card title="서비스 목적" sub="시장 이야기는 숫자 대신 쉬운 문장으로 시장과 그 배경을 설명하는 영역입니다">
          <ul className="plain intro-list">
            <li>오늘 시장, 해외 시장, 경제지표 발표를 <b>쉬운 문장</b>으로 정리합니다.</li>
            <li>문장마다 <b>근거 숫자·출처·기준 시각</b>을 함께 보여 줍니다. 확인된 사실과 해석을 구분해 표시합니다.</li>
            <li>과거를 다룰 때는 <b>그때 알 수 있었던 자료만</b> 씁니다(나중에 수정된 값을 섞지 않음).</li>
            <li>수집한 실제 자료가 없으면 이야기를 만들지 않고 "자료 없음"으로 표시합니다.</li>
          </ul>
          <div className="actions">
            <Link className="btn-primary btn-link" to={link("/")}>오늘의 시장으로 이동</Link>
            <span className="muted small">지금은 시장 이야기 자료를 수집하기 전입니다. 이 화면의 기능 목록은 안내이며 실제 자료가 아닙니다.</span>
          </div>
        </Card>
        <Card title="지금 쓸 수 있는 관련 기능" sub="투자 분석 영역의 기존 화면">
          <ul className="link-list">
            {RELATED.map((r) => (
              <li key={r.path}>
                <Link to={link(r.path)}>{r.label}</Link>
                <span className="muted small">{r.desc}</span>
              </li>
            ))}
          </ul>
        </Card>
      </div>
      <Card title="앞으로 제공될 기능" sub="자료 수집·검증 기반을 갖춘 뒤 차례로 열립니다. 열리기 전에는 메뉴에 '구현 예정'으로 표시합니다">
        <ul className="feature-grid">
          {planned.map((m) => (
            <li key={m.id} className={pending?.id === m.id ? "on" : ""}>
              <Icon name={m.icon} />
              <div><b>{m.label}</b> <span className="pill pill-muted">구현 예정</span><div className="muted small">{m.desc}</div></div>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
