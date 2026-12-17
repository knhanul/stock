import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, qs, type Envelope, type Json } from "./api";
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
 *  - 늦게 도착한 이전 요청의 응답은 버린다(seq).
 *  - 선택(대상)이 바뀌거나 해제되면 이전 대상의 응답을 즉시 숨긴다(다른 종목 결과가 남지 않음). */
export function useApi<T = Json>(path: string | null, opts?: { poll?: number }): Loaded<T> {
  const [got, setGot] = useState<{ path: string; env: Envelope<T> } | null>(null);
  const [error, setError] = useState<{ path: string; e: ApiError | Error } | null>(null);
  const [loading, setLoading] = useState(false);
  const [tick, setTick] = useState(0);
  const seq = useRef(0);

  const reload = useCallback(() => setTick((x) => x + 1), []);

  useEffect(() => {
    if (!path) {
      seq.current++;
      setLoading(false);
      return;
    }
    const my = ++seq.current;
    setLoading(true);
    api<Envelope<T>>(path)
      .then((r) => {
        if (my !== seq.current) return;
        setGot({ path, env: r });
        setError(null);
      })
      .catch((e) => {
        if (my !== seq.current) return;
        setError({ path, e });
      })
      .finally(() => my === seq.current && setLoading(false));
  }, [path, tick]);

  useEffect(() => {
    if (!path || !opts?.poll) return;
    const id = window.setInterval(() => setTick((x) => x + 1), opts.poll);
    return () => window.clearInterval(id);
  }, [path, opts?.poll]);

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
  return useApi<T>(path, { poll: sel.mode === "live" ? 5000 : undefined });
}
