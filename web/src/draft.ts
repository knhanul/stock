// 편집 초안: 종목 장면 차트와 기법 연구소가 같은 초안을 공유한다(저장 전 spec).
// localStorage에 전략별로 남겨 화면을 옮기거나 새로고침해도 유실되지 않는다. 저장하거나 '저장한 버전으로 복원'하면 지운다.
import type { Json } from "./api";

export interface Draft {
  sid: string;
  base_version: number;
  spec: Json;
  updated: number;
  /** 마지막으로 고친 화면 */
  from: "story" | "lab";
}

const K = (sid: string) => `stockapp.draft.${sid}`;

export function loadDraft(sid: string | undefined | null): Draft | null {
  if (!sid) return null;
  try {
    const raw = localStorage.getItem(K(sid));
    return raw ? (JSON.parse(raw) as Draft) : null;
  } catch {
    return null;
  }
}

export function saveDraft(d: Draft): void {
  localStorage.setItem(K(d.sid), JSON.stringify(d));
  window.dispatchEvent(new CustomEvent("stockapp-draft", { detail: d.sid }));
}

export function clearDraft(sid: string): void {
  localStorage.removeItem(K(sid));
  window.dispatchEvent(new CustomEvent("stockapp-draft", { detail: sid }));
}

/** spec['root'] 기준 경로에 값을 넣은 새 spec */
export function setPaths(spec: Json, paths: (string | number)[][], value: Json): Json {
  const out = JSON.parse(JSON.stringify(spec));
  for (const p of paths) {
    let cur = out.root;
    for (let i = 0; i < p.length - 1; i++) {
      if (cur[p[i]] === undefined) cur[p[i]] = typeof p[i + 1] === "number" ? [] : {};
      cur = cur[p[i]];
    }
    cur[p[p.length - 1]] = value;
  }
  return out;
}
