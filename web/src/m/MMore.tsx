// 스마트폰: 더보기(/m/more). 로그인, 아래 탭에 없는 분석 화면, 관리 화면(기존 화면으로 열기), PC 화면으로 바꾸기. 목록과 권한은 menu.ts 를 그대로 따른다.
import { useNavigate } from "react-router-dom";
import { logout } from "../api";
import { useSel } from "../ctx";
import { Icon } from "../icons";
import { AREAS, areaItems, canSee, menuTabs } from "../menu";
import { useViewer } from "../SideNav";
import { MCard } from "./parts";
import { setPhoneUi } from "./path";

/** 아래 탭으로 바로 가는 메뉴는 여기서 되풀이하지 않는다 */
const IN_TABS = ["/stories", "/symbol", "/watch"];

export function MMore() {
  const { go, link } = useSel();
  const nav = useNavigate();
  const v = useViewer();
  const FROM = { from: "더보기" };
  const me = v.me;
  return (
    <div className="m-col">
      {me?.guest && <section className="m-card"><p>로그인 없이 보고 있습니다. 로그인하면 시장 이야기와 관찰을 쓸 수 있습니다.</p><a className="btn-primary m-login" href={`${me.login_url || "/auth/nuni/login"}?next=${encodeURIComponent("/m")}`}>카카오로 로그인</a></section>}
      {me?.mode === "nuni_id" && me.user && <section className="m-card m-user"><span><b>{me.user.nickname}</b> 님</span><button type="button" className="ghost" onClick={() => void logout()}>로그아웃</button></section>}
      {(["stories", "invest"] as const).map((a) => (
        <MCard key={a} title={AREAS.find((x) => x.key === a)!.label}>
          <ul className="m-list">{areaItems(a).filter((m) => m.show && canSee(m.access, v) && !IN_TABS.includes(m.path)).flatMap((m) => menuTabs(m).map(([path, label], i) => ({ path, label: i ? label : m.label, icon: m.icon, sub: i ? "" : m.desc }))).map((m) => (
            <li key={m.path}><button type="button" className="m-row" onClick={() => go(m.path, {}, FROM)}><Icon name={m.icon} /><span className="m-row-l"><span className="m-row-n">{m.label}</span>{m.sub && <span className="m-row-s">{m.sub}</span>}</span><span aria-hidden className="muted">›</span></button></li>))}</ul>
        </MCard>))}
      {v.member && <MCard title="관리" sub="PC용 화면으로 열립니다"><ul className="m-list">
        {v.admin && <li><button type="button" className="m-row" onClick={() => go("/data", {}, FROM)}><Icon name="db" /><span className="m-row-l"><span className="m-row-n">데이터 관리</span></span><span aria-hidden className="muted">›</span></button></li>}
        <li><button type="button" className="m-row" onClick={() => go("/ops", {}, FROM)}><Icon name="settings" /><span className="m-row-l"><span className="m-row-n">운영·설정</span></span><span aria-hidden className="muted">›</span></button></li></ul></MCard>}
      <section className="m-card"><p className="small muted">이 기기에서 첫 화면을 PC용으로 열고 싶으면 바꿀 수 있습니다. PC 화면 맨 아래에서 언제든 돌아올 수 있습니다.</p>
        <button type="button" className="ghost m-wide" onClick={() => { setPhoneUi("pc"); nav(link("/home").replace(/^\/m(?=\?|$)/, "/home")); }}>PC 화면으로 보기</button></section>
    </div>
  );
}
