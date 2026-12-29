// 스마트폰: 시장 현황(/m/market)과 테마(/m/theme). 값과 판정은 서버 응답 그대로이고 표 대신 줄과 카드로 보여 준다.
import { useState } from "react";
import { fmt, signClass, type Json } from "../api";
import { LineChart } from "../Chart";
import { themeSwitch, useSel } from "../ctx";
import { headNumbers, pp, recentChanges } from "../homeview";
import { useMeta, useScrollMemory, useTimed, useViewState } from "../hooks";
import { ConceptButton } from "../learn/Concept";
import { TrendMarketCard, TrendThemeCard, trendOk } from "../pages/TrendParts";
import { Empty, ErrorBox, KV, Loading, Pill, StaleBar } from "../ui";
import { Changes } from "./MHome";
import { Chips, MCard, Pct, Row } from "./parts";

const SORT = { share: "거래대금 비중", avg: "평균 등락", up: "상승 종목 비율" } as const;
type SortK = keyof typeof SORT;

export function MMarket() {
  const { sel, go } = useSel();
  const meta = useMeta().data;
  const q = useTimed<Json>("/api/market");
  const m = q.data, c = q.env?.context;
  const [v, setV] = useViewState<{ sort: SortK; all: boolean }>("m.market", { sort: "share", all: false });
  useScrollMemory("m.market", !!m);
  const openTheme = (id: string) => go("/theme", themeSwitch(sel, id, meta?.theme_members));
  if (!m) return q.error ? <ErrorBox error={q.error} what="시장 현황" onRetry={q.reload} /> : <Loading />;
  if (m.status !== "ok") return <Empty>{m.status}: 이 시각에 쓸 수 있는 시장 집계가 아직 없습니다.</Empty>;
  const key: Record<SortK, (t: Json) => number> = { share: (t) => t.share ?? -1, avg: (t) => t.avg_change_pct ?? -999, up: (t) => t.breadth ?? -1 };
  const themes: Json[] = [...(m.themes || [])].sort((a, b) => key[v.sort](b) - key[v.sort](a));
  const changes = recentChanges(m, v.all ? 200 : 8);
  return (
    <div className="m-col">
      <StaleBar on={q.stale} />
      {q.error && <ErrorBox error={q.error} what="시장 갱신" onRetry={q.reload} />}
      <section className="m-hero"><p className="m-lede">{m.story?.headline}</p>
        <ul className="m-why">{(m.story?.reasons || []).map((r: Json) => <li key={r.text}>{r.text}</li>)}</ul>
        <p className="small muted">{m.story?.no_cause}</p></section>
      <div id="market-numbers" className="m-nums" role="group" aria-label="시장 숫자">{headNumbers(m, c, null).map((n) => (
        <div key={n.label} className="m-num"><span>{n.label}</span><b>{n.value}</b>{n.pct != null && <em className={signClass(n.pct)}>{fmt.pct(n.pct)}</em>}<small>{n.sub}</small></div>))}</div>
      <MCard title={<>지수와 종목 흐름 <ConceptButton k="breadth" /></>}><p>{m.divergence?.text}</p>
        <p className="small muted">최근 5분 지수 변화 {fmt.pct(m.index?.change_recent?.["5"])} · 상승 비율 변화 {pp(m.breadth?.ratio_change_pp?.["5"])} · {m.scope?.label}</p></MCard>
      <MCard id="market-themes" title={<>테마 순위 <ConceptButton k="share" /></>} sub="아래 숫자는 거래대금 점유와 10분 전과의 차이, 대장주는 최근 10분 거래대금 1위입니다">
        <Chips label="테마 정렬" value={v.sort} options={Object.entries(SORT) as [SortK, string][]} onChange={(sort) => setV({ ...v, sort })} />
        {themes.length === 0 ? <Empty>이 시각에 집계할 수 있는 테마가 없습니다.</Empty> : <ul className="m-list">{themes.map((t) => (
          <Row key={t.theme_id} name={t.name} tag={<Pill s={t.state} />} value={fmt.ratio(t.share)} note={<>10분 {pp(t.share_change_10m_pp)}</>}
            sub={<>평균 <Pct v={t.avg_change_pct} /> · {t.up}/{t.members_priced ?? t.members_observed} 상승 · 대장주 {t.concentration_10m == null ? "—" : t.leader_name}{t.leader_changed && " (교체)"}</>} onClick={() => openTheme(t.theme_id)} />))}</ul>}
      </MCard>
      {trendOk(m.trend) && <TrendMarketCard t={m.trend} onTheme={openTheme} />}
      <MCard id="market-changes" title="오늘의 변화 기록" sub="최근 것부터 보여 드립니다">
        {changes.length ? <Changes rows={changes} /> : <Empty>아직 기록된 변화가 없습니다.</Empty>}
        {(m.timeline?.length ?? 0) > 8 && <button type="button" className="ghost m-wide" onClick={() => setV({ ...v, all: !v.all })}>{v.all ? "최근 것만" : `전체 ${m.timeline.length}개 보기`}</button>}
      </MCard>
      <details className="m-card more"><summary>숫자의 근거와 집계 범위</summary>
        <ul className="m-ev-list">{Object.values<Json>(m.evidence || {}).map((e) => <li key={e.id}><b>{e.label}</b> {fmt.ev(e as { value: unknown; unit?: string })}<br /><span className="small muted">{e.basis}{e.data_until && ` · ${e.data_until}분봉까지`}</span></li>)}</ul></details>
    </div>
  );
}

export function MTheme() {
  const { sel, set, go } = useSel();
  const meta = useMeta().data;
  const mk = useTimed<Json>(sel.theme ? null : "/api/market");   // 고른 시각의 테마를 고른다(최신 값을 섞지 않음)
  const tid = sel.theme || mk.data?.themes?.[0]?.theme_id;
  const q = useTimed<Json>(tid ? `/api/themes/${tid}` : null);
  const [by, setBy] = useState<"change_pct" | "value_cum" | "rel_volume_cum">("change_pct");
  const d = q.data;
  const names = Object.entries<string>(meta?.themes || {}).sort((a, b) => a[1].localeCompare(b[1], "ko"));
  const openSym = (symbol: string, why = "") => go("/symbol", { symbol, theme: tid }, { from: "테마와 대장주", why: `${q.data?.theme?.name || ""} 테마${why ? `의 ${why}` : "의 구성 종목"}입니다.` });
  const trendPct: Record<string, number> = Object.fromEntries((q.data?.trend?.members || []).map((x: Json) => [x.symbol, x.day_pct]));
  const val = (r: Json) => (by === "change_pct" ? r.change_pct ?? trendPct[r.symbol] ?? r.late?.change_pct : r[by] ?? r.late?.[by]) ?? -1e18;
  const t = d?.theme;
  return (
    <div className="m-col" id="theme-detail">
      {names.length > 0 && <select className="m-pick" aria-label="테마 고르기" value={tid || ""} onChange={(e) => set(themeSwitch(sel, e.target.value, meta?.theme_members))}>{!tid && <option value="">테마 고르기</option>}{names.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>}
      {(q.error || mk.error) && <ErrorBox error={q.error || mk.error} what="테마" onRetry={q.error ? q.reload : mk.reload} />}
      <StaleBar on={q.stale} />
      {!d && !q.error && !mk.error && (mk.data && !tid ? <Empty>이 시각에 집계할 수 있는 테마가 없습니다.</Empty> : <Loading />)}
      {d && !t && <Empty>기준 시각에 이용할 수 있는 자료가 없습니다.</Empty>}
      {t && <>
        <section className="m-hero"><h1>{t.name} <Pill s={t.state} /></h1><p className="m-lede">{t.movement?.text}</p>
          {d.current_state && <p className="m-why">{d.current_state.since}부터 {d.current_state.minutes}분째 '{d.current_state.state}' · {d.current_state.reason}</p>}</section>
        <div id="theme-numbers" className="m-nums">
          <div className="m-num"><span>평균 등락률</span><b className={signClass(t.avg_change_pct)}>{fmt.pct(t.avg_change_pct)}</b><small>전일 대비</small></div>
          <div className="m-num"><span>상승 종목 <ConceptButton k="themebreadth" /></span><b>{t.up}/{t.members_priced ?? t.members_observed}</b><small>2% 이상 {t.up2}개</small></div>
          <div className="m-num"><span>거래대금 점유율 <ConceptButton k="share" /></span><b>{fmt.ratio(t.share)}</b><small>10분 전보다 {pp(t.share_change_10m_pp)}</small></div>
          <div className="m-num"><span>전일 거래대금 대비 <ConceptButton k="valueratio" /></span><b>{fmt.x(t.value_ratio_prev_day)}</b><small>같은 시각까지의 누적끼리 비교</small></div>
        </div>
        <MCard id="theme-roles" title="눈에 띄는 종목"><ul className="m-list">{([["first_mover", "먼저 움직인 종목"], ["top_value", "거래대금 1위"], ["top_gain", "상승률 1위"]] as const).map(([k, l]) => {
          const r = d.roles[k];
          return r ? <Row key={k} name={r.name} value={k === "first_mover" ? r.at : k === "top_value" ? fmt.big(r.value_cum) : <Pct v={r.change_pct} />} sub={`${l} · ${r.why}`} onClick={() => openSym(r.symbol, l)} />
            : <li key={k} className="m-none small muted">{l}: 해당 없음(기준 미충족)</li>;
        })}</ul></MCard>
        <MCard id="theme-members" title={`구성 종목 ${d.members.length}개`}>
          <Chips label="구성 종목 정렬" value={by} options={[["change_pct", "등락률"], ["value_cum", "거래대금"], ["rel_volume_cum", "상대 거래량"]]} onChange={setBy} />
          <ul className="m-list">{[...d.members].sort((a: Json, b: Json) => val(b) - val(a)).map((r: Json) => (
            <Row key={r.symbol} name={r.name} value={<Pct v={r.change_pct ?? trendPct[r.symbol] ?? r.late?.change_pct} />} note={r.missing ? "지연 시세" : <>5분 <Pct v={r.change_5m} /></>} sub={r.late ? `실시간 구독 밖 · 토스 ${r.late.t} 분봉 · 5분 ${fmt.pct(r.late.change_5m)} · 거래대금 약 ${fmt.big(r.late.value_cum)}` : r.missing ? `${r.missing}${trendPct[r.symbol] != null ? ". 등락률은 전 종목 추세 자료(최대 10분 지연)입니다" : ""}` : `거래대금 ${fmt.big(r.value_cum)}(${r.value_rank ?? "—"}위) · 상대 거래량 ${fmt.x(r.rel_volume_cum)}`} onClick={() => openSym(r.symbol)} />))}</ul>
          {d.counts.excluded?.length > 0 && <p className="small muted">평균 등락률과 상승 비율은 값이 있는 {d.counts.valid}종목으로 계산했습니다({d.counts.total}종목 중 {d.counts.excluded.length}종목 제외).</p>}
        </MCard>
        {trendOk(d.trend) && <TrendThemeCard t={d.trend} sel={sel.symbol} onPick={openSym} />}
        {d.series.length > 1 && <MCard title={<>상승 종목 비율 흐름 <ConceptButton k="breadth" /></>} className="m-lc"><LineChart height={220} xLabels={d.series.map((s: Json) => s.t)} ymin={0} ymax={1} yFmt={(v) => `${Math.round(v * 100)}%`} series={[{ name: "상승 종목 비율", color: "#1c64d1", pts: d.series.map((s: Json) => s.breadth) }]} /></MCard>}
        <details className="m-card more"><summary>자세한 숫자와 상태 기록</summary>
          <KV items={[[<>시장 대비 <ConceptButton k="relstrength" /></>, t.rel_strength_pp == null ? "—" : `${t.rel_strength_pp > 0 ? "+" : ""}${t.rel_strength_pp.toFixed(2)}%p`],
            [<>대장주 <ConceptButton k="leader" /></>, t.concentration_10m == null ? "—(최근 10분 거래 없음)" : `${t.leader_name}${t.leader_changed ? " (10분 전에서 교체)" : ""}`],
            ["최근 10분 한 종목 비중", `${fmt.ratio(t.concentration_10m)}${t.single_stock_concentration ? " (한 종목 쏠림)" : ""}`], ["관측", t.coverage_label]]} />
          {d.leader_changes.length > 1 && <p className="small">대장주 교체: {d.leader_changes.map((l: Json) => `${l.t} ${l.name}`).join(" · ")}</p>}
          <ol className="m-tl">{[...t.state_history].reverse().map((r: Json, i: number) => <li key={i}><time>{r.t}</time><div><b>{r.state}</b><span>{r.reason}</span></div></li>)}</ol>
          <p className="small muted">{d.params.note}. {d.membership_note}.</p></details>
      </>}
    </div>
  );
}
