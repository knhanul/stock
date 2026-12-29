// 스마트폰: 종목 찾기(/m/find)과 종목(/m/symbol). 조건·판정·관찰 등록은 PC 종목 화면과 같은 API 를 쓴다.
import { useEffect, useState } from "react";
import { api, fmt, type Json } from "../api";
import { useSel } from "../ctx";
import { useApi, useGuest, useMeta, useScrollMemory, useTimed, useViewState } from "../hooks";
import { BarSource, barOf, PriceLine, SymbolExtra, useQuotes, useViewing } from "../live";
import { ConceptButton } from "../learn/Concept";
import { trendOk } from "../pages/TrendParts";
import { Empty, ErrorBox, GuestNote, Loading, Pill, StaleBar } from "../ui";
import { Chips, Conds, MCard, Pct, PriceChart, Row, Sheet } from "./parts";

const DEF = { min_value_rank: 15, min_rel_volume: 2.0, min_rel_strength: 1.0, kinds: "stock" };
type Tab = "cand" | "trend" | "not" | "ex" | "hist";
const KINDS: [string, string][] = [["stock", "보통주만"], ["stock,etf,preferred,spac", "보통주+ETF·우선주·스팩"], ["stock,unclassified", "보통주+미분류"]];

export function MFind() {
  const { go } = useSel();
  const [v, setV] = useViewState<{ f: typeof DEF; tab: Tab; quick: string }>("m.find", { f: DEF, tab: "cand", quick: "" });
  const [word, setWord] = useState("");
  const [sheet, setSheet] = useState(false);
  const q = useTimed<Json>("/api/discovery", v.f);
  const meta = useMeta().data;
  const D = q.data;
  useScrollMemory("m.find", !!D);
  const open = (symbol: string, reasons: string[] = []) => go("/symbol", { symbol }, { from: "종목 찾기", why: reasons.slice(0, 3).join(" · ") });
  const k = word.trim().toLowerCase();
  const all = Object.entries<Json>(meta?.symbols || {});
  const hits = k ? all.filter(([code, s]) => s.name.toLowerCase().includes(k) || code.startsWith(k)).slice(0, 12) : [];
  const quick = D?.quick?.[v.quick]?.available ? D.quick[v.quick] : null;
  const pass = (rows: Json[]) => (quick ? rows.filter((r) => quick.symbols.includes(r.symbol)) : rows);
  const trend: Json[] | null = trendOk(D?.trend) ? D!.trend.candidates || [] : null;
  const tab = v.tab === "trend" && !trend ? "cand" : v.tab;
  const kind = KINDS.find(([x]) => x === v.f.kinds)?.[1];
  const changed = JSON.stringify(v.f) !== JSON.stringify(DEF);
  const list = (rows: Json[], none: string) => rows.length === 0 ? <Empty>{none}</Empty> : <ul className="m-list">{rows.map((r) => (
    <Row key={r.symbol} name={r.name} tag={r.history_status && <Pill s={r.history_status} />} value={<Pct v={r.inputs.change_pct} />} note={`대금 ${r.inputs.value_rank ?? "—"}위`} sub={(r.reasons || []).join(" · ")} onClick={() => open(r.symbol, r.reasons)} />))}</ul>;
  return (
    <div className="m-col">
      <input className="m-search" type="search" placeholder="종목 이름이나 코드로 찾기" aria-label="종목 찾기" value={word} onChange={(e) => setWord(e.target.value)} />
      {k ? <MCard title={`'${word.trim()}' 찾은 종목`}>{hits.length ? <ul className="m-list">{hits.map(([code, s]) => <Row key={code} name={s.name} sub={`${code} · ${s.market}`} onClick={() => open(code)} />)}</ul> : <Empty>{meta ? "찾는 종목이 없습니다." : "종목 목록을 불러오는 중입니다."}</Empty>}</MCard> : <>
        <StaleBar on={q.stale} />
        {q.error && <ErrorBox error={q.error} what="종목 찾기" onRetry={q.reload} />}
        {!D && !q.error && <Loading />}
        {D && <>
          <MCard title={<>지금 적용한 조건 <ConceptButton k="candidate" /></>} more={["조건 바꾸기", () => setSheet(true)]}>
            <p className="small">거래대금 {v.f.min_value_rank}위 이내 · 최근 15분 상대 거래량 {v.f.min_rel_volume}배 이상 · 시장 대비 {v.f.min_rel_strength}%p 이상 · {kind} <ConceptButton k="relstrength" /></p>
            <p className="small muted">{D.as_of_kst?.slice(11, 16) >= "15:30" ? "15:30 마감" : D.as_of_kst?.slice(11, 16)} 기준 · 마지막 분봉 {D.data_until ?? "—"}{changed && <> · <button type="button" className="link" onClick={() => setV({ ...v, f: DEF })}>처음 조건으로</button></>}</p>
            {D.quick && <Chips label="빠른 필터" value={v.quick} onChange={(x) => setV({ ...v, quick: x === v.quick ? "" : x })} options={[["", "전체"], ...Object.entries<Json>(D.quick).map(([x, y]) => [x, y.available ? `${y.label} ${y.symbols.length}` : `${y.label} (자료 없음)`, !y.available] as [string, string, boolean])]} />}
            {quick && <p className="small muted">{quick.formula}</p>}
            <p className="small muted">빠른 필터와 추세 후보는 위 조건과 다른 기준으로 세므로, 후보가 0개여도 숫자가 있을 수 있습니다.</p>
          </MCard>
          <section className="m-card">
            <Chips<Tab> label="목록 종류" value={tab} onChange={(x) => setV({ ...v, tab: x })} options={[["cand", `후보 ${pass(D.candidates).length}`], ...(trend ? [["trend", `추세 후보 ${trend.length}`] as [Tab, string]] : []), ["not", `미선정 ${pass(D.not_selected).length}`], ["ex", `제외 ${D.excluded.length}`], ["hist", `이력 ${D.history.length}`]]} />
            {tab === "cand" && list(pass(D.candidates), "지금 조건에 맞는 종목이 없습니다. 조건을 바꾸거나 '미선정'에서 모자란 이유를 볼 수 있습니다.")}
            {tab === "not" && list(pass(D.not_selected), "미선정 종목이 없습니다.")}
            {tab === "trend" && trend && <><p className="m-sub">{D.trend.label}</p>{trend.length ? <ul className="m-list">{trend.map((r) => <Row key={r.symbol} name={r.name} value={<Pct v={r.day_pct} />} note={<>30분 <Pct v={r.ret30} /></>} sub={r.reasons.slice(0, 3).join(" · ")} onClick={() => open(r.symbol, r.reasons)} />)}</ul> : <Empty>조건에 맞는 종목이 아직 없습니다.</Empty>}</>}
            {tab === "ex" && (D.excluded.length ? <ul className="m-list">{D.excluded.map((r: Json) => <Row key={r.symbol} name={r.name} note={r.kind} sub={r.reason} onClick={() => open(r.symbol)} />)}</ul> : <Empty>제외된 종목이 없습니다.</Empty>)}
            {tab === "hist" && (D.history.length ? <ul className="m-list">{D.history.map((r: Json, i: number) => <Row key={i} name={r.name} value={<Pill s={r.action} />} note={r.t} sub={(r.reasons || []).join(" · ")} onClick={() => open(r.symbol)} />)}</ul> : <Empty>아직 후보 편입·탈락이 없습니다. 장중 5분마다 다시 판정합니다.</Empty>)}
          </section>
          <MCard title={<>오늘 눈에 띄는 종목 <ConceptButton k="valuerank" /></>}><ul className="m-list">
            {D.highlights.top_gain && <Row name={D.highlights.top_gain.name} value={<Pct v={D.highlights.top_gain.change_pct} />} sub="상승률 1위" onClick={() => open(D.highlights.top_gain.symbol)} />}
            {D.highlights.top_value && <Row name={D.highlights.top_value.name} value={fmt.big(D.highlights.top_value.value_cum)} sub="거래대금 1위" onClick={() => open(D.highlights.top_value.symbol)} />}
            {(D.highlights.first_movers || []).map((x: Json) => <Row key={x.theme + x.symbol} name={x.name} value={x.at} sub={`${x.theme}에서 먼저 움직인 종목`} onClick={() => open(x.symbol)} />)}
          </ul></MCard>
        </>}
      </>}
      {sheet && <FilterSheet f={v.f} close={() => setSheet(false)} apply={(f) => { setV({ ...v, f }); setSheet(false); }} />}
    </div>
  );
}

function FilterSheet({ f, close, apply }: { f: typeof DEF; close: () => void; apply: (f: typeof DEF) => void }) {
  const [x, setX] = useState({ rank: String(f.min_value_rank), vol: String(f.min_rel_volume), str: String(f.min_rel_strength), kinds: f.kinds });
  const n = { min_value_rank: Number(x.rank), min_rel_volume: Number(x.vol), min_rel_strength: Number(x.str), kinds: x.kinds };
  const ok = [x.rank, x.vol, x.str].every((s) => s.trim() !== "" && Number.isFinite(Number(s))) && Number.isInteger(n.min_value_rank) && n.min_value_rank >= 1 && n.min_value_rank <= 40;
  return (
    <Sheet title="발굴 조건 바꾸기" close={close}>
      <div className="m-form">
        <label>거래대금 순위(위 이내, 1~40) <input type="number" inputMode="numeric" min={1} max={40} value={x.rank} onChange={(e) => setX({ ...x, rank: e.target.value })} /></label>
        <label>최근 15분 상대 거래량(배 이상) <input type="number" inputMode="decimal" step={0.1} value={x.vol} onChange={(e) => setX({ ...x, vol: e.target.value })} /></label>
        <label>시장 대비(%p 이상) <input type="number" step={0.5} value={x.str} onChange={(e) => setX({ ...x, str: e.target.value })} /></label>
        <label>종목 유형 <select value={x.kinds} onChange={(e) => setX({ ...x, kinds: e.target.value })}>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
      </div>
      <div className="m-acts"><button type="button" className="primary" disabled={!ok} onClick={() => apply(n)}>적용</button><button type="button" className="ghost" onClick={() => apply(DEF)}>처음 조건으로</button></div>
    </Sheet>
  );
}

export function MSymbol() {
  const guest = useGuest();
  const { sel, set, go } = useSel();
  const sid = sel.sid || "builtin:orb_story";
  const q = useTimed<Json>(sel.symbol ? `/api/symbols/${sel.symbol}` : null, { sid, version: sel.v });
  const b = useTimed<Json>(sel.symbol ? `/api/bars/${sel.symbol}` : null);
  const list = useApi<Json[]>("/api/strategies");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const quote = useQuotes([sel.symbol])[sel.symbol || ""];
  useViewing(sel.symbol);
  useEffect(() => setMsg(null), [sel.symbol, sid]);
  if (!sel.symbol) return <Empty action={<button type="button" onClick={() => go("/symbol")}>종목 찾기로 가기</button>}>고른 종목이 없습니다.</Empty>;
  const S = q.data;
  if (!S) return q.error ? <ErrorBox error={q.error} what="종목" onRetry={q.reload} /> : <Loading />;
  const ds = S.discovery, now = ds?.now, st = S.strategy, bars: Json[] = b.data?.bars || [];
  const last = bars[bars.length - 1];
  const watch = async () => {
    setBusy(true);
    try {
      const d = (await api<Json>("/api/watch", { method: "POST", body: { sid, version: sel.v, symbol: sel.symbol, date: q.env?.context.date } })).data;
      setMsg({ ok: true, text: d.existing ? "이미 관찰 중입니다." : `관찰을 시작했습니다: ${d.strategy_name} v${d.version}` });
      q.reload();
    } catch (e) { setMsg({ ok: false, text: `등록하지 못했습니다: ${(e as Error).message}` }); } finally { setBusy(false); }
  };
  const mine = S.watches?.find((w: Json) => w.strategy_id === sid || w.strategy_name === st?.name);
  const FROM = { from: "종목" };
  return (
    <div className="m-col">
      <StaleBar on={q.stale} />
      {q.error && <ErrorBox error={q.error} what="종목 갱신" onRetry={q.reload} />}
      <section className="m-card m-sym">
        <div className="m-sym-h"><h1>{S.symbol.name}</h1><Pill s={S.data_state.state} title={S.data_state.reason} /></div>
        <div className="small muted">{S.symbol.symbol} · {S.symbol.market}{S.themes.map((t: Json) => <span key={t.theme_id}> · <button type="button" className="link" onClick={() => go("/theme", { theme: t.theme_id })}>{t.name}</button></span>)}</div>
        <PriceLine q={quote} bar={barOf(b.data, { price: now?.inputs?.close ?? last?.c, pct: now?.inputs.change_pct, t: last?.t })} />
        {S.data_state.state !== "정상" && <p className="notice notice-warn small">자료 {S.data_state.state}{S.data_state.reason && ` — ${S.data_state.reason}`}. 가격과 조건은 마지막 분봉 기준이라 지금 시세와 다를 수 있습니다. <ConceptButton k="quotelag" /></p>}
        {b.error ? <ErrorBox error={b.error} what="분봉" onRetry={b.reload} /> : bars.length > 1 ? <PriceChart bars={bars} /> : b.data ? <Empty>기준 시각까지 이용할 수 있는 분봉이 없습니다.</Empty> : <Loading />}
        <BarSource d={b.data} />
        <SymbolExtra symbol={S.symbol.symbol} />
        {now && <div className="m-facts"><span>거래대금 <b>{now.inputs.value_rank ?? "—"}위</b></span><span>15분 거래량 <b>{fmt.x(now.inputs.rel_volume_15m)}</b></span><span>시장 대비 <b>{now.inputs.rel_strength == null ? "—" : `${now.inputs.rel_strength > 0 ? "+" : ""}${now.inputs.rel_strength.toFixed(1)}%p`}</b></span></div>}
      </section>

      <MCard title="기법으로 보기" sub="완성된 분봉 기준입니다. 진행 정도는 수익 확률이 아닙니다">
        <select className="m-pick" aria-label="기법 고르기" value={sid} onChange={(e) => set({ sid: e.target.value, v: undefined }, { replace: true })}>{!(list.data || []).some((s) => s.strategy_id === sid) && <option value={sid}>{st?.name || sid}</option>}{(list.data || []).map((s) => <option key={s.strategy_id} value={s.strategy_id}>{s.name}</option>)}</select>
        <Conds ev={S.evaluation} name={st?.name} />
        {msg && <p className={msg.ok ? "note ok-text" : "errorbox"} role="status">{msg.text}</p>}
        {guest ? <GuestNote>관찰 등록은 내 목록에 저장되므로 로그인이 필요해요.</GuestNote>
          : mine ? <button type="button" className="m-wide" onClick={() => go(mine.watch_id ? `/watch?watch_id=${mine.watch_id}` : "/watch")}>관찰 중 · 상태 보기</button>
          : <button type="button" className="primary m-wide" disabled={!S.listed || busy} onClick={watch}>{busy ? "등록하는 중…" : "이 기법으로 관찰하기"}</button>}
      </MCard>

      {ds && <MCard title="발굴 기록">
        <p>{ds.origin === "발굴" ? `${ds.first_found.t}에 후보로 처음 발견됐습니다${ds.status && ds.status !== "편입" ? ` · 최근 변화: ${ds.status}` : ""}.` : "발굴 목록에 오른 적 없이 직접 고른 종목입니다."}</p>
        {ds.origin === "발굴" && <p className="small muted">발견 당시 근거: {ds.first_found.reasons.join(" · ")}</p>}
        {ds.drop_conditions.length > 0 && (ds.now?.candidate
          ? <><h3>후보에서 빠지는 조건</h3><ul className="m-checks">{ds.drop_conditions.map((c: Json) => <li key={c.cond} className={c.ok ? "ok" : "no"}><span>{c.cond}<small>{c.now}</small></span><b>{c.ok ? "해당 없음" : "걸림"}</b></li>)}</ul></>
          : <><h3>후보가 되는 조건</h3><ul className="m-checks">{ds.drop_conditions.map((c: Json) => <li key={c.cond} className={c.ok ? "ok" : "no"}><span>{c.need || c.cond}<small>{c.now}</small></span><b>{c.ok ? "충족" : "부족"}</b></li>)}</ul></>)}
      </MCard>}

      <MCard title="더 깊이 보기"><ul className="m-list">
        <Row name="종목 장면 차트" sub="기법의 신호를 차트에서 차례로 보기" onClick={() => go("/story", {}, FROM)} />
        <Row name="과거 사례" sub="이 기법을 지난 날에 가상으로 실험하기" onClick={() => go("/experiment", { sid, v: String(st?.version) }, FROM)} />
        <Row name="기법 연구소" sub="이 기법의 뜻과 조건 살펴보기" onClick={() => go("/lab", { sid }, FROM)} />
      </ul></MCard>
    </div>
  );
}
