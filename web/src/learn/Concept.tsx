// 개념 설명: 지표 이름 옆의 작은 버튼과 설명 패널(넓은 화면은 오른쪽, 좁은 화면은 아래에서 올라오는 시트).
// 주소·선택·정렬·스크롤·초안·시계를 건드리지 않는다. 화면을 옮기면 닫힌다.
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { useSel } from "../ctx";
import { useNarrow } from "../hooks";
import { screenTitle } from "../menu";
import { CONCEPTS, conceptArticle, conceptsIn, type ConceptKey } from "./registry";

const Ctx = createContext<{ open: (k: ConceptKey, from: HTMLElement) => void; now: ConceptKey | null } | null>(null);

export function ConceptProvider({ children }: { children: ReactNode }) {
  const [k, setK] = useState<ConceptKey | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const loc = useLocation();
  useEffect(() => setK(null), [loc.pathname]);
  const open = (key: ConceptKey, from: HTMLElement) => { opener.current = from; setK(key); };
  const close = () => { setK(null); opener.current?.focus({ preventScroll: true }); };
  return <Ctx.Provider value={{ open, now: k }}>{children}{k && <Panel k={k} close={close} />}</Ctx.Provider>;
}

function Panel({ k, close }: { k: ConceptKey; close: () => void }) {
  const c = CONCEPTS[k], a = conceptArticle(k);
  const narrow = useNarrow();
  const { go } = useSel();
  const loc = useLocation();
  const box = useRef<HTMLDivElement>(null);
  const shut = useRef(close);
  shut.current = close;
  useEffect(() => { box.current?.querySelector<HTMLElement>(".cp-x")?.focus({ preventScroll: true }); }, [k]);
  useEffect(() => {
    // 뒤에 열려 있는 다른 시트까지 함께 닫히지 않게 먼저 받는다
    const on = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); shut.current(); return; }
      if (e.key !== "Tab" || !narrow || !box.current) return;
      const f = [...box.current.querySelectorAll<HTMLElement>("button, a[href]")];
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    window.addEventListener("keydown", on, true);
    return () => window.removeEventListener("keydown", on, true);
  }, [narrow]);
  return (
    <>
      {narrow && <div className="cp-scrim" aria-hidden onClick={close} />}
      <div ref={box} className={`cp ${narrow ? "cp-sheet" : "cp-side"}`} role="dialog" aria-modal={narrow || undefined} aria-labelledby="cp-t">
        <div className="cp-h"><h2 id="cp-t">{c.term}</h2><button type="button" className="ghost small-btn cp-x" onClick={close}>닫기</button></div>
        <p>{c.easy}</p>
        <h3>왜 보나요</h3><p>{c.why}</p>
        <h3>해석이 어려운 때</h3><p>{c.hard}</p>
        {a && <button type="button" className="cp-more" onClick={() => go(`/learn/${a.slug}`, {}, { from: screenTitle(loc.pathname) || "이전 화면" })}>그림과 이야기로 보기</button>}
      </div>
    </>
  );
}

export function ConceptButton({ k }: { k: ConceptKey }) {
  const c = useContext(Ctx);
  if (!c) return null;
  return <button type="button" className={`cb ${c.now === k ? "on" : ""}`} aria-haspopup="dialog" aria-expanded={c.now === k} aria-label={`${CONCEPTS[k].term} 설명`} title={`${CONCEPTS[k].term} 설명`} onClick={(e) => c.open(k, e.currentTarget)}>?</button>;
}

/** 표시 중인 조건 문구에 나온 개념만 한 줄로 모아 보여 준다(표의 줄마다 반복하지 않음) */
export function ConceptsFor({ text }: { text: string }) {
  const ks = conceptsIn(text);
  if (!ks.length) return null;
  return <div className="cb-line small muted">용어 설명{ks.map((k) => <span key={k}> {CONCEPTS[k].term.split("(")[0]} <ConceptButton k={k} /></span>)}</div>;
}
