// 스마트폰 화면(/m)의 주소 규칙과 화면 선택. 기존 주소는 바꾸지 않는다.
import type { Sel } from "../ctx";

const UI = "stockapp.ui";

/** 휴대폰 크기인가(가로로 눕힌 경우, 펼친 접이식 휴대폰 포함) */
export const isPhone = () => window.matchMedia("(max-width: 600px), (max-width: 720px) and (pointer: coarse), (max-height: 500px) and (pointer: coarse)").matches;

/** 스마트폰 화면을 쓸지. 사용자가 PC 화면을 골라 두었으면 따른다 */
export function preferPhone(): boolean {
  try { if (localStorage.getItem(UI) === "pc") return false; } catch { /* 저장소를 못 쓰면 화면 크기로만 정한다 */ }
  return isPhone();
}

export function setPhoneUi(v: "pc" | "phone") {
  try { if (v === "pc") localStorage.setItem(UI, "pc"); else localStorage.removeItem(UI); } catch { /* 무시 */ }
}

/** 짝이 되는 스마트폰 화면이 있는 주소(나머지는 기존 화면이 열린다) */
const PAIR: Record<string, string> = { "/home": "/m", "/market": "/m/market", "/theme": "/m/theme", "/watch": "/m/watch", "/stories": "/m/story", "/learn": "/m/learn",
  "/stories/similar": "/m/similar", "/stories/events": "/m/events", "/stories/calendar": "/m/calendar", "/stories/archive": "/m/archive", "/story": "/m/chart", "/replay": "/m/replay", "/lab": "/m/lab", "/trend-lab": "/m/trend-lab", "/experiment": "/m/experiment", "/batch": "/m/batch", "/performance": "/m/record" };

export function toPhone(path: string, patch?: Partial<Sel>): string {
  const [p, q = ""] = path.split("?");
  if (p === "/symbol") return patch?.symbol ? "/m/symbol" : "/m/find";
  if (p === "/watch" && q) { const id = new URLSearchParams(q).get("watch_id"); if (id) return `/m/watch/${id}`; }
  if (p.startsWith("/learn/")) return `/m${path}`;
  return PAIR[p] ? PAIR[p] + (q && `?${q}`) : path;
}
/** 휴대폰에서 기존 주소(북마크·열려 있던 탭·메뉴)로 들어왔을 때 대신 열 스마트폰 주소. 짝이 없으면 null */
export function phoneOf(loc: { pathname: string; search: string; hash: string }): string | null {
  const sp = new URLSearchParams(loc.search);
  const id = loc.pathname === "/watch" ? sp.get("watch_id") : null;
  const to = toPhone(loc.pathname + (id ? `?watch_id=${encodeURIComponent(id)}` : ""), { symbol: sp.get("symbol") || undefined });
  if (to !== "/m" && !to.startsWith("/m/")) return null;
  if (id) sp.delete("watch_id");
  const q = sp.toString();
  return to + (q && `?${q}`) + loc.hash;
}
