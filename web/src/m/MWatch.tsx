// 스마트폰: 관찰 목록(/m/watch)과 관찰 상세(/m/watch/:id). PC 실시간 관찰과 같은 /api/monitor 응답을 쓴다.
// 상세를 따로 주소로 두어 휴대폰의 뒤로 가기로 목록에 돌아온다.
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, type Json } from "../api";
import { useSel } from "../ctx";
import { BarSource, barOf, PriceCell, PriceLine, SymbolExtra, useQuotes } from "../live";
import { useGuest, useScrollMemory, useTimed, useViewState } from "../hooks";
import { ConceptButton } from "../learn/Concept";
import { remainText } from "../pages/Watch";
import { Empty, ErrorBox, Loading, Pill, StaleBar } from "../ui";
import { Chips, Conds, MCard, PriceChart, Row } from "./parts";

const BUCKETS = ["전체", "충족", "근접", "무효", "지연", "관찰 중"] as const;
type Bucket = (typeof BUCKETS)[number];
interface Undo { id: number; name: string }
const UNDO = "stockapp.m.undo";
const readUndo = (): Undo | null => { try { return JSON.parse(sessionStorage.getItem(UNDO) || "null"); } catch { return null; } };

export function MWatch() {
  const { go } = useSel();
  const q = useTimed<Json>("/api/monitor");
  const [v, setV] = useViewState<{ b: Bucket }>("m.watch", { b: "전체" });
  const [undo, setUndo] = useState<Undo | null>(readUndo);
  const [msg, setMsg] = useState("");
  const d = q.data;
  const quotes = useQuotes((d?.items || []).map((w: Json) => w.symbol));
  useScrollMemory("m.watch", !!d);
  useEffect(() => { sessionStorage.removeItem(UNDO); }, []);
  if (!d) return q.error ? <ErrorBox error={q.error} what="관찰 목록" onRetry={q.reload} /> : <Loading />;
  const items: Json[] = d.items || [], shown = v.b === "전체" ? items : items.filter((w) => w.bucket === v.b);
  const restore = async () => {
    if (!undo) return;
    try {
      const r = (await api<Json>(`/api/watch/${undo.id}/restore`, { method: "POST" })).data;
      setMsg(r.restored ? `${undo.name} 관찰을 되살렸습니다.` : `되살리지 않았습니다: ${r.reason ?? "이미 관찰 중"}`);
      setUndo(null); q.reload();
    } catch (e) { setMsg(`되살리지 못했습니다: ${(e as Error).message}`); }
  };
  return (
    <div className="m-col">
      <StaleBar on={q.stale} />
      {q.error && <ErrorBox error={q.error} what="관찰 목록 갱신" onRetry={q.reload} />}
      {undo && <div className="notice notice-muted m-undo" role="status"><span>{undo.name} 관찰을 해제했습니다.</span><button type="button" className="ghost small-btn" onClick={restore}>되돌리기</button></div>}
      {msg && <div className="notice notice-muted" role="status">{msg}</div>}
      <Chips label="관찰 상태" value={v.b} onChange={(b) => setV({ b })} options={BUCKETS.map((b) => [b, <>{b} <b>{d.summary?.[b] ?? 0}</b></>])} />
      {items.length === 0 ? <section className="m-card"><Empty action={<button type="button" onClick={() => go("/symbol")}>종목 찾기로 가기</button>}>관찰 중인 종목이 없습니다. 종목 화면에서 '이 기법으로 관찰하기'를 누르면 여기에 모입니다.</Empty></section>
        : shown.length === 0 ? <section className="m-card"><Empty>'{v.b}' 상태인 관찰이 없습니다.</Empty></section>
        : <ul className="m-cards" aria-label="관찰 목록">{shown.map((w) => (
          <li key={w.watch_id}><button type="button" className="m-wcard" onClick={() => go(`/watch?watch_id=${w.watch_id}`)}>
            <span className="m-w1"><b>{w.name}</b><Pill s={w.state} /></span><PriceCell q={quotes[w.symbol]} price={w.last_price} pct={w.change_pct} /><span className="small muted">{w.strategy_name} v{w.version}{w.bucket !== w.state && ` · ${w.bucket}`}</span>
            <span className="m-w2">{w.hold_reason ? `보류: ${w.hold_reason}` : `남은 조건: ${remainText(w)}`}</span>
            <span className="small muted">{(w.last_change_kst ?? w.updated_kst)?.slice(11, 16)}에 바뀜</span></button></li>))}</ul>}
      <MCard title={<>알림 이력 <ConceptButton k="alertlog" /></>} sub="서비스 안에만 남는 기록입니다. 밖으로 보내지 않습니다">
        {d.alerts?.length ? <ul className="m-list">{[...d.alerts].reverse().slice(0, 30).map((a: Json) => <Row key={a.alert_key} name={`${a.date.slice(5)} ${a.kst.slice(11, 16)}`} value={<Pill s={a.state} />} sub={`${a.message}${a.suppressed_repeats ? ` (반복 ${a.suppressed_repeats}회 억제)` : ""}`} onClick={() => go(`/watch?watch_id=${a.watch_id}`)} />)}</ul> : <Empty>이 시각까지 알림이 없습니다.</Empty>}
      </MCard>
      <details className="m-card more"><summary>집계 기준</summary><p className="small">{d.bucket_rule}</p><p className="small">{d.near_rule}</p><p className="small">{d.alert_policy?.rule} · 같은 알림은 {d.alert_policy?.cooldown_min}분 동안 다시 기록하지 않습니다</p></details>
    </div>
  );
}

export function MWatchOne() {
  const { id } = useParams();
  const { go, link, set } = useSel();
  const nav = useNavigate();
  const guest = useGuest();
  const q = useTimed<Json>("/api/monitor");
  const w: Json | undefined = (q.data?.items || []).find((x: Json) => String(x.watch_id) === id);
  const b = useTimed<Json>(w ? `/api/bars/${w.symbol}` : null);
  const quote = useQuotes([w?.symbol])[w?.symbol];
  const [ask, setAsk] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  if (!q.data) return q.error ? <ErrorBox error={q.error} what="관찰" onRetry={q.reload} /> : <Loading />;
  if (!w) return <Empty action={<button type="button" onClick={() => go("/watch")}>관찰 목록으로</button>}>이 날짜의 목록에 없는 관찰입니다. 해제했거나 다른 날짜의 관찰일 수 있습니다.</Empty>;
  const bars: Json[] = b.data?.bars || [];
  const alerts: Json[] = (q.data.alerts || []).filter((a: Json) => a.watch_id === w.watch_id);
  const remove = async () => {
    try {
      await api(`/api/watch/${w.watch_id}`, { method: "DELETE" });
      try { sessionStorage.setItem(UNDO, JSON.stringify({ id: w.watch_id, name: w.name })); } catch { /* 되돌리기 없이 진행 */ }
      nav(link("/watch"), { replace: true });
    } catch (e) { setErr(e as Error); setAsk(false); }
  };
  const FROM = { from: "관찰 상세" };
  return (
    <div className="m-col">
      <StaleBar on={q.stale} />
      <ErrorBox error={err || q.error} what="관찰" />
      <section className="m-card m-sym">
        <div className="m-sym-h"><h1>{w.name}</h1><Pill s={w.state} /></div>
        <div className="small muted">{w.symbol} · {w.strategy_name} v{w.version}{w.registered_date !== w.date && ` · ${w.registered_date.slice(5)} 등록`} · 자료 {w.data_state.state}</div>
        <PriceLine q={quote} bar={barOf(b.data, { price: w.last_price, pct: w.change_pct, t: w.last_price_t })} />
        {(w.hold_reason || w.data_state.state !== "정상") && <p className="notice notice-warn small">{w.hold_reason ? `판단 보류: ${w.hold_reason}` : `자료 ${w.data_state.state}${w.data_state.reason ? ` — ${w.data_state.reason}` : ""}`}. 가격과 조건은 마지막 분봉 기준입니다. <ConceptButton k="quotelag" /></p>}
        {b.error ? <ErrorBox error={b.error} what="분봉" onRetry={b.reload} /> : bars.length > 1 ? <PriceChart bars={bars} /> : b.data ? <Empty>기준 시각까지 이용할 수 있는 분봉이 없습니다.</Empty> : <Loading />}
        <BarSource d={b.data} />
        <SymbolExtra symbol={w.symbol} />
      </section>
      <MCard title="조건 상태"><Conds ev={w.evaluation} name={w.strategy_name} />
        {!["충족", "무효"].includes(w.bucket) && <p className="small muted">{w.near?.applicable ? (w.near.near ? "근접: 남은 조건이 하나입니다." : `남은 조건 ${w.near.left ?? "-"}개`) : "이 기법은 근접 판단을 하지 않습니다."} <ConceptButton k="near" /></p>}</MCard>
      <MCard title="상태 이력">{w.transitions.length ? <ol className="m-tl">{w.transitions.map((t: Json, i: number) => <li key={i}><time>{t.t}</time><div><b>{t.from && `${t.from} → `}{t.state}</b><span>{t.reason}{t.after_signal_pct != null && ` · 신호 후 ${t.after_signal_pct}%`}</span></div></li>)}</ol> : <Empty>아직 상태 변화가 없습니다.</Empty>}</MCard>
      {alerts.length > 0 && <MCard title="이 관찰의 알림" sub="누르면 그 시각의 상태를 보여 드립니다"><ul className="m-list">{alerts.map((a) => <Row key={a.alert_key} name={`${a.date.slice(5)} ${a.kst.slice(11, 16)}`} value={<Pill s={a.state} />} sub={a.message} onClick={() => { set({ mode: "fixed", date: a.date, t: a.kst.slice(11, 16) }); window.scrollTo(0, 0); }} />)}</ul></MCard>}
      <div className="m-acts">
        <button type="button" onClick={() => go("/symbol", { symbol: w.symbol, sid: w.strategy_id, v: String(w.version) })}>종목 보기</button>
        <button type="button" className="ghost" onClick={() => go("/story", { symbol: w.symbol, sid: w.strategy_id, v: String(w.version) }, FROM)}>종목 장면 차트</button>
        {!guest && (ask ? <span className="m-ask">관찰을 해제할까요? <button type="button" className="ghost" onClick={remove}>해제</button><button type="button" className="ghost" onClick={() => setAsk(false)}>취소</button></span> : <button type="button" className="ghost" onClick={() => setAsk(true)}>관찰 해제</button>)}
      </div>
    </div>
  );
}
