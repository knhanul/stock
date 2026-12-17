import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, qs, type Envelope, type Json } from "./api";
import { useSel } from "./ctx";

export interface Loaded<T> {
  data: T | null;
  env: Envelope<T> | null;
  error: ApiError | Error | null;
  loading: boolean;
  reload: () => void;
}

/** GET 하나를 불러온다. live 모드면 주기적으로 다시 불러온다(합성 시계가 흐름). */
export function useApi<T = Json>(path: string | null, opts?: { poll?: number }): Loaded<T> {
  const [env, setEnv] = useState<Envelope<T> | null>(null);
  const [error, setError] = useState<ApiError | Error | null>(null);
  const [loading, setLoading] = useState(false);
  const [tick, setTick] = useState(0);
  const seq = useRef(0);

  const reload = useCallback(() => setTick((x) => x + 1), []);

  useEffect(() => {
    if (!path) return;
    const my = ++seq.current;
    setLoading(true);
    api<Envelope<T>>(path)
      .then((r) => {
        if (my !== seq.current) return;
        setEnv(r);
        setError(null);
      })
      .catch((e) => {
        if (my !== seq.current) return;
        setError(e);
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

  return { data: env ? env.data : null, env, error, loading, reload };
}

/** 기준 시각(맥락)을 붙여 부르고, 실시간이면 5초마다 갱신한다. */
export function useTimed<T = Json>(base: string | null, extra?: Record<string, string | number | undefined | null | boolean>): Loaded<T> {
  const { sel, timeParams } = useSel();
  const path = base ? base + qs({ ...timeParams, ...(extra || {}) }) : null;
  return useApi<T>(path, { poll: sel.mode === "live" ? 5000 : undefined });
}
