// 스마트폰: 종목 장면 차트(/m/chart). 판단·장면·초안은 PC 화면과 같은 훅(useStoryChart)이다. 실시간일 때는 현재가를 차트 위에 따로 보여 주고, 판단은 완성된 분봉으로만 한다.
import { useState } from "react";
import { fmt, type Json } from "../api";
import { StoryChart } from "../Chart";
import { ConceptButton } from "../learn/Concept";
import { PriceLine, useQuotes, useViewing } from "../live";
import { useApi } from "../hooks";
import { LAYER_KO, StoryKnobs, StoryNotices, useStoryChart } from "../pages/Story";
import { stepT } from "../TopBar";
import { Empty, ErrorBox, Loading, Pill, StaleBar } from "../ui";
import { Chips, Conds, MCard, Row } from "./parts";

type Span = "all" | "60" | "30";
const SPANS: [Span, string][] = [["all", "하루 전체"], ["60", "최근 1시간"], ["30", "최근 30분"]];

export function MChart() {
  const x = useStoryChart();
  const { set, go, g, d, err, sel, symbol, sid, useDraft, scene, goScene, scenes, sc, layers, manual, setManual, auto, setAuto, stratName } = x;
  const list = useApi<Json[]>("/api/strategies");
  const quote = useQuotes([symbol])[symbol];
  useViewing(symbol);
  const [span, setSpan] = useState<Span>("all");
  if (!symbol) return <Empty action={<button type="button" onClick={() => go("/symbol", { symbol: undefined })}>종목 고르기</button>}>차트로 볼 종목을 골라 주세요.</Empty>;
  if (err && !d) return <ErrorBox error={err} what="종목 장면 차트" onRetry={useDraft ? undefined : g.reload} />;
  if (!d) return <Loading />;
  const raw = d.cursor_kst.slice(11, 16), cursor = d.cursor_kst.slice(0, 10) === d.date && raw <= "15:30" ? raw : "15:30", last = d.bars.at(-1), FROM = { from: "종목 장면 차트" };
  // 장면이 가리키는 구간이 잘리면 하루 전체로 그린다
  const start = last && span !== "all" ? Math.max(0, last.i - Number(span) + 1) : 0;
  const from = sc?.focus && sc.focus[0] < start ? 0 : start;
  const clock = (n: number) => set({ mode: "fixed", date: d.date, t: stepT(cursor, n) }, { replace: true });
  return (
    <div className="m-col m-stack">
      <StaleBar on={!!g.stale && !useDraft} />
      <StoryNotices x={x} />
      <section className="m-card m-sym">
        <div className="m-sym-h"><h1>{d.name}</h1>{d.supported ? <Pill s={d.state_now} /> : <Pill s="실행 차단" />}</div>
        <div className="small muted">{d.symbol} · {d.date.slice(5)} {cursor} 분봉까지{useDraft && " · 고친 조건으로 보는 중"}</div>
        {quote ? <PriceLine q={quote} /> : last && <div className="m-price"><b>{fmt.won(last.c)}</b><span className="small muted">{last.t} 분봉</span></div>}
        <select className="m-pick" aria-label="기법 고르기" value={sid} onChange={(e) => set({ sid: e.target.value, v: undefined }, { replace: true })}>{!(list.data || []).some((s) => s.strategy_id === sid) && <option value={sid}>{stratName}</option>}{(list.data || []).map((s) => <option key={s.strategy_id} value={s.strategy_id}>{s.name}</option>)}</select>
        {d.state_why && <p className="small">{d.state_now}: {d.state_why}</p>}
        {!d.supported && <div className="notice notice-bad" role="alert">이 기법은 종목 장면 차트로 설명할 수 없습니다: {d.unsupported_reason}</div>}
      </section>

      <section className="m-card">
        <div className="m-tele">
          <Chips label="장면" value={String(scene)} onChange={(k) => { setAuto(false); goScene(Number(k)); }} options={[["0", "전체"], ...scenes.map((s): [string, string] => [String(s.n), `${s.n}. ${s.title}`])]} />
          {sc ? <div className="scene" aria-live="polite">{sc.t && <span className="small muted num">{sc.t}{sc.t_end && sc.t_end !== sc.t ? `~${sc.t_end}` : ""}</span>}
            <p className={sc.ready ? "story-text" : "story-text muted"}>{sc.ready ? sc.text : `아직 설명할 수 없습니다: ${sc.reason}`}</p></div>
            : scenes.length > 0 && <p className="small muted">장면을 차례로 넘기면 신호가 생기는 과정을 차트 위에서 짚어 드립니다.</p>}
        </div>
        {d.bars.length === 0 ? <Empty>기준 시각까지 완성된 분봉이 없습니다(장 시작 전이거나 자료가 없음).</Empty>
          : <StoryChart compact from={from} bars={d.bars} total={from ? last.i + 4 : Math.max(60, d.bars.length + 10)} layers={layers} vwap={d.series.vwap} relvol={d.series.rel_volume_1m} ind={d.indicator} theme={d.series.theme_breadth} range={d.range} baseline={d.baseline} events={d.events} risk={d.risk} focus={sc?.focus || null} />}
        <Chips label="차트 구간" value={from ? span : "all"} onChange={setSpan} options={SPANS} />
        {scenes.length > 0 && <div className="m-next">
          <button type="button" className="ghost" onClick={() => { if (!auto && scene >= scenes.length) goScene(0); setAuto(!auto); }}>{auto ? "멈춤" : "자동 설명"}</button>
          {scene < scenes.length ? <button type="button" onClick={() => { setAuto(false); goScene(scene + 1); }}>다음: {scenes[scene].title} ›</button> : <button type="button" onClick={() => goScene(0)}>전체 보기</button>}</div>}
        <details className="more"><summary>차트에 보일 것</summary>
          <div className="layers" role="group" aria-label="차트에 보일 것">{Object.keys(LAYER_KO).filter((k) => k !== "explanation").map((k) => <label key={k} className={layers[k] ? "on" : ""}><input type="checkbox" checked={!!layers[k]} disabled={!!sc} onChange={(e) => setManual({ ...manual, [k]: e.target.checked })} /> {LAYER_KO[k]}</label>)}</div>
          <p className="small muted">{sc ? "장면을 보는 동안에는 장면에 맞춰 고정됩니다." : <>VWAP <ConceptButton k="vwap" /> 첫 범위 <ConceptButton k="orb" /></>}</p></details>
        <details className="more"><summary>1분씩 옮겨 보기</summary><div className="m-acts"><button type="button" className="ghost" onClick={() => clock(-1)}>−1분</button><button type="button" className="ghost" onClick={() => clock(1)}>+1분</button></div>
          <p className="small muted">시각을 옮기면 실시간 갱신을 멈추고 그 시각까지의 자료로 봅니다.{sel.mode !== "live" && " 위의 '지금으로'를 누르면 돌아옵니다."}</p></details>
      </section>

      {d.judgement && <MCard title={`${cursor}의 판단`} sub="완성된 분봉으로만 판단합니다. 진행 정도는 수익 확률이 아닙니다"><Conds ev={d.judgement} name={stratName} /></MCard>}
      <MCard title="사건">{d.events.length ? <ol className="m-tl">{d.events.map((e: Json, i: number) => <li key={i}><time>{e.t}</time><div><b>{e.label}</b></div></li>)}</ol> : <Empty>기준 시각까지 사건이 없습니다.</Empty>}</MCard>
      <StoryKnobs x={x} />
      <MCard title="이어서 보기"><ul className="m-list">
        <Row name="종목 화면" sub="시세와 관찰 등록" onClick={() => go("/symbol", { symbol }, FROM)} />
        <Row name="종목 실험" sub="이 기법을 지난 날에 가상으로 실험하기" onClick={() => go("/experiment", { symbol, sid }, FROM)} />
      </ul></MCard>
    </div>
  );
}
