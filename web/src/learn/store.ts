// 투자 이야기의 즐겨찾기·최근 읽은 이야기. 서버에 보내지 않고 이 기기의 브라우저에만 둔다.
// - 로그인 계정이 확인되면 계정마다 다른 칸(localStorage). 회원 ID 원문은 남기지 않고 짧은 해시만 칸 이름에 쓴다.
// - 계정을 확인할 수 없으면(로그인 없이 보기·로그인 없는 서버) 이 탭을 닫을 때까지만(sessionStorage).
import { useCallback, useEffect, useState } from "react";
import { useMe, type Me } from "../hooks";

export interface Recent { id: string; at: number; section?: string }
export interface Shelf { fav: string[]; recent: Recent[] }
const EMPTY: Shelf = { fav: [], recent: [] };
const EVENT = "stockapp-learn";
const MAX_RECENT = 10;

function hash(s: string): string {
  let a = 0x811c9dc5, b = 5381;
  for (let i = 0; i < s.length; i++) { const c = s.charCodeAt(i); a = Math.imul(a ^ c, 0x01000193) >>> 0; b = (Math.imul(b, 33) + c) >>> 0; }
  return a.toString(36) + b.toString(36);
}

function slot(me: Me | null): { store: Storage; key: string; kept: boolean } {
  const sub = me && !me.guest ? me.user?.sub : undefined;
  return sub ? { store: localStorage, key: `stockapp.learn.${hash(sub)}`, kept: true } : { store: sessionStorage, key: "stockapp.learn.visit", kept: false };
}

function read(me: Me | null): Shelf {
  try {
    const { store, key } = slot(me);
    const x = JSON.parse(store.getItem(key) || "null");
    return x ? { fav: Array.isArray(x.fav) ? x.fav : [], recent: Array.isArray(x.recent) ? x.recent : [] } : EMPTY;
  } catch {
    return EMPTY;
  }
}

export function useShelf() {
  const { me, ready } = useMe();
  const [shelf, setShelf] = useState<Shelf>(EMPTY);
  useEffect(() => {
    if (!ready) return;
    const on = () => setShelf(read(me));
    on();
    window.addEventListener(EVENT, on);
    window.addEventListener("storage", on);
    return () => { window.removeEventListener(EVENT, on); window.removeEventListener("storage", on); };
  }, [me, ready]);
  const change = useCallback((f: (s: Shelf) => Shelf) => {
    if (!ready) return;
    const { store, key } = slot(me);
    try { store.setItem(key, JSON.stringify(f(read(me)))); } catch { /* 저장 불가: 이번 화면에서만 */ }
    window.dispatchEvent(new Event(EVENT));
  }, [me, ready]);
  const toggleFav = useCallback((id: string) => change((s) => ({ ...s, fav: s.fav.includes(id) ? s.fav.filter((x) => x !== id) : [id, ...s.fav] })), [change]);
  const visit = useCallback((id: string, section?: string) => change((s) => ({ ...s, recent: [{ id, at: Date.now(), section }, ...s.recent.filter((r) => r.id !== id)].slice(0, MAX_RECENT) })), [change]);
  return { shelf, ready, kept: ready && slot(me).kept, toggleFav, visit };
}
