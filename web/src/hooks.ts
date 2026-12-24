import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, qs, SlowError, type Envelope, type Json } from "./api";
import { useSel } from "./ctx";

export interface Loaded<T> {
  data: T | null;
  env: Envelope<T> | null;
  error: ApiError | Error | null;
  loading: boolean;
  /** 보이는 자료가 지금 요청과 다른 기준 시각의 것(같은 대상, 새 시각 응답을 기다리는 중) */
  stale: boolean;
  reload: () => void;
}

const TIME_KEYS = new Set(["t", "date", "mode"]);

/** 요청 대상(경로 + 시각 이외 쿼리). 대상이 바뀌면 이전 응답을 버리고, 시각만 바뀌면 이전 응답을 '갱신 중'으로 유지한다. */
export function entityKey(path: string): string {
  const [p, q] = path.split("?");
  const u = new URLSearchParams(q || "");
  const keep = [...u.entries()].filter(([k]) => !TIME_KEYS.has(k)).sort(([a], [b]) => a.localeCompare(b));
  return p + "?" + new URLSearchParams(keep).toString();
}

/** GET 하나를 불러온다. live 모드면 주기적으로 다시 불러온다(합성 시계가 흐름).
 *  - 폴링은 이전 요청이 끝난 뒤에 다음 요청을 예약한다(느린 응답이 쌓여 서버를 막지 않음). 탭이 숨겨져 있으면 쉬었다가 다시 보일 때 부른다.
 *  - 화면을 떠나거나 경로(대상·시각)가 바뀌면 진행 중 요청을 AbortController 로 취소한다.
 *  - 늦게 도착한 이전 요청의 응답은 버린다(seq).
 *  - timeout: 처음 여는 화면이 끝없이 기다리지 않게, 보여 줄 값이 아직 없을 때만 그 시간 뒤에 멈추고 알린다.
 *  - 선택(대상)이 바뀌거나 해제되면 이전 대상의 응답을 즉시 숨긴다(다른 종목 결과가 남지 않음). */
export function useApi<T = Json>(path: string | null, opts?: { poll?: number; timeout?: number }): Loaded<T> {
  const [got, setGot] = useState<{ path: string; env: Envelope<T> } | null>(null);
  const [error, setError] = useState<{ path: string; e: ApiError | Error } | null>(null);
  const [loading, setLoading] = useState(false);
  const [tick, setTick] = useState(0);
  const seq = useRef(0);
  const poll = opts?.poll, limit = opts?.timeout;
  const shown = useRef<string | null>(null);   // 지금 보여 줄 값이 있는 대상

  const reload = useCallback(() => setTick((x) => x + 1), []);

  useEffect(() => {
    if (!path) {
      seq.current++;
      setLoading(false);
      return;
    }
    const my = ++seq.current;
    const ac = new AbortController();
    let alive = true;
    let timer: number | undefined;
    const schedule = () => {
      if (alive && poll) timer = window.setTimeout(run, poll);
    };
    const onVisible = () => {
      if (!document.hidden) {
        document.removeEventListener("visibilitychange", onVisible);
        run();
      }
    };
    function run() {
      if (!alive) return;
      if (poll && document.hidden && my === seq.current && timer !== undefined) {
        // 숨겨진 탭: 폴링을 멈췄다가 다시 보일 때 한 번 부르고 이어 간다(첫 요청은 그대로 보낸다)
        document.addEventListener("visibilitychange", onVisible);
        return;
      }
      setLoading(true);
      let late = false, cut: number | undefined;
      const one = new AbortController();
      const stop = () => one.abort();
      ac.signal.addEventListener("abort", stop);
      if (limit && shown.current !== entityKey(path!)) cut = window.setTimeout(() => { late = true; one.abort(); }, limit);
      api<Envelope<T>>(path!, { signal: one.signal })
        .then((r) => {
          if (!alive || my !== seq.current) return;
          shown.current = entityKey(path!);
          setGot({ path: path!, env: r });
          setError(null);
        })
        .catch((e) => {
          if (!alive || ac.signal.aborted || my !== seq.current) return;
          setError({ path: path!, e: late ? new SlowError(Math.round(limit! / 1000)) : e });
        })
        .finally(() => {
          window.clearTimeout(cut);
          ac.signal.removeEventListener("abort", stop);
          if (!alive || my !== seq.current) return;
          setLoading(false);
          schedule();
        });
    }
    run();
    return () => {
      alive = false;
      ac.abort();
      if (timer !== undefined) window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [path, tick, poll, limit]);

  useEffect(() => {
    const f = () => setTick((x) => x + 1);
    window.addEventListener("stockapp:refresh", f);
    return () => window.removeEventListener("stockapp:refresh", f);
  }, []);

  const same = !!(path && got && entityKey(got.path) === entityKey(path));
  const env = same ? got!.env : null;
  const err = path && error && entityKey(error.path) === entityKey(path) ? error.e : null;
  return { data: env ? env.data : null, env, error: err, loading, stale: same && got!.path !== path, reload };
}

/** 기준 시각(맥락)을 붙여 부르고, 실시간이면 5초마다 갱신한다. */
export function useTimed<T = Json>(base: string | null, extra?: Record<string, string | number | undefined | null | boolean>): Loaded<T> {
  const { sel, timeParams } = useSel();
  const path = base ? base + qs({ ...timeParams, ...(extra || {}) }) : null;
  return useApi<T>(path, { poll: sel.mode === "live" ? 5000 : undefined, timeout: 20000 });
}

/** 이름표(테마·종목·전략)와 그날 테마 구성. 선택 요약·선택 규칙에 쓴다. */
export function useMeta() {
  const { sel } = useSel();
  return useApi<any>(`/api/meta${sel.mode !== "live" && sel.date ? `?date=${sel.date}` : ""}`);
}

/** 화면별 보기 상태(필터·탭 등)를 세션 동안 기억한다. 다른 화면에 다녀와도 복원. */
export function useViewState<T>(key: string, init: T): [T, (v: T) => void] {
  const k = `stockapp.view.${key}`;
  const [v, setV] = useState<T>(() => {
    try {
      const s = sessionStorage.getItem(k);
      return s ? { ...init, ...JSON.parse(s) } : init;
    } catch {
      return init;
    }
  });
  const put = useCallback((x: T) => {
    setV(x);
    try { sessionStorage.setItem(k, JSON.stringify(x)); } catch { /* 무시 */ }
  }, [k]);
  return [v, put];
}

/** 스크롤 위치를 화면별로 기억했다가 돌아오면 복원한다. */
export function useScrollMemory(key: string, ready: boolean) {
  const k = `stockapp.scroll.${key}`;
  useEffect(() => {
    if (!ready) return;
    const y = Number(sessionStorage.getItem(k) || 0);
    if (y) window.scrollTo(0, y);
    const save = () => sessionStorage.setItem(k, String(window.scrollY));
    window.addEventListener("scroll", save, { passive: true });
    return () => window.removeEventListener("scroll", save);
  }, [k, ready]);
}

/** 좁은 화면(모바일·작은 태블릿) 여부. 목록·상세 배치를 바꾸는 데 쓴다. */
export function useNarrow(px = 860): boolean {
  const q = `(max-width: ${px}px)`;
  const [n, setN] = useState(() => typeof window !== "undefined" && window.matchMedia(q).matches);
  useEffect(() => {
    const m = window.matchMedia(q);
    const on = () => setN(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, [q]);
  return n;
}

/** 로그인 상태(/api/auth/me). 한 번만 불러 여러 화면이 같이 쓴다. guest=true 면 로그인 없이 보기(읽기 전용). */
export interface Me {
  mode: string; authenticated?: boolean; user: { sub: string; nickname: string } | null; guest?: boolean; login_url?: string;
  /** 데이터 관리 관리자 여부(서버 판정, STOCK-02). 관리자 ID 원문은 오지 않는다 */
  admin?: boolean; admin_configured?: boolean; admin_reason?: string; admin_strict?: boolean; data_area?: boolean;
}
let meP: Promise<Me | null> | null = null;
export function loadMe(): Promise<Me | null> {
  if (!meP) meP = fetch("/api/auth/me").then((r) => r.json()).catch(() => null);
  return meP;
}
export function useMe(): { me: Me | null; ready: boolean } {
  const [s, setS] = useState<{ me: Me | null; ready: boolean }>({ me: null, ready: false });
  useEffect(() => {
    let on = true;
    loadMe().then((me) => on && setS({ me, ready: true }));
    return () => { on = false; };
  }, []);
  return s;
}

/** 로그인 없이 보기(읽기 전용)인가. 저장·실행 버튼을 비활성으로 두고 이유를 보여 줄 때 쓴다. */
export function useGuest(): boolean {
  return !!useMe().me?.guest;
}
