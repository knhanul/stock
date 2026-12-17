// 화면 사이에서 유지되는 맥락: 기준 시각(모드·날짜·시각), 선택(테마·종목·전략·버전).
// 주소(URL 쿼리)에 담아 새로고침·공유·뒤로 가기에도 같은 맥락을 다시 만든다. 마지막 선택은 localStorage에도 남긴다.
import { createContext, useCallback, useContext, useEffect, useMemo, type ReactNode } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";

export interface Sel {
  mode: "live" | "fixed" | "replay";
  date?: string;
  t?: string;
  theme?: string;
  symbol?: string;
  sid?: string;
  v?: string;
}

const KEYS: (keyof Sel)[] = ["mode", "date", "t", "theme", "symbol", "sid", "v"];
const LS = "stockapp.sel";

interface Ctx {
  sel: Sel;
  set: (patch: Partial<Sel>) => void;
  go: (path: string, patch?: Partial<Sel>) => void;
  link: (path: string, patch?: Partial<Sel>) => string;
  timeParams: { mode: string; date?: string; t?: string };
}

const SelCtx = createContext<Ctx | null>(null);

function toQuery(sel: Sel): string {
  const u = new URLSearchParams();
  for (const k of KEYS) {
    const v = sel[k];
    if (v && !(k === "mode" && v === "live")) u.set(k, v);
  }
  const s = u.toString();
  return s ? `?${s}` : "";
}

export function SelProvider({ children }: { children: ReactNode }) {
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const loc = useLocation();

  const sel: Sel = useMemo(() => {
    const s: Sel = { mode: (sp.get("mode") as Sel["mode"]) || "live" };
    for (const k of KEYS) if (k !== "mode" && sp.get(k)) (s as unknown as Record<string, string>)[k] = sp.get(k)!;
    return s;
  }, [sp]);

  // 처음 열 때 주소에 선택이 없으면 마지막 선택을 되살린다(기준 시각은 되살리지 않음: 실시간이 기본)
  useEffect(() => {
    if (!sp.toString()) {
      try {
        const last = JSON.parse(localStorage.getItem(LS) || "{}") as Partial<Sel>;
        const keep: Partial<Sel> = { theme: last.theme, symbol: last.symbol, sid: last.sid, v: last.v };
        if (keep.theme || keep.symbol || keep.sid) nav(loc.pathname + toQuery({ mode: "live", ...keep }), { replace: true });
      } catch {
        /* 무시 */
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    localStorage.setItem(LS, JSON.stringify(sel));
  }, [sel]);

  const link = useCallback((path: string, patch?: Partial<Sel>) => path + toQuery({ ...sel, ...(patch || {}) }), [sel]);
  const set = useCallback((patch: Partial<Sel>) => nav(loc.pathname + toQuery({ ...sel, ...patch }), { replace: false }), [nav, loc.pathname, sel]);
  const go = useCallback((path: string, patch?: Partial<Sel>) => nav(link(path, patch)), [nav, link]);
  const timeParams = useMemo(() => (sel.mode === "live" ? { mode: "live" } : { mode: sel.mode, date: sel.date, t: sel.t }), [sel]);

  return <SelCtx.Provider value={{ sel, set, go, link, timeParams }}>{children}</SelCtx.Provider>;
}

export function useSel(): Ctx {
  const c = useContext(SelCtx);
  if (!c) throw new Error("SelProvider 없음");
  return c;
}
