// 직접 바꿔 보기 3종. 값을 바꾸면 숫자·그림·설명이 바로 바뀐다. 맞히기·점수·다음 단계 잠금은 없다.
import { useId, useState, type ReactNode } from "react";
import { fmt } from "../api";
import type { LabKind } from "./articles";
import { BO, breadth, BREADTH, breakout, VW, vwap } from "./calc";

const won = (v: number) => `${v.toLocaleString("ko-KR")}원`;

export function Lab({ kind }: { kind: LabKind }) {
  return kind === "breadth" ? <BreadthLab /> : kind === "vwap" ? <VwapLab /> : <BreakoutLab />;
}

function Frame({ setup, control, children, text, compare, changed, reset }: { setup: string; control: ReactNode; children: ReactNode; text: ReactNode; compare: [string, string, string][]; changed: boolean; reset: () => void }) {
  return (
    <div className="lab">
      <div className="lab-h"><span className="pill pill-warn">교육용 가상 사례</span> <span className="small muted">{setup}</span></div>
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

function BreadthLab() {
  const [n, setN] = useState(BREADTH.start);
  const b = breadth(n), o = breadth(BREADTH.start);
  const text = b.up > b.down ? `지수가 오르고, 오른 종목(${b.up}개)도 내린 종목(${b.down}개)보다 많습니다. 상승이 여러 종목에 퍼진 모습입니다.`
    : b.up === b.down ? `지수는 올랐지만 오른 종목과 내린 종목이 ${b.up}개로 같습니다. 지수만 봐서는 이 상황을 알 수 없습니다.`
    : `지수는 올랐지만 내린 종목(${b.down}개)이 오른 종목(${b.up}개)보다 많습니다. 크기가 큰 일부 종목이 지수를 끌어올렸을 수 있습니다.`;
  return (
    <Frame setup={`지수 +${BREADTH.index}%는 그대로 두고, 관측한 ${BREADTH.total}종목 중 오른 종목 수만 바꿉니다(보합 ${BREADTH.flat}개 고정).`} changed={n !== BREADTH.start} reset={() => setN(BREADTH.start)}
      control={<Slider label="오른 종목 수" value={n} text={`${b.up}개`} min={0} max={BREADTH.max} onChange={setN} />} text={text}
      compare={[["지수", `+${BREADTH.index}%`, `+${BREADTH.index}%`], ["상승 종목 비율", `${o.pct}%`, `${b.pct}%`], ["오른 · 보합 · 내린", `${o.up} · ${o.flat} · ${o.down}`, `${b.up} · ${b.flat} · ${b.down}`]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">상승 종목 비율</span><b>{b.pct}%</b><span className="small">지수 <span className="up">▲ +{BREADTH.index}%</span></span></div>
        <div>
          <div className="waffle" role="img" aria-label={`100종목 중 상승 ${b.up}, 보합 ${b.flat}, 하락 ${b.down}`}>{Array.from({ length: 100 }, (_, i) => <i key={i} className={i < b.up ? "u" : i < b.up + b.flat ? "f" : "d"} />)}</div>
          <div className="lab-key small"><span><i className="u" />▲ 상승 {b.up}</span><span><i className="f" />보합 {b.flat}</span><span><i className="d" />▼ 하락 {b.down}</span></div>
        </div>
      </div>
    </Frame>
  );
}

function VwapLab() {
  const [n, setN] = useState(VW.start);
  const v = vwap(n), o = vwap(VW.start);
  const y = (p: number) => 180 - ((p - 9_900) / 1_200) * 160;
  const w = (q: number) => q * 34;
  const text = v.high === 0 ? "모두 10,000원에서 거래돼 평균도 10,000원입니다." : v.high === VW.total ? "모두 11,000원에서 거래돼 평균도 11,000원입니다."
    : v.high === v.low ? "두 가격에서 같은 양이 거래돼 평균이 한가운데인 10,500원에 놓입니다." : `${v.high < v.low ? "10,000원" : "11,000원"}에서 더 많이 거래돼 평균이 그쪽으로 끌려갑니다. 가격은 그대로인데 거래량만으로 평균이 움직였습니다.`;
  const row = (p: number, q: number) => (
    <g key={p}><text x={0} y={y(p) + 4} className="lab-ax">{won(p)}</text>{q > 0 && <rect x={70} y={y(p) - 13} width={w(q)} height={26} rx={4} fill="#8fb4ea" />}<text x={76 + w(q)} y={y(p) + 4} className="lab-ax">{q}주</text></g>
  );
  return (
    <Frame setup={`모두 ${VW.total}주를 10,000원과 11,000원에 나누어 거래합니다.`} changed={n !== VW.start} reset={() => setN(VW.start)}
      control={<Slider label="11,000원에 거래된 양" value={n} text={`${v.high}주`} min={0} max={VW.total} onChange={setN} />} text={text}
      compare={[["VWAP", won(o.avg), won(v.avg)], ["거래대금", won(o.value), won(v.value)], ["10,000원 · 11,000원", `${o.low}주 · ${o.high}주`, `${v.low}주 · ${v.high}주`]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">VWAP</span><b>{won(v.avg)}</b><span className="small">{won(v.value)} ÷ {VW.total}주</span></div>
        <svg viewBox="0 0 520 200" className="lab-svg" role="img" aria-label={`10,000원에서 ${v.low}주, 11,000원에서 ${v.high}주, 평균선 ${won(v.avg)}`}>
          {row(VW.high, v.high)}{row(VW.low, v.low)}
          <line x1={70} x2={430} y1={y(v.avg)} y2={y(v.avg)} stroke="#c2570c" strokeWidth={2.5} className="lab-move" />
          <text x={436} y={y(v.avg) + 4} className="lab-ax strong">평균 {fmt.num(v.avg)}</text>
        </svg>
      </div>
    </Frame>
  );
}

const PRESET = [9_970, 10_000, 10_030];
function BreakoutLab() {
  const [n, setN] = useState(BO.start);
  const r = breakout(n), o = breakout(BO.start);
  const y = (p: number) => 180 - ((p - 9_880) / 290) * 165;
  const twice = (x: typeof r) => (x.twice ? "해당" : "해당 없음"), back = (x: typeof r) => (x.back ? "해당" : "해당 없음");
  const text = r.back ? `다음 봉이 기준선보다 ${won(-r.diff)} 낮게 마감했습니다. 한 번 넘었지만 바로 되돌아온 모습입니다.`
    : r.diff === 0 ? "다음 봉이 기준선과 같은 값에서 마감했습니다. 넘은 것도, 아래로 내려온 것도 아니어서 두 조건 모두 해당하지 않습니다."
    : `다음 봉도 기준선보다 ${won(r.diff)} 높게 마감해 두 번 연속 넘었습니다. 다만 이 조건 하나가 기법 전체의 판정은 아닙니다.`;
  const dot = (x: number, p: number, l: string) => (
    <g><line x1={x} x2={x} y1={y(BO.line)} y2={y(p)} stroke="#c3c9d3" strokeWidth={2} /><circle cx={x} cy={y(p)} r={7} fill="#1c64d1" stroke="#fff" strokeWidth={2} />
      <text x={x + 14} y={y(p) + 4} className="lab-ax strong">{l} {fmt.num(p)}</text></g>
  );
  return (
    <Frame setup={`첫 5분 고점 ${won(BO.line)}, 처음 넘은 봉의 종가 ${won(BO.first)}. 다음 봉의 종가를 바꿉니다.`} changed={n !== BO.start} reset={() => setN(BO.start)}
      control={<><Slider label="다음 봉 종가" value={n} text={won(n)} min={BO.min} max={BO.max} step={BO.step} onChange={setN} />
        <span className="lab-pre" role="group" aria-label="자주 보는 값">{PRESET.map((p) => <button key={p} type="button" className={`ghost small-btn ${n === p ? "on" : ""}`} aria-pressed={n === p} onClick={() => setN(p)}>{won(p)}</button>)}</span></>} text={text}
      compare={[["다음 봉 종가", won(o.next), won(r.next)], ["두 번 연속 초과", twice(o), twice(r)], ["돌파 후 되돌림", back(o), back(r)]]}>
      <svg viewBox="0 0 520 200" className="lab-svg wide" role="img" aria-label={`기준선 ${won(BO.line)}, 첫 종가 ${won(BO.first)}, 다음 종가 ${won(n)}`}>
        <line x1={0} x2={520} y1={y(BO.line)} y2={y(BO.line)} stroke="#c2570c" strokeWidth={2} strokeDasharray="6 4" />
        <text x={0} y={y(BO.line) - 7} className="lab-ax strong">첫 5분 고점 10,000</text>
        {dot(180, BO.first, "첫 돌파")}{dot(350, n, "다음 봉")}
      </svg>
      <div className="lab-sides">
        <div className={r.twice ? "yes" : ""}><b>두 번 연속 초과</b><span>{r.twice ? "✓ 해당" : "해당 없음"}</span><small>두 종가가 모두 기준선보다 높을 때</small></div>
        <div className={r.back ? "yes" : ""}><b>돌파 후 되돌림</b><span>{r.back ? "✓ 해당" : "해당 없음"}</span><small>다음 종가가 기준선보다 낮을 때</small></div>
      </div>
    </Frame>
  );
}
