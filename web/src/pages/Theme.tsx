import { ConceptButton } from "../learn/Concept";
import { useEffect, useMemo, useRef, useState } from "react";
import { fmt, signClass } from "../api";
import { LineChart } from "../Chart";
import { themeSwitch, useSel } from "../ctx";
import { useMeta, useNarrow, useTimed } from "../hooks";
import { Card, Empty, ErrorBox, KV, Loading, Pill, StaleBar, Table } from "../ui";
import { TrendThemeCard, trendOk } from "./TrendParts";

export function Theme() {
  const { sel, set, go } = useSel();
  const meta = useMeta().data;
  const mk = useTimed<any>("/api/market");
  const tid = sel.theme || mk.data?.themes?.[0]?.theme_id;
  // 기본으로 고른 첫 테마도 주소에 넣는다(주소를 공유하면 같은 테마가 열리게)
  useEffect(() => {
    if (!sel.theme && tid) set({ theme: tid }, { replace: true });
  }, [sel.theme, tid, set]);
  const q = useTimed<any>(tid ? `/api/themes/${tid}` : null);
  const d = q.data;
  const openSym = (sym: string, why = "구성 종목") => go("/symbol", { symbol: sym, theme: tid }, { from: "테마와 대장주", row: sym, why: `${d?.theme?.name || ""} 테마의 ${why}입니다.` });
  // 실시간 분봉이 없는 종목은 늦은 자료(실시간 화면의 등락률은 전 종목 추세, 나머지는 토스 1분봉)로 채우고, 그렇게 채웠다고 적는다
  const trendPct: Record<string, number> = Object.fromEntries((d?.trend?.members || []).map((x: any) => [x.symbol, x.day_pct]));
  return (
    <div className="grid g-side-left theme-page">
      <div className="col side theme-side">
        <ThemePicker themes={mk.data?.themes || []} tid={tid} error={mk.error} empty={!!mk.data && mk.data.status !== "ok"}
          onPick={(id) => set(themeSwitch(sel, id, meta?.theme_members))} />
      </div>
      <div className="col" id="theme-detail">
        {q.error && <ErrorBox error={q.error} what="테마" onRetry={q.reload} />}
        <StaleBar on={q.stale} />
        {d && d.status === "자료 없음" && <Card title="테마"><Empty>이 시각까지 받은 구성 종목 시세가 없습니다. 위의 시간 막대에서 장중 시각을 골라 보세요.</Empty></Card>}
        {!d && !q.error && tid && <Loading />}
        {d && d.theme && (
          <>
            <Card className="hero" title={<>{d.theme.name} <Pill s={d.theme.state} />{d.theme.raw_name && d.theme.raw_name !== d.theme.name && <span className="muted small"> 원본 테마명: {d.theme.raw_name}</span>}</>} sub={d.membership_note}>
              <p className="lede">{d.theme.movement?.text}</p>
              <div className="stagepath" aria-label="테마 단계(실제 관측한 단계만 진하게)">
                {d.stages.map((x: any, i: number) => (
                  <span key={x.state} style={{ display: "contents" }}>
                    {i > 0 && <span className="arr" aria-hidden>→</span>}
                    <span className={`stg ${x.observed ? "seen" : ""} ${x.current ? "cur" : ""}`} title={x.first_at ? `처음 ${x.first_at}` : "관측되지 않음"}>
                      {x.state}{x.observed ? ` ${x.first_at}` : ""}{x.current ? " · 현재" : ""}
                    </span>
                  </span>
                ))}
                {d.reignite.length > 0 && <Pill s="재점화" title={d.reignite.map((r: any) => r.t).join(", ")} />}
              </div>
              {d.current_state && <div className="small">현재 단계 <b>{d.current_state.state}</b> · {d.current_state.since}부터 {d.current_state.minutes}분째 · 전환 이유: {d.current_state.reason}</div>}
              {d.leader_changes.length > 1 && <details className="more small"><summary>대장주가 오늘 {d.leader_changes.length - 1}번 바뀌었습니다 · 마지막 {d.leader_changes.at(-1).t} {d.leader_changes.at(-1).name}</summary>
                <p className="muted">{d.leader_changes.map((l: any) => `${l.t} ${l.from ? `${l.from} → ` : ""}${l.name}`).join(" · ")}</p></details>}
              <div className="roles" id="theme-roles" style={{ marginTop: 10 }}>
                {([["first_mover", "먼저 움직인 종목"], ["top_value", "거래대금 1위"], ["top_gain", "상승률 1위"]] as const).map(([k, l]) => {
                  const r = d.roles[k];
                  return (
                    <div key={k} className="role">
                      <div className="rl">{l}{k === "top_value" && <> <ConceptButton k="valuerank" /></>}</div>
                      {r ? <><button className="link rn" onClick={() => openSym(r.symbol, l)}>{r.name}</button>
                        <div className="xs muted">{k === "first_mover" ? `${r.at} · ` : k === "top_value" ? `${fmt.big(r.value_cum)} · ` : `${fmt.pct(r.change_pct)} · `}{r.why}</div></> : <div className="muted small">해당 없음(기준 미충족)</div>}
                    </div>
                  );
                })}
              </div>
            </Card>
            <Card id="theme-numbers" title="숫자" sub={d.changes.note}>
              <div className="stats">
                <div className="stat"><div className="stat-l">평균 등락률(전일 대비)</div><div className={`stat-v ${signClass(d.changes.vs_prev_close_pct)}`}>{fmt.pct(d.changes.vs_prev_close_pct)}</div></div>
                <div className="stat"><div className="stat-l">최근 1·3·5분 평균 등락 변화</div><div className="stat-v" style={{ fontSize: 22 }}>{["1", "3", "5"].map((n) => d.changes.recent_pp?.[n] == null ? "—" : `${d.changes.recent_pp[n] > 0 ? "+" : ""}${d.changes.recent_pp[n].toFixed(2)}`).join(" · ")}<span className="small">%p</span></div></div>
                <div className="stat"><div className="stat-l">구성 종목 수</div><div className="stat-v">{d.counts.total}</div><div className="stat-s">관측 {d.counts.observed} · 유효 {d.counts.valid} — {d.counts.note}</div>{d.counts.excluded?.length > 0 && <div className="stat-s">계산에서 빠진 종목: {d.counts.excluded.map((x: any) => `${x.name}(${x.reason})`).join(", ")}</div>}</div>
              </div>
              <KV items={[
                [<>거래대금 점유율 <ConceptButton k="share" /></>, `${fmt.ratio(d.theme.share)} (10분 ${d.theme.share_change_10m_pp == null ? "—" : `${d.theme.share_change_10m_pp > 0 ? "+" : ""}${d.theme.share_change_10m_pp}%p`})`],
                [<>상승 종목 <ConceptButton k="themebreadth" /></>, `${d.theme.up}/${d.theme.members_priced ?? d.theme.members_observed}${d.theme.members_priced != null && d.theme.members_priced !== d.theme.members_observed ? `(등락 확인 종목 기준, 관측 구성 ${d.theme.members_observed})` : ""} · 2% 이상 ${d.theme.up2}개`],
                ["평균 등락률", <span className={signClass(d.theme.avg_change_pct)}>{fmt.pct(d.theme.avg_change_pct)}</span>],
                [<>시장 대비 <ConceptButton k="relstrength" /></>, d.theme.rel_strength_pp == null ? "—" : `${d.theme.rel_strength_pp > 0 ? "+" : ""}${d.theme.rel_strength_pp.toFixed(2)}%p`],
                [<>전일 동시간 거래대금 <ConceptButton k="valueratio" /></>, fmt.x(d.theme.value_ratio_prev_day)],
                [<>대장주 <ConceptButton k="leader" /></>, d.theme.concentration_10m == null ? "—(최근 10분 거래 없음)" : <>{d.theme.leader_name}{d.theme.leader_changed && <> (10분 전 {d.members.find((r: any) => r.symbol === d.theme.leader_10m_ago)?.name || d.theme.leader_10m_ago}에서 교체)</>}</>],
                ["최근 10분 한 종목 비중", <span className={d.theme.single_stock_concentration ? "warn-text" : ""}>{fmt.ratio(d.theme.concentration_10m)}{d.theme.single_stock_concentration ? " (한 종목 쏠림)" : ""}</span>],
                ["상위 3위 진입", d.theme.top3_since || "—"],
                ["관측", d.theme.coverage_label],
              ]} />
            </Card>
            {trendOk(d.trend) && <TrendThemeCard t={d.trend} sel={sel.symbol} onPick={openSym} />}
            <Card title={<>흐름(5분 간격) <ConceptButton k="breadth" /></>} sub="상승 종목 비율과 전일 동시간 거래대금 배수는 단위가 달라 따로 그립니다">
              {d.series.length ? (
                <div className="grid g2">
                  <LineChart xLabels={d.series.map((s: any) => s.t)} ymin={0} ymax={1} yFmt={(v) => `${Math.round(v * 100)}%`}
                    series={[{ name: "상승 종목 비율", color: "#00b894", pts: d.series.map((s: any) => s.breadth) }]} />
                  <LineChart xLabels={d.series.map((s: any) => s.t)} ymin={0} yFmt={(v) => `${v.toFixed(1)}배`}
                    series={[{ name: "전일 동시간 대비 거래대금", color: "#257de0", pts: d.series.map((s: any) => s.value_ratio) }]} />
                </div>
              ) : <Empty>아직 5분 구간이 없습니다</Empty>}
            </Card>
            <Card title="상태 전환 기록" sub={`판정 기준 ${d.params.version} · ${d.params.note}`}>
              <Table cols={[
                { k: "t", h: "시각" },
                { k: "state", h: "상태", r: (r) => <Pill s={r.state} /> },
                { k: "from", h: "이전", r: (r) => r.from || "—" },
                { k: "reason", h: "이유" },
                { k: "b", h: "상승 비율", num: true, r: (r) => fmt.ratio(r.breadth) },
                { k: "v", h: "거래대금 배수", num: true, r: (r) => fmt.x(r.value_ratio) },
              ]} rows={d.theme.state_history} />
            </Card>
            <Card id="theme-members" title={<>구성 종목 <span className="small muted">상대 거래량 <ConceptButton k="relvol" /></span></>} sub="행을 누르면 같은 기준 시각의 종목 화면으로 이동합니다(테마 선택 유지). 실시간 구독 밖 종목은 토스 1분봉(최대 10분쯤 늦음)으로 채웠고, 테마 평균과 단계에는 넣지 않습니다. 순위와 상대 거래량은 기준이 달라 비워 둡니다">
              <Table caption="구성 종목" rowKey={(r) => r.symbol} selected={sel.symbol} onRow={(r) => openSym(r.symbol)} rowLabel={(r) => `${r.name} 종목 열기`} cols={[
                { k: "name", h: "종목", r: (r) => <><b>{r.name}</b> <span className="muted small">{r.symbol}</span></> },
                { k: "c", h: "등락률", num: true, r: (r) => r.missing ? <>{(trendPct[r.symbol] ?? r.late?.change_pct) != null && <span className={signClass(trendPct[r.symbol] ?? r.late.change_pct)} title={trendPct[r.symbol] != null ? "전 종목 추세 자료(최대 10분 지연)의 당일 등락률" : "토스 1분봉(최대 10분쯤 늦음)과 전일 종가로 계산"}>{fmt.pct(trendPct[r.symbol] ?? r.late.change_pct)} <span className="xs muted">지연</span></span>}<div className="xs muted">{r.late ? `실시간 구독 밖 · 토스 ${r.late.t} 분봉` : r.missing}</div></> : <span className={signClass(r.change_pct)}>{fmt.pct(r.change_pct)}</span> },
                { k: "c5", h: "5분", num: true, r: (r) => <span className={signClass(r.change_5m ?? r.late?.change_5m)}>{fmt.pct(r.change_5m ?? r.late?.change_5m)}</span> },
                { k: "v", h: "누적 거래대금", num: true, r: (r) => r.late ? <span title="토스 1분봉의 거래대금 합(추정)">약 {fmt.big(r.late.value_cum)}</span> : fmt.big(r.value_cum) },
                { k: "rv", h: "상대 거래량", num: true, r: (r) => fmt.x(r.rel_volume_cum) },
                { k: "rank", h: "거래대금 순위", num: true, r: (r) => r.value_rank ?? "—" },
                { k: "o", h: "다른 테마", r: (r) => (r.other_themes || []).join(", ") || "—" },
              ]} rows={d.members} />
            </Card>
          </>
        )}
      </div>
    </div>
  );
}

const STATE_ORDER: Record<string, number> = { 주도: 0, 확산: 1, "움직임 감지": 2, 약화: 3, 소멸: 4, 잠잠: 5 };
const SORTS = { move: "움직임 순", avg: "평균 등락 순", name: "이름 순" } as const;
type SortK = keyof typeof SORTS;
const MOBILE_TOP = 10;
let pendingJump: string | null = null; // 고른 테마 ID. 주소가 바뀐 뒤(새 테마로 다시 그려진 뒤) 한 번 이동한다

/** 테마 선택: 검색·정렬·한 줄 요약(평균 등락·상승 종목). PC 는 목록만 따로 스크롤, 좁은 화면은 상위 10개 + 전체 보기, 고르면 접고 상세로 이동. */
function ThemePicker({ themes, tid, error, empty, onPick }: { themes: any[]; tid?: string; error: any; empty: boolean; onPick: (id: string) => void }) {
  const narrow = useNarrow(1100);
  const [qtext, setQ] = useState("");
  const [sortK, setSortK] = useState<SortK>("move");
  const [open, setOpen] = useState(false);
  const listRef = useRef<HTMLUListElement>(null);
  const rows = useMemo(() => {
    const k = qtext.trim().toLowerCase();
    const f = k ? themes.filter((t) => t.name.toLowerCase().includes(k)) : themes;
    const by: Record<SortK, (a: any, b: any) => number> = {
      move: (a, b) => (STATE_ORDER[a.state] ?? 9) - (STATE_ORDER[b.state] ?? 9) || (b.avg_change_pct ?? -999) - (a.avg_change_pct ?? -999),
      avg: (a, b) => (b.avg_change_pct ?? -999) - (a.avg_change_pct ?? -999),
      name: (a, b) => a.name.localeCompare(b.name, "ko"),
    };
    return [...f].sort(by[sortK]);
  }, [themes, qtext, sortK]);
  const cur = themes.find((t) => t.theme_id === tid);
  const collapsed = narrow && !open && !qtext;
  const shown = collapsed ? rows.slice(0, MOBILE_TOP) : rows;
  // PC: 선택한 줄이 목록 패널 안에서 보이게(목록만 스크롤)
  useEffect(() => {
    if (narrow) return;
    listRef.current?.querySelector("button.on")?.scrollIntoView({ block: "nearest" });
  }, [tid, narrow]);
  // 고른 뒤(목록이 접힌 다음 그려진 뒤) 상세 첫머리로: 위에 붙어 있는 상단 막대 높이만큼 띄운다
  useEffect(() => {
    if (!pendingJump || pendingJump !== tid) return;
    pendingJump = null;
    // 상세 자료가 도착해 화면이 길어진 뒤에 이동한다(그 전에는 끝까지 내릴 수 없음). 최대 3초 기다림
    let tries = 0;
    let timer = 0;
    const go = () => {
      const el = document.getElementById("theme-detail");
      if (!el) return;
      if (!el.querySelector(".hero") && tries++ < 30) { timer = window.setTimeout(go, 100); return; }
      const bar = document.querySelector(".topbar")?.getBoundingClientRect().bottom ?? 0;
      const r = el.getBoundingClientRect();
      if (narrow || r.top < bar) window.scrollTo({ top: Math.max(0, r.top + window.scrollY - bar - 8), behavior: "smooth" });
    };
    go();
    return () => window.clearTimeout(timer);
  }, [tid, open, qtext, narrow]);
  const pick = (id: string) => {
    pendingJump = id;
    onPick(id);
    if (narrow) {
      setOpen(false);
      setQ("");
    }
  };
  return (
    <Card className="theme-picker" title={<>테마 선택 <span className="muted small">{themes.length}개</span></>}
      right={<label className="small">정렬 <select value={sortK} onChange={(e) => setSortK(e.target.value as SortK)} aria-label="테마 정렬">
        {Object.entries(SORTS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>}>
      {error && <ErrorBox error={error} />}
      {sortK === "move" && <p className="xs muted">움직임 순: 주도, 확산, 움직임 감지, 약화, 소멸, 잠잠 단계 차례이고, 같은 단계에서는 평균 등락률이 높은 순입니다. 평균이 "—"인 테마는 이 시각에 시세를 받은 구성 종목이 없습니다.</p>}
      <input className="tp-search" type="search" placeholder="테마 이름 검색" value={qtext} onChange={(e) => setQ(e.target.value)} aria-label="테마 이름 검색" />
      {narrow && cur && !open && <div className="tp-cur small">선택: <b>{cur.name}</b> <Pill s={cur.state} /></div>}
      <ul className="picker tp-list" ref={listRef}>
        {shown.map((t: any) => (
          <li key={t.theme_id}>
            <button className={t.theme_id === tid ? "on" : ""} onClick={() => pick(t.theme_id)} aria-current={t.theme_id === tid ? "true" : undefined}>
              <span className="tp-name">{t.name}</span>
              <span className="tp-meta">
                <span className={`tp-avg ${signClass(t.avg_change_pct)}`}>{fmt.pct(t.avg_change_pct)}</span>
                <span className="muted xs" title="오른 종목/관측 종목">{t.up ?? "—"}/{t.members_observed ?? "—"}</span>
                <Pill s={t.state} />
              </span>
            </button>
          </li>
        ))}
      </ul>
      {qtext && rows.length === 0 && <Empty>'{qtext}' 테마가 없습니다</Empty>}
      {narrow && !qtext && rows.length > MOBILE_TOP && (
        <button className="ghost tp-more" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? "접기" : `전체 보기(${rows.length}개)`}
        </button>
      )}
      {empty && <Empty>이 시각까지 받은 시장 자료가 없어 테마를 셀 수 없습니다. 위의 시간 막대에서 장중 시각을 골라 보세요.</Empty>}
    </Card>
  );
}
