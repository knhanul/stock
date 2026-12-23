// 직접 바꿔 보기. 값을 바꾸면 숫자·그림·설명이 바로 바뀐다. 맞히기·점수·다음 단계 잠금은 없다.
import { useId, useState, type ReactNode } from "react";
import { fmt } from "../api";
import type { LabText } from "./articles";
import { ATR, BO, breadth, BREADTH, breakout, firstRsi, NB, netBuy, relStrength, relVolume, RS, RSI, RV, RV_AVG, SHARE, themeShare, trueRange, VW, vwap } from "./calc";

const won = (v: number) => `${v.toLocaleString("ko-KR")}원`;

/** 기준값보다 작을 때·같을 때·클 때의 문구 */
const state = (t: LabText, v: number, at: number) => t.states[v < at ? 0 : v === at ? 1 : 2];

export function Lab({ t }: { t: LabText }) {
  switch (t.kind) {
    case "breadth": return <BreadthLab t={t} />;
    case "vwap": return <VwapLab t={t} />;
    case "breakout": return <BreakoutLab t={t} />;
    case "share": return <ShareLab t={t} />;
    case "relvol": return <RelVolLab t={t} />;
    case "netbuy": return <NetBuyLab t={t} />;
    case "rsi": return <RsiLab t={t} />;
    case "atr": return <AtrLab t={t} />;
    case "relstrength": return <RelStrengthLab t={t} />;
  }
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

/** 0에서 시작하는 서로 독립된 막대. hot 은 막대 안에서 진하게 칠할 부분의 값 */
function Bars({ max, rows, label }: { max: number; rows: { l: string; v: number; text: string; hot?: number }[]; label: string }) {
  return (
    <div className="hbars" role="img" aria-label={`${label}: ${rows.map((r) => `${r.l} ${r.text}`).join(", ")}`}>
      {rows.map((r) => <div key={r.l}><span>{r.l}</span><span className="hbar"><i style={{ width: `${(r.v / max) * 100}%` }}>{!!r.hot && <b style={{ width: `${(r.hot / r.v) * 100}%` }} />}</i></span><strong>{r.text}</strong></div>)}
    </div>
  );
}

const eok = (v: number) => `${v.toLocaleString("ko-KR")}억 원`;
const signed = (v: number) => `${v > 0 ? "+" : ""}${eok(v)}`;

function ShareLab({ t }: { t: LabText }) {
  const [n, setN] = useState(SHARE.start);
  const v = themeShare(n), o = themeShare(SHARE.start);
  return (
    <Frame t={t} changed={n !== SHARE.start} reset={() => setN(SHARE.start)}
      control={<Slider label={t.input} value={n} text={eok(n)} min={SHARE.min} max={SHARE.max} step={SHARE.step} onChange={setN} />} text={t.states[n > 0 ? 1 : 0]}
      compare={[["A · D 거래대금", `${eok(o.a)} · ${eok(o.d)}`, `${eok(v.a)} · ${eok(v.d)}`], ["시장 합계(중복 제거)", eok(o.market), eok(v.market)], ["테마 가 점유율", `${o.gaPct}%`, `${v.gaPct}%`], ["테마 나 점유율", `${o.naPct}%`, `${v.naPct}%`], ["두 점유율 합", `${o.sum}%`, `${v.sum}%`]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">두 점유율 합</span><b>{v.sum}%</b><span className="small">{v.gaPct}% + {v.naPct}%</span></div>
        <div>
          <Bars label="누적 거래대금" max={SHARE.market} rows={[{ l: "관측 시장", v: v.market, text: eok(v.market), hot: v.a }, { l: "테마 가", v: v.ga, text: `${eok(v.ga)} · ${v.gaPct}%`, hot: v.a }, { l: "테마 나", v: v.na, text: `${eok(v.na)} · ${v.naPct}%`, hot: v.a }]} />
          <div className="lab-key small"><span><i className="hot" />겹치는 종목 A</span><span><i className="rest" />나머지 종목</span></div>
        </div>
      </div>
    </Frame>
  );
}

function RelVolLab({ t }: { t: LabText }) {
  const [n, setN] = useState(RV.start);
  const ju = (v: number) => `${v.toLocaleString("ko-KR")}주`, x = (v: number) => `${relVolume(v).toFixed(1)}배`;
  return (
    <Frame t={t} changed={n !== RV.start} reset={() => setN(RV.start)}
      control={<Slider label={t.input} value={n} text={ju(n)} min={RV.min} max={RV.max} step={RV.step} onChange={setN} />} text={state(t, n, RV_AVG)}
      compare={[["이전 5거래일 평균", ju(RV_AVG), ju(RV_AVG)], ["오늘 동시간 누적", ju(RV.start), ju(n)], ["누적 상대 거래량", x(RV.start), x(n)]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">누적 상대 거래량</span><b>{x(n)}</b><span className="small">{ju(n)} ÷ {ju(RV_AVG)}</span></div>
        <Bars label="같은 시각까지의 누적 거래량" max={RV.max} rows={[{ l: "이전 5거래일 동시간 평균", v: RV_AVG, text: ju(RV_AVG) }, { l: "오늘 동시간 누적", v: n, text: ju(n), hot: n }]} />
      </div>
    </Frame>
  );
}

function NetBuyLab({ t }: { t: LabText }) {
  const [n, setN] = useState(NB.start);
  const v = netBuy(n), o = netBuy(NB.start);
  const idx = `${NB.index}%`;
  return (
    <Frame t={t} changed={n !== NB.start} reset={() => setN(NB.start)}
      control={<Slider label={t.input} value={n} text={eok(n)} min={NB.min} max={NB.max} step={NB.step} onChange={setN} />} text={state(t, n, NB.sell)}
      compare={[["매수 거래대금", eok(NB.start), eok(n)], ["매도 거래대금", eok(NB.sell), eok(NB.sell)], ["순매수 거래대금", signed(o.net), signed(v.net)], ["방향", o.dir, v.dir], ["가상 지수(고정)", idx, idx]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">매수 - 매도</span><b>{signed(v.net)}</b><span className="small">{v.dir}</span></div>
        <Bars label="거래대금" max={NB.max} rows={[{ l: "매수", v: n, text: eok(n), hot: n }, { l: "매도", v: NB.sell, text: eok(NB.sell) }]} />
      </div>
      <p className="small lab-side">가상 지수 등락률 <span className="down">▼ {idx}</span> <span className="muted">수급으로 계산한 값이 아니라 따로 고정한 숫자입니다.</span></p>
    </Frame>
  );
}

const plus = (v: number, unit: string) => `${v > 0 ? "+" : ""}${v.toLocaleString("ko-KR")}${unit}`;

function RsiLab({ t }: { t: LabText }) {
  const [n, setN] = useState(RSI.start);
  const v = firstRsi(n), o = firstRsi(RSI.start);
  const avg = (x: number) => `${(x / RSI.n).toFixed(2)}원`;
  return (
    <Frame t={t} changed={n !== RSI.start} reset={() => setN(RSI.start)}
      control={<Slider label={t.input} value={n} text={plus(n, "원")} min={RSI.min} max={RSI.max} step={RSI.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["마지막 종가", won(o.close), won(v.close)], ["평균 상승 폭", avg(o.gain), avg(v.gain)], ["평균 하락 폭", avg(o.loss), avg(v.loss)], ["첫 RSI", o.rsi.toFixed(2), v.rsi.toFixed(2)]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">첫 RSI</span><b>{v.rsi.toFixed(2)}</b><span className="small">100 × {v.gain} ÷ ({v.gain} + {v.loss})</span></div>
        <div>
          <Bars label="14회 변화의 폭 합계" max={RSI.loss - RSI.min} rows={[{ l: "상승 폭 합계", v: v.gain, text: won(v.gain), hot: v.gain }, { l: "하락 폭 합계", v: v.loss, text: won(v.loss) }]} />
          <div className="gauge" role="img" aria-label={`RSI 눈금 0에서 100 중 ${v.rsi.toFixed(2)}. 참고선은 30과 70`}>
            <span className="gauge-t">RSI 눈금(0~100)</span>
            <div className="gauge-b">{[30, 70].map((x) => <i key={x} style={{ left: `${x}%` }} />)}<b style={{ left: `${v.rsi}%` }} /></div>
            <div className="gauge-n">{[0, 30, 70, 100].map((x) => <span key={x} style={{ left: `${x}%` }}>{x}</span>)}</div>
          </div>
          <p className="small muted">점선 30·70은 참고선이며 사고파는 신호가 아닙니다.</p>
        </div>
      </div>
    </Frame>
  );
}

function AtrLab({ t }: { t: LabText }) {
  const [n, setN] = useState(ATR.start);
  const v = trueRange(n), o = trueRange(ATR.start);
  const dec = (x: number) => `${x.toFixed(2)}원`;
  const x = (p: number) => 30 + ((p - 9_650) / 900) * 460;
  const [a, b] = v.at === 0 ? [n, ATR.high] : v.at === 2 ? [ATR.low, n] : [ATR.low, ATR.high];
  const row = (l: string, d: number) => ({ l, v: d, text: won(d), hot: d === v.tr ? d : 0 });
  return (
    <Frame t={t} changed={n !== ATR.start} reset={() => setN(ATR.start)}
      control={<Slider label={t.input} value={n} text={won(n)} min={ATR.min} max={ATR.max} step={ATR.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["이전 봉 종가", won(ATR.start), won(n)], ["현재 봉 저가 · 고가(고정)", `${won(ATR.low)} · ${won(ATR.high)}`, `${won(ATR.low)} · ${won(ATR.high)}`], ["현재 TR", won(o.tr), won(v.tr)], ["ATR(14개 단순 평균)", dec(o.atr), dec(v.atr)]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">ATR</span><b>{dec(v.atr)}</b><span className="small">({ATR.prior.toLocaleString("ko-KR")} + TR {v.tr}) ÷ {ATR.n}</span></div>
        <div className="dists">
          <svg viewBox="0 0 520 150" className="lab-svg" role="img" aria-label={`가격 위치: 이전 종가 ${won(n)}, 현재 봉 저가 ${won(ATR.low)}에서 고가 ${won(ATR.high)}. TR ${won(v.tr)}`}>
            <text x={x(n)} y={22} textAnchor={n < 9_800 ? "start" : n > 10_350 ? "end" : "middle"} dx={n < 9_800 ? -8 : n > 10_350 ? 8 : 0} className="lab-ax strong">이전 종가 {fmt.num(n)}</text>
            <line x1={x(9_650)} x2={x(10_550)} y1={48} y2={48} stroke="#c3c9d3" strokeWidth={2} />
            <line x1={x(ATR.low)} x2={x(ATR.high)} y1={48} y2={48} stroke="#1c64d1" strokeWidth={10} />
            {[ATR.low, ATR.high].map((p) => <line key={p} x1={x(p)} x2={x(p)} y1={38} y2={58} stroke="#1c64d1" strokeWidth={3} />)}
            <circle cx={x(n)} cy={48} r={7} fill="#c2570c" stroke="#fff" strokeWidth={2} />
            <text x={x(10_250)} y={80} textAnchor="middle" className="lab-ax">현재 봉 {fmt.num(ATR.low)}~{fmt.num(ATR.high)}</text>
            <line x1={x(a)} x2={x(b)} y1={106} y2={106} stroke="#1f2937" strokeWidth={2} />
            {[a, b].map((p) => <line key={p} x1={x(p)} x2={x(p)} y1={99} y2={113} stroke="#1f2937" strokeWidth={2} />)}
            <text x={(x(a) + x(b)) / 2} y={134} textAnchor="middle" className="lab-ax strong">TR {won(v.tr)}</text>
          </svg>
          <Bars label="세 거리" max={ATR.high - ATR.min} rows={[row("고가 - 저가", v.range), row("|고가 - 이전 종가|", v.toHigh), row("|저가 - 이전 종가|", v.toLow)]} />
          <div className="lab-key small"><span><i className="hot" />가장 큰 거리(TR)</span><span><i className="rest" />나머지 거리</span></div>
        </div>
      </div>
    </Frame>
  );
}

function RelStrengthLab({ t }: { t: LabText }) {
  const [n, setN] = useState(RS.start);
  const v = relStrength(n), o = relStrength(RS.start);
  const span = RS.max - RS.min, zero = (-RS.min / span) * 100;
  const pct = (x: number) => `${x > 0 ? "▲ " : x < 0 ? "▼ " : ""}${plus(x, "%")}`;
  const rows: [string, number][] = [["시장 지수(고정)", RS.market], ["종목", n]];
  return (
    <Frame t={t} changed={n !== RS.start} reset={() => setN(RS.start)}
      control={<Slider label={t.input} value={n} text={plus(n, "%")} min={RS.min} max={RS.max} step={RS.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["시장 지수 등락률(고정)", plus(RS.market, "%"), plus(RS.market, "%")], ["종목 등락률", plus(RS.start, "%"), plus(n, "%")], ["시장 대비 상대강도", plus(o.pp, "%p"), plus(v.pp, "%p")]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">시장 대비 상대강도</span><b>{plus(v.pp, "%p")}</b><span className="small">{plus(n, "%")} - ({plus(RS.market, "%")})</span></div>
        <div className="hbars dbars" role="img" aria-label={`등락률: ${rows.map(([l, x]) => `${l} ${plus(x, "%")}`).join(", ")}. 0% 기준선`}>
          {rows.map(([l, x]) => <div key={l}><span>{l}</span>
            <span className="dbar"><i className={x < 0 ? "d" : "u"} style={{ left: `${x < 0 ? zero + (x / span) * 100 : zero}%`, width: `${(Math.abs(x) / span) * 100}%` }} /><em style={{ left: `${zero}%` }} /></span>
            <strong className={x > 0 ? "up" : x < 0 ? "down" : ""}>{pct(x)}</strong></div>)}
          <div aria-hidden><span /><span className="dbar-n"><span style={{ left: 0 }}>{RS.min}%</span><span style={{ left: `${zero}%` }}>0%</span><span style={{ left: "100%" }}>+{RS.max}%</span></span><strong /></div>
        </div>
      </div>
    </Frame>
  );
}
