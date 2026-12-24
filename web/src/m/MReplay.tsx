// 스마트폰: 시장 다시보기(/m/replay). 재생 상태·이동·기록 대조는 PC 화면과 같은 훅(useReplay)이다. 재생 단추는 엄지가 닿는 화면 아래에 두고, 고른 종목의 그 시각까지 그래프를 함께 보여 준다.
import { useState } from "react";
import { fmt, type Json } from "../api";
import { DayOptions } from "../DayOptions";
import { useMeta, useTimed } from "../hooks";
import { useSel } from "../ctx";
import { noteWhy } from "../why";
import { ConceptButton } from "../learn/Concept";
import { breadthScope, GAPK, ReplayRecord, useReplay } from "../pages/Replay";
import { Empty, ErrorBox, Loading, Pill } from "../ui";
import { MCard, Pct, PriceChart, Row } from "./parts";

const hm = (m: number) => `${String(9 + Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;

export function MReplay() {
  const x = useReplay();
  const { go } = useSel();
  const { sel, set, days, ctx, date, t, sid, fq, reveal, setRv, exposed, evq, playing, setPlaying, events, stepMsg, step, F, minutes } = x;
  const [drag, setDrag] = useState<number | null>(null);
  const [all, setAll] = useState(false);
  // 시각을 옮길 때마다 방문 기록을 쌓지 않는다: 뒤로 가기 한 번이면 직전 화면
  const at = (patch: Json) => { setPlaying(false); set({ mode: "replay", date, ...patch }, { replace: true }); };
  const drop = () => { if (drag !== null) { if (drag !== minutes) at({ t: hm(drag) }); setDrag(null); } };
  const move = (dir: "next" | "prev", unit: "bar" | "event") => { setPlaying(false); void step(dir, unit, true); };
  const list = reveal === "review" ? events : [...events].reverse();
  const FROM = { from: "시장 다시보기" };
  return (
    <div className="m-col m-stack m-rp">
      <div className="m-rp-top">
        <select className="m-pick" aria-label="재생 날짜" value={date} onChange={(e) => at({ date: e.target.value, t })}><DayOptions days={days} past={ctx.data?.past_days} /></select>
        <span className="seg" role="radiogroup" aria-label="재생 방식">{([["training", "모의훈련"], ["review", "전체 복기"]] as const).map(([k, l]) => <button key={k} type="button" role="radio" aria-checked={reveal === k} className={reveal === k ? "on" : ""} onClick={() => setRv({ reveal: k })}>{l}</button>)}</span>
      </div>
      <p className="small muted">{t.slice(0, 5)}까지 알 수 있었던 자료만 보여 드립니다. <ConceptButton k="lookahead" /></p>
      {reveal === "review" ? <div className="notice notice-warn" role="status">전체 복기에서는 이 시각 뒤의 사건도 '이후'로 표시해 보여 드립니다.</div>
        : exposed && <div className="notice notice-muted" role="status">이 날짜의 전체 복기를 {exposed}에 봤습니다. 지금 판단은 이후를 알고 한 것일 수 있습니다.</div>}
      {fq.error && <ErrorBox error={fq.error} what="재생 화면" onRetry={fq.reload} />}
      {!F && !fq.error && <Loading />}
      {F && <>
        <MCard title={`${F.as_of_kst.slice(11, 16)}의 시장`}>
          {F.market.status === "ok" ? <>
            <div className="m-facts"><span>코스피 <b><Pct v={F.market.index.change_pct} /></b></span><span>오른 종목 <b>{F.market.breadth.up}</b></span><span>내린 종목 <b>{F.market.breadth.down}</b></span></div>
            <p className="small muted">오른·내린 종목은 {breadthScope(F)}</p>
            {F.market.themes.length > 0 && <p className="small">앞선 테마: {F.market.themes.slice(0, 3).map((h: Json) => `${h.name}(${h.state})`).join(" · ")}</p>}</> : <Empty>{F.market.status}</Empty>}
          {F.feed.state !== "정상" && <p className="small">자료 상태 <Pill s={F.feed.state} /></p>}
          {F.gaps.length > 0 && <p className="small warn-text">수신 공백: {F.gaps.map((g: Json) => `${g.symbol || "전체"} ${g.from}~${g.to} ${GAPK[g.kind] || g.kind}`).join(", ")}. 비어 있는 그대로 둡니다.</p>}
        </MCard>
        {sel.symbol && sel.mode === "replay" && <Picked symbol={sel.symbol} go={(p) => go(p, {}, FROM)} close={() => set({ symbol: undefined }, { replace: true })} />}
        <MCard title={<>그 시점의 후보 <ConceptButton k="candidate" /></>} sub="누르면 그 시각까지의 가격 흐름을 보여 드립니다">
          {F.candidates.length ? <ul className="m-list">{F.candidates.map((c: Json) => <Row key={c.symbol} name={c.name} tag={c.symbol === sel.symbol ? <Pill s="보는 중" /> : undefined} value={<Pct v={c.inputs.change_pct} />} sub={c.reasons.join(" · ")} onClick={() => { noteWhy(c.symbol, "시장 다시보기", (c.reasons || []).slice(0, 3).join(" · "), t.slice(0, 5)); set({ symbol: c.symbol }, { replace: true }); document.getElementById("rp-pick")?.scrollIntoView({ block: "center" }); }} />)}</ul> : <Empty>이 시각에는 후보가 없습니다.</Empty>}
        </MCard>
        {sid && <MCard title={<>기법 신호 <ConceptButton k="fill" /></>}>{F.signals.length ? <ul className="m-checks">{F.signals.map((s: Json, i: number) => <li key={i}><span>{s.name}<small>{s.progress || s.reason}</small></span><Pill s={s.status} /></li>)}</ul> : <Empty>후보 종목에 나온 신호가 없습니다.</Empty>}</MCard>}
        <MCard title="사건" sub={reveal === "training" ? "이후 사건은 미리 보여 드리지 않습니다" : "누르면 그 시각으로 옮깁니다"}>
          {evq.error ? <ErrorBox error={evq.error} what="사건" onRetry={evq.reload} /> : list.length ? <><ul className="m-list">{list.slice(0, all ? undefined : 8).map((e: Json, i: number) => <Row key={i} name={<><span className="num">{e.avail_kst.slice(11, 16)}</span> {e.label}</>} tag={e.future ? <Pill s="이후" /> : undefined} onClick={() => at({ t: e.avail_kst.slice(11) })} />)}</ul>
            {list.length > 8 && <button type="button" className="ghost m-wide" onClick={() => setAll(!all)}>{all ? "접기" : `전체 ${list.length}개 보기`}</button>}</> : <Empty>이 시각까지 사건이 없습니다.</Empty>}
        </MCard>
        {F.history?.length > 0 && <details className="m-card more"><summary>후보 편입·탈락 이력 {F.history.length}건</summary><p className="small muted">판정한 분봉의 시각입니다. 사건 목록은 그 자료를 쓸 수 있게 된 시각이라 1~2분 늦을 수 있습니다.</p><ul className="m-checks">{F.history.map((h: Json, i: number) => <li key={i}><span>{h.t} {h.name}</span><Pill s={h.action} /></li>)}</ul></details>}
      </>}
      <ReplayRecord x={x} />
      <div className="m-play" role="group" aria-label="재생 조작">
        <div className="m-play-t"><b>{drag === null ? t.slice(0, 5) : hm(drag)}</b><input aria-label="재생 시각" aria-valuetext={drag === null ? t : hm(drag)} type="range" min={0} max={390} value={drag ?? minutes} onChange={(e) => setDrag(Number(e.target.value))} onPointerUp={drop} onPointerCancel={drop} onKeyUp={drop} onBlur={drop} /></div>
        <div className="m-play-b">
          <button type="button" className="ghost" onClick={() => move("prev", "event")}>이전 사건</button>
          <button type="button" className="ghost" aria-label="이전 봉" onClick={() => move("prev", "bar")}>−1분</button>
          <button type="button" className="primary" onClick={() => setPlaying(!playing)}>{playing ? "멈춤" : "재생"}</button>
          <button type="button" className="ghost" aria-label="다음 봉" onClick={() => move("next", "bar")}>+1분</button>
          {reveal === "review" && <button type="button" className="ghost" onClick={() => move("next", "event")}>다음 사건</button>}
        </div>
        <span className="sr-only" role="status">{playing ? "" : stepMsg}</span>
      </div>
    </div>
  );
}

function Picked({ symbol, go, close }: { symbol: string; go: (p: string) => void; close: () => void }) {
  const b = useTimed<Json>(`/api/bars/${symbol}`);
  const meta = useMeta();
  const bars: Json[] = b.data?.bars || [];
  return (
    <section id="rp-pick" className="m-card">
      <div className="m-card-h"><h2>{meta.data?.symbols?.[symbol]?.name || symbol}</h2><button type="button" className="link" onClick={close}>닫기</button></div>
      {b.error ? <ErrorBox error={b.error} what="분봉" onRetry={b.reload} /> : bars.length > 1 ? <PriceChart bars={bars} /> : b.data ? <Empty>이 시각까지 이용할 수 있는 분봉이 없습니다.</Empty> : <Loading />}
      {bars.length > 0 && <p className="small muted">마지막 분봉 {bars[bars.length - 1].t} · 거래량 {fmt.num(bars[bars.length - 1].v)}주</p>}
      <div className="m-acts"><button type="button" className="ghost" onClick={() => go("/symbol")}>종목 보기</button><button type="button" className="ghost" onClick={() => go("/story")}>종목 장면 차트</button></div>
    </section>
  );
}
