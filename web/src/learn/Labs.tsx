// 직접 바꿔 보기. 값을 바꾸면 숫자·그림·설명이 바로 바뀐다. 맞히기·점수·다음 단계 잠금은 없다.
import { useId, useState, type CSSProperties, type ReactNode } from "react";
import { fmt } from "../api";
import type { LabText } from "./articles";
import { last30, XD, AV, macroMix, MX, NC, newsTiming, WF, workflowStage, CO, commodityIndex, dHour, FE, fxExposure, knownBy, presentValue, PV, UK, groupDays, meanMedian, SA, SG, SW, tday, weightRank, outcomeAfter, SC, scoreRank, similarCoverage, SO, SP, AL, alertCooldown, NR, nearCase, QB, quoteBar, candidateHistory, CH, LD, leaderBase, MS, shareBase, CA, capitalOverlap, CB, comparisonBasis, DS, duplicateSignals, costNet, IB, intrabarPath, partialFill, PF, TC, availableBars, EM, environmentMix, LA, minuteAt, sampleFlip, SS, ATR, DD, drawdownPath, OV, PO, realizedPayoff, validationSplit, BO, breadth, BREADTH, breakout, clock, EX, execStrength, failedBreakout, FB, firstRsi, FL, NB, netBuy, PB, pullback, relStrength, relVolume, RS, RSI, RV, RV_AVG, SHARE, signalFill, similarScore, SM, TB, themeAverage, themeConcentration, themeShare, trueRange, TV, valueRank, VR, VW, vwap, winRate, WR } from "./calc";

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
    case "exec": return <ExecLab t={t} />;
    case "pullback": return <PullbackLab t={t} />;
    case "failed": return <FailedLab t={t} />;
    case "valuerank": return <ValueRankLab t={t} />;
    case "valueratio": return <ValueRatioLab t={t} />;
    case "themebreadth": return <ThemeBreadthLab t={t} />;
    case "similar": return <SimilarLab t={t} />;
    case "fill": return <FillLab t={t} />;
    case "winrate": return <WinRateLab t={t} />;
    case "payoff": return <PayoffLab t={t} />;
    case "drawdown": return <DrawdownLab t={t} />;
    case "overfit": return <OverfitLab t={t} />;
    case "lookahead": return <LookaheadLab t={t} />;
    case "sample": return <SampleLab t={t} />;
    case "envmix": return <EnvMixLab t={t} />;
    case "cost": return <CostLab t={t} />;
    case "partial": return <PartialLab t={t} />;
    case "intrabar": return <IntrabarLab t={t} />;
    case "alloc": return <AllocLab t={t} />;
    case "dupsignal": return <DupSignalLab t={t} />;
    case "basis": return <BasisLab t={t} />;
    case "sharebase": return <ShareBaseLab t={t} />;
    case "leader": return <LeaderLab t={t} />;
    case "candidate": return <CandidateLab t={t} />;
    case "near": return <NearLab t={t} />;
    case "alertlog": return <AlertLab t={t} />;
    case "quotelag": return <QuoteLab t={t} />;
    case "simrank": return <SimRankLab t={t} />;
    case "simcover": return <SimCoverLab t={t} />;
    case "simafter": return <SimAfterLab t={t} />;
    case "simweight": return <SimWeightLab t={t} />;
    case "simgap": return <SimGapLab t={t} />;
    case "simmean": return <SimMeanLab t={t} />;
    case "fxexpo": return <FxLab t={t} />;
    case "pvrate": return <PvLab t={t} />;
    case "commod": return <CommodLab t={t} />;
    case "uskr": return <UsKrLab t={t} />;
    case "macromix": return <MacroMixLab t={t} />;
    case "newscause": return <NewsLab t={t} />;
    case "aicheck": return <AiCheckLab t={t} />;
    case "workflow": return <WorkflowLab t={t} />;
    case "expiryday": return <ExpiryDayLab t={t} />;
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

function ExecLab({ t }: { t: LabText }) {
  const [n, setN] = useState(EX.start);
  const v = execStrength(n), o = execStrength(EX.start);
  const ju = (x: number) => `${x.toLocaleString("ko-KR")}주`, pct = (x: number | null) => (x === null ? "계산 불가" : `${fmt.num(x, 2)}%`);
  return (
    <Frame t={t} changed={n !== EX.start} reset={() => setN(EX.start)}
      control={<Slider label={t.input} value={n} text={ju(n)} min={EX.min} max={EX.max} step={EX.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["매수 방향 · 매도 방향", `${ju(EX.start)} · ${ju(o.sell)}`, `${ju(n)} · ${ju(v.sell)}`], ["두 방향 합계(고정)", ju(EX.total), ju(EX.total)], ["체결강도", pct(o.pct), pct(v.pct)], ["합계 중 매수 방향 비중", pct(o.share), pct(v.share)]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">체결강도</span><b>{pct(v.pct)}</b><span className="small">{ju(n)} ÷ {ju(v.sell)}{v.pct === null ? "" : " × 100"}</span></div>
        <div>
          <div className="sbar" role="img" aria-label={`두 방향 합계 ${ju(EX.total)} 중 매수 방향 ${ju(n)}, 매도 방향 ${ju(v.sell)}. 가운데 선은 합계의 절반`}>
            <span className="sbar-ref">절반</span>
            {([["hot", n], ["rest", v.sell]] as const).map(([k, x]) => x > 0 && <i key={k} className={k} style={{ width: `${(x / EX.total) * 100}%` }} />)}
          </div>
          <div className="lab-key small"><span><i className="hot" />매수 방향 {ju(n)}</span><span><i className="rest" />매도 방향 {ju(v.sell)}</span></div>
          <p className="small">합계 중 매수 방향 비중 <b>{pct(v.share)}</b> <span className="muted">체결강도와 다른 숫자입니다.</span></p>
        </div>
      </div>
    </Frame>
  );
}

function PullbackLab({ t }: { t: LabText }) {
  const [n, setN] = useState(PB.start);
  const v = pullback(n), o = pullback(PB.start);
  const p3 = (x: number) => `${x > 0 ? "+" : ""}${x.toFixed(3)}%`;
  const x = (m: number) => 165 + m * 19, y = (p: number) => 200 - ((p - 9_680) / 600) * 175;
  const line = (p: number, l: string, dash = true) => <g><line x1={130} x2={515} y1={y(p)} y2={y(p)} stroke={dash ? "#6b7280" : "#c3c9d3"} strokeWidth={dash ? 1.5 : 2} strokeDasharray={dash ? "5 4" : undefined} /><text x={0} y={y(p) + 5} className="lab-ax">{l} <tspan className="strong">{fmt.num(p)}</tspan></text></g>;
  const dot = (m: number, p: number, l: string, now = false) => <g><circle cx={x(m)} cy={y(p)} r={now ? 8 : 6} fill={now ? "#c2570c" : "#1c64d1"} stroke="#fff" strokeWidth={2} /><text x={x(m)} y={224} textAnchor={m === 10 ? "end" : m === 15 ? "start" : "middle"} dx={m === 10 ? 8 : m === 15 ? -14 : 0} className="lab-ax">09:{10 + m}</text><text x={x(m)} y={243} textAnchor={m === 10 ? "end" : m === 15 ? "start" : "middle"} dx={m === 10 ? 8 : m === 15 ? -14 : 0} className="lab-ax">{l}</text></g>;
  return (
    <Frame t={t} changed={n !== PB.start} reset={() => setN(PB.start)}
      control={<Slider label={t.input} value={n} text={won(n)} min={PB.min} max={PB.max} step={PB.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["09:25 종가", won(PB.start), won(n)], ["고점 대비 등락률", p3(o.drawdown), p3(v.drawdown)], ["최근 3분 변화율", p3(o.change3m), p3(v.change3m)], ["관찰 상태", o.state, v.state]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">이 사례의 관찰 상태</span><b>{v.state}</b><span className="small">고점 대비 {p3(v.drawdown)}</span><span className="small">최근 3분 {p3(v.change3m)}</span></div>
        <svg viewBox="0 0 520 250" className="lab-svg" role="img" aria-label={`종가: 09:10 ${won(PB.high)}, 09:20 ${won(PB.step2)}, 09:22 ${won(PB.ref)}, 09:25 ${won(n)}. 무효 기준 ${won(PB.stop)}, 반등 기준 ${won(PB.rebound)}. 상태 ${v.state}`}>
          {line(PB.high, "당일 고가", false)}{line(PB.rebound, "반등 기준")}{line(PB.stop, "무효 기준")}
          {dot(0, PB.high, "상승")}{dot(10, PB.step2, "조정")}{dot(12, PB.ref, "기준")}{dot(15, n, "관찰", true)}
          <text x={x(11)} y={y(PB.ref) + 24} textAnchor="middle" className="lab-ax">{fmt.num(PB.ref)}</text>
          <text x={x(15) + 14} y={y(n) + 5} className="lab-ax strong halo">{fmt.num(n)}</text>
        </svg>
      </div>
      <p className="small muted">점은 고른 시각의 종가만 나타냅니다. 09:10 상승(전일 대비 +3% 이상)과 09:20 조정(거래량 800주 ÷ 1,000주 = 0.8배)은 이미 충족했다고 고정했습니다. 상태는 사고파는 신호가 아닙니다.</p>
    </Frame>
  );
}

function FailedLab({ t }: { t: LabText }) {
  const [n, setN] = useState(FB.start);
  const v = failedBreakout(n), o = failedBreakout(FB.start);
  const x = (m: number) => 118 + m * 25, y = (p: number) => 105 - ((p - FB.line) / 50) * 55;
  const seen = (s: boolean) => (s ? "패턴 관측" : "시간 조건 미충족");
  return (
    <Frame t={t} changed={n !== FB.start} reset={() => setN(FB.start)}
      control={<Slider label={t.input} value={n} text={`${n}분`} min={FB.min} max={FB.max} step={FB.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["상향 교차(고정)", "09:10", "09:10"], ["하향 교차", o.time, v.time], ["관찰 마감(10분째 포함)", "09:20", "09:20"], ["10분 조건", seen(o.seen), seen(v.seen)]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">하향 교차</span><b>{n}분째</b><span className="small">{v.time} · {seen(v.seen)}</span></div>
        <svg viewBox="0 0 520 215" className="lab-svg" role="img" aria-label={`전일 고가 ${won(FB.line)}. 09:10 종가 ${won(FB.above)}으로 상향 교차, ${v.time} 종가 ${won(FB.below)}으로 하향 교차. 관찰 마감 09:20`}>
          <text x={0} y={y(FB.line) - 4} className="lab-ax">전일 고가</text><text x={0} y={y(FB.line) + 14} className="lab-ax strong">{fmt.num(FB.line)}</text>
          <line x1={80} x2={505} y1={y(FB.line)} y2={y(FB.line)} stroke="#c2570c" strokeWidth={2} strokeDasharray="6 4" />
          <line x1={x(FB.window)} x2={x(FB.window)} y1={24} y2={178} stroke="#6b7280" strokeWidth={1.5} strokeDasharray="3 4" /><text x={x(FB.window)} y={16} textAnchor="middle" className="lab-ax">관찰 마감</text>
          <polyline points={v.closes.map((q) => `${x(q.m)},${y(q.c)}`).join(" ")} fill="none" stroke="#1c64d1" strokeWidth={2} />
          {v.closes.map((q) => { const key = q.m === 0 || q.m === n; return <circle key={q.m} cx={x(q.m)} cy={y(q.c)} r={key ? 7 : 4} fill="#1c64d1" stroke="#fff" strokeWidth={key ? 2 : 1} />; })}
          <text x={x(0)} y={y(FB.above) - 14} textAnchor="middle" className="lab-ax strong">상향 교차</text>
          <text x={x(n)} y={y(FB.below) + 23} textAnchor={n === 1 ? "start" : n > 13 ? "end" : "middle"} dx={n === 1 ? -8 : n > 13 ? 14 : 0} className="lab-ax strong">하향 교차</text>
          {[0, 5, 10, 15].map((m) => <text key={m} x={x(m)} y={207} textAnchor="middle" className="lab-ax">09:{10 + m}</text>)}
        </svg>
      </div>
      <p className="small muted">하향 교차 뒤의 봉은 그리지 않습니다. 시간 조건에 해당하지 않는다고 돌파가 성공했다는 뜻은 아닙니다.</p>
    </Frame>
  );
}

const ABC = ["A", "B", "C", "D", "E"];

/** 0 기준선 양쪽으로 그리는 막대. 평균선은 점선으로 따로 표시한다. 방향은 색이 아니라 위치와 부호로 읽는다 */
function Signed({ label, rows, min, max, fmtV, tick = fmtV, avg }: { label: string; rows: { l: string; v: number }[]; min: number; max: number; fmtV: (v: number) => string; tick?: (v: number) => string; avg?: number }) {
  const at = (x: number) => ((x - min) / (max - min)) * 100, zero = at(0);
  return (
    <div className="hbars dbars plain" role="img" aria-label={`${label}: ${rows.map((r) => `${r.l} ${fmtV(r.v)}`).join(", ")}. 0 기준선${avg === undefined ? "" : `, 평균선 ${fmtV(avg)}`}`}>
      {rows.map(({ l, v: x }) => <div key={l}><span>{l}</span>
        <span className="dbar"><i className={x < 0 ? "d" : "u"} style={{ left: `${Math.min(at(x), zero)}%`, width: `${Math.abs(at(x) - zero)}%` }} /><em style={{ left: `${zero}%` }} />{avg !== undefined && <em className="avg" style={{ left: `${at(avg)}%` }} />}</span>
        <strong>{fmtV(x)}</strong></div>)}
      <div aria-hidden><span /><span className="dbar-n"><span style={{ left: 0 }}>{tick(min)}</span><span style={{ left: `${zero}%` }}>{tick(0)}</span><span style={{ left: "100%" }}>{tick(max)}</span></span><strong /></div>
    </div>
  );
}

const Returns = ({ rows, ...p }: { label: string; rows: number[]; min: number; max: number; avg?: number }) => <Signed {...p} rows={rows.map((v, i) => ({ l: ABC[i], v }))} fmtV={(v) => plus(v, "%")} />;

function ValueRankLab({ t }: { t: LabText }) {
  const [n, setN] = useState(VR.start);
  const v = valueRank(n), o = valueRank(VR.start), ret = plus(VR.returns[0], "%");
  return (
    <Frame t={t} changed={n !== VR.start} reset={() => setN(VR.start)}
      control={<Slider label={t.input} value={n} text={eok(n)} min={VR.min} max={VR.max} step={VR.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["A 누적 거래대금", eok(VR.start), eok(n)], ["네 종목 거래대금 합", eok(o.total), eok(v.total)], ["A 거래대금 순위", `${o.rank}위`, `${v.rank}위`], ["A 등락률(고정)", ret, ret], ["A 등락률 순위", `${o.returnRank}위`, `${v.returnRank}위`]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">A 거래대금 순위</span><b>{v.rank}위</b><span className="small">등락률 순위 {v.returnRank}위({ret})</span><span className="small muted">가상 네 종목 안에서의 순위</span></div>
        <div className="lab-panels">
          <div><h4>누적 거래대금</h4><Bars label="누적 거래대금" max={VR.max} rows={[n, ...VR.others].map((x, i) => ({ l: ABC[i], v: x, text: eok(x), hot: i === 0 ? x : 0 }))} /></div>
          <div><h4>등락률(고정)</h4><Returns label="등락률" rows={VR.returns} min={-3} max={3} /></div>
        </div>
      </div>
      <p className="small muted">금액이 같으면 종목코드가 앞선 A를 먼저 둡니다.</p>
    </Frame>
  );
}

function ValueRatioLab({ t }: { t: LabText }) {
  const [n, setN] = useState(TV.start);
  const v = themeConcentration(n), o = themeConcentration(TV.start);
  const pair = (x: { today: number[] }) => `${eok(x.today[0])} · ${eok(x.today[1])}`;
  return (
    <Frame t={t} changed={n !== TV.start} reset={() => setN(TV.start)}
      control={<Slider label={t.input} value={n} text={eok(n)} min={TV.min} max={TV.max} step={TV.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["전일 동시간 배수", `${o.ratio}배`, `${v.ratio}배`], ["최근 10분 최대 종목 비중", `${o.conc}%`, `${v.conc}%`], ["오늘 누적 최대 종목 비중", `${o.cumMax}%`, `${v.cumMax}%`], ["오늘 누적 A · 나머지 각각", pair(o), pair(v)]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">전일 동시간 배수</span><b>{v.ratio}배</b><span className="small">오늘 {eok(v.total)} ÷ 직전 거래일 {eok(TV.prev)}</span></div>
        <div className="lab-panels">
          <div><h4>최근 10분(09:50~10:00) · 합계 {eok(TV.recent)}</h4>
            <div className="refbars" style={{ "--ref": TV.line / TV.recent } as CSSProperties}><Bars label={`최근 10분 거래대금. 점선은 합계의 ${TV.line}%`} max={TV.recent} rows={v.recent.map((x, i) => ({ l: ABC[i], v: x, text: eok(x), hot: x }))} /></div>
            <p className="small">최대 종목 비중 <b>{v.conc}%</b>{v.at === 0 && "(다섯 종목 동률)"} <span className="muted">· 점선은 집중도 기준 {TV.line}%({v.met ? "이상" : "미달"}). 매매 신호가 아닙니다.</span></p></div>
          <div><h4>오늘 10:00까지 누적 · 합계 {eok(v.total)}</h4>
            <Bars label="오늘 누적 거래대금" max={TV.earlier + TV.recent} rows={v.today.map((x, i) => ({ l: ABC[i], v: x, text: eok(x), hot: v.recent[i] }))} />
            <p className="small">최대 종목 비중 <b>{v.cumMax}%</b> <span className="muted">· 위의 최근 10분 비중과 분모가 다릅니다.</span></p></div>
          <div className="lab-key small"><span><i className="hot" />최근 10분</span><span><i className="rest" />09:50까지(각 {eok(TV.earlier)})</span></div>
        </div>
      </div>
    </Frame>
  );
}

function ThemeBreadthLab({ t }: { t: LabText }) {
  const [n, setN] = useState(TB.start);
  const v = themeAverage(n), o = themeAverage(TB.start);
  const cnt = (x: typeof v) => `${x.up} · ${x.flat} · ${x.down}`;
  return (
    <Frame t={t} changed={n !== TB.start} reset={() => setN(TB.start)}
      control={<Slider label={t.input} value={n} text={plus(n, "%")} min={TB.min} max={TB.max} step={TB.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["테마 평균 등락률", plus(o.avg, "%"), plus(v.avg, "%")], ["상승 · 보합 · 하락", cnt(o), cnt(v)], ["상승 종목 비율", `${o.pct}%`, `${v.pct}%`], ["시장 등락률(고정)", plus(TB.market, "%"), plus(TB.market, "%")], ["시장 대비 상대강도", plus(o.rel, "%p"), plus(v.rel, "%p")]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">테마 평균 등락률</span><b>{plus(v.avg, "%")}</b><span className="small">유효 {v.n}/{v.n}종목의 산술평균</span></div>
        <div className="lab-big"><span className="small muted">상승 종목 비율</span><b>{v.pct}%</b><span className="small">상승 {v.up} · 보합 {v.flat} · 하락 {v.down}</span></div>
        <div className="lab-big"><span className="small muted">시장 대비 상대강도</span><b>{plus(v.rel, "%p")}</b><span className="small">{plus(v.avg, "%")} - ({plus(TB.market, "%")})</span></div>
      </div>
      <div className="lab-panels"><div><h4>종목별 등락률</h4><Returns label="종목별 등락률" rows={v.all} min={TB.min} max={TB.max} avg={v.avg} />
        <div className="lab-key small"><span><i className="avg" />테마 평균 {plus(v.avg, "%")}</span></div></div></div>
    </Frame>
  );
}

function SimilarLab({ t }: { t: LabText }) {
  const [n, setN] = useState(SM.start);
  const v = similarScore(n), o = similarScore(SM.start);
  const pt = (x: number | null) => (x === null ? "계산하지 않음" : `${x}점`);
  const part = (label: string, line: number) => (
    <div className="refbars" style={{ "--ref": line / 100 } as CSSProperties}><Bars label={`${label}. 점선은 기준 ${line}%`} max={100} rows={[{ l: label, v: n, text: `${n}%`, hot: n }]} />
      <p className="small muted">점선은 기준 {line}%({n >= line ? "이상" : "미달"})</p></div>
  );
  return (
    <Frame t={t} changed={n !== SM.start} reset={() => setN(SM.start)}
      control={<Slider label={t.input} value={n} text={`${n}%`} min={SM.min} max={SM.max} step={SM.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["원점수(고정 가정)", `${SM.raw}점`, `${SM.raw}점`], ["보정 점수", pt(o.score), pt(v.score)], ["비교 상태", o.status, v.status], ["미래 상승 확률", "계산하지 않음", "계산하지 않음"]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">보정 점수</span><b>{v.score === null ? "자료 부족" : `${v.score}점`}</b><span className="small">{v.status}</span><span className="small muted">확률이 아니라 닮은 정도</span></div>
        <div className="lab-panels">
          <div><h4>유사도(0~100점)</h4><Bars label="유사도" max={100} rows={[{ l: "원점수", v: SM.raw, text: `${SM.raw}점` }, ...(v.score === null ? [] : [{ l: "보정 점수", v: v.score, text: `${v.score}점`, hot: v.score }])]} />
            {v.score === null && <p className="small">보정 점수: 자료 부족(비중 {SM.minScore}% 미만)</p>}</div>
          <div><h4>비교한 자료의 비중(%)</h4>{part("충족률", SM.minCoverage)}{part("비교 가능 비중", SM.minComparable)}</div>
        </div>
      </div>
    </Frame>
  );
}

function FillLab({ t }: { t: LabText }) {
  const [n, setN] = useState(FL.start);
  const v = signalFill(n), o = signalFill(FL.start), end = FL.end * 5;
  const ju = (x: number) => `${x.toLocaleString("ko-KR")}주`, done = (x: typeof v) => (x.at ? `${clock(x.attempt)} · ${won(x.open)}` : "없음(미체결)");
  const marks: [string, number, number?][] = [["신호 봉 시작", 0], ["봉 마감", FL.end], ["자료 이용 가능", v.confirm, FL.end], ["체결 시도", v.attempt, v.confirm]];
  return (
    <Frame t={t} changed={n !== FL.start} reset={() => setN(FL.start)}
      control={<Slider label={t.input} value={n} text={`${n}초`} min={FL.min} max={FL.max} step={FL.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["신호 확정(자료 이용 가능)", clock(o.confirm), clock(v.confirm)], ["체결 시도 시각 · 가정 가격", `${clock(o.attempt)} · ${won(o.open)}`, `${clock(v.attempt)} · ${won(v.open)}`], ["가상 체결 시각 · 가격", done(o), done(v)], ["희망 · 참여 상한", `${ju(o.want)} · ${ju(o.cap)}`, `${ju(v.want)} · ${ju(v.cap)}`], ["체결 · 취소", `${ju(o.qty)} · ${ju(o.cancel)}`, `${ju(v.qty)} · ${ju(v.cancel)}`], ["가상 체결금액", won(o.amount), won(v.amount)]]}>
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">가상 시도 결과</span><b>{v.status}</b><span className="small">시도 가격 {won(v.open)}</span><span className="small">신호 종가 {won(FL.close)}보다 {plus(v.open - FL.close, "원")}</span></div>
        <div className="lab-panels">
          <div><h4>시각(가상 09:00~09:05)</h4>
            <div className="hbars dbars times" role="img" aria-label={marks.map(([l, x]) => `${l} ${clock(x)}`).join(", ")}>
              {marks.map(([l, x, from]) => <div key={l}><span>{l}</span>
                <span className="dbar">{from !== undefined && x > from && <i className="wait" style={{ left: `${(from / end) * 100}%`, width: `${((x - from) / end) * 100}%` }} />}<i className="dot" style={{ left: `${(x / end) * 100}%` }} /></span><strong>{clock(x)}</strong></div>)}
              <div aria-hidden><span /><span className="dbar-n">{[0, 1, 2, 3, 4, 5].map((m) => <span key={m} style={{ left: `${m * 20}%` }}>09:0{m}</span>)}</span><strong /></div>
            </div></div>
          <div><h4>수량(시도 봉 거래량 {ju(v.volume)}의 {FL.share}%까지)</h4>
            <Bars label="수량" max={150} rows={[{ l: "희망", v: v.want, text: ju(v.want) }, { l: "참여 상한", v: v.cap, text: ju(v.cap) }, { l: "가상 체결", v: v.qty, text: ju(v.qty), hot: v.qty }, { l: "취소", v: v.cancel, text: ju(v.cancel) }]} />
            <p className="small">가상 체결금액 <b>{won(v.amount)}</b> <span className="muted">· 비용과 청산은 계산하지 않습니다.</span></p></div>
        </div>
      </div>
    </Frame>
  );
}

function WinRateLab({ t }: { t: LabText }) {
  const [n, setN] = useState(WR.start);
  const v = winRate(n), o = winRate(WR.start), w = (x: number) => plus(x, "원");
  return (
    <Frame t={t} changed={n !== WR.start} reset={() => setN(WR.start)}
      control={<Slider label={t.input} value={n} text={won(n)} min={WR.min} max={WR.max} step={WR.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["비용 전 총손익", w(o.gross), w(v.gross)], ["총비용(고정)", won(o.cost), won(v.cost)], ["비용 후 총손익", w(o.net), w(v.net)], ["완료 거래당 평균 순손익", w(o.avg), w(v.avg)], ["승률", `${o.pct}%`, `${v.pct}%`]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">승률</span><b>{v.pct}%</b><span className="small">비용 후 이익 {WR.wins}건 ÷ 완료 {v.n}건</span></div>
        <div className="lab-big"><span className="small muted">비용 후 총손익</span><b>{w(v.net)}</b><span className="small">비용 전 {w(v.gross)} - 비용 {won(v.cost)}</span></div>
        <div className="lab-big"><span className="small muted">완료 거래</span><b>{v.n}건</b><span className="small">{WR.small}건 미만이라 작은 표본</span></div>
      </div>
      <div className="lab-panels"><div><h4>비용 후 금액</h4>
        <Signed label="비용 후 금액" min={-110_000} max={80_000} fmtV={w} tick={(x) => (x ? `${plus(x / 10_000, "만")}` : "0원")} rows={[{ l: `이익 ${WR.wins}건 합`, v: v.won }, { l: `손실 ${WR.losses}건 합`, v: v.lost }, { l: "총 순손익", v: v.net }]} /></div></div>
    </Frame>
  );
}

/** 만 원 단위의 짧은 눈금 */
const man = (x: number) => (x ? plus(x / 10_000, "만") : "0원");
const pct2 = (x: number) => `${x.toFixed(2)}%`, pct3 = (x: number) => `${x.toFixed(3)}%`;

function PayoffLab({ t }: { t: LabText }) {
  const [n, setN] = useState(PO.start);
  const v = realizedPayoff(n), o = realizedPayoff(PO.start), w = (x: number) => plus(x, "원");
  return (
    <Frame t={t} changed={n !== PO.start} reset={() => setN(PO.start)}
      control={<Slider label={t.input} value={n} text={won(n)} min={PO.min} max={PO.max} step={PO.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["계획상 목표/손절 비율(고정)", `${PO.planned}배`, `${PO.planned}배`], ["실현 손익비", `${o.ratio.toFixed(2)}배`, `${v.ratio.toFixed(2)}배`], ["총 순손익", w(o.net), w(v.net)], ["거래당 평균 순손익", w(o.avg), w(v.avg)], ["승률(고정)", `${o.pct}%`, `${v.pct}%`], ["가정상 손익분기 이익 비율(예측 확률이 아님)", pct2(o.breakEven), pct2(v.breakEven)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">실현 손익비</span><b>{v.ratio.toFixed(2)}배</b><span className="small">계획상 목표/손절 비율 {PO.planned}배(고정 예시)</span></div>
        <div className="lab-big"><span className="small muted">총 순손익</span><b>{w(v.net)}</b><span className="small">완료 {v.n}건, 거래당 평균 {w(v.avg)}</span></div>
        <div className="lab-big"><span className="small muted">가정상 손익분기 이익 비율</span><b>{pct2(v.breakEven)}</b><span className="small">예측 확률이 아님 · 이 표본의 승률 {v.pct}%</span></div>
      </div>
      <div className="lab-panels"><div><h4>비용 후 건당 평균 금액(이익 {PO.wins}건, 손실 {PO.losses}건)</h4>
        <Signed label="비용 후 건당 평균 금액" min={-10_000} max={30_000} fmtV={w} tick={man} rows={[{ l: "평균 순이익", v: n }, { l: "평균 순손실", v: -PO.loss }]} /></div></div>
    </Frame>
  );
}

function DrawdownLab({ t }: { t: LabText }) {
  const [n, setN] = useState(DD.start);
  const v = drawdownPath(n), o = drawdownPath(DD.start), w = (x: number) => plus(x, "원");
  const x = (i: number) => 40 + i * 88, y = (q: number) => 200 - ((q - 80_000) / 65_000) * 180, name = (i: number) => (i ? `거래${i}` : "시작");
  const path = (rows: number[]) => rows.map((q, i) => `${x(i)},${y(q)}`).join(" ");
  // 고점은 새 고점이 나온 거래에서만 올라가는 계단
  const steps = v.peaks.map((q, i) => (i ? `H${x(i)}V${y(q)}` : `M${x(0)} ${y(q)}`)).join("");
  return (
    <Frame t={t} changed={n !== DD.start} reset={() => setN(DD.start)}
      control={<Slider label={t.input} value={n} text={won(n)} min={DD.min} max={DD.max} step={DD.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["최종 순손익(고정)", w(o.net), w(v.net)], ["최대 낙폭 금액", w(o.won), w(v.won)], ["고점 대비 최대 낙폭률", pct3(o.peakPct), pct3(v.peakPct)], ["처음 투입금 대비 낙폭", pct3(o.capitalPct), pct3(v.capitalPct)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">최대 낙폭 금액</span><b>{w(v.won)}</b><span className="small">최종 순손익은 {w(v.net)}으로 같음</span></div>
        <div className="lab-big"><span className="small muted">고점 대비 최대 낙폭률</span><b>{pct3(v.peakPct)}</b><span className="small">나누는 값: 그때까지의 고점 자산</span></div>
        <div className="lab-big"><span className="small muted">처음 투입금 대비 낙폭</span><b>{pct3(v.capitalPct)}</b><span className="small">나누는 값: 시작 자산 {won(DD.capital)}</span></div>
      </div>
      <div><h4>거래 종료 시점의 자산</h4>
        <p className="lab-key small"><span><i style={{ background: "#1c64d1" }} />자산</span><span><i style={{ background: "#6b7280" }} />그때까지의 고점(점선)</span><span><i style={{ background: "#c2570c" }} />최대 낙폭 구간</span></p>
        <svg viewBox="0 0 520 232" className="lab-svg" role="img" aria-label={`자산: ${v.equity.map((q, i) => `${name(i)} ${won(q)}`).join(", ")}. 최대 낙폭은 ${name(v.from)} 고점 ${won(v.equity[v.from])}에서 ${name(v.to)} ${won(v.equity[v.to])}까지 ${w(v.won)}`}>
          <path d={steps} fill="none" stroke="#6b7280" strokeWidth={1.5} strokeDasharray="5 4" />
          <line x1={x(v.to)} x2={x(v.to)} y1={y(v.equity[v.from])} y2={y(v.equity[v.to])} stroke="#c2570c" strokeWidth={5} strokeLinecap="round" />
          <polyline points={path(v.equity)} fill="none" stroke="#1c64d1" strokeWidth={2} />
          {v.equity.map((q, i) => { const key = i === v.from || i === v.to; return <circle key={i} cx={x(i)} cy={y(q)} r={key ? 7 : 5} fill={key ? "#c2570c" : "#1c64d1"} stroke="#fff" strokeWidth={2} />; })}
          {v.equity.map((q, i) => <text key={i} x={x(i)} y={y(q) + (i > 0 && q < v.equity[i - 1] ? 24 : -13)} textAnchor="middle" className="lab-ax strong halo">{q / 10_000}만</text>)}
          {v.equity.map((_, i) => <text key={i} x={x(i)} y={228} textAnchor="middle" className="lab-ax">{name(i)}</text>)}
        </svg>
      </div>
      <p className="small muted">거래가 끝난 시점만 이은 선이라 보유 중의 평가 손익은 나타나지 않습니다. 가상 실험 보고서의 '최대 낙폭' %는 세 번째 값처럼 투입 금액으로 나눈 값입니다.</p>
    </Frame>
  );
}

function OverfitLab({ t }: { t: LabText }) {
  const [n, setN] = useState(OV.start);
  const v = validationSplit(n), o = validationSplit(OV.start), w = (x: number) => plus(x, "원");
  return (
    <Frame t={t} changed={n !== OV.start} reset={() => setN(OV.start)}
      control={<Slider label={t.input} value={n} text={`조건 ${v.name}`} min={OV.min} max={OV.max} step={OV.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["가상 조건", o.name, v.name], ["개발 평균 순손익(건당)", w(o.dev), w(v.dev)], ["검증 평균 순손익(건당)", w(o.val), w(v.val)], ["개발 총 순손익", w(o.devTotal), w(v.devTotal)], ["검증 총 순손익", w(o.valTotal), w(v.valTotal)], ["평균 차이(개발-검증)", w(o.gap), w(v.gap)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">조건 {v.name} · 개발 평균</span><b>{w(v.dev)}</b><span className="small">완료 {OV.trades}건, 총 {w(v.devTotal)}</span></div>
        <div className="lab-big"><span className="small muted">조건 {v.name} · 검증 평균</span><b>{w(v.val)}</b><span className="small">완료 {OV.trades}건, 총 {w(v.valTotal)}</span></div>
        <div className="lab-big"><span className="small muted">평균 차이(개발-검증)</span><b>{w(v.gap)}</b><span className="small">같은 조건, 다른 기간</span></div>
      </div>
      <div className="lab-panels"><div><h4>조건 {v.name}의 거래당 평균 순손익</h4>
        <Signed label={`조건 ${v.name}의 거래당 평균 순손익`} min={-1_000} max={3_000} fmtV={w} rows={[{ l: "개발 구간", v: v.dev }, { l: "검증 구간", v: v.val }]} /></div></div>
    </Frame>
  );
}

function LookaheadLab({ t }: { t: LabText }) {
  const [n, setN] = useState(LA.start);
  // 이 예시 안에서만 쓰는 상태. 실제 시장 다시보기의 재생 방식·사전 노출 기록은 건드리지 않는다
  const [review, setReview] = useState(false), [seen, setSeen] = useState(false);
  const v = availableBars(n, review), o = availableBars(LA.start, false);
  const x = (end: number) => 72 + (end + 1) * 84, y = (c: number) => 180 - ((c - 9_500) / 1_000) * 150;
  const pts = (rows: typeof v.visible) => rows.map((b) => `${x(b.end)},${y(b.close)}`).join(" ");
  const say = (rows: typeof v.visible) => rows.map((b) => `${minuteAt(b.end)} ${won(b.close)}`).join(", ");
  return (
    <Frame t={t} changed={n !== LA.start || review} reset={() => { setN(LA.start); setReview(false); }}
      control={<><Slider label={t.input} value={n} text={minuteAt(n)} min={LA.min} max={LA.max} step={LA.step} onChange={setN} />
        <div className="seg-r" role="radiogroup" aria-label="예시 보기 방식">
          <button type="button" role="radio" aria-checked={!review} className={review ? "" : "on"} onClick={() => setReview(false)}>모의훈련</button>
          <button type="button" role="radio" aria-checked={review} className={review ? "on" : ""} onClick={() => { setReview(true); setSeen(true); }}>전체 복기</button>
        </div></>}
      text={v.at < 0 ? `${minuteAt(n)} 기준으로 이용할 수 있는 마지막 봉은 ${minuteAt(v.latest.end)}에 끝난 봉입니다.` : t.states[v.at]}
      compare={[["기준 시각", minuteAt(LA.start), minuteAt(n)], ["이용 가능한 분봉", `${o.visible.length}개`, `${v.visible.length}개`], ["마지막 확인값", won(o.latest.close), won(v.latest.close)], ["그 봉의 종료 시각", minuteAt(o.latest.end), minuteAt(v.latest.end)]]}>
      {review ? <p className="notice notice-warn small"><b>전체 복기</b> 기준 시각에는 알 수 없던 자료를 회색 점선과 '이후'로 함께 보여 줍니다.</p>
        : seen && <p className="notice notice-muted small"><b>사전 노출</b> 이 예시의 전체 복기를 이미 봤습니다. 지금 모의훈련은 처음 보는 상황과 같지 않습니다.</p>}
      <div className="lab-two">
        <div className="lab-big"><span className="small muted">마지막 확인값</span><b>{won(v.latest.close)}</b><span className="small">{minuteAt(v.latest.end)} 종료 봉</span><span className="small muted">기준 시각 {minuteAt(n)}</span></div>
        <div>
          <svg viewBox="0 0 520 226" className="lab-svg" role="img" aria-label={`기준 시각 ${minuteAt(n)}. 이용 가능한 분봉 종가: ${say(v.visible)}${v.future.length ? `. 이후 자료: ${say(v.future)}` : ""}`}>
            {[9_500, 10_000, 10_500].map((c) => <g key={c}><line x1={56} x2={510} y1={y(c)} y2={y(c)} stroke="#e3e7ee" /><text x={0} y={y(c) + 4} className="lab-ax">{fmt.num(c)}</text></g>)}
            {v.future.length > 0 && <polyline points={pts([v.latest, ...v.future])} fill="none" stroke="#7f8ba0" strokeWidth={2} strokeDasharray="5 5" />}
            <polyline points={pts(v.visible)} fill="none" stroke="#1c64d1" strokeWidth={2} />
            {v.future.map((b) => <circle key={b.id} cx={x(b.end)} cy={y(b.close)} r={5} fill="#fff" stroke="#7f8ba0" strokeWidth={2} />)}
            {v.visible.map((b) => <circle key={b.id} cx={x(b.end)} cy={y(b.close)} r={b === v.latest ? 7 : 5} fill="#1c64d1" stroke="#fff" strokeWidth={2} />)}
            {LA.ends.map((e) => <text key={e} x={x(e)} y={204} textAnchor="middle" className="lab-ax">{minuteAt(e)}</text>)}
            <text x={x(-1) - 18} y={222} className="lab-ax">봉 종료 시각</text>
          </svg>
          <table className="lab-cmp small"><caption className="sr-only">분봉 목록</caption>
            <thead><tr><th scope="col">봉 종료</th><th scope="col">이용 가능</th><th scope="col">종가</th></tr></thead>
            <tbody>{[...v.visible, ...v.future].map((b) => { const later = b.avail > n; return <tr key={b.id} className={later ? "muted" : ""}><th scope="row">{minuteAt(b.end)}{later && " (이후)"}</th><td>{minuteAt(b.avail)}</td><td>{won(b.close)}</td></tr>; })}</tbody></table>
        </div>
      </div>
      <p className="small muted">시간 눈금은 미리 정해진 일정이고, 모의훈련에서는 이용 가능해진 봉만 그립니다. 비어 있는 자리를 0이나 추정값으로 채우지 않습니다. 이 예시의 보기 방식은 실제 시장 다시보기에 영향을 주지 않습니다.</p>
    </Frame>
  );
}

function SampleLab({ t }: { t: LabText }) {
  const [n, setN] = useState(SS.start);
  const v = sampleFlip(n), o = sampleFlip(SS.start), pp = (x: number) => plus(x, "%p");
  const card = (l: string, s: typeof v.a) => <div className="lab-big"><span className="small muted">{l} 승률</span><b>{s.pct}%</b><span className="small">이익 {s.wins}건 ÷ 완료 {s.n}건, 손실 {s.losses}건</span><span className="small muted">처음 대비 {pp(s.pp)}</span></div>;
  return (
    <Frame t={t} changed={n !== SS.start} reset={() => setN(SS.start)}
      control={<Slider label={t.input} value={n} text={`${n}건`} min={SS.min} max={SS.max} step={SS.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["A 이익 · 손실(완료 10건)", `${o.a.wins} · ${o.a.losses}`, `${v.a.wins} · ${v.a.losses}`], ["A 승률", `${o.a.pct}%`, `${v.a.pct}%`], ["B 이익 · 손실(완료 100건)", `${o.b.wins} · ${o.b.losses}`, `${v.b.wins} · ${v.b.losses}`], ["B 승률", `${o.b.pct}%`, `${v.b.pct}%`], ["승률 변화 A · B", `${pp(o.a.pp)} · ${pp(o.b.pp)}`, `${pp(v.a.pp)} · ${pp(v.b.pp)}`]]}>
      <div className="lab-trio">{card("A", v.a)}{card("B", v.b)}</div>
      <h4>승률(0~100%)</h4>
      <div className="refbars" style={{ "--ref": SS.base / 100 } as CSSProperties}><Bars label={`승률. 점선은 처음 승률 ${SS.base}%`} max={100} rows={[{ l: "A 10건", v: v.a.pct, text: `${v.a.pct}%`, hot: v.a.pct }, { l: "B 100건", v: v.b.pct, text: `${v.b.pct}%`, hot: v.b.pct }]} /></div>
      <p className="small muted">점선은 처음 승률 {SS.base}%입니다. 실험 보고서는 완료 {SS.small}건 미만에 표본 부족 안내를 붙이지만, {SS.small}건을 넘으면 믿을 만하다는 뜻은 아닙니다.</p>
    </Frame>
  );
}

function EnvMixLab({ t }: { t: LabText }) {
  const [n, setN] = useState(EM.start);
  const v = environmentMix(n), o = environmentMix(EM.start), w = (x: number) => plus(x, "원"), avg = (x: number | null) => (x === null ? "—" : w(x));
  const card = (l: string, count: number, a: number | null) => <div className="lab-big"><span className="small muted">{l} 관측 평균</span><b>{avg(a)}</b><span className="small">{count ? `완료 ${count}건` : "완료 0건이라 계산하지 않음"}</span></div>;
  return (
    <Frame t={t} changed={n !== EM.start} reset={() => setN(EM.start)}
      control={<Slider label={t.input} value={n} text={`${n}건`} min={EM.min} max={EM.max} step={EM.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["거래 건수 A · B", `${o.a} · ${o.b}`, `${v.a} · ${v.b}`], ["A 순손익 합", w(o.aNet), w(v.aNet)], ["B 순손익 합", w(o.bNet), w(v.bNet)], ["전체 순손익", w(o.net), w(v.net)], ["전체 건당 평균", w(o.avg), w(v.avg)], ["관측 평균 A · B", `${avg(o.aAvg)} · ${avg(o.bAvg)}`, `${avg(v.aAvg)} · ${avg(v.bAvg)}`]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">전체 건당 평균</span><b>{w(v.avg)}</b><span className="small">전체 {w(v.net)} ÷ 완료 {EM.total}건</span></div>
        {card("A", v.a, v.aAvg)}{card("B", v.b, v.bAvg)}
      </div>
      <h4>거래 비중</h4>
      <div className="sbar" role="img" aria-label={`완료 ${EM.total}건 중 A ${v.a}건, B ${v.b}건. 가운데 선은 절반`}><span className="sbar-ref">절반</span>{v.a > 0 && <i className="hot" style={{ width: `${v.a}%` }} />}{v.b > 0 && <i className="rest" style={{ width: `${v.b}%` }} />}</div>
      <div className="lab-key small" style={{ marginBottom: 16 }}><span><i className="hot" />A 지수 마지막 유효 변화 양수 {v.a}건</span><span><i className="rest" />B 유효 변화 0 이하 {v.b}건</span></div>
      <div className="lab-panels"><div><h4>비용 후 순손익 합</h4>
        <Signed label="비용 후 순손익 합" min={-100_000} max={200_000} fmtV={w} tick={man} rows={[{ l: "A", v: v.aNet }, { l: "B", v: v.bNet }, { l: "전체", v: v.net }]} /></div></div>
      <p className="small muted">계산에 쓴 가정값은 A 건당 {w(EM.a)}, B 건당 {w(EM.b)}으로 고정입니다. 거래가 0건인 그룹은 가정값이 있어도 관측 평균을 비워 둡니다.</p>
    </Frame>
  );
}

/** 소수 첫째 자리까지의 원 */
const won1 = (x: number) => `${x.toLocaleString("ko-KR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}원`;
const plus1 = (x: number) => `${x > 0 ? "+" : ""}${won1(x)}`;

function CostLab({ t }: { t: LabText }) {
  const [n, setN] = useState(TC.start);
  const v = costNet(n), o = costNet(TC.start);
  return (
    <Frame t={t} changed={n !== TC.start} reset={() => setN(TC.start)}
      control={<Slider label={t.input} value={n} text={`${n}bp(${n / 100}%)`} min={TC.min} max={TC.max} step={TC.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["비용 전 손익(고정)", plus1(o.gross), plus1(v.gross)], ["매수 수수료", won1(o.buyFee), won1(v.buyFee)], ["매도 수수료", won1(o.sellFee), won1(v.sellFee)], [`가상 매도 비용 ${TC.tax}bp(고정)`, won1(o.tax), won1(v.tax)], ["비용 합", won1(o.fees), won1(v.fees)], ["비용 후 순손익", plus1(o.net), plus1(v.net)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">비용 전 손익</span><b>{plus1(v.gross)}</b><span className="small">매도 {won(TC.sell)} - 매수 {won(TC.buy)}</span></div>
        <div className="lab-big"><span className="small muted">비용 합</span><b>{won1(v.fees)}</b><span className="small">수수료 {won1(v.commission)} + 매도 비용 {won1(v.tax)}</span></div>
        <div className="lab-big"><span className="small muted">비용 후 순손익</span><b>{plus1(v.net)}</b><span className="small">비용 전 손익 - 비용 합</span></div>
      </div>
      <div className="lab-panels"><div><h4>비용 전에서 비용 후까지</h4>
        <Signed label="비용 전후 금액" min={-2_000} max={1_000} fmtV={plus1} tick={(x) => plus(x, "원")} rows={[{ l: "비용 전", v: v.gross }, { l: "비용 차감", v: -v.fees }, { l: "비용 후", v: v.net }]} /></div></div>
      <p className="small muted">1bp는 0.01%입니다. 체결 가격은 이미 정해진 값이라 슬리피지를 여기서 다시 빼지 않습니다. 실제 요율이 아닌 가상 비용입니다.</p>
    </Frame>
  );
}

function PartialLab({ t }: { t: LabText }) {
  const [n, setN] = useState(PF.start);
  const v = partialFill(n), o = partialFill(PF.start), ju = (x: number) => `${x}주`, perBar = (x: typeof v) => x.bars.map((b) => b.qty).join(" · ");
  return (
    <Frame t={t} changed={n !== PF.start} reset={() => setN(PF.start)}
      control={<Slider label={t.input} value={n} text={`${n}%`} min={PF.min} max={PF.max} step={PF.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["주문 수량(고정)", ju(PF.want), ju(PF.want)], ["봉별 체결(주)", perBar(o), perBar(v)], ["체결 수량", ju(o.filled), ju(v.filled)], ["취소 잔량", ju(o.cancel), ju(v.cancel)], ["가상 체결 금액", won(o.amount), won(v.amount)], ["결과", o.status, v.status]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">체결 수량</span><b>{ju(v.filled)}</b><span className="small">{v.status} · 주문 {PF.want}주의 {v.rate}%</span></div>
        <div className="lab-big"><span className="small muted">취소 잔량</span><b>{ju(v.cancel)}</b><span className="small">세 번째 봉 뒤에 남은 수량</span></div>
        <div className="lab-big"><span className="small muted">가상 체결 금액</span><b>{won(v.amount)}</b><span className="small">{v.filled ? `${v.filled}주 × ${won(PF.price)}` : "체결이 없어 손익은 미계산"}</span></div>
      </div>
      <h4>주문 {PF.want}주</h4>
      <div className="sbar" role="img" aria-label={`주문 ${PF.want}주 중 체결 ${v.filled}주, 취소 ${v.cancel}주. 가운데 선은 절반`}><span className="sbar-ref">절반</span>{v.filled > 0 && <i className="hot" style={{ width: `${v.filled}%` }} />}{v.cancel > 0 && <i className="rest" style={{ width: `${v.cancel}%` }} />}</div>
      <div className="lab-key small" style={{ marginBottom: 16 }}><span><i className="hot" />체결 {ju(v.filled)}</span><span><i className="rest" />취소 {ju(v.cancel)}</span></div>
      <h4>봉 거래량 가운데 모형이 체결한 양</h4>
      <Bars label="봉 거래량과 그중 모형 체결" max={400} rows={v.bars.map((b, i) => ({ l: `${i + 1}번째 봉`, v: b.volume, text: `${b.qty} / ${b.volume}주`, hot: b.qty }))} />
      <table className="lab-cmp small" style={{ marginTop: 12 }}><caption className="sr-only">봉별 체결 계산</caption>
        <thead><tr><th scope="col">봉</th><th scope="col">거래량</th><th scope="col">상한 {n}%</th><th scope="col">체결</th><th scope="col">남은 주문</th></tr></thead>
        <tbody>{v.bars.map((b, i) => <tr key={i}><th scope="row">{i + 1}번째</th><td>{ju(b.volume)}</td><td>{ju(b.cap)}</td><td>{ju(b.qty)}</td><td>{ju(b.left)}</td></tr>)}</tbody></table>
    </Frame>
  );
}

function IntrabarLab({ t }: { t: LabText }) {
  const [n, setN] = useState(IB.start);
  const both = [intrabarPath(0), intrabarPath(1)], v = both[n], o = both[IB.start], w = (x: number) => plus(x, "원"), names = ["A: 고가 먼저", "B: 저가 먼저"];
  const y = (p: number) => 170 - ((p - 9_500) / 1_000) * 150;
  const lines = (from: number, to: number) => <>{([["목표", IB.target], ["손절", IB.stop]] as const).map(([l, p]) => <g key={l}><line x1={from} x2={to} y1={y(p)} y2={y(p)} stroke="#c2570c" strokeWidth={1.5} strokeDasharray="6 4" /><text x={0} y={y(p) + 4} className="lab-ax">{l}</text></g>)}</>;
  const chart = (r: typeof v, on: boolean) => {
    const x = (i: number) => 60 + i * 72, k = Math.floor(r.hit), hx = x(r.hit), hy = y(r.exit), pt = (i: number) => `${x(i)},${y(r.path[i])}`, i4 = [0, 1, 2, 3], color = on ? "#1c64d1" : "#7f8ba0";
    return (
      <svg viewBox="0 0 300 200" className="lab-svg" role="img" aria-label={`가상 경로 ${names[r.at]}. ${r.path.map((p, i) => `${r.names[i]} ${won(p)}`).join(", ")}. ${r.first} 기준 ${won(r.exit)}에 먼저 닿음. 가로축은 순번이며 시각이 아님`}>
        {lines(36, 296)}
        <polyline points={[`${hx},${hy}`, ...i4.filter((i) => i > k).map(pt)].join(" ")} fill="none" stroke="#a9b1be" strokeWidth={2} strokeDasharray="4 4" />
        <polyline points={[...i4.filter((i) => i <= k).map(pt), `${hx},${hy}`].join(" ")} fill="none" stroke={color} strokeWidth={3} />
        {i4.map((i) => <circle key={i} cx={x(i)} cy={y(r.path[i])} r={4} fill={i <= k ? color : "#a9b1be"} stroke="#fff" strokeWidth={1} />)}
        <circle cx={hx} cy={hy} r={7} fill="#c2570c" stroke="#fff" strokeWidth={2} />
        {i4.map((i) => <text key={i} x={x(i)} y={194} textAnchor="middle" className="lab-ax">{r.names[i]}</text>)}
      </svg>
    );
  };
  return (
    <Frame t={t} changed={n !== IB.start} reset={() => setN(IB.start)}
      control={<div className="lab-s"><p style={{ margin: "0 0 6px" }}>{t.input} <b>{names[n]}</b></p><div className="seg-r" role="radiogroup" aria-label={t.input}>{names.map((l, i) => <button key={l} type="button" role="radio" aria-checked={n === i} className={n === i ? "on" : ""} onClick={() => setN(i)}>{l}</button>)}</div></div>} text={t.states[v.at]}
      compare={[["시가 · 고가 · 저가 · 종가", [IB.open, IB.high, IB.low, IB.close].map((x) => fmt.num(x)).join(" · "), [IB.open, IB.high, IB.low, IB.close].map((x) => fmt.num(x)).join(" · ")], ["먼저 닿은 가상 기준", o.first, v.first], ["가정 청산 가격", won(o.exit), won(v.exit)], ["비용 전 가정 손익", w(o.gross), w(v.gross)], ["실제 순서", "알 수 없음", "알 수 없음"]]}>
      <div className="lab-trio">
        {both.map((r) => <div key={r.at} className="lab-big"><span className="small muted">경로 {names[r.at]}{r.at === n && " (선택)"}</span><b>{w(r.gross)}</b><span className="small">{r.first} {won(r.exit)}에 먼저 닿았다고 가정</span></div>)}
        <div className="lab-big"><span className="small muted">실제 순서</span><b>알 수 없음</b><span className="small">네 가격만으로는 확인되지 않음</span></div>
      </div>
      <div className="lab-two">
        <div><h4>같은 분봉</h4>
          <svg viewBox="0 0 190 200" className="lab-svg" style={{ maxWidth: 190 }} role="img" aria-label={`분봉. 시가 ${won(IB.open)}, 고가 ${won(IB.high)}, 저가 ${won(IB.low)}, 종가 ${won(IB.close)}. 목표 ${won(IB.target)}, 손절 ${won(IB.stop)}`}>
            {lines(36, 186)}
            <line x1={110} x2={110} y1={y(IB.high)} y2={y(IB.low)} stroke="#4b5563" strokeWidth={2} /><rect x={94} y={y(IB.close)} width={32} height={y(IB.open) - y(IB.close)} fill="#7f8ba0" stroke="#4b5563" />
            <text x={118} y={y(IB.high) + 4} className="lab-ax">고가</text><text x={118} y={y(IB.low) + 6} className="lab-ax">저가</text>
          </svg></div>
        <div className="lab-panels" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))" }}>{both.map((r) => <div key={r.at}><h4>경로 {names[r.at]}</h4>{chart(r, r.at === n)}</div>)}</div>
      </div>
      <p className="small muted">주황 점은 먼저 닿은 기준, 회색 점선은 청산했다고 가정한 뒤의 움직임입니다. 가로축은 순번이고 실제 초·분이 아닙니다. 목표 {won(IB.target)}, 손절 {won(IB.stop)}은 가상 숫자입니다.</p>
    </Frame>
  );
}

function AllocLab({ t }: { t: LabText }) {
  const [n, setN] = useState(CA.start);
  const v = capitalOverlap(n), o = capitalOverlap(CA.start), w = (x: number) => plus(x, "원"), span = (a: number, b: number) => `${minuteAt(a)}~${minuteAt(b)}`;
  const cell = 22, x = (m: number) => 40 + m * cell;
  const hold = (l: string, from: number, to: number, y: number, color: string) => <g><text x={8} y={y + 20} className="lab-ax strong">{l}</text><rect x={x(from)} y={y} width={(to - from + 1) * cell - 2} height={30} rx={4} fill={color} /></g>;
  return (
    <Frame t={t} changed={n !== CA.start} reset={() => setN(CA.start)}
      control={<Slider label={t.input} value={n} text={minuteAt(n)} min={CA.min} max={CA.max} step={CA.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["B 예약 구간", span(o.entry, o.exit), span(v.entry, v.exit)], ["겹친 봉", `${o.overlap}개`, `${v.overlap}개`], ["최대 예약액", won(o.peak), won(v.peak)], ["초기 예산 초과액", won(o.gap), won(v.gap)], ["독립 손익 합(계좌 성과 아님)", w(o.sum), w(v.sum)], ["계좌 수익률", "미계산", "미계산"]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">겹친 봉</span><b>{v.overlap}개</b><span className="small">A {span(0, CA.aExit)}, B {span(v.entry, v.exit)}</span></div>
        <div className="lab-big"><span className="small muted">최대 예약액</span><b>{won(v.peak)}</b><span className="small">{v.gap ? `초기 예산보다 ${won(v.gap)} 많음` : "초기 예산 안"}</span></div>
        <div className="lab-big"><span className="small muted">독립 손익 합</span><b>{w(v.sum)}</b><span className="small">A {w(CA.aNet)}, B {w(CA.bNet)} · 계좌 성과 아님</span></div>
      </div>
      <h4>원금을 예약한 봉</h4>
      <svg viewBox="0 0 520 142" className="lab-svg" role="img" aria-label={`A 는 ${span(0, CA.aExit)}, B 는 ${span(v.entry, v.exit)} 봉에 원금을 예약. 겹친 봉 ${v.overlap}개`}>
        {v.overlap > 0 && <rect x={x(v.entry) - 1} y={6} width={v.overlap * cell} height={100} fill="#fde7d3" stroke="#c2570c" strokeDasharray="5 4" />}
        {hold("A", 0, CA.aExit, 18, "#1c64d1")}{hold("B", v.entry, v.exit, 62, "#7f8ba0")}
        {[0, 5, 10, 15, 20].map((m) => <text key={m} x={x(m) + cell / 2} y={132} textAnchor="middle" className="lab-ax">{minuteAt(m)}</text>)}
      </svg>
      <h4>초기 예산과 최대 예약액</h4>
      <Bars label="초기 예산과 최대 예약액" max={CA.each * 2} rows={[{ l: "초기 예산", v: CA.budget, text: won(CA.budget) }, { l: "최대 예약", v: v.peak, text: won(v.peak), hot: v.peak }]} />
      <p className="small muted">주황 구간이 겹친 봉입니다. 한 봉 안의 매도와 매수 순서를 알 수 없어 양끝 봉을 모두 예약한 것으로 봅니다. 계좌 수익률, 낙폭, 자산 곡선은 자금 배분 규칙이 없어 계산하지 않습니다.</p>
    </Frame>
  );
}

function DupSignalLab({ t }: { t: LabText }) {
  const [n, setN] = useState(DS.start);
  const v = duplicateSignals(n), o = duplicateSignals(DS.start), total = DS.signals.length, list = (x: number[]) => x.join(", ");
  const x = (i: number) => 32 + i * 36, exits = v.intervals.map((q) => q.exit);
  return (
    <Frame t={t} changed={n !== DS.start} reset={() => setN(DS.start)}
      control={<Slider label={t.input} value={n} text={`${n}봉`} min={DS.min} max={DS.max} step={DS.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["처음 찾은 신호(고정)", `${total}개`, `${total}개`], ["허용된 신호 봉", list(o.accepted), list(v.accepted)], ["보유 중 제외된 신호 봉", list(o.skipped), list(v.skipped)], ["완료 거래", `${o.intervals.length}건`, `${v.intervals.length}건`], ["미체결(별도)", "0건", "0건"]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">처음 찾은 신호</span><b>{total}개</b><span className="small">허용 {v.accepted.length}개 + 제외 {v.skipped.length}개</span></div>
        <div className="lab-big"><span className="small muted">완료 거래</span><b>{v.intervals.length}건</b><span className="small">진입 시도 {v.accepted.length}건, 미체결 0건</span></div>
        <div className="lab-big"><span className="small muted">보유 중 제외</span><b>{v.skipped.length}개</b><span className="small">진입을 시도하지 않아 미체결이 아님</span></div>
      </div>
      <h4>신호와 보유 구간</h4>
      <p className="lab-key small" style={{ flexWrap: "wrap" }}><span><i style={{ background: "#1c64d1" }} />허용된 신호</span><span><i style={{ background: "#c3c9d3" }} />보유 중 제외</span><span><i style={{ background: "#fff", border: "2px dashed #c2570c" }} />청산 봉이라 제외</span><span><i style={{ background: "#b9cff0" }} />보유 구간</span></p>
      <svg viewBox="0 0 520 150" className="lab-svg" role="img" aria-label={`허용된 신호 ${list(v.accepted)}번 봉, 제외된 신호 ${list(v.skipped)}번 봉. ${v.intervals.map((q, i) => `거래 ${i + 1} 보유 ${q.entry}~${q.exit}번 봉`).join(", ")}`}>
        <text x={0} y={14} className="lab-ax">신호</text><text x={0} y={76} className="lab-ax">보유</text>
        {DS.signals.map((q) => { const ok = v.accepted.includes(q), atExit = !ok && exits.includes(q); return <circle key={q} cx={x(q)} cy={36} r={10} fill={ok ? "#1c64d1" : atExit ? "#fff" : "#c3c9d3"} stroke={atExit ? "#c2570c" : "none"} strokeWidth={2} strokeDasharray={atExit ? "4 3" : undefined} />; })}
        {v.intervals.map((q, i) => <g key={q.signal}><rect x={x(q.entry) - 15} y={84} width={(q.exit - q.entry) * 36 + 30} height={28} rx={5} fill="#b9cff0" /><text x={(x(q.entry) + x(q.exit)) / 2} y={103} textAnchor="middle" className="lab-ax strong">{i + 1}</text></g>)}
        {Array.from({ length: DS.end + 1 }, (_, i) => <text key={i} x={x(i)} y={140} textAnchor="middle" className="lab-ax">{i}</text>)}
      </svg>
      <p className="small muted">가로축은 가상의 봉 번호이고, 보유 구간의 숫자는 거래 순서입니다. 허용된 신호는 다음 봉에 진입합니다. 건수가 많거나 적다고 성과가 좋다는 뜻은 아닙니다.</p>
    </Frame>
  );
}

function BasisLab({ t }: { t: LabText }) {
  const [n, setN] = useState(CB.start);
  const v = comparisonBasis(n), o = comparisonBasis(CB.start), w = (x: number) => plus(x, "원"), basis = (same: boolean) => (same ? "같음" : "다름");
  const card = (l: string, s: typeof v.a) => <div className="lab-big"><span className="small muted">{l} 비용 후 순손익</span><b>{w(s.net)}</b><span className="small">평균 거래 수익률 {pct3(s.pct)}</span><span className="small muted">비용 {won(s.fee)} × {CB.trades}건</span></div>;
  return (
    <Frame t={t} changed={n !== CB.start} reset={() => setN(CB.start)}
      control={<Slider label={t.input} value={n} text={won(n)} min={CB.min} max={CB.max} step={CB.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["비용 기준", basis(o.same), basis(v.same)], ["B 비용 합", won(o.b.cost), won(v.b.cost)], ["A 순손익(고정)", w(o.a.net), w(v.a.net)], ["B 순손익", w(o.b.net), w(v.b.net)], ["순손익 차이(B-A)", w(o.diff), w(v.diff)], ["평균 거래 수익률 A · B", `${pct3(o.a.pct)} · ${pct3(o.b.pct)}`, `${pct3(v.a.pct)} · ${pct3(v.b.pct)}`]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">두 실험의 비용 기준</span><b>{basis(v.same)}</b><span className="small">거래당 A {won(CB.aFee)}, B {won(n)}</span><span className="small muted">다른 기준은 같다고 고정</span></div>
        {card("A", v.a)}{card("B", v.b)}
      </div>
      <h4>비용 전 손익 합 가운데 비용 후 남은 금액</h4>
      <Bars label="비용 후 순손익 / 비용 전 손익 합" max={CB.bGross} rows={[v.a, v.b].map((s, i) => ({ l: ABC[i], v: s.gross, text: `${s.net / 10_000}만 / ${s.gross / 10_000}만원`, hot: s.net }))} />
      <p className="small muted">진한 부분이 비용 후, 막대 전체가 비용 전입니다. 평균 거래 수익률은 거래마다 {won(CB.capital)}을 넣었다고 본 평균이며 계좌 수익률이 아닙니다. 숫자가 큰 쪽이 더 좋은 기법이라는 뜻도 아닙니다.</p>
    </Frame>
  );
}

function ShareBaseLab({ t }: { t: LabText }) {
  const [n, setN] = useState(MS.start);
  const v = shareBase(n), o = shareBase(MS.start), p2 = (x: number) => `${x.toFixed(2)}%`, pp = (x: number) => `${x > 0 ? "+" : ""}${x.toFixed(2)}%p`;
  return (
    <Frame t={t} changed={n !== MS.start} reset={() => setN(MS.start)}
      control={<Slider label={t.input} value={n} text={eok(n)} min={MS.min} max={MS.max} step={MS.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["시장 전체 증가율", `+${o.growth}%`, `+${v.growth}%`], ["테마 증가율(고정)", `+${MS.themeGrowth}%`, `+${MS.themeGrowth}%`], ["10:30 점유율", p2(o.share), p2(v.share)], ["점유율 변화", pp(o.pp), pp(v.pp)], ["나머지 시장 누적", eok(o.other), eok(v.other)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">10:30 테마 점유율</span><b>{p2(v.share)}</b><span className="small">10:20의 {p2(MS.sharePct)}에서 {pp(v.pp)}</span></div>
        <div className="lab-big"><span className="small muted">테마 거래대금 증가</span><b>+{MS.themeGrowth}%</b><span className="small">{eok(MS.themeBefore)}에서 {eok(MS.themeNow)}</span></div>
        <div className="lab-big"><span className="small muted">시장 전체 증가</span><b>+{v.growth}%</b><span className="small">{eok(MS.marketBefore)}에서 {eok(n)}</span></div>
      </div>
      <h4>누적 거래대금(억 원)</h4>
      <Bars label="시장 누적 거래대금 가운데 테마" max={MS.max} rows={[{ l: "10:20", v: MS.marketBefore, text: `${fmt.num(MS.themeBefore)} / ${fmt.num(MS.marketBefore)}`, hot: MS.themeBefore }, { l: "10:30", v: n, text: `${fmt.num(MS.themeNow)} / ${fmt.num(n)}`, hot: MS.themeNow }]} />
      <div className="lab-key small"><span><i className="hot" />테마</span><span><i className="rest" />나머지 시장</span></div>
      <h4>테마 점유율(전체 막대가 100%)</h4>
      <Bars label="테마 점유율" max={100} rows={[{ l: "10:20", v: 100, text: p2(MS.sharePct), hot: MS.sharePct }, { l: "10:30", v: 100, text: p2(v.share), hot: v.share }]} />
      <p className="small muted">위 막대는 금액, 아래 막대는 비율이라 길이를 서로 비교하지 않습니다. 시장 합계는 종목마다 한 번만 더한 값이고, 두 시각의 관측 종목이 같다고 가정합니다. 점유율 변화는 누가 사고팔았는지나 자금 유출을 뜻하지 않습니다.</p>
    </Frame>
  );
}

function LeaderLab({ t }: { t: LabText }) {
  const [n, setN] = useState(LD.start);
  const v = leaderBase(n), o = leaderBase(LD.start), p2 = (x: number) => `${x.toFixed(2)}%`;
  return (
    <Frame t={t} changed={n !== LD.start} reset={() => setN(LD.start)}
      control={<Slider label={t.input} value={n} text={eok(n)} min={LD.min} max={LD.max} step={LD.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["최근 10분 1위", o.recent, v.recent], ["누적 1위", o.cum, v.cum], ["B 누적 거래대금", eok(o.b), eok(v.b)], ["최근 10분 합계", eok(o.total), eok(v.total)], ["최근 집중도", p2(o.conc), p2(v.conc)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">최근 10분 1위(대장주 기준)</span><b>{v.recent}</b><span className="small">10:20에는 {LD.before}</span></div>
        <div className="lab-big"><span className="small muted">누적 1위</span><b>{v.cum}</b><span className="small">장 시작부터 10:30까지</span></div>
        <div className="lab-big"><span className="small muted">최근 집중도</span><b>{p2(v.conc)}</b><span className="small">최근 10분 {eok(Math.max(LD.aRecent, n))} ÷ {eok(v.total)}</span></div>
      </div>
      <h4>최근 10분 거래대금(10:20~10:30)</h4>
      <Bars label="최근 10분 거래대금" max={LD.max} rows={[{ l: "A", v: LD.aRecent, text: eok(LD.aRecent) }, { l: "B", v: n, text: eok(n) }]} />
      <h4>누적 거래대금(10:30까지)</h4>
      <Bars label="누적 거래대금" max={LD.bBefore + LD.max} rows={[{ l: "A", v: v.a, text: eok(v.a), hot: LD.aBefore }, { l: "B", v: v.b, text: eok(v.b), hot: LD.bBefore }]} />
      <div className="lab-key small"><span><i className="hot" />10:20까지</span><span><i className="rest" />최근 10분</span></div>
      <p className="small muted">두 그림은 눈금이 달라 막대 길이를 서로 비교하지 않습니다. 동률이면 여기서는 공동 1위로 적지만, 실제 화면은 종목 코드 순서로 하나를 보여 줍니다. 1위는 거래대금 기준일 뿐 가격 방향이나 추천이 아닙니다.</p>
    </Frame>
  );
}

function CandidateLab({ t }: { t: LabText }) {
  const [n, setN] = useState(CH.start);
  const hist = candidateHistory(n), v = hist[n], o = candidateHistory(CH.start)[CH.start];
  const later = n < CH.start, old = (x: string) => (later ? "아직 오지 않은 봉" : x), res = (ok: boolean | null) => (ok === null ? "자료 없음" : ok ? "✓ 충족" : "✗ 기준 밖");
  const vals = [[`${CH.rankMax}위 이내`, `${v.rank}위`], [`${CH.volMin}배 이상`, v.vol === null ? "—" : `${v.vol.toFixed(1)}배`], [`+${CH.strMin}%p 이상`, `+${v.str.toFixed(1)}%p`]];
  return (
    <Frame t={t} changed={n !== CH.start} reset={() => setN(CH.start)}
      control={<Slider label={t.input} value={n} text={v.time} min={CH.min} max={CH.max} step={CH.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["판정 봉", old(o.time), v.time], ["현재 상태", old(o.status), v.status], ["이력 변화", old(o.event || "변화 없음"), v.event || "변화 없음"], ["이유", old(o.reason), v.reason]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">{v.time} 봉의 상태</span><b>{v.status}</b><span className="small">{v.reason}</span></div>
        <div className="lab-big"><span className="small muted">이력 변화</span><b>{v.event || "변화 없음"}</b><span className="small">{v.event === "탈락" && v.candidate === null ? "조건 미달이 아니라 자료를 확인하지 못함" : "바로 앞 판정과 비교"}</span></div>
      </div>
      <h4>조건별 판정</h4>
      <table className="lab-cmp small"><caption className="sr-only">{v.time} 봉의 조건별 판정</caption>
        <thead><tr><th scope="col">조건</th><th scope="col">기준</th><th scope="col">값</th><th scope="col">결과</th></tr></thead>
        <tbody>{v.conds.map((c, i) => <tr key={c.l}><th scope="row">{c.l}</th><td>{vals[i][0]}</td><td>{vals[i][1]}</td><td>{res(c.ok)}</td></tr>)}</tbody></table>
      <h4 style={{ marginTop: 18 }}>이 봉까지의 판정 이력</h4>
      <table className="lab-cmp small"><caption className="sr-only">{v.time} 봉까지의 판정 이력</caption>
        <thead><tr><th scope="col">봉</th><th scope="col">상태</th><th scope="col">변화</th><th scope="col">이유</th></tr></thead>
        <tbody>{hist.map((h) => <tr key={h.time}><th scope="row">{h.time}</th><td>{h.status}</td><td>{h.event || "—"}</td><td>{h.reason}</td></tr>)}</tbody></table>
      <p className="small muted">고른 봉 뒤의 판정은 보여 주지 않습니다. 봉 이름은 5분 간격의 가상 눈금이고 실제 자료가 도착한 시각이 아닙니다.</p>
    </Frame>
  );
}

const OPS = { AND: "모두 만족(AND)", THEN: "순서대로(THEN)", OR: "하나 이상(OR)", LEAF: "단일 조건" };
function NearLab({ t }: { t: LabText }) {
  const [n, setN] = useState(NR.start);
  const v = nearCase(n), o = nearCase(NR.start), unit = v.op === "THEN" ? "단계" : "개";
  const near = (x: typeof v) => (x.applicable ? (x.near ? "예" : "아니오") : "판정 안 함"), left = (x: typeof v) => (x.left === null ? "—" : `${x.left}${x.op === "THEN" ? "단계" : "개"}`);
  const res = (c: boolean | null) => (v.status === "평가 불가" ? "평가하지 않음" : c === null ? "자료 없음" : v.op === "THEN" ? (c ? "✓ 완료" : "아직") : c ? "✓ 충족" : "✗ 미충족");
  return (
    <Frame t={t} changed={n !== NR.start} reset={() => setN(NR.start)}
      control={<Slider label={t.input} value={n} text={v.label} min={NR.min} max={NR.max} step={NR.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["조건 구조", OPS[o.op], OPS[v.op]], ["평가 상태", o.status, v.status], ["근접", near(o), near(v)], ["남은 조건·단계", left(o), left(v)], ["수익 확률", "미계산", "미계산"]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">근접</span><b>{near(v)}</b><span className="small">{v.applicable ? (v.near ? `남은 ${unit === "단계" ? "단계" : "조건"}가 하나` : v.status === "무효" ? "무효라서 근접이 아님" : v.left === 0 ? "이미 모두 충족" : `아직 ${left(v)} 남음`) : v.conds.includes(null) ? "필요한 자료가 없음" : v.status === "평가 불가" ? "평가할 수 없는 기법" : "'하나만 남음'을 정할 수 없는 구조"}</span></div>
        <div className="lab-big"><span className="small muted">평가 상태</span><b>{v.status}</b><span className="small">{OPS[v.op]}</span></div>
        <div className="lab-big"><span className="small muted">수익 확률</span><b>미계산</b><span className="small">조건 개수로는 알 수 없음</span></div>
      </div>
      <h4>{v.op === "THEN" ? "단계별 진행" : "조건별 상태"}</h4>
      <table className="lab-cmp small"><caption className="sr-only">{v.label}</caption>
        <thead><tr><th scope="col">{v.op === "THEN" ? "단계" : "조건"}</th><th scope="col">상태</th></tr></thead>
        <tbody>{v.conds.map((c, i) => <tr key={i}><th scope="row">{v.op === "THEN" ? `${i + 1}단계` : `조건 ${ABC[i]}`}</th><td>{res(c)}</td></tr>)}</tbody></table>
      <p className="small muted">남은 하나가 얼마나 어려운 조건인지, 언제 맞을지는 이 개수로 알 수 없습니다. 여기서는 근접 계산만 보여 주며 관찰 목록의 분류나 알림을 만들지 않습니다.</p>
    </Frame>
  );
}

function AlertLab({ t }: { t: LabText }) {
  const [n, setN] = useState(AL.start);
  const v = alertCooldown(n), o = alertCooldown(AL.start), at = (m: number) => minuteAt(m), list = (x: typeof v.rows) => x.map((r) => at(r.minute)).join(", ") || "없음";
  const x = (m: number) => 70 + m * 10, y = { 충족: 44, 무효: 104 };
  return (
    <Frame t={t} changed={n !== AL.start} reset={() => setN(AL.start)}
      control={<Slider label={t.input} value={n} text={`${n}분`} min={AL.min} max={AL.max} step={AL.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["상태 전환(고정)", `${o.rows.length}번`, `${v.rows.length}번`], ["신규 기록", list(o.made), list(v.made)], ["반복 억제", list(o.held), list(v.held)], ["외부 발송", "0건", "0건"]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">상태 전환</span><b>{v.rows.length}번</b><span className="small">억제해도 줄지 않음</span></div>
        <div className="lab-big"><span className="small muted">신규 기록</span><b>{v.made.length}건</b><span className="small">외부 발송 0건</span></div>
        <div className="lab-big"><span className="small muted">반복 억제</span><b>{v.held.length}건</b><span className="small">같은 상태끼리 {n}분 미만</span></div>
      </div>
      <h4>전환과 기록</h4>
      <p className="lab-key small"><span><i style={{ background: "#1c64d1", borderRadius: "50%" }} />신규 기록</span><span><i style={{ background: "#fff", border: "2px dashed #c2570c", borderRadius: "50%" }} />반복 억제</span></p>
      <svg viewBox="0 0 520 124" className="lab-svg" role="img" aria-label={v.rows.map((r) => `${at(r.minute)} ${r.state} ${r.suppressed ? "반복 억제" : "신규 기록"}`).join(", ")}>
        {(["충족", "무효"] as const).map((k) => <g key={k}><text x={0} y={y[k] + 5} className="lab-ax strong">{k}</text><line x1={50} x2={515} y1={y[k]} y2={y[k]} stroke="#dfe3ea" strokeWidth={2} /></g>)}
        {v.rows.map((r) => <g key={r.minute}><circle cx={x(r.minute)} cy={y[r.state]} r={9} fill={r.suppressed ? "#fff" : "#1c64d1"} stroke={r.suppressed ? "#c2570c" : "#1c64d1"} strokeWidth={2} strokeDasharray={r.suppressed ? "4 3" : undefined} /><text x={x(r.minute)} y={y[r.state] - 18} textAnchor="middle" className="lab-ax">{at(r.minute)}</text></g>)}
      </svg>
      <table className="lab-cmp small"><caption className="sr-only">전환별 기록 결과</caption>
        <thead><tr><th scope="col">시각</th><th scope="col">상태</th><th scope="col">결과</th><th scope="col">비교한 기록</th></tr></thead>
        <tbody>{v.rows.map((r) => <tr key={r.minute}><th scope="row">{at(r.minute)}</th><td>{r.state}</td><td>{r.suppressed ? "반복 억제" : "신규 기록"}</td><td>{r.prev === null ? "같은 상태의 첫 기록" : `${at(r.prev)} 기록에서 ${r.minute - r.prev}분 뒤`}</td></tr>)}</tbody></table>
      <p className="small muted">충족과 무효는 따로 비교하고, 억제된 전환은 비교 기준 시각을 바꾸지 않습니다. 간격이 억제 시간과 정확히 같으면 새로 기록합니다. 실제 알림 설정과 기록은 바뀌지 않습니다.</p>
    </Frame>
  );
}

function QuoteLab({ t }: { t: LabText }) {
  const [n, setN] = useState(QB.start);
  const v = quoteBar(n), o = quoteBar(QB.start), from = 65, to = 70, cw = 74;
  const gap = (g: typeof v.gap) => (g === "halt" ? "체결 없음 기록" : g ? "수신 공백 기록" : "없음"), quote = (q: boolean) => (q ? "있음" : "없음"), fresh = (f: boolean) => (f ? "자료 제한 없음" : "만들지 않음");
  const why = v.feed !== "정상" ? "종목보다 시장 전체 수신 상태를 먼저 봄" : v.state === "정상" ? "종목과 시장의 마지막 봉이 같음" : v.gap ? `${gap(v.gap)}이 있음` : v.quote ? "마지막 봉이 끝난 뒤의 가격이 있음" : "다른 근거가 없는 추정, 거래정지 확정 아님";
  const row = (l: string, k: number, y: number) => <g><text x={0} y={y + 23} className="lab-ax strong">{l}</text>{Array.from({ length: to - from + 1 }, (_, i) => { const has = from + i <= k; return <rect key={i} x={62 + i * cw} y={y} width={cw - 8} height={36} rx={4} fill={has ? "#8fb4ea" : "#fff"} stroke={has ? "#8fb4ea" : "#c2570c"} strokeWidth={1.5} strokeDasharray={has ? undefined : "5 4"} />; })}</g>;
  return (
    <Frame t={t} changed={n !== QB.start} reset={() => setN(QB.start)}
      control={<Slider label={t.input} value={n} text={v.label} min={QB.min} max={QB.max} step={QB.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["시장 전체 수신 상태", o.feed, v.feed], ["관련 공백 기록", gap(o.gap), gap(v.gap)], ["더 최근 현재가", quote(o.quote), quote(v.quote)], ["자료 상태", o.state, v.state], ["보류 안내", o.hold, v.hold], ["새 충족 기록", fresh(o.fresh), fresh(v.fresh)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">자료 상태</span><b>{v.state}{v.guess ? "(추정)" : ""}</b><span className="small">{why}</span></div>
        <div className="lab-big"><span className="small muted">종목의 마지막 봉</span><b>{v.symbolBar}</b><span className="small">시장 전체는 {v.marketBar}</span></div>
        <div className="lab-big"><span className="small muted">보류 안내</span><b>{v.at === 2 ? "판단 보류" : v.at === 1 ? "무체결" : "없음"}</b><span className="small">{v.hold}</span></div>
      </div>
      <h4>이용 가능한 1분봉</h4>
      <p className="lab-key small"><span><i style={{ background: "#8fb4ea" }} />도착한 봉</span><span><i style={{ background: "#fff", border: "1.5px dashed #c2570c" }} />아직 없는 봉</span></p>
      <svg viewBox="0 0 520 120" className="lab-svg" role="img" aria-label={`시장 전체의 마지막 봉 ${v.marketBar}, 종목의 마지막 봉 ${v.symbolBar}. 더 최근 현재가 ${quote(v.quote)}`}>
        {row("시장", v.market, 4)}{row("종목", v.symbol, 50)}
        {Array.from({ length: to - from + 1 }, (_, i) => <text key={i} x={62 + i * cw + (cw - 8) / 2} y={110} textAnchor="middle" className="lab-ax">{minuteAt(from + i - 61)}</text>)}
      </svg>
      <p className="small">더 최근 현재가: <b>{quote(v.quote)}</b>{v.quote ? " · 종목의 마지막 봉이 끝난 뒤에 갱신된 가격 시각이 있습니다. 가격만으로 빠진 봉의 고가, 저가, 거래량을 채우지 않습니다." : ""}</p>
      <p className="small muted">봉 이름은 그 1분이 시작한 시각입니다. 정상은 자료가 늦지 않았다는 뜻일 뿐 기법이 충족됐다는 뜻이 아닙니다.</p>
    </Frame>
  );
}

function SimRankLab({ t }: { t: LabText }) {
  const [n, setN] = useState(SP.start);
  const v = scoreRank(n), o = scoreRank(SP.start), p2 = (x: number) => x.toFixed(2);
  const parts = [["72점 미만", v.below, "#8fb4ea"], ["72점 동점", v.equal, "#c2570c"], ["72점 초과", v.above, "#c3c9d3"]] as const;
  let x = 0;
  return (
    <Frame t={t} changed={n !== SP.start} reset={() => setN(SP.start)}
      control={<Slider label={t.input} value={n} text={v.label} min={SP.min} max={SP.max} step={SP.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["유사도(고정)", `${SP.score}점`, `${SP.score}점`], ["적격 비교일", `${o.n}일`, `${v.n}일`], ["미만 · 동점 · 초과", `${o.below} · ${o.equal} · ${o.above}`, `${v.below} · ${v.equal} · ${v.above}`], ["백분위(계산값)", p2(o.percentile), p2(v.percentile)], ["상위 비율(계산값)", `${p2(o.top)}%`, `${p2(v.top)}%`], ["상대 순위 해석", o.reliable ? "가능" : "보류", v.reliable ? "가능" : "보류"]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">유사도</span><b>{SP.score}점</b><span className="small">모집단이 바뀌어도 그대로</span></div>
        <div className="lab-big"><span className="small muted">상대 순위</span><b>{v.reliable ? `상위 ${p2(v.top)}%` : "순위 판단 어려움"}</b><span className="small">{v.reliable ? `백분위 ${p2(v.percentile)}` : `비교일이 ${SP.need}일보다 적음`}</span></div>
        <div className="lab-big"><span className="small muted">적격 비교일</span><b>{v.n}일</b><span className="small">상대 순위는 {SP.need}일부터 표시</span></div>
      </div>
      <h4>비교일의 점수 분포</h4>
      <svg viewBox="0 0 520 44" className="lab-svg" role="img" aria-label={parts.map(([l, c]) => `${l} ${c}일`).join(", ")}>
        {parts.map(([l, c, f]) => { const w = (c / v.n) * 520, at = x; x += w; return c > 0 && <rect key={l} x={Math.min(at, 517)} y={4} width={Math.max(3, w - 1)} height={36} fill={f} />; })}
      </svg>
      <p className="lab-key small" style={{ flexWrap: "wrap" }}>{parts.map(([l, c, f]) => <span key={l}><i style={{ background: f }} />{l} {c}일</span>)}</p>
      <p className="small muted">막대 전체가 적격 비교일입니다. 동점은 절반만 아래로 셉니다. 유사도와 상위 비율은 앞으로 오를 확률이 아닙니다.</p>
    </Frame>
  );
}

function SimCoverLab({ t }: { t: LabText }) {
  const [n, setN] = useState(SC.start);
  const v = similarCoverage(n), o = similarCoverage(SC.start), p = (x: number | null) => (x === null ? "—" : `${x.toFixed(2)}%`), pt = (x: number | null) => (x === null ? "—" : `${x}점`), why = (x: typeof v) => x.reasons.join(", ") || "없음";
  return (
    <Frame t={t} changed={n !== SC.start} reset={() => setN(SC.start)}
      control={<Slider label={t.input} value={n} text={v.label} min={SC.min} max={SC.max} step={SC.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["현재 자료 충족률", `${o.have}%`, `${v.have}%`], ["사례 자료 충족률", `${o.got}%`, `${v.got}%`], ["비교 가능 비중", p(o.comparable), p(v.comparable)], ["원점수", pt(o.raw), pt(v.raw)], ["조정 점수", pt(o.score), pt(v.score)], ["분류", o.kind, v.kind], ["제한 이유", why(o), why(v)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">조정 점수</span><b>{v.score === null ? "점수 없음" : pt(v.score)}</b><span className="small">{v.raw === null ? "0점이 아니라 계산하지 않음" : `원점수 ${pt(v.raw)}`}</span></div>
        <div className="lab-big"><span className="small muted">비교 가능 비중</span><b>{p(v.comparable)}</b><span className="small">{v.comparable === null ? `함께 비교한 비중이 ${SC.minScore}%보다 작음` : `${v.got}% ÷ ${v.have}%`}</span></div>
        <div className="lab-big"><span className="small muted">분류</span><b>{v.kind === "자료 부족·점수 없음" ? "자료 부족" : v.kind}</b><span className="small">{v.reasons.length ? why(v) : v.at === 2 ? "제한 이유 없음" : "점수를 만들지 않음"}</span></div>
      </div>
      <h4>처음 고른 지표 비중 가운데</h4>
      <Bars label="지표 비중" max={100} rows={[{ l: "선택 전체", v: 100, text: "100%" }, { l: "현재 있음", v: v.have, text: `${v.have}%`, hot: v.have }, { l: "함께 비교", v: v.got, text: `${v.got}%`, hot: v.got }]} />
      <h4>점수(0~100점, 가운데 50점)</h4>
      {v.raw === null || v.score === null ? <p className="small">비교한 자료가 너무 적어 원점수와 조정 점수를 계산하지 않습니다.</p>
        : <Bars label="점수" max={100} rows={[{ l: "원점수", v: v.raw, text: pt(v.raw) }, { l: "조정 점수", v: v.score, text: pt(v.score), hot: v.score }]} />}
      <p className="small muted">조정은 빠진 만큼 50점 쪽으로 당기는 계산이라, 원점수가 50점보다 낮으면 오히려 올라갑니다. 점수와 충족률은 예측의 정확도가 아닙니다.</p>
    </Frame>
  );
}

function SimAfterLab({ t }: { t: LabText }) {
  const [n, setN] = useState(SO.start);
  const v = outcomeAfter(n), o = outcomeAfter(SO.start), ph = Math.floor(n / 3), hz = n % 3;
  const p = (x: number | null) => (x === null ? "—" : `${x > 0 ? "+" : ""}${x.toFixed(2)}%`), ratio = (x: number | null) => (x === null ? "—" : `${x.toFixed(2)}%`), span = (x: typeof v) => `${SO.days[x.from]} 종가에서 ${SO.days[x.to]} 종가`;
  const x = (i: number) => 40 + i * 73;
  const seg = (label: string, names: string[], on: number, pick: (i: number) => void) => <div className="lab-s"><p style={{ margin: "0 0 6px" }}>{label} <b>{names[on]}</b></p><div className="seg-r" role="radiogroup" aria-label={label}>{names.map((l, i) => <button key={l} type="button" role="radio" aria-checked={on === i} className={on === i ? "on" : ""} onClick={() => pick(i)}>{l}</button>)}</div></div>;
  return (
    <Frame t={t} changed={n !== SO.start} reset={() => setN(SO.start)}
      control={<>{seg("분석 시점", SO.phases, ph, (i) => setN(i * 3 + hz))}{seg("이후 기간", SO.horizons.map((h) => `${h}거래일`), hz, (i) => setN(ph * 3 + i))}</>} text={`${t.states[v.at]}${v.small ? ` ${t.states[2]}` : ""}`}
      compare={[["계산 구간", span(o), span(v)], ["유효 사례", `${o.valid}/${o.n}`, `${v.valid}/${v.n}`], ["상승 · 하락 · 보합", `${o.up} · ${o.down} · ${o.flat}`, `${v.up} · ${v.down} · ${v.flat}`], ["상승 비율", ratio(o.ratio), ratio(v.ratio)], ["평균", p(o.mean), p(v.mean)], ["중앙값", p(o.median), p(v.median)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">유효 사례</span><b>{v.valid}/{v.n}</b><span className="small">{v.small ? `${SO.small}개 미만이라 표본이 작음` : ""}</span></div>
        <div className="lab-big"><span className="small muted">상승 비율</span><b>{ratio(v.ratio)}</b><span className="small">상승 {v.up}, 하락 {v.down}, 보합 {v.flat}</span></div>
        <div className="lab-big"><span className="small muted">중앙값</span><b>{p(v.median)}</b><span className="small">평균 {p(v.mean)}</span></div>
      </div>
      <h4>시작과 끝</h4>
      <svg viewBox="0 0 520 84" className="lab-svg" role="img" aria-label={`${v.phase} 기준 이후 ${v.h}거래일: ${span(v)}까지`}>
        <line x1={x(0)} x2={x(6)} y1={40} y2={40} stroke="#dfe3ea" strokeWidth={3} /><line x1={x(v.from)} x2={x(v.to)} y1={40} y2={40} stroke="#1c64d1" strokeWidth={5} />
        {SO.days.map((d, i) => { const on = i === v.from || i === v.to; return <g key={d}><circle cx={x(i)} cy={40} r={on ? 9 : 5} fill={on ? "#1c64d1" : "#c3c9d3"} /><text x={x(i)} y={72} textAnchor="middle" className={`lab-ax ${on ? "strong" : ""}`}>{d}</text>{on && <text x={x(i)} y={20} textAnchor="middle" className="lab-ax strong">{i === v.from ? "시작" : "끝"}</text>}</g>; })}
      </svg>
      <table className="lab-cmp small"><caption className="sr-only">사례별 이후 결과</caption>
        <thead><tr><th scope="col">가상 사례</th><th scope="col">{SO.days[v.from]} 종가</th><th scope="col">{SO.days[v.to]} 종가</th><th scope="col">변화</th></tr></thead>
        <tbody>{v.cases.map((c) => <tr key={c.name}><th scope="row">{c.name}</th><td>{c.a ?? "—"}</td><td>{c.b ?? "아직 없음"}</td><td>{c.pct === null ? "계산하지 않음" : p(c.pct)}</td></tr>)}</tbody></table>
      <p className="small muted">D는 비교한 과거의 그날입니다. 변화가 ±{SO.flat}% 안이면 보합으로 셉니다. 끝 종가가 아직 없는 사례는 0%로 채우지 않고 뺍니다. 지난 기록의 집계이며 앞으로의 확률이나 매매 수익률이 아닙니다.</p>
    </Frame>
  );
}

function SimWeightLab({ t }: { t: LabText }) {
  const [n, setN] = useState(SW.start);
  const v = weightRank(n), o = weightRank(SW.start), w = (x: typeof v) => `${x.us}% : ${x.rate}%`, hi = (x: typeof v) => (x.at === 1 ? "공동(동점)" : x.higher);
  return (
    <Frame t={t} changed={n !== SW.start} reset={() => setN(SW.start)}
      control={<Slider label={t.input} value={n} text={`${n}% (금리 ${v.rate}%)`} min={SW.min} max={SW.max} step={SW.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["미국 시장 : 금리 비중", w(o), w(v)], ["A 종합 점수", `${o.A.score}점`, `${v.A.score}점`], ["B 종합 점수", `${o.B.score}점`, `${v.B.score}점`], ["더 높은 점수", hi(o), hi(v)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">과거 A</span><b>{v.A.score}점</b><span className="small">미국 {v.A.us} + 금리 {v.A.rate}</span></div>
        <div className="lab-big"><span className="small muted">과거 B</span><b>{v.B.score}점</b><span className="small">미국 {v.B.us} + 금리 {v.B.rate}</span></div>
        <div className="lab-big"><span className="small muted">더 높은 점수</span><b>{hi(v)}</b><span className="small">비교 기준이 바뀐 결과</span></div>
      </div>
      <h4>종합 점수와 그룹별 기여(0~100점)</h4>
      <Bars label="종합 점수" max={100} rows={[{ l: "과거 A", v: v.A.score, text: `${v.A.score}점`, hot: v.A.us }, { l: "과거 B", v: v.B.score, text: `${v.B.score}점`, hot: v.B.us }]} />
      <p className="small muted">진한 부분은 미국 시장, 옅은 부분은 금리가 보탠 점수입니다.</p>
      <table className="lab-cmp small"><caption className="sr-only">그룹 점수와 기여</caption>
        <thead><tr><th scope="col">그룹(비중)</th><th scope="col">A 점수 → 기여</th><th scope="col">B 점수 → 기여</th></tr></thead>
        <tbody>{SW.groups.map((g, i) => { const k = i ? "rate" as const : "us" as const; return <tr key={g}><th scope="row">{g}({v[k]}%)</th><td>{SW.A[i]}점 → {v[k] ? `${v.A[k]}점` : "비교에서 제외"}</td><td>{SW.B[i]}점 → {v[k] ? `${v.B[k]}점` : "비교에서 제외"}</td></tr>; })}</tbody></table>
      <p className="small muted">그룹 점수는 그대로이고 비중만 바뀝니다. 두 사례 모두 자료 충족률과 비교 가능 비중을 100%로 둡니다. 중요도는 시장이 움직인 원인의 비율이나 앞으로 오를 확률이 아닙니다.</p>
    </Frame>
  );
}

function SimGapLab({ t }: { t: LabText }) {
  const [n, setN] = useState(SG.start);
  const v = groupDays(n), o = groupDays(SG.start), g = (x: number) => (x ? `${x}거래일` : "묶지 않음"), list = (x: number[]) => x.map(tday).join(", ") || "없음";
  const x = (p: number) => 22 + p * 21.6, y = (s: number) => 130 - (s - 65) * 3.4;
  return (
    <Frame t={t} changed={n !== SG.start} reset={() => setN(SG.start)}
      control={<Slider label={t.input} value={n} text={g(n)} min={SG.min} max={SG.max} step={SG.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["사례 간격", g(o.gap), g(v.gap)], ["묶기 전 적격 비교일", `${o.eligible}일`, `${v.eligible}일`], ["대표 사례", `${o.reps.length}개`, `${v.reps.length}개`], ["대표에서 빠진 날", list(o.skipped), list(v.skipped)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">묶기 전 적격 비교일</span><b>{v.eligible}일</b><span className="small">간격을 바꿔도 그대로</span></div>
        <div className="lab-big"><span className="small muted">대표 사례</span><b>{v.reps.length}개</b><span className="small">점수가 높은 날부터 고름</span></div>
        <div className="lab-big"><span className="small muted">대표에서 빠진 날</span><b>{v.skipped.length}일</b><span className="small">{list(v.skipped)}</span></div>
      </div>
      <h4>가상 거래일과 유사도 점수</h4>
      <svg viewBox="0 0 520 190" className="lab-svg" role="img" aria-label={SG.rows.map(([p, s]) => `${tday(p)} ${s}점 ${v.reps.some((r) => r.pos === p) ? "대표" : "대표 아님"}`).join(", ")}>
        <line x1={x(0)} x2={x(SG.last)} y1={150} y2={150} stroke="#dfe3ea" strokeWidth={2} />
        {Array.from({ length: SG.last + 1 }, (_, p) => <line key={p} x1={x(p)} x2={x(p)} y1={146} y2={154} stroke="#c3c9d3" />)}
        {v.reps.filter((r) => r.days > 1).map((r) => <rect key={r.pos} x={x(r.from) - 8} width={x(r.to) - x(r.from) + 16} y={144} height={12} rx={6} fill="#b9cff0" />)}
        {SG.rows.map(([p, s]) => { const on = v.reps.some((r) => r.pos === p); return <g key={p}><line x1={x(p)} x2={x(p)} y1={y(s)} y2={150} stroke={on ? "#1c64d1" : "#c3c9d3"} strokeWidth={on ? 2 : 1} />
          {on ? <rect x={x(p) - 7} y={y(s) - 7} width={14} height={14} fill="#1c64d1" transform={`rotate(45 ${x(p)} ${y(s)})`} /> : <circle cx={x(p)} cy={y(s)} r={5} fill="#fff" stroke="#8a93a3" strokeWidth={2} />}
          <text x={x(p)} y={y(s) - 13} textAnchor="middle" className={`lab-ax ${on ? "strong" : ""}`}>{s}</text></g>; })}
        {[0, 5, 10, 15, 20].map((p) => <text key={p} x={x(p)} y={180} textAnchor="middle" className="lab-ax">{tday(p)}</text>)}
      </svg>
      <p className="lab-key small" style={{ flexWrap: "wrap" }}><span><i style={{ background: "#1c64d1", transform: "rotate(45deg)" }} />대표</span><span><i style={{ background: "#fff", border: "2px solid #8a93a3", borderRadius: "50%" }} />대표가 아닌 적격 비교일</span><span><i style={{ background: "#b9cff0" }} />비슷한 시기</span></p>
      <table className="lab-cmp small"><caption className="sr-only">대표 사례와 비슷한 시기</caption>
        <thead><tr><th scope="col">대표</th><th scope="col">점수</th><th scope="col">비슷한 시기</th><th scope="col">그중 조건에 맞는 날</th></tr></thead>
        <tbody>{v.reps.map((r, i) => <tr key={r.pos}><th scope="row">{i + 1}. {tday(r.pos)}</th><td>{r.score}점</td><td>{r.days > 1 ? `${tday(r.from)} ~ ${tday(r.to)}` : tday(r.pos)}</td><td>{r.days}일</td></tr>)}</tbody></table>
      <p className="small muted">비슷한 시기에는 대표와 간격 이내이고, 대표보다 {SG.drop}점 넘게 낮지 않으며, 그 대표가 가장 가까운 날만 넣습니다. 묶었다고 같은 사건이라는 뜻은 아닙니다.</p>
    </Frame>
  );
}

function SimMeanLab({ t }: { t: LabText }) {
  const [n, setN] = useState(SA.start);
  const v = meanMedian(n), o = meanMedian(SA.start), p = (x: number, d = 2) => `${x > 0 ? "+" : ""}${x.toFixed(d)}%`, cnt = (x: typeof v) => `${x.up} · ${x.down} · ${x.flat}`;
  const y = (q: number) => 166 - q * 11, x = (i: number) => 92 + i * 50;
  return (
    <Frame t={t} changed={n !== SA.start} reset={() => setN(SA.start)}
      control={<Slider label={t.input} value={n} text={p(n, 0)} min={SA.min} max={SA.max} step={SA.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["평균", p(o.mean), p(v.mean)], ["중앙값", p(o.median), p(v.median)], ["상승 · 하락 · 보합", cnt(o), cnt(v)], ["상승 비율", `${o.ratio.toFixed(2)}%`, `${v.ratio.toFixed(2)}%`], ["최저 ~ 최고", `${p(o.min, 0)} ~ ${p(o.max, 0)}`, `${p(v.min, 0)} ~ ${p(v.max, 0)}`], ["유효 사례", `${o.n}/${o.n}`, `${v.n}/${v.n}`]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">평균</span><b>{p(v.mean)}</b><span className="small">모두 더해 {v.n}으로 나눔</span></div>
        <div className="lab-big"><span className="small muted">중앙값</span><b>{p(v.median)}</b><span className="small">크기순 가운데 값</span></div>
        <div className="lab-big"><span className="small muted">상승 비율</span><b>{v.ratio.toFixed(2)}%</b><span className="small">상승 {v.up}, 하락 {v.down}, 보합 {v.flat}</span></div>
      </div>
      <h4>가상 사례별 결과</h4>
      <svg viewBox="0 0 520 246" className="lab-svg" role="img" aria-label={`${v.xs.map((q, i) => `${"ABCDEFG"[i]} ${p(q, 0)}`).join(", ")}, 평균 ${p(v.mean)}, 중앙값 ${p(v.median)}`}>
        <line x1={64} x2={436} y1={y(0)} y2={y(0)} stroke="#8a93a3" />
        {v.xs.map((q, i) => <g key={i}><rect x={x(i) - 15} width={30} y={Math.min(y(q), y(0))} height={Math.abs(q) * 11} fill={i === 6 ? "#1c64d1" : "#b9cff0"} /><text x={x(i)} y={q > 0 ? y(q) - 6 : y(q) + 17} textAnchor="middle" className="lab-ax">{p(q, 0)}</text><text x={x(i)} y={242} textAnchor="middle" className="lab-ax strong">{"ABCDEFG"[i]}</text></g>)}
        <line x1={64} x2={436} y1={y(v.median)} y2={y(v.median)} stroke="#5b6472" strokeWidth={2} strokeDasharray="3 4" /><text x={60} y={y(v.median) + 5} textAnchor="end" className="lab-ax strong">중앙값</text>
        <line x1={64} x2={436} y1={y(v.mean)} y2={y(v.mean)} stroke="#c2570c" strokeWidth={2} strokeDasharray="8 4" /><text x={441} y={y(v.mean) + 5} className="lab-ax strong">평균</text>
      </svg>
      <p className="small muted">평균이 0%인 것과 보합 사례(±{SA.flat}% 안)는 다릅니다. 유효 사례가 {SA.small}개보다 적어 표본이 작습니다. 지수 변화율의 단순 평균이며 계좌 수익률이나 앞으로 오를 확률이 아닙니다.</p>
    </Frame>
  );
}

const wonText = (v: number) => `${v.toLocaleString("ko-KR")}원`;
const wonDiff = (v: number) => (v === 0 ? "0원" : `${v > 0 ? "+" : ""}${wonText(v)}`);

function FxLab({ t }: { t: LabText }) {
  const [n, setN] = useState(FE.start);
  const v = fxExposure(n), o = fxExposure(FE.start), b = fxExposure(FE.base), r = (x: number) => `${x.toLocaleString("ko-KR")}원/달러`, net = (x: number) => `${x > 0 ? "+" : ""}${x.toLocaleString("ko-KR")}달러`;
  return (
    <Frame t={t} changed={n !== FE.start} reset={() => setN(FE.start)}
      control={<Slider label={t.input} value={n} text={r(n)} min={FE.min} max={FE.max} step={FE.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["환율", r(o.rate), r(v.rate)], ["A 단순 차액", wonText(o.A.gap), wonText(v.A.gap)], ["B 단순 차액", wonText(o.B.gap), wonText(v.B.gap)], [`A 변화(${r(FE.base)} 대비)`, wonDiff(o.A.change), wonDiff(v.A.change)], [`B 변화(${r(FE.base)} 대비)`, wonDiff(o.B.change), wonDiff(v.B.change)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">원/달러 환율</span><b>{r(n)}</b><span className="small">비교 기준 {r(FE.base)}</span></div>
        <div className="lab-big"><span className="small muted">기업 A의 변화</span><b>{wonDiff(v.A.change)}</b><span className="small">순달러 수입 {net(v.A.net)}</span></div>
        <div className="lab-big"><span className="small muted">기업 B의 변화</span><b>{wonDiff(v.B.change)}</b><span className="small">순달러 수입 {net(v.B.net)}</span></div>
      </div>
      <h4>단순 차액(원)</h4>
      <Bars label="단순 차액" max={400_000} rows={[["A", b.A.gap, v.A.gap], ["B", b.B.gap, v.B.gap]].flatMap(([k, x, y]) => [{ l: `${k} · 기준 환율`, v: +x, text: wonText(+x) }, { l: `${k} · 고른 환율`, v: +y, text: wonText(+y), hot: +y }])} />
      <p className="small muted">순달러 수입은 달러 매출에서 달러 비용을 뺀 값입니다. 매출과 비용을 고정한 가상 계산이며 실제 기업의 실적이나 주가를 뜻하지 않습니다.</p>
    </Frame>
  );
}

function PvLab({ t }: { t: LabText }) {
  const [n, setN] = useState(PV.start);
  const v = presentValue(n), o = presentValue(PV.start), w = (x: number) => `${x.toLocaleString("ko-KR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}원`, man = (x: number) => `약 ${(x / 10_000).toFixed(2)}만원`;
  return (
    <Frame t={t} changed={n !== PV.start} reset={() => setN(PV.start)}
      control={<Slider label={t.input} value={n} text={`연 ${n}%`} min={PV.min} max={PV.max} step={PV.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["연간 할인율", `${o.pct}%`, `${v.pct}%`], ["1년 뒤 지급의 현재가치", w(o.pv1), w(v.pv1)], ["5년 뒤 지급의 현재가치", w(o.pv5), w(v.pv5)]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">받기로 한 금액</span><b>100만원</b><span className="small">할인율을 바꿔도 그대로</span></div>
        <div className="lab-big"><span className="small muted">1년 뒤 받을 때</span><b>{man(v.pv1)}</b><span className="small">현재가치</span></div>
        <div className="lab-big"><span className="small muted">5년 뒤 받을 때</span><b>{man(v.pv5)}</b><span className="small">현재가치</span></div>
      </div>
      <h4>지금의 가치로 바꾸면(0~100만원)</h4>
      <Bars label="현재가치" max={PV.cash} rows={[{ l: "지급 예정 금액", v: PV.cash, text: wonText(PV.cash) }, { l: "1년 뒤 지급", v: v.pv1, text: w(v.pv1), hot: v.pv1 }, { l: "5년 뒤 지급", v: v.pv5, text: w(v.pv5), hot: v.pv5 }]} />
      <p className="small muted">할인율은 직접 고른 가상 값이며 시장 금리와 다릅니다. 시장 금리가 3.5%에서 4.0%가 되면 +0.5%p, 곧 +50bp입니다. 주식의 적정 가격이나 채권의 수익률을 계산한 것이 아닙니다.</p>
    </Frame>
  );
}

function CommodLab({ t }: { t: LabText }) {
  const [n, setN] = useState(CO.start);
  const v = commodityIndex(n), o = commodityIndex(CO.start), usd = (x: number) => (x >= 1000 ? x.toLocaleString("en-US") : x < 10 ? x.toFixed(2) : String(x)), q = (x: number | null) => (x === null ? "계산하지 않음" : `${+x.toFixed(2)}`), p = (x: number | null) => (x === null ? "계산하지 않음" : `${x > 0 ? "+" : ""}${x.toFixed(2)}%`);
  const x = (i: number) => 260 + (i - 100) * 14;
  return (
    <Frame t={t} changed={n !== CO.start} reset={() => setN(CO.start)}
      control={<Slider label="구리 종료 가격" value={n} text={`${v.usd.toFixed(2)}달러/파운드`} min={CO.min} max={CO.max} step={CO.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["구리 종료 가격", `${o.usd.toFixed(2)}달러`, `${v.usd.toFixed(2)}달러`], ...v.rows.map((r, i): [string, string, string] => [`${r.name} 변화율`, p(o.rows[i].pct), p(r.pct)])]}>
      <div className="lab-trio">{v.rows.map((r) => <div key={r.name} className="lab-big"><span className="small muted">{r.name}</span><b>{p(r.pct)}</b><span className="small">시작 100 → 종료 {q(r.idx)}</span></div>)}</div>
      <h4>시작 가격을 100으로 맞춘 종료 값</h4>
      <svg viewBox="0 0 520 150" className="lab-svg" role="img" aria-label={v.rows.map((r) => `${r.name} ${q(r.idx)}`).join(", ")}>
        {v.rows.map((r, i) => r.idx !== null && <g key={r.name}><text x={0} y={33 + i * 38} className="lab-ax strong">{r.name}</text><rect x={Math.min(x(r.idx), 260)} width={Math.max(1, Math.abs(x(r.idx) - 260))} y={16 + i * 38} height={24} fill={i === 2 ? "#1c64d1" : "#b9cff0"} />
          <text x={x(r.idx) + (r.idx < 100 ? -6 : 6)} y={33 + i * 38} textAnchor={r.idx < 100 ? "end" : "start"} className="lab-ax strong">{q(r.idx)}</text></g>)}
        <line x1={260} x2={260} y1={8} y2={124} stroke="#5b6472" strokeWidth={2} /><text x={260} y={145} textAnchor="middle" className="lab-ax">시작 100</text>
      </svg>
      <table className="lab-cmp small"><caption className="sr-only">원래 가격과 단위</caption>
        <thead><tr><th scope="col">상품(단위)</th><th scope="col">시작 가격</th><th scope="col">종료 가격</th></tr></thead>
        <tbody>{v.rows.map((r) => <tr key={r.name}><th scope="row">{r.name}({r.unit})</th><td>{usd(r.from)}</td><td>{usd(r.to)}</td></tr>)}</tbody></table>
      <p className="small muted">시작과 끝 가격만 있는 가상 예시라 중간 흐름은 그리지 않습니다. 달러 가격의 변화율이며 원화로 계산한 투자 수익률이 아닙니다.</p>
    </Frame>
  );
}

function UsKrLab({ t }: { t: LabText }) {
  const [n, setN] = useState(UK.start);
  const v = knownBy(n), o = n < UK.start ? null : knownBy(UK.start), p = (x: number | null) => (x === null ? "—" : `${x > 0 ? "+" : ""}${x.toFixed(2)}%`);   // 고른 시각이 처음 값보다 앞이면 처음 값의 결과도 '아직 모르는 자료'라 가린다
  const x = (h: number) => 66 + (h - UK.from) * 6, hid = "고른 시각보다 뒤라 가림", rows = [["미국", v.us, o?.us], ["한국", v.kr, o?.kr]] as const;
  return (
    <Frame t={t} changed={n !== UK.start} reset={() => setN(UK.start)}
      control={<Slider label={t.input} value={n} text={dHour(n)} min={UK.min} max={UK.max} step={UK.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["기준 시각", dHour(UK.start), dHour(n)], ...rows.flatMap(([k, a, b]): [string, string, string][] => [[`${k} 최신 거래일`, b ? b.day ?? "—" : hid, a.day ?? "—"], [`${k} 변화율`, b ? p(b.pct) : hid, p(a.pct)]])]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">가상 기준 시각</span><b>{dHour(n)}</b><span className="small">이때까지 알려진 자료만</span></div>
        {rows.map(([k, a]) => <div key={k} className="lab-big"><span className="small muted">{k} 변화율</span><b>{p(a.pct)}</b><span className="small">{a.pct === null ? "직전 자료가 없어 계산하지 않음" : `${a.day} 거래일, 직전 자료 대비`}</span></div>)}
      </div>
      <h4>기준 시각까지 알려진 자료</h4>
      <svg viewBox="0 0 520 170" className="lab-svg" role="img" aria-label={`기준 시각 ${dHour(n)}. ${rows.map(([k, a]) => `${k} ${a.seen.map((s) => `${s[0]} ${s[2]}`).join(", ")}`).join(". ")}`}>
        <rect x={x(n)} y={12} width={Math.max(0, 510 - x(n))} height={118} fill="#eef1f5" /><line x1={x(n)} x2={x(n)} y1={12} y2={130} stroke="#c2570c" strokeWidth={2} />
        {rows.map(([k, a], i) => <g key={k}><text x={0} y={55 + i * 56} className="lab-ax strong">{k}</text><line x1={x(UK.from)} x2={x(n)} y1={50 + i * 56} y2={50 + i * 56} stroke="#dfe3ea" strokeWidth={3} />
          {a.seen.map((s, j) => { const on = j === a.seen.length - 1; return <g key={s[0]}><circle cx={x(s[1])} cy={50 + i * 56} r={on ? 8 : 5} fill={on ? "#1c64d1" : "#8fb4ea"} /><text x={n - s[1] < 5 ? x(n) - 5 : x(s[1])} y={34 + i * 56} textAnchor={n - s[1] < 5 ? "end" : "middle"} className={`lab-ax ${on ? "strong" : ""}`}>{s[0]} {s[2]}</text></g>; })}</g>)}
        <text x={Math.min(x(n), 470)} y={154} textAnchor="middle" className="lab-ax strong">{dHour(n)}</text>
      </svg>
      <p className="small muted">회색은 아직 알 수 없는 시간이라 값을 보여 주지 않습니다.</p>
      <table className="lab-cmp small"><caption className="sr-only">시장별 최신 자료</caption>
        <thead><tr><th scope="col">시장</th><th scope="col">최신 거래일</th><th scope="col">지수</th><th scope="col">알려진 시각</th></tr></thead>
        <tbody>{rows.map(([k, a]) => <tr key={k}><th scope="row">{k}</th><td>{a.day ?? "—"}</td><td>{a.value ?? "—"}</td><td>{a.at === null ? "—" : dHour(a.at)}</td></tr>)}</tbody></table>
      <p className="small muted">시각은 모두 가상이며 실제 거래소의 개장·마감 시각이 아닙니다. 두 시장의 최신 거래일이 다를 수 있습니다.</p>
    </Frame>
  );
}

function MacroMixLab({ t }: { t: LabText }) {
  const [n, setN] = useState(MX.start);
  const v = macroMix(n), o = macroMix(MX.start), raw = (x: number, u: string) => `${x > 0 ? "+" : ""}${u === "bp" ? x : x.toFixed(2)}${u}`, z = (x: number | null) => (x === null ? "—" : `${x > 0 ? "+" : ""}${x.toFixed(2)}`);
  const x = (q: number) => 300 + q * 66;
  return (
    <Frame t={t} changed={n !== MX.start} reset={() => setN(MX.start)}
      control={<Slider label={t.input} value={n} text={raw(n, "%")} min={MX.min} max={MX.max} step={MX.step} onChange={(q) => setN(q || 0)} />} text={t.states[v.at]}
      compare={v.rows.map((r, i): [string, string, string] => [`${r.name}(변화 · z)`, `${raw(o.rows[i].cur, r.unit)} · ${z(o.rows[i].z)}`, `${raw(r.cur, r.unit)} · ${z(r.z)}`])}>
      <h4>지표마다 단위가 다른 원래 변화</h4>
      <div className="lab-trio">{v.rows.map((r) => <div key={r.name} className="lab-big"><span className="small muted">{r.name}</span><b>{raw(r.cur, r.unit)}</b><span className="small">{r.unit === "bp" ? "금리 수준의 차이" : "가격 변화율"}</span></div>)}</div>
      <h4>각자의 평소와 비교한 크기(z)</h4>
      <svg viewBox="0 0 520 184" className="lab-svg" role="img" aria-label={v.rows.map((r) => `${r.name} z ${z(r.z)}`).join(", ")}>
        {[-2, -1, 1, 2].map((q) => <line key={q} x1={x(q)} x2={x(q)} y1={8} y2={156} stroke="#eef1f5" />)}
        {v.rows.map((r, i) => <g key={r.name}><text x={0} y={33 + i * 37} className="lab-ax strong">{r.name}</text>
          {r.z !== null && <><rect x={Math.min(x(0), x(r.z))} width={Math.max(1, Math.abs(r.z) * 66)} y={16 + i * 37} height={24} fill={i === 3 ? "#1c64d1" : "#b9cff0"} /><text x={x(r.z) + (r.z < 0 ? -6 : 6)} y={33 + i * 37} textAnchor={r.z < 0 ? "end" : "start"} className="lab-ax strong">{z(r.z)}</text></>}</g>)}
        <line x1={x(0)} x2={x(0)} y1={8} y2={156} stroke="#5b6472" strokeWidth={2} />{[-2, 0, 2].map((q) => <text key={q} x={x(q)} y={178} textAnchor="middle" className="lab-ax">{q === 0 ? "평소 평균" : z(q)}</text>)}
      </svg>
      <table className="lab-cmp small"><caption className="sr-only">가상 이전 변화와 평균, 표준편차</caption>
        <thead><tr><th scope="col">지표</th><th scope="col">가상 이전 변화 5개</th><th scope="col">평균</th><th scope="col">표준편차</th></tr></thead>
        <tbody>{v.rows.map((r) => <tr key={r.name}><th scope="row">{r.name}({r.unit})</th><td>{r.hist.join(", ")}</td><td>{r.mean === null ? "—" : +r.mean.toFixed(2)}</td><td>{r.sd === null ? "—" : r.sd.toFixed(2)}</td></tr>)}</tbody></table>
      <p className="small muted">z는 평소 평균에서 표준편차 몇 개만큼 떨어졌는지입니다. 좋고 나쁨이 아니며 지표끼리 더하지 않습니다. 이전 변화 5개는 설명용이라 실제 분석에 필요한 표본 수에는 모자랍니다.</p>
    </Frame>
  );
}

function NewsLab({ t }: { t: LabText }) {
  const [n, setN] = useState(NC.start);
  const v = newsTiming(n), o = newsTiming(NC.start), m = (q: number) => `T${String(q).padStart(2, "0")}`, rel = (q: typeof v) => `${q.rel}${q.edge ? "(경계)" : ""}`;
  const x = (q: number) => 52 + q * 17.6, y = (q: number) => 116 - (q - 100) * 18;
  return (
    <Frame t={t} changed={n !== NC.start} reset={() => setN(NC.start)}
      control={<Slider label={t.input} value={n} text={m(n)} min={NC.min} max={NC.max} step={NC.step} onChange={setN} />} text={t.states[v.at]}
      compare={[["뉴스가 처음 공개된 시각", m(o.t), m(v.t)], ["관측 구간과의 관계", rel(o), rel(v)], ["원인 판단", o.cause, v.cause]]}>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">{m(NC.from)}~{m(NC.to)} 가격 변화</span><b>+{v.pct}%</b><span className="small">{v.a} → {v.b}, 뉴스 시각과 상관없이 그대로</span></div>
        <div className="lab-big"><span className="small muted">뉴스 공개는 구간의</span><b>{v.at === 1 ? (v.edge ? "경계" : "안") : v.rel}</b><span className="small">{v.edge ? "같은 시각 안의 순서는 알 수 없음" : `${m(n)}에 처음 공개`}</span></div>
        <div className="lab-big"><span className="small muted">원인</span><b>{v.cause}</b><span className="small">시각만으로는 알 수 없음</span></div>
      </div>
      <h4>가격 관측점과 사건 시각</h4>
      <svg viewBox="0 0 520 226" className="lab-svg" role="img" aria-label={`가격 ${NC.points.map(([a, b]) => `${m(a)} ${b}`).join(", ")}. 뉴스 공개 ${m(n)}, 다른 사건 ${m(NC.other)}`}>
        <rect x={x(NC.from)} width={x(NC.to) - x(NC.from)} y={16} height={180} fill="#eef1f5" />
        <polyline points={NC.points.map(([a, b]) => `${x(a)},${y(b)}`).join(" ")} fill="none" stroke="#c3c9d3" strokeWidth={2} strokeDasharray="4 4" />
        {NC.points.map(([a, b]) => <g key={a}><circle cx={x(a)} cy={y(b)} r={6} fill="#1c64d1" /><text x={x(a)} y={y(b) - 12} textAnchor="middle" className="lab-ax strong">{b}</text></g>)}
        <text x={0} y={155} className="lab-ax strong">뉴스</text><line x1={x(0)} x2={x(25)} y1={150} y2={150} stroke="#dfe3ea" strokeWidth={2} /><rect x={x(n) - 7} y={143} width={14} height={14} fill="#c2570c" />
        <text x={0} y={187} className="lab-ax strong">공시</text><line x1={x(0)} x2={x(25)} y1={182} y2={182} stroke="#dfe3ea" strokeWidth={2} /><circle cx={x(NC.other)} cy={182} r={6} fill="#fff" stroke="#5b6472" strokeWidth={2} />
        {NC.points.map(([a]) => <text key={a} x={x(a)} y={216} textAnchor="middle" className="lab-ax">{m(a)}</text>)}
      </svg>
      <p className="small muted">회색 구간이 +3%가 관측된 {m(NC.from)}~{m(NC.to)}입니다. 점선은 관측점을 이은 선일 뿐 그 사이의 실제 움직임이 아닙니다. {m(NC.other)}에는 다른 가상 기업 공시도 있었습니다.</p>
    </Frame>
  );
}

const PAIR: CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))", gap: 12, marginBottom: 12 };
const BOX: CSSProperties = { border: "1px solid var(--line)", borderRadius: 10, padding: "10px 14px" };

function Pick({ label, names, on, pick }: { label: string; names: string[]; on: number; pick: (i: number) => void }) {
  return (
    <div className="lab-s"><p style={{ margin: "0 0 6px" }}>{label} <b>{names[on]}</b></p>
      <div className="seg-r" role="radiogroup" aria-label={label} style={{ flexWrap: "wrap", borderRadius: 16 }}>{names.map((l, i) => <button key={l} type="button" role="radio" aria-checked={on === i} className={on === i ? "on" : ""} onClick={() => pick(i)}>{l}</button>)}</div></div>
  );
}

function AiCheckLab({ t }: { t: LabText }) {
  const [n, setN] = useState(AV.start);
  const v = AV.cases[n], o = AV.cases[AV.start];
  return (
    <Frame t={t} changed={n !== AV.start} reset={() => setN(AV.start)} control={<Pick label={t.input} names={AV.cases.map((c) => c.label)} on={n} pick={setN} />} text={t.states[n]}
      compare={[["가상 사례", o.label, v.label], ["근거 자료", o.source, v.source], ["사실 확인", o.fact, v.fact], ["해석", o.reading, v.reading]]}>
      <div style={PAIR}>
        <div style={BOX}><p className="small muted">가상 AI 해설(실제 해설 아님)</p><p><b>“{v.ai}”</b></p></div>
        <div style={BOX}><p className="small muted">{AV.cutoff}까지 확인할 수 있던 근거</p><p><b>{v.source}</b></p>{v.record && <ul className="plain small">{v.record.split("; ").map((x) => <li key={x}>{x}</li>)}</ul>}</div>
      </div>
      <div className="lab-trio">
        <div className="lab-big"><span className="small muted">사실 확인</span><b>{v.fact}</b><span className="small">근거 수치 {v.value === null ? "—" : `+${v.value}%`}</span></div>
        <div className="lab-big"><span className="small muted">해석</span><b>{v.reading}</b><span className="small">사실과 따로 봅니다</span></div>
      </div>
      <p className="small muted">미리 써 둔 다섯 가지 예시입니다. AI를 부르지 않으며, 사례의 순서는 신뢰도 순위가 아닙니다.</p>
    </Frame>
  );
}

function WorkflowLab({ t }: { t: LabText }) {
  const [n, setN] = useState(WF.start);
  const v = workflowStage(n), o = workflowStage(WF.start), p = (x: number) => `${x > 0 ? "+" : ""}${x}%`;
  return (
    <Frame t={t} changed={n !== WF.start} reset={() => setN(WF.start)} control={<Pick label={t.input} names={WF.stages.map((s) => s.title)} on={n - 1} pick={(i) => setN(i + 1)} />} text={t.states[n - 1]}
      compare={[["기능", o.title, v.title], ["가상 시각", o.time, v.time], ["이 기능이 답하는 질문", o.question, v.question]]}>
      <div style={PAIR}>
        <div style={BOX}><p className="small muted">가상 사례 · {v.time}</p><ul className="plain">{v.facts.map((x) => <li key={x}>{x}</li>)}</ul></div>
        <div style={BOX}><p className="small muted">이 기능이 답하는 질문</p><p><b>{v.question}</b></p>{(v.candidate || v.watch) && <p className="small">가상 상태: <b>{v.candidate || v.watch}</b></p>}</div>
      </div>
      {v.trades && <table className="lab-cmp small"><caption className="sr-only">별도 가상 거래 4건의 비용 전후</caption>
        <thead><tr><th scope="col">가상 거래</th><th scope="col">비용 전</th><th scope="col">비용 후</th></tr></thead>
        <tbody>{v.trades.gross.map((g, i) => <tr key={i}><th scope="row">{i + 1}</th><td>{p(g)}</td><td>{p(v.trades!.net[i])}</td></tr>)}<tr><th scope="row">평균</th><td><b>{p(v.trades.grossMean)}</b></td><td><b>{p(v.trades.netMean)}</b></td></tr></tbody></table>}
      <p className="small muted">실제 화면은 아래 '실제 화면에서 확인하기'의 '{v.screen}'에서 엽니다. 순서 없이 필요한 것만 봐도 됩니다. 여기서 고른 것은 저장되지 않습니다.{n === 5 && " 이 가상 거래는 앞의 가상 종목 A와 관계없는 별도 사례입니다."}</p>
    </Frame>
  );
}

function ExpiryDayLab({ t }: { t: LabText }) {
  const [n, setN] = useState(XD.start);
  const [a, setA] = useState<number | null>(null);
  const v = XD.cases[n], o = XD.cases[XD.start], pct = (c: typeof v) => `${last30(c.p) > 0 ? "+" : ""}${last30(c.p)}%`;
  const at = [0, 5, 10, 15, 20, 30], x = (m: number) => 50 + m * 14.6, y = (q: number) => 100 - (q - 1000) * 4.6;
  return (
    <Frame t={t} changed={n !== XD.start || a !== null} reset={() => { setN(XD.start); setA(null); }} control={<Pick label={t.input} names={XD.cases.map((c) => c.label)} on={n} pick={setN} />} text={t.states[n]}
      compare={[["가상의 날", o.label, v.label], ["만기", o.expiry ? "있음" : "없음", v.expiry ? "있음" : "없음"], ["마지막 30분", pct(o), pct(v)]]}>
      <svg viewBox="0 0 520 206" className="lab-svg" role="img" aria-label={`${v.label}: ${XD.times.map((h, i) => `${h} ${v.p[i]}`).join(", ")}`}>
        <rect x={x(20)} width={x(30) - x(20)} y={16} height={160} fill="#eef1f5" /><text x={(x(20) + x(30)) / 2} y={30} textAnchor="middle" className="lab-ax">주문을 모으는 시간</text>
        <polyline points={v.p.slice(0, 5).map((q, i) => `${x(at[i])},${y(q)}`).join(" ")} fill="none" stroke="#1c64d1" strokeWidth={2.5} />
        <line x1={x(20)} y1={y(v.p[4])} x2={x(30)} y2={y(v.p[5])} stroke="#1c64d1" strokeWidth={2} strokeDasharray="4 4" />
        {v.p.map((q, i) => <g key={i}><circle cx={x(at[i])} cy={y(q)} r={5} fill={i === 5 ? "#c2570c" : "#1c64d1"} />{(i === 0 || i > 3) && <text x={x(at[i])} y={y(q) - 11} textAnchor="middle" className="lab-ax strong">{q}</text>}<text x={x(at[i])} y={196} textAnchor="middle" className="lab-ax">{XD.times[i]}</text></g>)}
      </svg>
      <div className="lab-s"><p style={{ margin: "8px 0 6px" }}><b>세 날을 보고 말할 수 있는 것은 무엇일까요?</b></p>
        <div className="chips" role="group" aria-label="답 고르기">{XD.quiz.map((q, i) => <button key={q} type="button" className={`chip ${a === i ? "on" : ""}`} aria-pressed={a === i} onClick={() => setA(i)}>{q}</button>)}</div>
        {a !== null && <p role="status">{a === XD.answer ? "맞습니다. " : "다른 날도 눌러 보세요. "}만기일 두 번의 결과가 서로 달랐고, 만기가 없던 날에도 크게 움직였습니다. 그래서 만기일만으로 방향을 판단할 수 없습니다.</p>}</div>
    </Frame>
  );
}
