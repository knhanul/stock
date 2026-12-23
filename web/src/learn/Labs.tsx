// 직접 바꿔 보기 3종. 값을 바꾸면 숫자·그림·설명이 바로 바뀐다. 맞히기·점수·다음 단계 잠금은 없다.
import { useId, useState, type ReactNode } from "react";
import { fmt } from "../api";
import type { LabText } from "./articles";
import { BO, breadth, BREADTH, breakout, VW, vwap } from "./calc";

const won = (v: number) => `${v.toLocaleString("ko-KR")}원`;

/** 기준값보다 작을 때·같을 때·클 때의 문구 */
const state = (t: LabText, v: number, at: number) => t.states[v < at ? 0 : v === at ? 1 : 2];

export function Lab({ t }: { t: LabText }) {
  return t.kind === "breadth" ? <BreadthLab t={t} /> : t.kind === "vwap" ? <VwapLab t={t} /> : <BreakoutLab t={t} />;
}

function Frame({ t, control, children, text, compare, changed, reset }: { t: LabText; control: ReactNode; children: ReactNode; text: string; compare: [string, string, string][]; changed: boolean; reset: () => void }) {
  return (
    <div className="lab">
      <div className="lab-h"><span className="pill pill-warn">교육용 가상 사례</span> <span className="small muted">{t.notice}</span></div>
      <h3>{t.label}</h3><p>{t.description}</p>
      <div className="lab-c">{control}<button type="button" className="ghost small-btn" disabled={!changed} onClick={reset}>처음 값으로</button></div>
      <div className="lab-g">{children}</div>
      <p className="lab-t" aria-live="polite">{text}</p>
      <table className="lab-cmp small"><caption className="sr-only">원래 사례와 비교</caption>
        <thead><tr><th scope="col"></th><th scope="col">원래 사례</th><th scope="col">지금 값</th></tr></thead>
        <tbody>{compare.map(([l, a, b]) => <tr key={l}><th scope="row">{l}</th><td>{a}</td><td className={a !== b ? "diff" : ""}>{b}</td></tr>)}</tbody></table>
    </div>
  );
}

function Slider({ label, value, text, min, max, step = 1, onChange }: { label: string; value: number; text: string; min: number; max: number; step?: number; onChange: (v: number) => void }) {
  const id = useId();
  return <div className="lab-s"><label htmlFor={id}>{label} <b>{text}</b></label><input id={id} type="range" min={min} max={max} step={step} value={value} aria-valuetext={text} onChange={(e) => onChange(Number(e.target.value))} /></div>;
}

function BreadthLab({ t }: { t: LabText }) {
  const [n, setN] = useState(BREADTH.start);
  const b = breadth(n), o = breadth(BREADTH.start);
  return (
    <Frame t={t} changed={n !== BREADTH.start} reset={() => setN(BREADTH.start)}
      control={<Slider label={t.input} value={n} text={`${b.up}개`} min={0} max={BREADTH.max} onChange={setN} />} text={state(t, b.up, BREADTH.total / 2)}
      compare={[["가상 지수", `+${BREADTH.index}%`, `+${BREADTH.index}%`], ["상승 종목 비율", `${o.pct}%`, `${b.pct}%`], ["상승 · 보합 · 하락", `${o.up} · ${o.flat} · ${o.down}`, `${b.up} · ${b.flat} · ${b.down}`]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">상승 종목 비율</span><b>{b.pct}%</b><span className="small">가상 지수 <span className="up">▲ +{BREADTH.index}%</span></span></div>
        <div>
          <div className="sbar" role="img" aria-label={`관측 ${BREADTH.total}개 중 상승 ${b.up}, 보합 ${b.flat}, 하락 ${b.down}. 기준선은 50%`}>
            <span className="sbar-ref">50%</span>
            {([["u", b.up], ["f", b.flat], ["d", b.down]] as const).map(([k, v]) => v > 0 && <i key={k} className={k} style={{ width: `${(v / BREADTH.total) * 100}%` }} />)}
          </div>
          <div className="lab-key small"><span><i className="u" />▲ 상승 {b.up}</span><span><i className="f" />보합 {b.flat}</span><span><i className="d" />▼ 하락 {b.down}</span></div>
        </div>
      </div>
    </Frame>
  );
}

function VwapLab({ t }: { t: LabText }) {
  const [n, setN] = useState(VW.start);
  const v = vwap(n), o = vwap(VW.start);
  const X1 = 160, X2 = 390, y = (p: number) => 150 - ((p - 9_900) / 1_200) * 130;
  const pct = (d: number) => `+${d.toFixed(2)}%`;
  const bar = (x: number, q: number, l: string) => (
    <g><rect x={x - 26} y={254 - q * 6} width={52} height={q * 6} rx={3} fill="#8fb4ea" /><text x={x} y={248 - q * 6} textAnchor="middle" className="lab-ax strong">{q}주</text>
      <text x={x} y={274} textAnchor="middle" className="lab-ax">{l}</text></g>
  );
  return (
    <Frame t={t} changed={n !== VW.start} reset={() => setN(VW.start)}
      control={<Slider label={t.input} value={n} text={`${v.high}주`} min={VW.min} max={VW.max} onChange={setN} />} text={state(t, v.high, VW.total / 2)}
      compare={[["VWAP", won(o.avg), won(v.avg)], ["VWAP 대비 마지막 가격", pct(o.dist), pct(v.dist)], ["누적 거래대금", won(o.value), won(v.value)], ["10,000원 · 11,000원", `${o.low}주 · ${o.high}주`, `${v.low}주 · ${v.high}주`]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">VWAP</span><b>{won(v.avg)}</b><span className="small">{won(v.value)} ÷ {VW.total}주</span></div>
        <svg viewBox="0 0 520 280" className="lab-svg" role="img" aria-label={`가격은 10,000원에서 11,000원으로, VWAP는 10,000원에서 ${won(v.avg)}으로. 거래량은 첫 거래 ${v.low}주, 다음 거래 ${v.high}주`}>
          {[VW.low, VW.high].map((p) => <g key={p}><line x1={84} x2={X2} y1={y(p)} y2={y(p)} stroke="#e6e9ef" /><text x={0} y={y(p) + 5} className="lab-ax">{won(p)}</text></g>)}
          <line x1={X1} y1={y(VW.low)} x2={X2} y2={y(VW.high)} stroke="#1c64d1" strokeWidth={2.5} />
          <line x1={X1} y1={y(VW.low)} x2={X2} y2={y(v.avg)} stroke="#c2570c" strokeWidth={2.5} strokeDasharray="6 4" />
          <circle cx={X1} cy={y(VW.low)} r={6} fill="#1c64d1" stroke="#fff" strokeWidth={2} />
          <circle cx={X2} cy={y(VW.high)} r={6} fill="#1c64d1" stroke="#fff" strokeWidth={2} />
          <circle cx={X2} cy={y(v.avg)} r={6} fill="#c2570c" stroke="#fff" strokeWidth={2} />
          <text x={X2 + 12} y={y(VW.high) + 2} className="lab-ax strong">가격 {fmt.num(VW.high)}</text>
          <text x={X2 + 12} y={Math.max(y(v.avg) + 5, y(VW.high) + 22)} className="lab-ax strong">VWAP {fmt.num(v.avg)}</text>
          <text x={0} y={226} className="lab-ax">거래량</text><line x1={84} x2={X2 + 40} y1={254} y2={254} stroke="#c3c9d3" />
          {bar(X1, v.low, "첫 거래")}{bar(X2, v.high, "다음 거래")}
        </svg>
      </div>
    </Frame>
  );
}

const PRESET = [9_970, 10_000, 10_030];
function BreakoutLab({ t }: { t: LabText }) {
  const [n, setN] = useState(BO.start);
  const r = breakout(n), o = breakout(BO.start);
  const y = (p: number) => 185 - ((p - 9_880) / 240) * 165;
  const X = [120, 270, 420];
  const twice = (x: typeof r) => (x.twice ? "해당" : "해당 없음"), back = (x: typeof r) => (x.back ? "해당" : "해당 없음");
  const diff = (d: number) => `${d > 0 ? "+" : ""}${won(d)}`;
  const dot = (x: number, p: number, l: string) => (
    <g><circle cx={x} cy={y(p)} r={7} fill="#1c64d1" stroke="#fff" strokeWidth={2} /><text x={x} y={p < BO.line ? y(p) + 25 : y(p) - 14} textAnchor="middle" className="lab-ax strong">{fmt.num(p)}</text>
      <text x={x} y={224} textAnchor="middle" className="lab-ax">{l}</text></g>
  );
  return (
    <Frame t={t} changed={n !== BO.start} reset={() => setN(BO.start)}
      control={<><Slider label={t.input} value={n} text={won(n)} min={BO.min} max={BO.max} step={BO.step} onChange={setN} />
        <span className="lab-pre" role="group" aria-label="자주 보는 값">{PRESET.map((p) => <button key={p} type="button" className={`ghost small-btn ${n === p ? "on" : ""}`} aria-pressed={n === p} onClick={() => setN(p)}>{won(p)}</button>)}</span></>} text={state(t, n, BO.line)}
      compare={[["다음 봉 종가", won(o.next), won(r.next)], ["기준선과의 차이", diff(o.diff), diff(r.diff)], ["두 종가 모두 고점 초과", twice(o), twice(r)], ["돌파 후 되돌림", back(o), back(r)]]}>
      <svg viewBox="0 0 520 230" className="lab-svg wide" role="img" aria-label={`첫 5분 고점 ${won(BO.line)}. 종가는 첫 구간 마지막 봉 ${won(BO.base)}, 돌파 봉 ${won(BO.first)}, 다음 봉 ${won(n)}`}>
        <text x={0} y={y(BO.line) - 4} className="lab-ax">첫 5분 고점</text><text x={0} y={y(BO.line) + 14} className="lab-ax strong">10,000</text>
        <line x1={X[0]} x2={520} y1={y(BO.line)} y2={y(BO.line)} stroke="#c2570c" strokeWidth={2} strokeDasharray="6 4" />
        {r.diff !== 0 && <line x1={X[2]} x2={X[2]} y1={y(BO.line)} y2={y(n)} stroke="#c3c9d3" strokeWidth={2} />}
        <polyline points={[BO.base, BO.first, n].map((p, i) => `${X[i]},${y(p)}`).join(" ")} fill="none" stroke="#1c64d1" strokeWidth={2.5} />
        {dot(X[0], BO.base, "첫 구간 마지막 봉")}{dot(X[1], BO.first, "돌파 봉")}{dot(X[2], n, "다음 봉")}
        <text x={X[2] + 14} y={y(n) + 5} className="lab-ax">{r.diff === 0 ? "" : diff(r.diff)}</text>
      </svg>
      <div className="lab-sides">
        <div className={r.twice ? "yes" : ""}><b>두 종가 모두 고점 초과</b><span>{r.twice ? "✓ 해당" : "해당 없음"}</span><small>돌파 종가와 다음 종가가 모두 기준선보다 높을 때</small></div>
        <div className={r.back ? "yes" : ""}><b>돌파 후 되돌림</b><span>{r.back ? "✓ 해당" : "해당 없음"}</span><small>다음 종가가 기준선보다 낮을 때</small></div>
      </div>
    </Frame>
  );
}
