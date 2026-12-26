// 화면 사이에서 유지되는 맥락: 기준 시각(모드·날짜·시각), 선택(테마·종목·전략·버전).
// 주소(URL 쿼리)에 담아 새로고침·공유·뒤로 가기에도 같은 맥락을 다시 만든다. localStorage에는 기준 시각을 빼고 테마·종목 등만 남긴다.
//
// 이동 규칙
// - 사용자가 화면을 옮기거나 선택을 바꾸면 history.push(뒤로 가기로 되돌릴 수 있음)
// - 자동 재생 틱·주소 정규화처럼 사용자가 의도하지 않은 변경은 history.replace(뒤로 가기 한 번으로 직전 화면)
// - 다른 화면으로 넘어갈 때 출발 위치(경로+쿼리+선택 행)를 history state에 남겨 '돌아가기'를 제공
//
// 선택 규칙
// - 테마를 바꾸면 그 테마(그날 구성)에 속하지 않은 종목 선택은 해제한다. 전략·버전·기준 시각은 유지한다.
// - 전략을 바꾸면 버전은 최신으로(버전 해제). 종목만 바꾸면 테마는 유지한다.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { noteWhy } from "./why";
import { clearSavedTime } from "./loginContext";
import { useLocation, useNavigate, useNavigationType, useSearchParams } from "react-router-dom";

export interface Sel {
  mode: "live" | "fixed" | "replay";
  date?: string;
  t?: string;
  theme?: string;
  symbol?: string;
  sid?: string;
  v?: string;
}

export interface ReturnTo {
  path: string;
  label: string;
  /** 돌아왔을 때 다시 선택할 행(관찰 행·거래 행 등) */
  row?: string;
  /** 떠날 때의 스크롤 위치 */
  y?: number;
  /** 그 화면이 가지고 있던 출발 위치(홈 → 시장 → 테마처럼 여러 번 옮긴 뒤에도 차례로 돌아간다) */
  prev?: ReturnTo | null;
}

export interface NavOpts {
  replace?: boolean;
  /** 출발 화면 이름. 주면 대상 화면에 '← 이름으로 돌아가기'가 나타난다. */
  from?: string;
  row?: string;
  /** 도착 화면 안의 구역(#id) */
  hash?: string;
  /** 종목을 고른 이유 한 줄(patch.symbol 과 함께). 다음 화면들이 이어서 보여 준다 */
  why?: string;
}

/** 고른 테마·종목·기법을 쓰지 않는 화면. 주소에 붙이지 않고, 분석 화면으로 돌아가면 마지막 선택을 이어 준다 */
const FREE = /^\/(home|ops|performance)$|^\/(data|stories)(\/|$)|^\/m$|^\/m\/(story|more|events|archive|similar|calendar|record)$/;
/** 시장 일정 화면의 sid 는 기법이 아니라 일정 번호다. 고른 기법으로 읽거나 남기지 않고, 기준 시각을 바꿔도 주소에 그대로 둔다 */
const CALENDAR = /^\/(stories|m)\/(calendar|events)$/;
const PICKS = ["theme", "symbol", "sid", "v"] as const;
const hasPick = (s: Partial<Sel>) => PICKS.some((k) => s[k]);
const isFree = (path: string) => FREE.test(path.split(/[?#]/)[0]);
function lastPick(): Partial<Sel> {
  try {
    const l = JSON.parse(localStorage.getItem(LS) || "{}") as Partial<Sel>;
    const out: Partial<Sel> = {};
    if (l && typeof l === "object") for (const k of PICKS) if (typeof l[k] === "string") out[k] = l[k];
    return out;
  } catch { return {}; }
}

const KEYS: (keyof Sel)[] = ["mode", "date", "t", "theme", "symbol", "sid", "v"];
const LS = "stockapp.sel";

interface Ctx {
  sel: Sel;
  set: (patch: Partial<Sel>, opts?: NavOpts) => void;
  go: (path: string, patch?: Partial<Sel>, opts?: NavOpts) => void;
  link: (path: string, patch?: Partial<Sel>) => string;
  timeParams: { mode: string; date?: string; t?: string };
  returnTo: ReturnTo | null;
  /** 돌아온 화면에서 다시 선택할 행(한 번만 소비) */
  backRow: string | null;
  goBack: () => void;
  /** 서버 자료 출처("live" | "synthetic" | null 로딩 중) */
  origin: "live" | "synthetic" | null;
  isLive: boolean;
}

const SelCtx = createContext<Ctx | null>(null);

export function toQuery(sel: Partial<Sel>): string {
  const u = new URLSearchParams();
  for (const k of KEYS) {
    const v = sel[k];
    if (v && !(k === "mode" && v === "live")) u.set(k, v);
  }
  const s = u.toString();
  return s ? `?${s}` : "";
}

/** 돌아가기 단계가 끝없이 길어지지 않게 자른다. */
function chain(r: ReturnTo | null, depth = 4): ReturnTo | null {
  return r && depth > 0 ? { ...r, prev: chain(r.prev || null, depth - 1) } : null;
}

/** 자료를 받아 화면이 길어진 뒤에 원래 위치·구역으로 맞춘다. 그사이 사용자가 직접 움직이면 그만둔다. */
function settle(place: () => boolean): () => void {
  let n = 0, timer = 0;
  const stop = () => { window.clearTimeout(timer); for (const e of ["wheel", "touchstart", "keydown", "pointerdown"]) window.removeEventListener(e, stop); };
  const run = () => { if (place() || ++n > 40) stop(); else timer = window.setTimeout(run, 100); };
  for (const e of ["wheel", "touchstart", "keydown", "pointerdown"]) window.addEventListener(e, stop, { passive: true });
  timer = window.setTimeout(run, 0);
  return stop;
}

/** 테마 전환 시 종목 선택 규칙. members가 없으면(아직 모름) 종목을 유지한다. */
export function themeSwitch(sel: Sel, theme: string | undefined, members?: Record<string, string[]>): Partial<Sel> {
  if (!theme) return { theme: undefined };
  const keepSymbol = !!sel.symbol && !!members && (members[theme] || []).includes(sel.symbol);
  return { theme, symbol: keepSymbol || !members ? sel.symbol : undefined };
}

export function SelProvider({ children }: { children: ReactNode }) {
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const loc = useLocation();
  const [origin, setOrigin] = useState<"live" | "synthetic" | null>(null);

  useEffect(() => {
    fetch("/api/health")
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => {
        if (j?.origin === "live" || j?.origin === "synthetic") setOrigin(j.origin);
        else if (j?.mode === "live" || j?.mode === "synthetic") setOrigin(j.mode);
      })
      .catch(() => {});
  }, []);

  const sel: Sel = useMemo(() => {
    const s: Sel = { mode: (sp.get("mode") as Sel["mode"]) || "live" };
    for (const k of KEYS) if (k !== "mode" && sp.get(k) && !(k === "sid" && CALENDAR.test(loc.pathname))) (s as unknown as Record<string, string>)[k] = sp.get(k)!;
    return s;
  }, [sp, loc.pathname]);

  // 예전 버전이 저장한 기준 시각을 지운다. 홈처럼 선택을 저장하지 않는 화면에서도 정리한다.
  useEffect(() => { clearSavedTime(); }, []);

  // 처음 열 때 주소에 선택이 없으면 마지막 선택을 되살린다(기준 시각은 되살리지 않음: 실시간이 기본). 주소 정규화라 replace.
  useEffect(() => {
    if (!sp.toString() && !isFree(loc.pathname)) {
      const keep = lastPick();
      if (hasPick(keep)) nav(loc.pathname + toQuery({ mode: "live", ...keep }) + loc.hash, { replace: true, state: loc.state });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (isFree(loc.pathname) && !hasPick(sel)) return;   // 선택을 쓰지 않는 화면에 들렀다고 마지막 선택을 지우지 않는다
    const saved: Partial<Sel> = {};
    for (const k of PICKS) if (sel[k]) saved[k] = sel[k];
    try { localStorage.setItem(LS, JSON.stringify(saved)); } catch { /* 저장소를 쓸 수 없음 */ }
  }, [sel, loc.pathname]);

  const returnTo = ((loc.state as { from?: ReturnTo } | null)?.from) || null;
  // 화면을 옮기면 맨 위에서, 돌아오면 떠난 위치에서, 구역(#id)을 지정했으면 그 구역에서 시작한다. 같은 화면 안의 변경과 브라우저 뒤로 가기는 건드리지 않는다.
  const kind = useNavigationType();
  useEffect(() => {
    const y = (loc.state as { y?: number } | null)?.y;
    if (kind === "POP") return;
    if (loc.hash.length > 1) {
      const id = decodeURIComponent(loc.hash.slice(1));
      return settle(() => {
        const el = document.getElementById(id);
        if (!el) return false;
        const top = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--sticky-top")) || 0;
        window.scrollTo(0, Math.max(0, el.getBoundingClientRect().top + window.scrollY - top));
        return true;
      });
    }
    if (y) return settle(() => { window.scrollTo(0, y); return Math.abs(window.scrollY - y) < 2; });
    if (kind === "PUSH") window.scrollTo(0, 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loc.pathname]);
  const backRow = ((loc.state as { backRow?: string } | null)?.backRow) || null;

  const link = useCallback((path: string, patch?: Partial<Sel>) => {
    const base = isFree(loc.pathname) && !hasPick(sel) ? { ...sel, ...lastPick() } : sel;
    const next: Partial<Sel> = { ...base, ...(patch || {}) };
    const q = toQuery(isFree(path) ? { mode: next.mode, date: next.date, t: next.t } : next);
    return path + (path.includes("?") ? q.replace("?", "&") : q);
  }, [sel, loc.pathname]);
  const set = useCallback(
    (patch: Partial<Sel>, opts?: NavOpts) => {
      // 같은 화면 안의 변경: 출발 위치 정보(state)는 유지한다
      let q = toQuery({ ...sel, ...patch });
      if (CALENDAR.test(loc.pathname)) for (const [k, v] of sp) if (!["mode", "date", "t"].includes(k)) q += `${q ? "&" : "?"}${k}=${encodeURIComponent(v)}`;
      nav(loc.pathname + q, { replace: !!opts?.replace, state: loc.state });
    },
    [nav, loc.pathname, loc.state, sel, sp],
  );
  const go = useCallback(
    (path: string, patch?: Partial<Sel>, opts?: NavOpts) => {
      const state = opts?.from ? { from: { path: loc.pathname + loc.search, label: opts.from, row: opts.row, y: Math.round(window.scrollY), prev: chain(returnTo) } as ReturnTo } : undefined;
      if (patch?.symbol && opts?.from) noteWhy(patch.symbol, opts.from, opts.why || "", sel.mode === "live" ? new Date(Date.now() + 9 * 3600e3).toISOString().slice(11, 16) : `${sel.date} ${(sel.t || "").slice(0, 5)}`);
      nav(link(path, patch) + (opts?.hash ? `#${opts.hash}` : ""), { replace: !!opts?.replace, state });
    },
    [nav, link, loc.pathname, loc.search, returnTo, sel],
  );
  const goBack = useCallback(() => {
    if (returnTo) nav(returnTo.path, { state: { backRow: returnTo.row, y: returnTo.y, from: returnTo.prev || undefined } });
  }, [nav, returnTo]);
  const timeParams = useMemo(() => (sel.mode === "live" ? { mode: "live" } : { mode: sel.mode, date: sel.date, t: sel.t }), [sel]);

  return <SelCtx.Provider value={{ sel, set, go, link, timeParams, returnTo, backRow, goBack, origin, isLive: origin === "live" }}>{children}</SelCtx.Provider>;
}

/** 화면 주소를 다른 화면 묶음으로 바꿔 주는 틀. 스마트폰 화면(/m)에서 기존 조각을 그대로 쓰면 그 안의 이동이 짝이 되는 스마트폰 화면으로 간다. */
export function PathMap({ map, children }: { map: (path: string, patch?: Partial<Sel>) => string; children: ReactNode }) {
  const c = useSel();
  const v = useMemo<Ctx>(() => ({ ...c, link: (p, patch) => c.link(map(p, patch), patch), go: (p, patch, opts) => c.go(map(p, patch), patch, opts) }), [c, map]);
  return <SelCtx.Provider value={v}>{children}</SelCtx.Provider>;
}

export function useSel(): Ctx {
  const c = useContext(SelCtx);
  if (!c) throw new Error("SelProvider 없음");
  return c;
}
