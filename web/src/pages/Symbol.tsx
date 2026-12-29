import { ConceptButton, ConceptsFor } from "../learn/Concept";
import { useEffect, useState } from "react";
import { api, fmt, signClass } from "../api";
import { useSel } from "../ctx";
import { LineChart } from "../Chart";
import { BarSource, barOf, PriceLine, SymbolExtra, SymbolSearch, useQuotes, useViewing } from "../live";
import { useApi, useGuest, useScrollMemory, useTimed, useViewState } from "../hooks";
import { Card, Empty, ErrorBox, GuestNote, KV, Loading, Pill, StaleBar, Table, Tabs } from "../ui";
import { TrendCands, trendOk } from "./TrendParts";
import { asOf, asOfText } from "../marketclock";
import { noteWhy } from "../why";

/** concepts=false: 같은 화면의 다른 자리에 이미 개념 설명을 둔 경우 */
export function EvalView({ ev, name = "", concepts = true }: { ev: any; name?: string; concepts?: boolean }) {
  if (!ev) return null;
  return (
    <div>
      <div className="evalhead">
        <Pill s={ev.status} /> <b>{ev.progress || ""}</b> <span className="muted small">{ev.progress_note}</span>
        {ev.reason && <div className="note">{ev.reason}</div>}
        {ev.invalid_reason && <div className="note bad-text">무효 이유: {ev.invalid_reason}</div>}
      </div>
      {concepts && <ConceptsFor text={[name, ...(ev.conditions || []).map((c: any) => c.text)].join(" ")} />}
      <Table caption="조건표" cols={[
        { k: "role", h: "구분", r: (r) => (r.role === "invalidate" ? <span className="bad-text small">무효 조건</span> : r.role === "step" ? <span className="small">{r.step}단계</span> : "") },
        { k: "text", h: "조건", r: (r) => <>{r.text}{r.gap_text && ev.remaining?.some((x: string) => x.endsWith(r.text)) && <div className="xs muted">{r.gap_text}</div>}</> },
        { k: "cur", h: "현재값", num: true, r: (r) => (r.missing ? <span className="muted">판단 불가</span> : r.current_text ?? "—") },
        { k: "ref", h: "기준", num: true, r: (r) => r.reference_text ?? "—" },
        { k: "ok", h: "지금", r: (r) => (r.missing ? <Pill s="판단 불가" /> : r.role === "invalidate" ? (r.satisfied_now ? (ev.status === "무효" ? <span className="bad-text">■ 무효 발생</span> : <span className="small">조건에 해당<div className="xs muted">지금 단계에서는 판정에 쓰지 않음</div></span>) : <span className="muted">해당 없음</span>) : r.satisfied_now ? <span className="ok-text">✓ 충족</span> : <span className="muted">✗ 미충족</span>) },
        { k: "first", h: "처음 충족", r: (r) => r.first_satisfied_kst?.slice(11, 16) || "—" },
      ]} rows={ev.conditions || []} />
      {ev.remaining?.length > 0 && <div className="small">남은 조건: {ev.remaining.join(" · ")}</div>}
      {ev.timeline?.length > 0 && (
        <ol className="timeline">
          {ev.timeline.map((x: any, i: number) => (
            <li key={i}><b>{x.t}</b> <Pill s={x.state} /> {(x.events || []).map((e: any) => `${e.type}${e.step ? ` ${e.step}` : ""}`).join(", ")}</li>
          ))}
        </ol>
      )}
    </div>
  );
}

const DEF_F = { min_value_rank: 15, min_rel_volume: 2.0, min_rel_strength: 1.0, kinds: "stock" };
type View = { f: typeof DEF_F; tab: "cand" | "not" | "ex" | "hist"; quick: string };

export function Symbol() {
  const guest = useGuest();
  const { sel, set, go, timeParams, backRow, origin } = useSel();
  const [view, setView] = useViewState<View>("symbol", { f: DEF_F, tab: "cand", quick: "" });
  const { f, tab, quick } = view;
  const disc = useTimed<any>("/api/discovery", f);
  const sid = sel.sid || "builtin:orb_story";
  const sq = useTimed<any>(sel.symbol ? `/api/symbols/${sel.symbol}` : null, { sid, version: sel.v });
  const bq = useTimed<any>(sel.symbol ? `/api/bars/${sel.symbol}` : null);
  const quote = useQuotes([sel.symbol])[sel.symbol || ""];
  useViewing(sel.symbol);
  const bars: any[] = bq.data?.bars ?? [];
  const strategies = useApi<any[]>("/api/strategies");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const D = disc.data;
  const da = asOf(disc.env?.context, sel.mode === "live", origin === "synthetic");
  const pickCand = (from: string, rows: any[]) => (s: string) => { noteWhy(s, from, (rows.find((r) => r.symbol === s)?.reasons || []).slice(0, 3).join(" · "), da?.time); set({ symbol: s }); };
  useScrollMemory("symbol", !!D);
  useEffect(() => setMsg(null), [sel.symbol, sid]);
  useEffect(() => {
    if (backRow && backRow !== sel.symbol) set({ symbol: backRow }, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [backRow]);

  async function watch() {
    try {
      const r = await api<any>("/api/watch", { method: "POST", body: { sid, version: sel.v, symbol: sel.symbol, date: sq.env?.context.date } });
      const d = r.data;
      setMsg({ ok: true, text: d.existing ? `이미 관찰 중입니다: ${d.strategy_name} v${d.version} (${d.registered_date} 등록)` : `관찰 등록: ${S.symbol.name} · ${d.strategy_name} v${d.version}. 해제할 때까지 다음 거래일에도 이어집니다.` });
      sq.reload();
    } catch (e: any) {
      setMsg({ ok: false, text: `등록 실패: ${e.message}` });
    }
  }
  async function snapshot() {
    const qs2 = new URLSearchParams({ ...(timeParams as any), ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, String(v)])) });
    const r = await api<any>(`/api/discovery/snapshot?${qs2}`, { method: "POST" });
    setMsg({ ok: true, text: `후보 스냅숏 #${r.data.snap_id} 저장 (${r.data.new ? "새로 저장" : "같은 입력 재현 확인"})` });
  }
  const setF = (nf: typeof DEF_F) => setView({ ...view, f: nf });
  const changed = JSON.stringify(f) !== JSON.stringify(DEF_F) || !!quick;
  const qset: Set<string> | null = quick && D?.quick?.[quick] ? new Set(D.quick[quick].symbols) : null;
  const filt = (rows: any[]) => (qset ? rows.filter((r) => qset.has(r.symbol)) : rows);

  const S = sq.data;
  const st = S?.strategy;
  const ds = S?.discovery;
  return (
    <div className="grid g-side-left wide-side">
      <div className="col side">
        <SymbolSearch onPick={(s) => set({ symbol: s })} />
        <Card title={<>종목 찾기 <ConceptButton k="candidate" /></>} sub={D ? `${da ? asOfText(da) : `${D.as_of_kst?.slice(11, 16)} 기준`} · 마지막 분봉 ${D.data_until ?? "—"}` : ""}
          right={<button className="ghost small-btn" onClick={snapshot} disabled={guest} title={guest ? "로그인하면 저장할 수 있어요" : undefined}>후보 저장</button>}>
          <StaleBar on={disc.stale} />
          {D?.quick && (
            <div className="chips" role="group" aria-label="빠른 필터">
              {Object.entries(D.quick).map(([k, q]: [string, any]) => (
                <button key={k} className={`chip ${quick === k ? "on" : ""}`} aria-pressed={quick === k} disabled={!q.available}
                  title={q.available ? q.formula : q.reason} onClick={() => setView({ ...view, quick: quick === k ? "" : k })}>
                  {q.label}{q.available ? ` ${q.symbols.length}` : " (자료 없음)"}
                </button>
              ))}
              {D.quick.exec_strength && <span className="cb-line small muted">체결강도 <ConceptButton k="exec" /></span>}
            </div>
          )}
          <div className="small muted" style={{ margin: "6px 0" }}>
            적용 조건: 거래대금 {f.min_value_rank}위 이내 · 15분 상대 거래량 ≥ {f.min_rel_volume}배 · 시장 대비 ≥ {f.min_rel_strength}%p <ConceptButton k="relstrength" /> · {f.kinds === "stock" ? "보통주만" : f.kinds}
            {quick && D?.quick?.[quick] && <> · 빠른 필터 <b>{D.quick[quick].label}</b>({D.quick[quick].formula})</>}
            {changed && <> <button className="link" onClick={() => setView({ ...view, f: DEF_F, quick: "" })}>초기화</button></>}
            <div>빠른 필터의 숫자와 전 종목 추세 후보는 이 조건과 다른 기준으로 세므로, 후보가 0개여도 숫자가 있을 수 있습니다.</div>
          </div>
          <details className="more">
            <summary>상세 필터(종목 유형·수치)</summary>
            <div className="filters">
              <label>거래대금 순위 이내 <input type="number" min={1} max={40} value={f.min_value_rank} onChange={(e) => setF({ ...f, min_value_rank: Number(e.target.value) })} /></label>
              <label>최근 15분 상대 거래량 ≥ <input type="number" step={0.1} value={f.min_rel_volume} onChange={(e) => setF({ ...f, min_rel_volume: Number(e.target.value) })} /></label>
              <label>시장 대비(%p) ≥ <input type="number" step={0.5} value={f.min_rel_strength} onChange={(e) => setF({ ...f, min_rel_strength: Number(e.target.value) })} /></label>
              <label>종목 유형
                <select value={f.kinds} onChange={(e) => setF({ ...f, kinds: e.target.value })}>
                  <option value="stock">보통주만</option>
                  <option value="stock,etf,preferred,spac">보통주+ETF·우선주·스팩</option>
                  <option value="stock,unclassified">보통주+미분류</option>
                </select>
              </label>
            </div>
          </details>
          {disc.error && <ErrorBox error={disc.error} what="발굴" onRetry={disc.reload} />}
          {!D && !disc.error && <Loading />}
          {D && (
            <>
              <div className="highlights small">
                {D.highlights.top_gain && <div>상승률 1위: <button className="link" onClick={() => set({ symbol: D.highlights.top_gain.symbol })}>{D.highlights.top_gain.name}</button> {fmt.pct(D.highlights.top_gain.change_pct)} <span className="muted">— {D.highlights.top_gain.why}</span></div>}
                {D.highlights.top_value && <div>거래대금 1위 <ConceptButton k="valuerank" />: <button className="link" onClick={() => set({ symbol: D.highlights.top_value.symbol })}>{D.highlights.top_value.name}</button> {fmt.big(D.highlights.top_value.value_cum)} <span className="muted">— {D.highlights.top_value.why}</span></div>}
                {D.highlights.first_movers?.length > 0 && <div>먼저 움직인 종목: {D.highlights.first_movers.map((x: any) => `${x.name}(${x.at})`).join(", ")}</div>}
              </div>
              <Tabs value={tab} onChange={(t) => setView({ ...view, tab: t })} options={[["cand", `후보 ${filt(D.candidates).length}`], ["not", `미선정 ${filt(D.not_selected).length}`], ["ex", `제외 ${D.excluded.length}`], ["hist", `이력 ${D.history.length}`]]} />
              {tab === "cand" && (filt(D.candidates).length ? <CandTable rows={filt(D.candidates)} sel={sel.symbol} onPick={pickCand("종목 찾기", D.candidates)} />
                : filt(D.not_selected).length > 0 && qset ? <Empty action={<button className="ghost" onClick={() => setView({ ...view, tab: "not" })}>미선정 {filt(D.not_selected).length}종목 보기</button>}>이 빠른 필터에 걸린 종목은 있지만, 위의 적용 조건까지 채운 종목은 없습니다.</Empty>
                : <Empty action={changed && <button className="ghost" onClick={() => setView({ ...view, f: DEF_F, quick: "" })}>필터 초기화</button>}>위의 적용 조건을 모두 채운 종목이 이 시각에는 없습니다. 미선정 탭에서 모자란 조건을 볼 수 있습니다.</Empty>)}
              {tab === "not" && <CandTable rows={filt(D.not_selected)} sel={sel.symbol} onPick={pickCand("종목 찾기(미선정)", D.not_selected)} />}
              {tab === "ex" && <Table caption="제외 종목" empty="제외된 종목이 없습니다." cols={[{ k: "name", h: "종목" }, { k: "kind", h: "유형" }, { k: "reason", h: "제외 이유" }]} rows={D.excluded} />}
              {tab === "hist" && <Table caption="편입·탈락 이력" empty="오늘은 아직 후보 편입·탈락이 없습니다. 장중 5분마다 다시 판정합니다." rowKey={(r) => r.t + r.symbol} onRow={(r) => set({ symbol: r.symbol })} cols={[{ k: "t", h: "시각" }, { k: "name", h: "종목" }, { k: "action", h: "변화", r: (r) => <Pill s={r.action} /> }, { k: "r", h: "그때의 이유", r: (r) => <span className="small">{(r.reasons || []).join(" · ")}</span> }]} rows={D.history} />}
            </>
          )}
        </Card>
        {trendOk(D?.trend) && <TrendCands t={D.trend} title="전 종목 추세 후보" sel={sel.symbol} onPick={pickCand("전 종목 추세 후보", D.trend.candidates || [])} />}
      </div>
      <div className="col">
        {!sel.symbol && <Card title="종목"><Empty>종목을 이름이나 코드로 찾거나, 후보 목록에서 고르세요.</Empty></Card>}
        {sq.error && <ErrorBox error={sq.error} what="종목" onRetry={sq.reload} />}
        {sel.symbol && !S && !sq.error && <Loading />}
        {S && (
          <>
            <StaleBar on={sq.stale} />
            <Card className="hero" title={<>{S.symbol.name} <span className="muted small">{S.symbol.market} · {S.symbol.kind === "stock" ? "보통주" : S.symbol.kind}</span></>}
              right={<Pill s={S.data_state.state} title={S.data_state.reason} />}>
              <PriceLine q={quote} bar={barOf(bq.data, { price: ds?.now?.inputs.close ?? bars.at(-1)?.c, pct: ds?.now?.inputs.change_pct, t: bars.at(-1)?.t })} />
              {bq.error ? <ErrorBox error={bq.error} what="분봉" onRetry={bq.reload} /> : bars.length > 1 ? (
                <LineChart height={190} xLabels={bars.map((r) => r.t)} yFmt={(v) => v.toLocaleString("ko-KR")}
                  ymin={Math.min(...bars.map((r) => r.c))} ymax={Math.max(...bars.map((r) => r.c))}
                  series={[{ name: "1분봉 종가(원)", color: "#1c64d1", pts: bars.map((r) => r.c) }]} />
              ) : <p className="small muted">{bq.data ? "기준 시각까지 이용할 수 있는 분봉이 없습니다." : "분봉을 불러오는 중입니다."}</p>}
              {bars.length > 1 && <p className="xs muted">그래프는 정규장(09:00~15:30) 분봉입니다. 장전·장후 가격은 그래프에 넣지 않고 아래에 따로 적습니다.</p>}
              <BarSource d={bq.data} />
              <SymbolExtra symbol={S.symbol.symbol} />
              {ds && (
                <div className="found">
                  {ds.origin === "발굴" ? (
                    <>
                      <p className="lede">{ds.first_found.t}에 후보로 처음 발견됐습니다{ds.status && ds.status !== "편입" ? ` · 최근 변화: ${ds.status}` : ""}.</p>
                      <div className="small"><b>발견 당시 근거</b>({ds.first_found.note}): {ds.first_found.reasons.join(" · ")}</div>
                    </>
                  ) : (
                    <>
                      <p className="lede"><span className="tag">직접 선택</span> 발굴 목록에 오른 적 없이 직접 고른 종목입니다.</p>
                      <div className="small muted">{ds.origin_note}</div>
                    </>
                  )}
                  {ds.now && <div className="small" style={{ marginTop: 6 }}><b>지금({ds.now.t})</b>: 등락 <span className={signClass(ds.now.inputs.change_pct)}>{fmt.pct(ds.now.inputs.change_pct)}</span> · {ds.now.reasons.join(" · ")}</div>}
                  {ds.drop_conditions.length > 0 && (
                    <div className="small" style={{ marginTop: 6 }}>
                      <b>{ds.now?.candidate ? "이 조건 중 하나라도 깨지면 후보에서 빠집니다" : `후보가 되는 조건(${ds.drop_conditions.filter((c: any) => !c.ok).length}개 부족)`}</b>
                      <ul className="plain">{ds.drop_conditions.map((c: any, i: number) => <li key={i} className={c.ok ? "" : "warn-text"}>{c.ok ? "✓" : "✗"} {ds.now?.candidate ? c.cond : c.need || c.cond} — {c.now}</li>)}</ul>
                    </div>
                  )}
                </div>
              )}
              <KV items={[
                ["테마", S.themes.length ? S.themes.map((t: any) => <button key={t.theme_id} className="link" onClick={() => go("/theme", { theme: t.theme_id })}>{t.name}&nbsp;</button>) : "테마 없음"],
                ["상장", `${S.symbol.listed_date}${S.symbol.delisted_date ? ` · 폐지 ${S.symbol.delisted_date}` : ""}${S.listed ? "" : " (기준일에 존재하지 않음)"}`],
                [<>자료 상태 <ConceptButton k="quotelag" /></>, `${S.data_state.state}${S.data_state.reason ? ` — ${S.data_state.reason}` : ""}`],
              ]} />
              <div className="actions">
                <label className="small">기법
                  <select aria-label="전략 선택" value={sid} onChange={(e) => set({ sid: e.target.value, v: undefined })}>
                    {(strategies.data || []).map((s: any) => <option key={s.strategy_id} value={s.strategy_id}>{s.name} (v{s.latest})</option>)}
                  </select>
                </label>
                <button className="primary" onClick={watch} disabled={!S.listed || guest} title={guest ? "로그인하면 등록할 수 있어요" : undefined}>관찰 등록 · {st?.name} v{st?.version}</button>
                {guest && <GuestNote>관찰 등록은 내 목록에 저장되므로 로그인이 필요해요.</GuestNote>}
                <button className="ghost" onClick={() => go("/story", {}, { from: "종목" })}>종목 장면 차트</button>
                <button className="ghost" onClick={() => go("/experiment", { sid, v: String(st?.version) }, { from: "종목" })}>과거 사례(가상 실험)</button>
                <button className="ghost" onClick={() => go("/lab", { sid }, { from: "종목" })}>연구소에서 수정</button>
              </div>
              {msg && <div className={msg.ok ? "note ok-text" : "errorbox"} role="status">{msg.text}</div>}
              {S.watches?.length > 0 && (
                <div className="note small">관찰 중({S.watches[0].date} 등록): {S.watches.map((w: any) => `${w.strategy_name} v${w.version}`).join(" · ")}{" "}
                  <button className="link" onClick={() => go("/watch", {}, { from: "종목" })}>관찰 목록 보기</button></div>
              )}
            </Card>
            <Card title="기법으로 보기" sub="완성 봉 기준. 진행 정도는 수익 확률이 아닙니다">
              <div className="small muted">{st?.name} v{st?.version} · 기법 구성 <Pill s={st?.label} /> <span className="xs">(조건을 계산할 수 있는지이며, 지금 신호가 났다는 뜻이 아닙니다)</span></div>
              <EvalView ev={S.evaluation} name={st?.name} />
            </Card>
          </>
        )}
      </div>
    </div>
  );
}

function CandTable({ rows, sel, onPick }: { rows: any[]; sel?: string; onPick: (s: string) => void }) {
  return (
    <Table caption="후보 종목" rowKey={(r) => r.symbol} selected={sel} onRow={(r) => onPick(r.symbol)} rowLabel={(r) => `${r.name} 선택`} cols={[
      { k: "name", h: "종목", r: (r) => <>{r.name}{r.history_status && <> <Pill s={r.history_status} /></>}</> },
      { k: "c", h: "등락", num: true, r: (r) => <span className={signClass(r.inputs.change_pct)}>{fmt.pct(r.inputs.change_pct)}</span> },
      { k: "rank", h: "대금순위", num: true, r: (r) => r.inputs.value_rank ?? "—" },
      { k: "rv", h: "15분 거래", num: true, r: (r) => fmt.x(r.inputs.rel_volume_15m) },
      { k: "why", h: "이유", r: (r) => <span className="small">{(r.reasons || []).join(" · ")}</span> },
    ]} rows={rows} />
  );
}
