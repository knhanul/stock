// API 호출. 서버 오류는 숨기지 않고 그대로 화면에 올린다(합성 값으로 바꾸지 않음).

import { clearSavedTime, loginNext } from "./loginContext";

export type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

export interface FeedStatus {
  state: string;
  reason?: string;
  last_data_kst: string | null;
  age_s: number | null;
  scenario?: string;
}

export interface Context {
  origin: string;
  origin_label: string;
  date: string;
  as_of: number;
  as_of_kst: string;
  mode: "live" | "fixed" | "replay";
  mode_label: string;
  feed: FeedStatus;
  feed_scenario: string;
  scope: string;
  scope_label: string;
  data_version: string;
  verification: string;
}

export interface Envelope<T = Json> {
  context: Context;
  data: T;
}

export class ApiError extends Error {
  status: number;
  body: Json;
  constructor(status: number, body: Json) {
    const detail = body?.detail && typeof body.detail === "object" ? body.detail.reason || body.detail.error : body?.detail;
    super(body?.reason || detail || body?.error || `HTTP ${status}`);
    this.status = status;
    this.body = body;
  }
}

/** 정해 둔 시간 안에 답이 오지 않아 기다리기를 멈춘 경우 */
export class SlowError extends Error {
  constructor(seconds: number) {
    super(`${seconds}초 안에 답이 오지 않아 기다리기를 멈췄습니다`);
  }
}

export async function api<T = Json>(path: string, init?: { method?: string; body?: Json; signal?: AbortSignal }): Promise<T> {
  const res = await fetch(path, {
    method: init?.method || "GET",
    signal: init?.signal,
    headers: init?.body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  let body: Json = null;
  try {
    body = await res.json();
  } catch {
    body = { error: "응답 해석 실패" };
  }
  if (res.status === 401 && body?.login_url && path !== "/api/auth/me") goLogin(body.login_url);
  if (!res.ok) throw new ApiError(res.status, body);
  return body as T;
}

/** 로그인(누니 ID·카카오)이 필요하면 지금 화면 주소를 들고 로그인으로 이동한다. */
export function goLogin(loginUrl = "/auth/nuni/login") {
  const next = loginNext(window.location.pathname + window.location.search);
  window.location.assign(`${loginUrl}?next=${encodeURIComponent(next)}`);
}

/** 로그아웃: 이 사이트 세션을 지우고 누니 ID 로그아웃 주소(있으면)로 이동한다. */
export async function logout() {
  clearSavedTime();
  try {
    const r = await fetch("/api/auth/logout", { method: "POST" });
    const b = await r.json();
    window.location.assign(b?.redirect || "/");
  } catch {
    window.location.assign("/auth/logout");
  }
}

export function qs(params: Record<string, string | number | undefined | null | boolean>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : "";
}

export const fmt = {
  won(v: number | null | undefined): string {
    if (v === null || v === undefined) return "—";
    return `${Math.round(v).toLocaleString("ko-KR")}원`;
  },
  big(v: number | null | undefined): string {
    if (v === null || v === undefined) return "—";
    const a = Math.abs(v);
    if (a >= 1e12) return `${(v / 1e12).toFixed(2)}조`;
    if (a >= 1e8) return `${(v / 1e8).toFixed(1)}억`;
    if (a >= 1e4) return `${(v / 1e4).toFixed(0)}만`;
    return v.toLocaleString("ko-KR");
  },
  pct(v: number | null | undefined, digits = 2): string {
    if (v === null || v === undefined) return "—";
    return `${v > 0 ? "+" : ""}${v.toFixed(digits)}%`;
  },
  ratio(v: number | null | undefined): string {
    if (v === null || v === undefined) return "—";
    return `${Math.round(v * 100)}%`;
  },
  x(v: number | null | undefined): string {
    if (v === null || v === undefined) return "—";
    return `${v.toFixed(2)}배`;
  },
  /** 근거 값: 단위에 맞게 읽기 쉬운 꼴로 */
  ev(e: { value: unknown; unit?: string }): string {
    const v = e.value, u = e.unit || "";
    if (v === null || v === undefined) return "—";
    if (typeof v !== "number") return `${String(v)}${u}`;
    if (u === "비율") return `${(v * 100).toFixed(1)}%`;
    if (u === "원") return `${fmt.big(v)}원`;
    if (u === "배") return fmt.x(v);
    if (u === "%p" || u === "%") return `${v > 0 ? "+" : ""}${v.toFixed(2)}${u}`;
    return `${fmt.num(v, 2)}${u}`;
  },
  num(v: number | null | undefined, d = 0): string {
    if (v === null || v === undefined) return "—";
    return v.toLocaleString("ko-KR", { maximumFractionDigits: d });
  },
};

export function signClass(v: number | null | undefined): string {
  if (v === null || v === undefined || v === 0) return "flat";
  return v > 0 ? "up" : "down";
}
