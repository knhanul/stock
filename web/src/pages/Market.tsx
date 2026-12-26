import { useState, type ReactNode } from "react";
import { fmt, signClass } from "../api";
import { themeSwitch, useSel } from "../ctx";
import { ConceptButton } from "../learn/Concept";
import { useMeta, useTimed, useViewState } from "../hooks";
import { Card, Empty, ErrorBox, fold, Loading, Pill, StaleBar, Stat, Table, useFoldState } from "../ui";
import { ExtCard, PastCard, useMarketExtra } from "./MarketExtra";
import { TrendCands, TrendMarketCard, trendOk } from "./TrendParts";

const idx2 = (v?: number | null) => (v == null ? "—" : v.toLocaleString("ko-KR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const hm = (t?: number) => (t == null ? "" : `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`);
/** "2026-12-24 15:31:00" → "12월 24일 15:31" */
const atText = (k?: string | null) => (k ? `${Number(k.slice(5, 7))}월 ${Number(k.slice(8, 10))}일 ${k.slice(11, 16)}` : "—");
const KIND: Record<string, string> = { etf: "ETF", preferred: "우선주", spac: "스팩", unclassified: "미분류", stock: "보통주" };
const MOVE_ORDER = ["상승 확산", "일부 종목 쏠림", "새로 움직임", "조용한 거래대금 증가", "약화"];
const MOVE_PILL: Record<string, string> = { "상승 확산": "확산", "일부 종목 쏠림": "쏠림", "새로 움직임": "움직임 감지", "조용한 거래대금 증가": "관찰", 약화: "약화", "관측 부족": "데이터 부족" };
const SORTS: [string, string, (r: any) => number][] = [
  ["share", "거래대금 점유", (r) => -(r.share ?? -1)],
  ["share_chg", "점유 10분 변화", (r) => -(r.share_change_10m_pp ?? -999)],
  ["breadth", "상승 종목 비율", (r) => -(r.breadth ?? -1)],
  ["avg", "평균 등락", (r) => -(r.avg_change_pct ?? -999)],
];
/** 테마 순위의 기본 열. 나머지는 "모든 열"에서 본다(30분 추세가 없으면 시장 대비를 대신 보여 준다) */
const BASIC = new Set(["name", "state", "share", "breadth", "avg", "t_r30", "leader"]);

export function Market() {
  const { sel, set, go, isLive } = useSel();
  const extra = useMarketExtra(isLive && sel.mode === "live");
  const meta = useMeta().data;
  const q = useTimed<any>("/api/market");
  const aiq = useTimed<any>("/api/ai/market");
  const [ev, setEv] = useState<string | null>(null);
  const [view, setView] = useViewState("market", { sort: "share", wideCols: false });   // 다른 화면에 다녀와도 정렬·열 선택 유지
  const sortK = view.sort;
  const setSortK = (sort: string) => setView({ ...view, sort });
  const [allChg, setAllChg] = useState(false);
  const themeFs = useFoldState();
  const othersFs = useFoldState();
  const m = q.data;
  const openTheme = (tid: string) => go("/theme", themeSwitch(sel, tid, meta?.theme_members), { from: "시장 현황" });
  const openSym = (symbol: string) => go("/symbol", { symbol }, { from: "시장 현황", row: symbol, why: (m?.trend?.candidates || []).find((r: any) => r.symbol === symbol)?.reasons?.slice(0, 3).join(" · ") || "시장 순위에서 눈에 띄었습니다." });
  if (q.error) return <ErrorBox error={q.error} what="시장 요약" onRetry={q.reload} />;
  if (!m) return <Loading />;
  const ctx = q.env?.context;
  if (m.status !== "ok") {
    return (
      <div className="col"><Card title="시장 현황">
        <Empty action={sel.mode !== "live" && <button className="ghost" onClick={() => set({ mode: "live", date: undefined, t: undefined })}>현재 시점으로</button>}>
          {m.status} — 기준 시각({ctx?.as_of_kst?.slice(11)})에 이용할 수 있는 분봉이 없습니다. 값을 0으로 채우지 않고 비워 둡니다.
        </Empty>
      </Card>
      <ExtCard e={extra?.ext} onPick={openSym} /></div>
    );
  }
  const st = m.story;
  const evd = ev ? m.evidence[ev] : null;
  const chip = (e: string) => (
    <button key={e} className={`evchip ${ev === e ? "on" : ""}`} onClick={() => setEv(ev === e ? null : e)} aria-pressed={ev === e} title={`근거 숫자 보기 (${e})`}>{evName(e)}</button>
  );
  const groups = MOVE_ORDER.map((k) => [k, m.themes.filter((t: any) => t.movement?.kind === k)] as [string, any[]]).filter(([, a]) => a.length);
  const thin = m.themes.filter((t: any) => t.movement?.kind === "관측 부족");
  const sorter = (SORTS.find((s) => s[0] === sortK) || SORTS[0])[2];
  const rows = [...m.themes].sort((a, b) => sorter(a) - sorter(b) || a.rank - b.rank);
  const w = m.wide && (m.wide.status === "ok" || m.wide.status === "stale") ? m.wide : null;
  const nameHit = (r: any, q: string) => String(r.name || "").toLowerCase().includes(q) || String(r.symbol || "").includes(q);
  const themeFold = fold(themeFs, rows, 10, nameHit, (r: any) => r.theme_id === sel.theme);
  // 별도 표시 종목: 이름이 코드뿐인 행은 숨기고(개수만 표시), 등락이 있는 종목을 위로
  const othersNamed: any[] = m.others.filter((r: any) => r.name && r.name !== r.symbol);
  const othersHidden = m.others.length - othersNamed.length;
  const othersSorted = [...othersNamed].sort((a: any, b: any) => (b.change_pct ?? -1e9) - (a.change_pct ?? -1e9));
  const othersFold = fold(othersFs, othersSorted, 8, nameHit);
  const wt: Record<string, any> = Object.fromEntries((w?.themes || []).map((t: any) => [t.theme_id, t]));
  const tr = trendOk(m.trend) ? m.trend : null;
  const tt: Record<string, any> = tr?.themes || {};
  // 오래된 자료(휴장일·장 마감 뒤)는 'N분 전' 대신 날짜와 시각으로 적는다('3838분 전'처럼 읽기 어려운 표기를 피함)
  const ago = (s: number | null | undefined, at?: string | null) => (s == null ? "—" : s < 90 ? `${s}초 전` : s < 3600 || !at ? `${Math.round(s / 60)}분 전` : `${atText(at)} 기준`);
  const vAgo = w?.value_asof ? Math.max(0, Math.round((w.as_of + (w.age_s || 0) - w.value_asof) / 60)) : null;
  return (
    <div className="grid g-main">
      <div className="col">
        <StaleBar on={q.stale} />
        <Card className="hero" title={<span className="muted small">지금 무엇이 달라졌나 · {st.kind}</span>}>
          <p className="lede">{st.headline}</p>
          <ul className="why">
            {st.reasons.map((r: any, i: number) => <li key={i}>{r.text} {r.evidence.map(chip)}</li>)}
          </ul>
          {evd && <Evidence e={evd} />}
          <div className="meta-line">
            기준 {ctx?.as_of_kst} · 자료 {m.evidence["E-idx"]?.data_until}분봉까지 · {m.scope.label} · 전일 동시간 비교: {st.prev_compare} · {st.no_cause}
          </div>
          <div className="actions">
            {st.related_themes.map((t: any, i: number) => (
              <button key={t.theme_id} className={i === 0 ? "primary" : "ghost"} onClick={() => openTheme(t.theme_id)}>
                {t.name} 테마 보기 <span className="xs">({t.kind})</span>
              </button>
            ))}
          </div>
        </Card>

        <Card id="market-numbers" title="시장 숫자" sub="지수 상승과 실제 상승 종목 비율(확산)은 다를 수 있어 나눠 봅니다">
          <div className="stats">
            <Stat label="코스피 (전일 대비)" cls={signClass(m.index.change_pct)}
              value={<>{idx2(m.index.value ?? m.indices?.KOSPI?.value)} <span className="stat-pct">{fmt.pct(m.index.change_pct)}</span></>}
              sub={m.index.gap ? m.index.gap.text
                : `최근 1·3·5분 ${fmt.pct(m.index.change_recent["1"])} · ${fmt.pct(m.index.change_recent["3"])} · ${fmt.pct(m.index.change_recent["5"])}`} />
            {m.indices?.KOSDAQ && (
              <Stat label="코스닥 (전일 대비)" cls={signClass(m.indices.KOSDAQ.change_pct)}
                value={<>{idx2(m.indices.KOSDAQ.value)} <span className="stat-pct">{fmt.pct(m.indices.KOSDAQ.change_pct)}</span></>}
                sub={`전일 ${idx2(m.indices.KOSDAQ.prev_close)} · 토스 1분봉 ${hm(m.indices.KOSDAQ.t)} 기준(장중 최대 10분 늦음)`} />
            )}
            <Stat label={<>상승 종목 비율 <ConceptButton k="breadth" /></>} value={fmt.ratio(m.breadth.ratio)}
              sub={<>오른 <span className="up">{m.breadth.up.toLocaleString()}</span> · 내린 <span className="down">{m.breadth.down.toLocaleString()}</span>{m.breadth.flat != null && <> · 보합 {m.breadth.flat.toLocaleString()}</>} · {m.breadth.basis || `관측 ${m.breadth.observed}종목`}
                {m.breadth_realtime && <><br />실시간 분봉 {m.breadth_realtime.observed}종목 기준 {fmt.ratio(m.breadth_realtime.ratio)}</>} · 5분 변화 {m.breadth.ratio_change_pp["5"] ?? "—"}%p</>} />
            <Stat label="누적 거래대금" value={fmt.big(m.trade_value.cum)}
              sub={<>{m.trade_value.basis ? `${m.trade_value.basis}${m.trade_value.asof_kst ? `, ${m.trade_value.asof_kst.slice(11, 16)}까지` : ""}` : "종목당 1회 합산"}
                <br />{m.trade_value.status === "비교 가능"
                  ? `전일 같은 시각의 ${fmt.x(m.trade_value.ratio)}${m.trade_value.compare?.symbols ? ` (같은 종목 ${m.trade_value.compare.symbols.toLocaleString()}개끼리)` : ""}`
                  : `전일 비교: ${m.trade_value.status}`}</>} />
            <Stat label="1분 변동성" value={m.volatility_1m_pct === null ? "—" : `${m.volatility_1m_pct.toFixed(3)}%`} sub="지수 1분 변화의 표준편차(최근 30분)" />
          </div>
          {m.divergence.flag && <div className="note warn-text">◆ {m.divergence.text}</div>}
          <details className="more small"><summary>ⓘ 숫자의 기준과 자료 시각</summary>
          {m.counts && <div className="small muted" title={m.counts.note}>종목 수 기준: {m.counts.label} — {m.counts.note}</div>}
          {w && <div className="small muted">전 종목 시세 {ago(w.age_s, w.as_of_kst)}{(w.age_s ?? 0) < 3600 ? " 갱신" : ""}{w.status === "stale" ? " (지연)" : ""} · 거래대금은 {vAgo == null ? "아직 없음" : vAgo < 60 ? `${w.value_asof_kst?.slice(11, 16)}까지(약 ${vAgo}분 전)` : `${atText(w.value_asof_kst)}까지`} · {w.note}</div>}
          </details>
        </Card>

        {m.wide && !w && <div className="note muted small">전 종목 시세: {m.wide.message || m.wide.status}</div>}

        <Card id="market-changes" title="주요 변화 시간표" sub="최근 순서입니다. 누르면 그 시각(자료 도착 시각)으로 고정해 당시 화면을 봅니다. 상단 '현재 시점으로 돌아가기'로 복귀합니다.">
          {m.timeline.length === 0 ? <Empty>아직 기록된 변화가 없습니다.</Empty> : (
            <ol className="tl">
              {(allChg ? m.timeline : m.timeline.slice(0, 3)).map((x: any, i: number) => (
                <li key={i}>
                  <button className="link" onClick={() => {
                    const patch: any = { mode: "fixed", date: ctx?.date, t: x.avail_kst?.slice(11) || x.t };
                    if (x.theme_id) Object.assign(patch, themeSwitch(sel, x.theme_id, meta?.theme_members));
                    set(patch);
                  }}>
                    <b>{x.t}</b> {x.label}
                  </button> <span className="muted xs">{x.reason}</span>
                </li>
              ))}
            </ol>
          )}
          {m.timeline.length > 3 && <button className="ghost small-btn" onClick={() => setAllChg(!allChg)}>{allChg ? "최근 3개만" : `${m.timeline.length}개 모두 보기`}</button>}
        </Card>

        {m.trend && !tr && <div className="note muted small">전 종목 추세: {m.trend.message || m.trend.status}</div>}
        {tr && <TrendMarketCard t={tr} onTheme={openTheme} />}
        {(extra?.past || extra?.ext) && <details className="card fold-card">
          <summary><b>장전·장후 시세와 과거 같은 시각 비교</b> <span className="muted small">정규장 밖 움직임과 지난 거래일 같은 시각 숫자</span></summary>
          <PastCard p={extra?.past} />
          <ExtCard e={extra?.ext} onPick={openSym} />
        </details>}

        <Card title="테마 움직임" sub="이름을 누르면 테마 화면으로 갑니다. 나누는 기준은 아래 '판정 기준'에 있습니다.">
          {groups.length === 0 && <Empty>기준에 해당하는 움직임이 아직 없습니다.</Empty>}
          {groups.map(([k, arr]) => (
            <div key={k} className="move-line">
              <span className="move-k"><Pill s={MOVE_PILL[k]} /> {MOVE_PILL[k] !== k && <b className="small">{k}</b>}</span>
              <span className="move-n">{arr.slice(0, 3).map((t: any) => <button key={t.theme_id} className="ghost small-btn" title={t.movement.text} onClick={() => openTheme(t.theme_id)}>{t.name}</button>)}
                {arr.length > 3 && <span className="small muted"> 외 {arr.length - 3}개(아래 테마 순위에서)</span>}</span>
            </div>
          ))}
          {groups.length > 0 && <details className="more small">
            <summary>이렇게 나눈 숫자 보기</summary>
            <ul className="plain">{groups.flatMap(([, arr]) => arr).map((t: any) => <li key={t.theme_id}><b>{t.name}</b> {t.movement.text}</li>)}</ul>
          </details>}
          {thin.length > 0 && <details className="more small"><summary>ⓘ 관측이 부족해 판단을 보류한 테마 {thin.length}개</summary><p className="muted">{thin.map((t: any) => `${t.name}(${t.coverage_label})`).join(", ")}</p></details>}
        </Card>

        <Card id="market-themes" title={<>테마 순위 <span className="small muted">점유율 <ConceptButton k="share" /> 점유 변화 <ConceptButton k="sharebase" /> 시장 대비 <ConceptButton k="relstrength" /> 대장주 <ConceptButton k="leader" /></span></>} sub="행을 누르면 테마 화면으로 이동합니다(선택 유지). 점유율은 시장 합계(종목당 1회) 대비라 테마 합이 100%를 넘을 수 있습니다."
          right={<span className="th-tools"><button className="ghost small-btn" aria-pressed={view.wideCols} onClick={() => setView({ ...view, wideCols: !view.wideCols })}>{view.wideCols ? "주요 열만" : "모든 열"}</button> <label className="small">정렬 <select value={sortK} onChange={(e) => setSortK(e.target.value)} aria-label="테마 정렬">{SORTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label></span>}>
          <Table caption="테마 순위" rowKey={(r) => r.theme_id} selected={sel.theme} onRow={(r) => openTheme(r.theme_id)} rowLabel={(r) => `${r.name} 테마 열기`}
            cols={([
              { k: "name", h: "테마", r: (r) => <>{r.rank}. {r.name}{r.rank_change ? <span className={r.rank_change > 0 ? "up xs" : "down xs"}> {r.rank_change > 0 ? "▲" : "▼"}{Math.abs(r.rank_change)}</span> : null}</> },
              { k: "state", h: "상태", r: (r) => <><Pill s={r.state} />{!view.wideCols && r.movement?.kind && r.movement.kind !== "변화 없음" && r.movement.kind !== r.state && <div className="xs muted">{r.movement.kind}</div>}</> },
              { k: "mv", h: "움직임", r: (r) => <span className="small">{r.movement?.kind}</span> },
              { k: "share", h: "거래대금 점유", num: true, r: (r) => <>{fmt.ratio(r.share)} <span className="muted xs">{r.share_change_10m_pp > 0 ? "+" : ""}{r.share_change_10m_pp == null ? "—" : `${r.share_change_10m_pp}%p`}</span></> },
              { k: "breadth", h: "상승 종목", num: true, r: (r) => <span title={`등락 확인 ${r.members_priced ?? r.members_observed}종목 중 상승 ${r.up}(관측 구성 ${r.members_observed})`}>{r.up}/{r.members_priced ?? r.members_observed}</span> },
              { k: "avg", h: "평균 등락", num: true, r: (r) => <span className={signClass(r.avg_change_pct)}>{fmt.pct(r.avg_change_pct)}</span> },
              { k: "rs", h: "시장 대비", num: true, r: (r) => r.rel_strength_pp === null ? "—" : <span className={signClass(r.rel_strength_pp)}>{r.rel_strength_pp > 0 ? "+" : ""}{r.rel_strength_pp?.toFixed(2)}%p</span> },
              { k: "vr", h: "전일 동시간", num: true, r: (r) => fmt.x(r.value_ratio_prev_day) },
              { k: "leader", h: "대장주", r: (r) => r.concentration_10m == null ? <span className="muted" title="최근 10분 거래 없음">—</span> : <>{r.leader_name}{r.leader_changed && <span className="pill pill-warn">교체</span>}</> },
              { k: "conc", h: "쏠림", r: (r) => (r.single_stock_concentration ? <span className="warn-text small">한 종목 {fmt.ratio(r.concentration_10m)}</span> : <span className="muted small">{fmt.ratio(r.concentration_10m)}</span>) },
              { k: "cov", h: "관측", r: (r) => <span className="muted small">{r.coverage_label}</span> },
              ...(w ? [
                { k: "w_avg", h: "전 종목 평균", num: true, r: (r: any) => <span className={signClass(wt[r.theme_id]?.avg_change_pct)}>{fmt.pct(wt[r.theme_id]?.avg_change_pct)}</span> },
                { k: "w_up", h: "전 종목 상승", num: true, r: (r: any) => (wt[r.theme_id] ? `${wt[r.theme_id].up}/${wt[r.theme_id].members_observed}` : "—") },
                { k: "w_share", h: "전 종목 점유(10분 지연)", num: true, r: (r: any) => fmt.ratio(wt[r.theme_id]?.share) },
              ] : []),
              ...(tr ? [
                { k: "t_r30", h: "30분 추세", num: true, r: (r: any) => <span className={signClass(tt[r.theme_id]?.ret30)}>{fmt.pct(tt[r.theme_id]?.ret30)}</span> },
                { k: "t_rank", h: "순위 변화(30분)", num: true, r: (r: any) => {
                  const x = tt[r.theme_id];
                  if (!x) return <span className="muted xs" title="계산 가능한 구성 종목 5개 미만">—</span>;
                  return <>{x.rank}위{x.rank_change ? <span className={x.rank_change > 0 ? "up xs" : "down xs"}> {x.rank_change > 0 ? "▲" : "▼"}{Math.abs(x.rank_change)}</span> : null}</>;
                } },
              ] : []),
            ] as { k: string; h: string; num?: boolean; r: (r: any) => ReactNode }[]).filter((c) => view.wideCols || BASIC.has(c.k) || (c.k === "rs" && !tr))}
            rows={themeFold.shown} />
          {themeFold.ctl}
        </Card>

        <details className="card fold-card">
          <summary><b>시장 해설(근거 상세)</b> <span className="muted small">{aiq.data?.ai_status || "기본 해설"} · 위 숫자를 문장으로 풀어 쓴 것</span></summary>
          <p className="small muted">모든 숫자는 근거 표시와 같은 값입니다. 원인을 단정하지 않습니다.</p>
          <ol className="sentences">
            {m.commentary.map((s: any) => <li key={s.id}>{s.text} {s.evidence.map(chip)}</li>)}
          </ol>
          {evd && <Evidence e={evd} />}
          <div className="small muted">거래대금 중복 방지: 시장 합계 {fmt.big(m.value_dedup.market_total)} · 테마 합 {fmt.big(m.value_dedup.theme_sum)} — {m.value_dedup.note}</div>
        </details>

        <details className="card fold-card">
          <summary><b>판정 기준</b> <span className="muted small">움직임 유형과 테마 상태를 나누는 규칙</span></summary>
          <p className="small muted">{m.movement_params.note}</p>
          <h4 title={`기준 버전 ${m.movement_params.version}`}>움직임 유형</h4>
          <ul className="small plain">
            {Object.entries(m.movement_params.formulas).map(([k, v]) => <li key={k}><b>{k}</b>: {String(v)}</li>)}
          </ul>
          <h4>테마 상태</h4>
          <ul className="small plain">
            <li><b>움직임 감지</b>: 거래대금이 전일 동시간 1.5배 이상이거나 점유율이 늘어남, 또는 평균 등락 +2% 이상이면서 절반 이상 상승</li>
            <li><b>확산</b>: 구성 종목 60% 이상 상승, 2% 이상 오른 종목 3개 이상, 한 종목 쏠림 60% 이하</li>
            <li><b>주도</b>: 확산 중 점유율 증가 1위 3번 연속</li>
            <li><b>약화·소멸</b>: 상승 비율·거래대금이 기준 아래로</li>
            <li>한 종목만 급등하면 <b>확산</b>이 아닙니다</li>
          </ul>
        </details>
      </div>
      <div className="col side">
        {tr && <TrendCands t={tr} title="전 종목 추세 후보" onPick={openSym} />}
        {w && (
          <Card title="전 종목 상승률 상위" sub={`보통주·우선주 · ${ago(w.age_s, w.as_of_kst)}`}>
            <Table caption="전 종목 상승률 상위" rowKey={(r: any) => r.symbol} onRow={(r: any) => openSym(r.symbol)} rowLabel={(r: any) => `${r.name} 종목 열기`} cols={[
              { k: "name", h: "이름", r: (r: any) => <>{r.name}{r.kind !== "stock" && <span className="muted xs"> {KIND[r.kind] || r.kind}</span>}</> },
              { k: "c", h: "등락", num: true, r: (r: any) => <span className={signClass(r.change_pct)}>{fmt.pct(r.change_pct)}</span> },
            ]} rows={w.top_gainers} />
          </Card>
        )}
        {w && w.top_value.length > 0 && (
          <Card title="전 종목 거래대금 상위" sub={`${atText(w.value_asof_kst)}까지 누적 · 토스 1분봉 종가×거래량 추정이라 키움 실시간 체결 기준인 종목 찾기·테마 화면과 금액·순위가 다를 수 있습니다`}>
            <Table caption="전 종목 거래대금 상위" rowKey={(r: any) => r.symbol} onRow={(r: any) => openSym(r.symbol)} rowLabel={(r: any) => `${r.name} 종목 열기`} cols={[
              { k: "name", h: "이름" },
              { k: "v", h: "거래대금", num: true, r: (r: any) => fmt.big(r.value_cum) },
              { k: "c", h: "등락", num: true, r: (r: any) => <span className={signClass(r.change_pct)}>{fmt.pct(r.change_pct)}</span> },
            ]} rows={w.top_value} />
          </Card>
        )}
        <details className="card fold-card">
          <summary><b>별도 표시 종목 {othersNamed.length}개</b> <span className="muted small">ETF·우선주·스팩·미분류는 시장 집계와 섞지 않습니다</span></summary>
          <p className="small muted">등락 높은 순{othersHidden ? ` · 이름 정보가 없는 ${othersHidden}종목은 숨김` : ""}</p>
          {othersFold.ctl}
          <Table caption="별도 표시 종목" cols={[
            { k: "name", h: "이름" },
            { k: "kind", h: "유형", r: (r) => KIND[r.kind] || r.kind },
            { k: "c", h: "등락", num: true, r: (r) => <span className={signClass(r.change_pct)}>{fmt.pct(r.change_pct)}</span> },
          ]} rows={othersFold.shown} />
        </details>
      </div>
    </div>
  );
}

function Evidence({ e }: { e: any }) {
  return (
    <div className="evidence" role="note">
      <b>{e.label}</b>: {fmt.ev(e as { value: unknown; unit?: string })} · 기준 {e.basis} · 시각 {e.as_of_kst}
      {e.data_until && ` · 자료 ${e.data_until}분봉까지`}
    </div>
  );
}

/** 근거 칩 이름: 내부 id(E-idx 등) 대신 사용자 말로. id 는 칩 설명(title)에 남긴다. */
const EV_NAME: Record<string, string> = {
  "E-idx": "지수", "E-adv": "상승 비율", "E-up": "오른 종목", "E-down": "내린 종목", "E-val": "거래대금", "E-valratio": "전일 대비", "E-adv5": "5분 변화",
};
function evName(e: string): string {
  if (EV_NAME[e]) return `근거: ${EV_NAME[e]}`;
  if (e.startsWith("E-theme-")) return e.endsWith("-chg") ? "근거: 점유 변화" : "근거: 테마 점유";
  if (e.startsWith("E-conc-")) return "근거: 쏠림";
  return "근거";
}
