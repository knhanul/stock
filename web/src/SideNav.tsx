// 공통 레이아웃: 좌측 영역별 하위 메뉴(접이식 사이드바)와 좁은 화면용 오버레이 메뉴.
// 메뉴 목록은 menu.ts 한 곳에서 읽는다. 권한 표시는 편의일 뿐이고 실제 판정은 서버가 한다.
import { createContext, useContext, useEffect, useRef, useState, type KeyboardEvent as RKE, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useSel } from "./ctx";
import { useMe, useNarrow } from "./hooks";
import { Icon } from "./icons";
import { AREAS, areaItems, areaOf, areaTarget, canSee, itemOf, itemTarget, rememberPath, type MenuItem, type Viewer } from "./menu";

const SIDE_PREF = "stockapp.side";

interface Layout {
  collapsed: boolean;
  setCollapsed: (v: boolean) => void;
  drawer: boolean;
  setDrawer: (v: boolean) => void;
}
const LayoutCtx = createContext<Layout | null>(null);

export function LayoutProvider({ children }: { children: ReactNode }) {
  const [collapsed, setC] = useState<boolean>(() => {
    try {
      const p = localStorage.getItem(SIDE_PREF);
      if (p === "collapsed") return true;
      if (p === "expanded") return false;
    } catch { /* 무시 */ }
    return typeof window !== "undefined" && window.innerWidth <= 1100; // 저장한 값이 없으면 1100px 이하에서 접힌 채 시작
  });
  const [drawer, setDrawer] = useState(false);
  const setCollapsed = (v: boolean) => {
    setC(v);
    try { localStorage.setItem(SIDE_PREF, v ? "collapsed" : "expanded"); } catch { /* 무시 */ }
  };
  // 너비가 바뀌면 차트·표·고정 줄 높이 계산이 다시 돌도록 resize 를 알린다(SVG 차트는 viewBox 로 새 너비를 따른다)
  useEffect(() => {
    const id = window.setTimeout(() => window.dispatchEvent(new Event("resize")), 0);
    return () => window.clearTimeout(id);
  }, [collapsed]);
  return <LayoutCtx.Provider value={{ collapsed, setCollapsed, drawer, setDrawer }}>{children}</LayoutCtx.Provider>;
}

export function useLayout(): Layout {
  const c = useContext(LayoutCtx);
  if (!c) throw new Error("LayoutProvider 없음");
  return c;
}

/** 화면 표시용 사용자 구분. member=로그인 회원(로그인 없는 서버 포함), admin=서버가 알려 준 데이터 관리 관리자 */
export function useViewer(): Viewer & { ready: boolean; dataArea: boolean; me: ReturnType<typeof useMe>["me"] } {
  const { me, ready } = useMe();
  const dataArea = me?.data_area !== false;
  return { ready, me, member: !!me && !me.guest, admin: !!me?.admin && dataArea, dataArea };
}

/** 지금 경로를 영역별 마지막 메뉴·메뉴 안 마지막 탭으로 기억한다(대분류를 다시 누르면 이어서 연다). */
export function useRememberPath() {
  const loc = useLocation();
  const v = useViewer();
  useEffect(() => {
    if (v.ready) rememberPath(loc.pathname, v);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loc.pathname, v.ready, v.admin]);
}

export function AreaTabs({ className, all = false, onPick }: { className: string; all?: boolean; onPick?: () => void }) {
  const loc = useLocation();
  const { link } = useSel();
  const v = useViewer();
  const cur = areaOf(loc.pathname, v);
  return (
    <nav className={className} aria-label="대분류">
      {AREAS.filter((a) => canSee(a.access, v) && (all || !a.aside)).map((a) => (
        <NavLink key={a.key} to={link(areaTarget(a, v))} onClick={onPick} className={cur === a.key ? "on" : ""} aria-current={cur === a.key ? "true" : undefined}>
          <Icon name={a.icon} size={16} /> <span>{a.label}</span>
        </NavLink>
      ))}
    </nav>
  );
}

export function SideNav() {
  const { collapsed, setCollapsed, drawer, setDrawer } = useLayout();
  const narrow = useNarrow(860);
  const loc = useLocation();
  const { link } = useSel();
  const v = useViewer();
  const area = areaOf(loc.pathname, v);
  const A = AREAS.find((a) => a.key === area)!;
  const items = areaItems(area).filter((m) => canSee(m.access, v));
  const cur = itemOf(loc.pathname);
  const mini = collapsed && !narrow;
  const navRef = useRef<HTMLElement>(null);
  const [tip, setTip] = useState<{ label: string; top: number; left: number } | null>(null);

  // 이동하면 오버레이 메뉴를 닫는다
  useEffect(() => { setDrawer(false); setTip(null); }, [loc.pathname]); // eslint-disable-line react-hooks/exhaustive-deps
  // 오버레이 메뉴: 열리면 현재(없으면 첫) 메뉴로 포커스, Esc 로 닫고 메뉴 버튼으로 포커스 복귀
  useEffect(() => {
    if (!narrow || !drawer) return;
    const el = (navRef.current?.querySelector("a.on, a") as HTMLElement | null);
    el?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { setDrawer(false); document.getElementById("menu-btn")?.focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [narrow, drawer]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!narrow) setDrawer(false); }, [narrow]); // eslint-disable-line react-hooks/exhaustive-deps

  if (A.solo || (narrow && !drawer)) return null;

  // 위·아래 화살표로 메뉴 사이 이동(Home/End 처음·끝)
  const onKeyDown = (e: RKE<HTMLElement>) => {
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
    const links = [...(navRef.current?.querySelectorAll<HTMLElement>("a[href]") || [])];
    const i = links.indexOf(document.activeElement as HTMLElement);
    if (i < 0) return;
    e.preventDefault();
    const j = e.key === "Home" ? 0 : e.key === "End" ? links.length - 1 : (i + (e.key === "ArrowDown" ? 1 : -1) + links.length) % links.length;
    links[j]?.focus();
  };
  const showTip = (m: MenuItem, el: HTMLElement) => {
    if (!mini) return;
    const r = el.getBoundingClientRect();
    setTip({ label: m.label, top: r.top + r.height / 2, left: r.right + 8 });
  };

  const shown = items.filter((m) => m.show);
  const planned = items.filter((m) => !m.show);
  const groups = A.groups?.length ? A.groups.map((g) => ({ ...g, items: shown.filter((m) => m.group === g.key) })).filter((g) => g.items.length)
    : [{ key: "all", label: "", items: shown }];

  return (
    <>
      {narrow && <div className="drawer-scrim snav-scrim" aria-hidden onClick={() => { setDrawer(false); document.getElementById("menu-btn")?.focus(); }} />}
      <nav ref={navRef} id="snav-nav" className={`snav ${mini ? "mini" : ""} ${narrow ? "drawer" : ""}`} aria-label={`${A.label} 메뉴`} onKeyDown={onKeyDown}>
        {narrow && <AreaTabs className="snav-areas" all />}
        <div className="snav-scroll" onScroll={() => setTip(null)}>
          {groups.map((g) => (
            <div key={g.key} className="snav-group" role="group" aria-label={g.label || A.label}>
              {g.label && !mini && <div className="snav-gl">{g.label}</div>}
              {g.label && mini && <hr className="snav-sep" aria-hidden />}
              <ul>
                {g.items.map((m) => {
                  const on = cur?.id === m.id;
                  return (
                    <li key={m.id}>
                      <NavLink to={link(itemTarget(m))} end className={on ? "on" : ""} aria-current={on ? "page" : undefined}
                        aria-label={mini ? m.label : undefined}
                        onMouseEnter={(e) => showTip(m, e.currentTarget)} onMouseLeave={() => setTip(null)}
                        onFocus={(e) => showTip(m, e.currentTarget)} onBlur={() => setTip(null)}>
                        <Icon name={m.icon} />
                        {!mini && <span className="snav-l">{m.label}</span>}
                      </NavLink>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
          {!mini && planned.length > 0 && (
            <details className="snav-planned">
              <summary>준비 중인 메뉴 {planned.length}개</summary>
              <ul>
                {planned.map((m) => (
                  <li key={m.id} title={m.desc}><Icon name={m.icon} size={16} /> <span>{m.label}</span> <span className="pill pill-muted">구현 예정</span></li>
                ))}
              </ul>
            </details>
          )}
        </div>
        {!narrow && (
          <button type="button" className="snav-toggle ghost" aria-expanded={!collapsed} aria-controls="snav-nav"
            aria-label={collapsed ? "메뉴 펼치기" : "메뉴 접기"} title={collapsed ? "메뉴 펼치기" : "메뉴 접기"} onClick={() => setCollapsed(!collapsed)}>
            <Icon name={collapsed ? "chevR" : "chevL"} />{!collapsed && <span>메뉴 접기</span>}
          </button>
        )}
      </nav>
      {tip && <div className="snav-tip" role="tooltip" style={{ top: tip.top, left: tip.left }}>{tip.label}</div>}
    </>
  );
}
