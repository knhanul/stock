// 화면 사이의 이야기 연결: 어디에서 무엇을 보고 이 종목을 골랐는지 한 줄로 이어 준다. 이 탭 안에서만 기억한다(서버에 보내지 않음).
import { useLocation } from "react-router-dom";
import { useSel } from "./ctx";
import { useMeta } from "./hooks";

const KEY = "stockapp.why";
interface Why { symbol: string; text: string; from: string; at: string }

/** 종목을 고른 이유를 남긴다. at 은 그때의 기준 시각 */
export function noteWhy(symbol: string, from: string, text: string, at = "") {
  try { sessionStorage.setItem(KEY, JSON.stringify({ symbol, from, text, at })); } catch { /* 저장 불가: 이어 보여 주지 않는다 */ }
}
function readWhy(symbol: string): Why | null {
  try { const w = JSON.parse(sessionStorage.getItem(KEY) || "null"); return w?.symbol === symbol ? w : null; } catch { return null; }
}

const STEPS: [string, string, RegExp][] = [
  ["/symbol", "종목", /^(\/m)?\/symbol$/], ["/story", "장면 차트", /^(\/story|\/m\/chart)$/], ["/watch", "관찰", /^(\/m)?\/watch(\/|$)/], ["/experiment", "가상 실험", /^(\/m)?\/experiment$/],
];

export function ContextLine() {
  const { sel, go } = useSel();
  const { pathname } = useLocation();
  const meta = useMeta().data;
  const cur = STEPS.findIndex(([, , re]) => re.test(pathname));
  if (cur < 0 || !sel.symbol) return null;
  const w = readWhy(sel.symbol), name = meta?.symbols?.[sel.symbol]?.name;
  if (!name) return null;
  return (
    <div className="ctxline small" role="note" aria-label="이 종목을 보는 이유와 다음 단계">
      <span><b>{name}</b> {w ? <>{w.from}에서 골랐습니다{w.at && `(${w.at} 기준)`}. <span className="muted">{w.text}</span></> : <span className="muted">이 종목을 순서대로 이어서 볼 수 있습니다.</span>}</span>
      <span className="ctxline-s">{STEPS.map(([p, l], i) => (
        <span key={p}>{i > 0 && <span aria-hidden className="muted"> › </span>}{i === cur ? <b aria-current="step">{l}</b> : <button type="button" className="link" onClick={() => go(p, { symbol: sel.symbol })}>{l}</button>}</span>))}</span>
    </div>
  );
}
