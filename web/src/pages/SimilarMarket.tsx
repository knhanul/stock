// 과거 유사 시장(/stories/similar, STOCK-10·11). 화면을 열 때는 마지막으로 저장된 결과만 읽고, NAS 자료는 '분석 실행'을 눌렀을 때만 읽는다.
// 화면의 모든 문장·숫자는 서버가 계산한 값이다. 자료가 없으면 이유를 보여 주고 예시 자료를 만들지 않는다.
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, signClass, type Envelope, type Json } from "../api";
import { useSel } from "../ctx";
import { ConceptButton } from "../learn/Concept";
import { useApi, useViewState } from "../hooks";
import { PathChart, type Line } from "../PathChart";
import { useViewer } from "../SideNav";
import { Card, Empty, ErrorBox, GuestNote, KV, Loading, Pill, Table, Tabs } from "../ui";

type Num = number | null | undefined;
const n1 = (v: Num, d = 1) => (v === null || v === undefined ? "—" : v.toFixed(d));
const chg = (v: Num, unit: string) => (v === null || v === undefined ? "계산 불가" : `${v > 0 ? "+" : ""}${unit === "bp" ? v.toFixed(0) : v.toFixed(1)}${unit}`);
const Chg = ({ v, unit = "%" }: { v: Num; unit?: string }) => <span className={signClass(v)}>{chg(v, unit)}</span>;
const HS: [string, string][] = [["d1", "1거래일"], ["d3", "3거래일"], ["d5", "5거래일"], ["d10", "10거래일"], ["d20", "20거래일"]];
const PHASES: [string, string][] = [["auto", "자동"], ["pre", "장전"], ["intraday", "장중"], ["post", "장후"]];
const CUR = "#4b2fc0", PAST = "#c2570c", REST = "#c3c9d3";

interface Form {
  phase: string; date: string; time: string; type: string; years: string; from: string; to: string; count: number;
  dedupe: boolean; min_gap: string; exclude_recent: string; min_coverage: string; gw: Record<string, string>; items: Record<string, number>;
}
const INIT: Form = { phase: "auto", date: "", time: "", type: "all", years: "0", from: "", to: "", count: 5, dedupe: true, min_gap: "", exclude_recent: "", min_coverage: "", gw: {}, items: {} };

/** 상단 기준 시각(실시간·시점 고정·재생)과 화면 조건 → 요청 */
function toBody(f: Form, sel: { mode: string; date?: string; t?: string }): Json {
  const fixed = sel.mode !== "live";
  const num = (s: string) => (s.trim() === "" ? undefined : Number(s));
  const date = f.date || (fixed ? sel.date : undefined);
  const time = f.time || (fixed && !f.date && f.phase === "auto" ? sel.t : undefined);
  const gw = Object.fromEntries(Object.entries(f.gw).filter(([, v]) => v.trim() !== "").map(([k, v]) => [k, Number(v)]));
  return {
    phase: f.phase, date, time: time ? time.slice(0, 5) : undefined, type: f.type, years: Number(f.years) > 0 ? Number(f.years) : undefined,
    from: f.years === "-1" && f.from ? f.from : undefined, to: f.years === "-1" && f.to ? f.to : undefined, dedupe: f.dedupe,
    min_gap: num(f.min_gap), exclude_recent: num(f.exclude_recent), min_coverage: num(f.min_coverage),
    group_weights: f.type !== "custom" && Object.keys(gw).length ? gw : undefined, weights: f.type === "custom" ? f.items : undefined,
  };
}

export function SimilarMarket() {
  return <Main />;
}

/** 과거 유사 시장의 조건·실행·결과. 휴대폰 화면(m/MSimilar)과 같이 쓴다 */
export function useSimilar() {
  const { sel } = useSel();
  const opt = useApi<Json>("/api/market-analysis/options");
  // 시장 이야기에서 넘어오면 그 이야기가 쓴 결과(key)와 고른 날(pick)을 연다. 캐시에서 밀려났으면 마지막 결과로
  const [q] = useSearchParams();
  const [gone, setGone] = useState(false);
  const key = gone ? null : q.get("key");
  const last = useApi<Json>(key ? `/api/market-analysis/result/${encodeURIComponent(key)}` : "/api/market-analysis/latest");
  useEffect(() => { if (key && last.error) setGone(true); }, [key, last.error]);
  const [f, setF] = useViewState<Form>("similar", INIT);
  const [res, setRes] = useState<Json>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const [fail, setFail] = useState<string | null>(null);
  const [pick, setPick] = useState<string | null>(q.get("pick"));

  const run = async () => {
    setBusy(true); setErr(null); setFail(null);
    try {
      const r = await api<Envelope<Json>>("/api/market-analysis/run", { method: "POST", body: toBody(f, sel) });
      if (r.data.empty) setFail(r.data.reason);
      else { setRes(r.data); setPick(null); }
    } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  const shown = res || (last.data && !last.data.empty ? last.data : null);
  const saved = !res && !!shown;
  const o = opt.data;

  return { f, setF, o, opt, busy, run, err, fail, shown, saved, last, pick, setPick };
}

function Main() {
  const { f, setF, o, opt, busy, run, err, fail, shown, saved, last, pick, setPick } = useSimilar();
  return (
    <div className="sim">
      <div className="story-intro"><p className="story-kicker">시간을 거슬러 읽는 시장</p><h2>오늘의 시장은 언제와 닮아 있었을까</h2><p>닮은 조건과 달랐던 점을 함께 읽고, 그 뒤 시장이 어떻게 움직였는지 살펴보세요.</p></div>
      <Card title="과거 유사 시장" sub="지금 시장의 움직임과 닮았던 과거를 찾고, 그 뒤 국내 시장이 실제로 어땠는지 봅니다">
        <Controls f={f} setF={setF} o={o} busy={busy} run={run} />
        <ErrorBox error={err || opt.error} what="과거 유사 시장" />
        {fail && <div className="notice notice-warn" role="status"><b>분석하지 못했습니다.</b> {fail}{shown && " 아래는 마지막으로 저장된 결과입니다."}</div>}
      </Card>
      {!shown && (last.loading ? <Loading /> : <Empty>{last.data?.reason || "아직 분석한 결과가 없습니다."}</Empty>)}
      {shown && <Result r={shown} saved={saved} count={f.count} pick={pick} setPick={setPick} />}
    </div>
  );
}

export function Controls({ f, setF, o, busy, run }: { f: Form; setF: (f: Form) => void; o: Json; busy: boolean; run: () => void }) {
  const { sel } = useSel();
  const { member } = useViewer();
  const up = (p: Partial<Form>) => setF({ ...f, ...p });
  const base = o?.group_weights?.[f.type] || {};
  const noItem = f.type === "custom" && Object.keys(f.items).length === 0;
  return (
    <>
      <div className="filters">
        <label>기준일 <input type="date" value={f.date} onChange={(e) => up({ date: e.target.value })} /></label>
        <label>구분
          <span className="seg" role="group" aria-label="장전·장중·장후">
            {PHASES.map(([k, l]) => <button key={k} type="button" className={f.phase === k ? "on" : ""} aria-pressed={f.phase === k} onClick={() => up({ phase: k, time: "" })}>{l}</button>)}
          </span>
        </label>
        <label>기준 시각 <input type="time" value={f.time} onChange={(e) => up({ time: e.target.value })} /></label>
        <label>유형 <select value={f.type} onChange={(e) => up({ type: e.target.value, gw: {} })}>{(o?.types || [{ id: "all", name: "종합 시장" }]).map((t: Json) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
        <label>검색 기간 <select value={f.years} onChange={(e) => up({ years: e.target.value })}>
          <option value="0">전체</option>{(o?.years || []).map((y: number) => <option key={y} value={y}>최근 {y}년</option>)}<option value="-1">직접 지정</option></select></label>
        {f.years === "-1" && <>
          <label>부터 <input type="date" value={f.from} onChange={(e) => up({ from: e.target.value })} /></label>
          <label>까지 <input type="date" value={f.to} onChange={(e) => up({ to: e.target.value })} /></label></>}
        <label>사례 수 <select value={f.count} onChange={(e) => up({ count: Number(e.target.value) })}>{(o?.tops || [5, 10, 20, 30]).map((n: number) => <option key={n} value={n}>{n}개</option>)}</select></label>
        {member ? <button className="primary" type="button" disabled={busy || noItem} onClick={run}>{busy ? "분석 중…" : "분석 실행"}</button> : <GuestNote>새 분석 실행:</GuestNote>}
      </div>
      <div className="muted small">
        {f.date ? `${f.date} 기준` : sel.mode === "live" ? "기준일을 비우면 지금 시각 기준" : `상단에서 고른 ${sel.date || ""} ${sel.t || ""} 기준`}
        {" · "}그 시각에 실제로 알 수 있던 자료만 씁니다. {o && `구분만 고르면 장전 ${o.phase_time.pre}, 장중 ${o.phase_time.intraday}, 장후 ${o.phase_time.post} 기준입니다.`}
      </div>
      {f.type === "custom" && o && (
        <fieldset className="sim-pick"><legend>비교할 지표와 중요도</legend>
          {o.items.map((x: Json) => {
            const w = f.items[x.item];
            const set = (v: number | null) => { const n = { ...f.items }; if (v === null) delete n[x.item]; else n[x.item] = v; up({ items: n }); };
            return (
              <div key={x.item}><label><input type="checkbox" checked={w !== undefined} onChange={(e) => set(e.target.checked ? 3 : null)} /> {x.name}</label>
                {w !== undefined && <select aria-label={`${x.name} 중요도`} value={w} onChange={(e) => set(Number(e.target.value))}>{[1, 2, 3, 4, 5].map((k) => <option key={k} value={k}>중요도 {k}</option>)}</select>}</div>
            );
          })}
          {noItem && <div className="muted small">지표를 하나 이상 골라 주세요.</div>}
        </fieldset>
      )}
      <details className="more"><summary>고급 설정</summary>
        <div className="filters">
          <label>최근 제외(거래일) <input type="number" min={0} max={250} placeholder={String(o?.defaults.exclude_recent ?? "")} value={f.exclude_recent} onChange={(e) => up({ exclude_recent: e.target.value })} /></label>
          <label><input type="checkbox" checked={f.dedupe} onChange={(e) => up({ dedupe: e.target.checked })} /> 가까운 날짜는 한 사례로 묶기</label>
          {f.dedupe && <label>사례 간격(거래일) <input type="number" min={0} max={250} placeholder={String(o?.defaults.min_gap ?? "")} value={f.min_gap} onChange={(e) => up({ min_gap: e.target.value })} /></label>}
          <label>최소 충족률(%) <input type="number" min={30} max={100} placeholder={String(o?.defaults.min_coverage ?? "")} value={f.min_coverage} onChange={(e) => up({ min_coverage: e.target.value })} /></label>
        </div>
        {f.type !== "custom" && o && <div className="filters">
          {Object.keys(o.groups).filter((g) => o.items.some((x: Json) => x.group === g)).map((g) => (
            <label key={g}>{o.groups[g]} 비중 <input type="number" min={0} max={100} placeholder={String(base[g] ?? 0)} value={f.gw[g] ?? ""} onChange={(e) => up({ gw: { ...f.gw, [g]: e.target.value } })} /></label>
          ))}
        </div>}
        <div className="actions"><button type="button" className="ghost" onClick={() => setF(INIT)}>처음 설정으로</button>
          <span className="muted small">비중은 초기 분석 가정이며 투자 성과로 검증된 값이 아닙니다.</span></div>
      </details>
    </>
  );
}

export type SimPart = "now" | "cases" | "after" | "compare" | "basis";
/** only: 휴대폰에서 한 부분씩 볼 때. onOpen: 사례를 골랐을 때 비교 부분으로 옮기는 방법(PC 는 스크롤) */
export function Result({ r, saved, count, pick, setPick, only, onOpen }: { r: Json; saved: boolean; count: number; pick: string | null; setPick: (d: string | null) => void; only?: SimPart; onOpen?: () => void }) {
  const s = r.similar, st = r.state;
  const top: Json[] = s.cases.slice(0, count);
  // 일정 이름표: 뽑힌 결과 옆에 붙이기만 한다. 점수·순위·날짜 묶기는 그대로다
  const base = s.when.date || s.when.as_of_kst.slice(0, 10);
  const tg = useApi<Json>(`/api/market-stories/calendar/tags?dates=${[base, ...[...s.cases, ...s.limited].map((c: Json) => c.date)].slice(0, 60).join(",")}`).data?.days as Record<string, Json> | undefined;
  const mine: string[] = (tg?.[base]?.tags || []).map((t: Json) => t.key);
  const same = (c: Json) => (tg?.[c.date]?.tags || []).some((t: Json) => mine.includes(t.key));
  const [only1, setOnly1] = useState(false);
  const nSame = top.filter(same).length;
  const cases = only1 && mine.length ? top.filter(same) : top;
  const all: Json[] = [...top, ...s.limited];
  const cur = all.find((c) => c.date === pick) || all[0];
  const has = (k: SimPart) => !only || only === k;
  const open = (d: string) => { setPick(d); if (onOpen) onOpen(); else document.getElementById("sim-compare")?.scrollIntoView({ behavior: "smooth", block: "start" }); };
  return (
    <>
      <div className={`notice ${s.warning ? "notice-warn" : "notice-muted"}`} role="status">
        <span><b>{s.when.as_of_kst} {s.when.phase_ko} 기준</b>{saved && " · 마지막으로 저장된 결과"} · 자료 확인 {s.data_checked_kst} · {s.type_ko} · {s.period.from} ~ {s.period.to}</span>
        {s.when.note && <span>{s.when.note}</span>}{s.warning && <span>{s.warning}</span>}
      </div>
      {has("now") && (st ? <Now st={st} /> : only && <Empty>이 결과에는 지금 시장의 특징이 저장되어 있지 않습니다.</Empty>)}
      {has("cases") && <Card title={<>가장 유사했던 과거 <ConceptButton k="similar" /> <span className="small muted">상대 순위 <ConceptButton k="simrank" /> 충족률 <ConceptButton k="simcover" /> 날짜 묶기 <ConceptButton k="simgap" /></span></>} sub={`비교한 ${s.counts.scored.toLocaleString()}일 중 닮은 정도가 높은 순서입니다. 앞으로 오를 확률을 뜻하지 않습니다`}>
        {s.query_note && <div className="notice notice-warn">{s.query_note}</div>}
        {s.typical && <p className="muted small">참고: 이 조건에서 보통 날의 점수는 {n1(s.typical.median, 0)}점, 상위 10%는 {n1(s.typical.q90, 0)}점 이상입니다. 이보다 뚜렷이 높아야 특별히 닮은 날입니다.{s.population && ` 상대 순위는 ${s.population.text} 전체에서 셉니다.`}</p>}
        {tg && top.length > 0 && <div className="ev-only small">{mine.length ? <><label><input type="checkbox" checked={only1} onChange={(e) => setOnly1(e.target.checked)} /> 같은 일정만</label> <span className="muted">기준일은 {tg[base].tags.map((t: Json) => t.label).join("·")}입니다. 지금 보이는 {top.length}건 가운데 {nSame}건이 같은 일정이며, 과거 전체를 센 통계가 아닙니다.</span></>
          : <span className="muted">기준일({base})에는 월물 만기·월말·연휴 같은 일정이 없습니다. 사례 옆 이름표는 그날 이미 알 수 있던 일정입니다.</span>}</div>}
        {only1 && mine.length > 0 && nSame === 0 ? <Empty>지금 보이는 결과 가운데 같은 일정이 있던 날은 없습니다.</Empty> : cases.length === 0 ? <Empty>비교할 수 있는 과거가 없습니다. 후보 {s.counts.range_days}일 가운데 자료가 부족한 날이 {s.counts.limited + s.counts.too_few}일입니다. 검색 기간을 넓히거나 유형을 바꿔 보세요.</Empty>
          : <ol className="sim-cases">{cases.map((c) => <CaseCard key={c.date} c={c} on={cur?.date === c.date} open={open} mk={s.markets} tag={tg?.[c.date]} />)}</ol>}
        {s.limited.length > 0 && <details className="more"><summary>자료가 부족해 순위에서 뺀 비슷한 날 {s.limited.length}개</summary>
          <Table rows={s.limited} rowKey={(c) => c.date} onRow={(c) => open(c.date)} rowLabel={(c) => `${c.date} 비교 보기`} cols={[
            { k: "date", h: "날짜" }, { k: "score", h: "유사도", num: true, r: (c) => n1(c.score, 0) }, { k: "coverage", h: "충족률", num: true, r: (c) => `${n1(c.coverage, 0)}%` },
            { k: "limited", h: "제한 이유", r: (c) => c.limited.join(", ") }]} /></details>}
      </Card>}
      {has("after") && (top.length > 0 ? <After s={s} cases={top} count={count} /> : only && <Empty>비교할 수 있는 과거가 없습니다.</Empty>)}
      {has("compare") && (cur ? <Compare s={s} c={cur} cases={all} setPick={setPick} brief={!!only} /> : only && <Empty>비교할 수 있는 과거가 없습니다.</Empty>)}
      {has("basis") && <Basis s={s} st={st} />}
    </>
  );
}

const mmdd = (d: string) => d.slice(5).replace("-", "/");
/** 축 카드가 무엇을 보고 붙인 이름인지: 기간과 기준일(입력 지표마다 마지막 종가 날짜가 다르면 범위로) */
export function axisRef(a: Json): string | null {
  const ds: string[] = [...new Set<string>((a.inputs || []).map((u: Json) => u.obs_date).filter(Boolean))].sort();
  if (!ds.length && a.obs_date) ds.push(a.obs_date);
  if (!ds.length) return null;
  const day = ds.length > 1 ? `${mmdd(ds[0])}~${mmdd(ds[ds.length - 1])}` : mmdd(ds[0]);
  const per = a.axis === "volatility" ? "현재 수준" : a.axis === "coupling" ? "상관·20일" : String(a.period || "").startsWith("최근 5·20거래일") ? "5일·20일" : null;
  return `${per ? `${per}, ` : ""}${day} ${a.axis === "flow" ? "" : "종가 "}기준`;
}
/** 장중 코스피의 직전 거래일 종가 대비 변화(확정 전 값). 유사도 계산에는 쓰지 않고 카드 옆에 반대 방향인지만 알린다 */
export function intradayChange(st: Json): { pct: number; at: string } | null {
  const x = st.intraday;
  if (!x || x.series_id !== "IDX.KR.KOSPI" || x.value == null) return null;
  const closes: Json[] = [...(st.groups || []).flatMap((g: Json) => g.items), ...(st.newer || [])]
    .filter((i: Json) => i.series_id === "IDX.KR.KOSPI" && i.ok && i.value && i.obs_date < x.date);
  const base = closes.sort((p, q) => (p.obs_date < q.obs_date ? 1 : -1))[0];
  return base ? { pct: (x.value / base.value - 1) * 100, at: String(x.known_at_kst || "").slice(11, 16) } : null;
}
export function oppositeNote(a: Json, now: { pct: number; at: string } | null): string | null {
  if (!now || a.axis !== "equity" || !a.level || !now.pct || Math.sign(now.pct) === Math.sign(a.level)) return null;
  return `오늘 장중 코스피는 ${now.pct > 0 ? "+" : ""}${now.pct.toFixed(1)}%로 반대 방향${now.at ? `(${now.at} 기준)` : ""}`;
}

/** ① 현재 시장의 특징 */
function Now({ st }: { st: Json }) {
  const now = intradayChange(st);
  return (
    <Card className="sim-current" title="현재 시장의 특징" sub="계산된 값만 문장으로 옮겼습니다. 원인이나 전망은 담지 않습니다">
      {st.sentences.length ? <ul className="sim-lines">{st.sentences.map((x: Json) => <li key={x.title}><b>{x.title}</b><span>{x.text}</span></li>)}</ul>
        : <p>평소와 뚜렷하게 다른 움직임이 없습니다.</p>}
      {st.intraday && <p className="small">장중 {st.intraday.name} {st.intraday.value.toLocaleString("ko-KR", { maximumFractionDigits: 2 })} ({st.intraday.known_at_kst}, {st.intraday.source}). 확정 전 값이라 유사도에는 쓰지 않습니다.</p>}
      <div className="sim-axes">
        {st.axes.map((a: Json) => (
          <div key={a.axis} className={`sim-axis ${a.level === null ? "off" : Math.abs(a.level) >= 2 ? "hot" : ""}`}>
            <div className="muted small">{a.title}</div><b>{a.label}</b><div className="small">{a.basis}</div>
            <div className="muted small">{axisRef(a) ?? ""}{a.level !== null && a.coverage < 100 ? ` · 자료 ${a.coverage}%` : ""}</div>
            {oppositeNote(a, now) && <div className="small warn-text sim-opp">{oppositeNote(a, now)}</div>}
          </div>
        ))}
      </div>
      <details className="more"><summary>지표별 변화 보기 (자료 있는 지표 {st.coverage.ok}/{st.coverage.total})</summary>
        {st.groups.map((g: Json) => (
          <div key={g.key}><h4>{g.title}</h4>
            <Table rows={g.items} rowKey={(x) => x.series_id} cols={[
              { k: "name", h: "지표" },
              { k: "value", h: "값", num: true, r: (x) => !x.ok ? <span className="muted">자료 없음</span> : x.kind === "flow" ? <span className="muted">단위 미확인</span> : x.value.toLocaleString("ko-KR", { maximumFractionDigits: 2 }) },
              ...["1", "5", "20", "60", "250"].map((n) => ({ k: `r${n}`, h: `${n}일`, num: true, r: (x: Json) => !x.ok ? "—" : x.kind === "flow" ? <span className={signClass(x.changes[n])}>{x.changes[n] == null ? "—" : x.changes[n] > 0 ? "순매수" : "순매도"}</span>
                : <span title={x.reasons[n]}><Chg v={x.changes[n]} unit={x.change_unit} /></span> })),
              { k: "pct", h: "5일 변화의 1년 중 위치", num: true, r: (x) => x.ok && x.anomaly.r5["250"].pct != null ? `${n1(x.anomaly.r5["250"].pct, 0)}%` : "—" },
              { k: "obs", h: "기준일·출처", r: (x) => x.ok ? <span className="small">{x.obs_date} · {x.provider_id}{x.source_revised ? " · 정정된 값" : ""}</span> : <span className="muted small">{x.reason}</span> }]} /></div>
        ))}
      </details>
      <details className="more"><summary>지표끼리 비교</summary>
        <Table rows={Object.values(st.relations as Record<string, Json[]>).flat()} rowKey={(x) => x.id} cols={[
          { k: "label", h: "비교" },
          { k: "5", h: "5일", num: true, r: (x) => x.ok && x.diff ? <Chg v={x.diff["5"]} unit={x.unit} /> : "—" }, { k: "20", h: "20일", num: true, r: (x) => x.ok && x.diff ? <Chg v={x.diff["20"]} unit={x.unit} /> : "—" },
          { k: "s", h: "상태", r: (x) => !x.ok ? <span className="muted small">{x.reason}</span> : x.kind === "corr" ? `상관 ${n1(x.corr, 2)} (최근 ${x.n}일, 원인을 뜻하지 않음)` : x.kind === "spread" ? `현재 ${n1(x.level, 2)}%p, 20일간 ${x.direction ?? "계산 불가"}` : "앞 지표가 더 올랐으면 +" }]} />
      </details>
      {st.economics.length > 0 && <details className="more"><summary>경제통계 (그때까지 발표된 값)</summary>
        <Table rows={st.economics} rowKey={(x) => x.series_id} cols={[{ k: "name", h: "통계" }, { k: "period", h: "기준기간", r: (x) => x.period || "—" },
          { k: "value", h: "값", num: true, r: (x) => x.ok ? `${x.value.toLocaleString("ko-KR", { maximumFractionDigits: 2 })} ${x.unit || ""}` : <span className="muted small">{x.reason}</span> },
          { k: "prev", h: "직전 대비", num: true, r: (x) => x.ok ? chg(x.mom ?? x.qoq ?? x.wow, x.change_unit) : "—" }, { k: "yoy", h: "1년 전 대비", num: true, r: (x) => x.ok ? chg(x.yoy, x.change_unit) : "—" },
          { k: "rel", h: "발표일", r: (x) => x.release_date || (x.ok ? "미상" : "—") }]} /></details>}
    </Card>
  );
}

const joinNames = (xs: Json[]) => xs.map((x) => x.name).join(", ");

/** 상대 순위(모집단 = 묶기 전 적격 비교일 전체). 표본이 적으면 순위로 말하지 않는다 */
export function rankText(p: Json): string {
  if (!p) return "";
  if (!p.reliable) return "순위 판단 어려움";
  const top = 100 - p.value;
  return `상위 ${top < 0.1 ? "0.1% 안" : top < 10 ? `${top.toFixed(1)}%` : `${top.toFixed(0)}%`}`;
}

/** ② 사례 카드 */
function CaseCard({ c, on, open, mk, tag }: { c: Json; on: boolean; open: (d: string) => void; mk: Json; tag?: Json }) {
  return (
    <li className={on ? "on" : ""}>
      <div className="sim-case-h"><span className="muted">{c.rank}위</span><b>{c.date}</b><span className="sim-score">{rankText(c.percentile)}</span>{tag?.tags.map((t: Json) => <span key={t.key} className="ev-tag">{t.label}</span>)}{tag && !tag.known && <span className="muted small">일정 미확인</span>}
        <span className="muted small">유사도 {n1(c.score, 0)}점 · 충족률 {n1(c.coverage, 0)}% · 지표 {c.n_items}개{c.span.days > 1 ? ` · 비슷한 시기 ${c.span.from} ~ ${c.span.to}` : ""}</span></div>
      <div className="small"><b>닮은 점</b> {joinNames(c.alike) || "두드러진 항목 없음"}</div>
      <div className="small"><b>다른 점</b> {joinNames(c.unlike) || "두드러진 항목 없음"}</div>
      <div className="sim-out">
        {Object.keys(mk).map((k) => { const o = c.outcome[k]; return (
          <div key={k}><span className="muted small">{mk[k].name}</span> {o ? <>당일 <Chg v={o.prev_close} /> · 이후 5일 <Chg v={o.d5} /> · 20일 <Chg v={o.d20} /></> : <span className="muted small">그날 자료 없음</span>}</div>); })}
      </div>
      <button type="button" className="ghost small-btn" aria-label={`${c.date} 현재와 비교`} onClick={() => open(c.date)}>현재와 비교</button>
    </li>
  );
}

/** ③ 과거에는 어떻게 움직였을까 */
function After({ s, cases, count }: { s: Json; cases: Json[]; count: number }) {
  const ids = Object.keys(s.markets);
  const [m, setM] = useState(ids[0]);
  const id = ids.includes(m) ? m : ids[0];
  const mk = s.markets[id], top = mk.top[String(count)] || mk.top["5"];
  const lines = useMemo(() => {
    const ps = cases.map((c) => ({ date: c.date, p: c.paths[id] })).filter((x) => x.p && x.p.mode === "index");
    const at = (p: Json, k: number) => (p.y[k - p.from] as number | undefined);
    const out: Line[] = ps.map((x) => ({ name: x.date, color: REST, width: 1.25, pts: x.p.y.map((y: number, i: number) => [x.p.from + i, y]).filter(([k]: number[]) => k >= 0) }));
    const med: [number, number][] = [];
    for (let k = 0; k <= 20; k++) {
      const v = ps.map((x) => at(x.p, k)).filter((y): y is number => y !== undefined).sort((a, b) => a - b);
      if (v.length === ps.length && v.length) med.push([k, v.length % 2 ? v[(v.length - 1) / 2] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2]);
    }
    if (med.length > 1) out.push({ name: "가운데 값", color: PAST, width: 2.5, pts: med, key: true });
    return out;
  }, [cases, id]);
  const rows = [["open_close", "당일 시가→종가"], ["prev_close", "전일 종가→당일 종가"], ...HS.map(([k, l]) => [k, `이후 ${l}`])].map(([k, l]) => ({ k, l, a: top[k], b: mk.baseline[k] }));
  const few = top.d5.valid < 10;
  return (
    <Card id="sim-after" title={<>과거에는 어떻게 움직였을까 <ConceptButton k="simafter" /> <span className="small muted">평균과 중앙값 <ConceptButton k="simmean" /></span></>} sub={`${s.measure.text} 지난 기록의 집계이며 앞으로의 확률이 아닙니다`} right={<Tabs value={id} options={ids.map((k) => [k, s.markets[k].name] as [string, string])} onChange={setM} />}>
      {few && <div className="notice notice-warn">계산할 수 있는 사례가 {top.d5.valid}개뿐이라 우연의 영향이 큽니다.</div>}
      <PathChart lines={lines} label={`비슷했던 ${cases.length}개 시기 이후 20거래일 ${mk.name} 흐름, 시작점 100`} unit="" legend={[["가운데 값(중앙값)", PAST], ["사례 하나하나", REST]]} />
      <Table rows={rows} rowKey={(x) => x.k} cols={[
        { k: "l", h: "구간" }, { k: "n", h: "사례", num: true, r: (x) => `${x.a.valid}/${x.a.n}` }, { k: "ud", h: "상승·하락·보합", num: true, r: (x) => x.a.valid ? `${x.a.up}·${x.a.down}·${x.a.flat}` : "—" },
        { k: "ur", h: "오른 비율", num: true, r: (x) => x.a.valid ? `${n1(x.a.up_ratio, 0)}%` : "—" }, { k: "med", h: "중앙값", num: true, r: (x) => <Chg v={x.a.median} /> }, { k: "mean", h: "평균", num: true, r: (x) => <Chg v={x.a.mean} /> },
        { k: "mm", h: "최저 ~ 최고", num: true, r: (x) => x.a.valid ? `${chg(x.a.min, "%")} ~ ${chg(x.a.max, "%")}` : "—" },
        { k: "b", h: "보통 날(전체 기간)", num: true, r: (x) => x.b.valid ? <span className="muted">오른 비율 {n1(x.b.up_ratio, 0)}%, 중앙값 {chg(x.b.median, "%")}</span> : "—" }]} />
      <details className="more"><summary>흩어진 정도와 사례별 결과</summary>
        <Table rows={rows} rowKey={(x) => x.k} cols={[{ k: "l", h: "구간" }, { k: "std", h: "표준편차", num: true, r: (x) => x.a.std == null ? "—" : `${n1(x.a.std)}%p` },
          { k: "q10", h: "하위 10%", num: true, r: (x) => <Chg v={x.a.q10} /> }, { k: "q25", h: "하위 25%", num: true, r: (x) => <Chg v={x.a.q25} /> }, { k: "q75", h: "상위 25%", num: true, r: (x) => <Chg v={x.a.q75} /> }, { k: "q90", h: "상위 10%", num: true, r: (x) => <Chg v={x.a.q90} /> }]} />
        <Table rows={cases} rowKey={(c) => c.date} cols={[{ k: "date", h: "날짜" }, ...HS.map(([k, l]) => ({ k, h: l, num: true, r: (c: Json) => <Chg v={c.outcome[id]?.[k]} /> })),
          { k: "u", h: "20일 중 최고", num: true, r: (c) => <Chg v={c.outcome[id]?.max_up} /> }, { k: "d", h: "20일 중 최저", num: true, r: (c) => <Chg v={c.outcome[id]?.max_down} /> }, { k: "m", h: "최대 낙폭", num: true, r: (c) => <Chg v={c.outcome[id]?.mdd} /> }]} />
      </details>
      <p className="muted small">업종지수는 저장된 자료가 없어 빠졌습니다.</p>
    </Card>
  );
}

/** ④ 현재와 과거 비교 */
function Compare({ s, c, cases, setPick, brief }: { s: Json; c: Json; cases: Json[]; setPick: (d: string) => void; brief?: boolean }) {
  const { link } = useSel();
  const ids = Object.keys(s.current_paths).filter((k) => c.paths[k]);
  const [sid, setSid] = useState("IDX.KR.KOSPI");
  const id = ids.includes(sid) ? sid : ids[0];
  useEffect(() => { if (id && id !== sid) setSid(id); }, [id, sid]);
  const a = id ? s.current_paths[id] : null, b = id ? c.paths[id] : null;
  const same = a && b && a.mode === b.mode;
  const pts = (p: Json): [number, number][] => p.y.map((y: number, i: number) => [p.from + i, y]);
  const unit = a?.mode === "bp" ? "bp" : "";
  const cell = (v: Json, x: Json): ReactNode => x.kind === "flow" ? <span className="muted small">방향만 비교</span> : x.mode === "move" ? <><Chg v={v.r5} unit={x.kind === "rate" ? "bp" : "%"} /> / <Chg v={v.r20} unit={x.kind === "rate" ? "bp" : "%"} /></> : null;
  return (
    <div id="sim-compare"><Card title="현재와 과거 비교" sub="0일 이전 20거래일과, 과거 사례에만 있는 이후 20거래일입니다. 현재의 이후는 아직 모르므로 비워 둡니다"
      right={<select aria-label="비교할 과거" value={c.date} onChange={(e) => setPick(e.target.value)}>{cases.map((x) => <option key={x.date} value={x.date}>{x.date} ({n1(x.score, 0)}점)</option>)}</select>}>
      {c.limited.length > 0 && <div className="notice notice-warn">비교 제한: {c.limited.join(", ")}</div>}
      <div className="filters"><label>지표 <select value={id} onChange={(e) => setSid(e.target.value)}>{ids.map((k) => <option key={k} value={k}>{s.current_paths[k].name}</option>)}</select></label>
        <span className="muted small">{a?.mode === "index" ? "0일 = 100" : a?.mode === "bp" ? "0일과의 차이(bp, 100bp = 1%p)" : "0일과의 차이(원값)"}{a && b && ` · 0일은 현재 ${a.date0}, 과거 ${b.date0}`}</span></div>
      {same ? <PathChart lines={[{ name: `과거 ${c.date}`, color: PAST, width: 2, pts: pts(b), key: true }, { name: "현재", color: CUR, width: 2.5, pts: pts(a), key: true }]} unit={unit} emptyAfter="현재의 이후는 아직 없음"
        label={`${a.name} 현재와 ${c.date} 비교`} legend={[["현재", CUR], [`과거 ${c.date}`, PAST]]} />
        : <Empty>{id ? "두 시기의 값 성격이 달라(0 이하 값 포함) 한 그래프로 비교하지 않습니다." : "비교할 자료가 없습니다."}</Empty>}
      <h4>그룹별 닮은 정도 <ConceptButton k="simweight" /></h4>
      <div className="sim-groups">{[...c.groups].sort((x: Json, y: Json) => y.weight - x.weight).map((g: Json) => (
        <div key={g.group}><span>{g.name}</span><span className="sim-bar"><i style={{ width: `${Math.max(1, g.score)}%` }} /></span><b>{n1(g.score, 0)}점</b><span className="muted small">비중 {n1(g.weight, 0)}%</span></div>))}</div>
      <details className="more" open={!brief}><summary>지표별 비교</summary>
        <Table rows={[...c.items].sort((x: Json, y: Json) => y.score - x.score)} rowKey={(x) => x.item} cols={[
          { k: "name", h: "지표" }, { k: "now", h: "현재 5일 / 20일", num: true, r: (x) => cell(x.now, x) ?? n1(x.level_now) }, { k: "then", h: "당시 5일 / 20일", num: true, r: (x) => cell(x.then, x) ?? n1(x.level_then) },
          { k: "gap", h: "20일 차이", num: true, r: (x) => x.mode !== "move" ? (x.level_now != null && x.level_then != null ? n1(x.level_now - x.level_then) : "—") : x.now.r20 == null || x.then.r20 == null ? "—" : `${n1(Math.abs(x.now.r20 - x.then.r20), x.kind === "rate" ? 0 : 1)}${x.kind === "rate" ? "bp" : "%p"}` },
          { k: "score", h: "닮은 정도", num: true, r: (x) => `${n1(x.score, 0)}점` }, { k: "w", h: "비중", num: true, r: (x) => `${n1(x.weight)}%` }]} />
        {c.missing.length > 0 && <p className="muted small">비교에서 빠진 지표: {c.missing.map((x: Json) => `${x.name}(${x.reason})`).join(", ")}</p>}
      </details>
      {c.events.length > 0 && <><h4>당시 주요 사건</h4><ul>{c.events.map((e: Json) => <li key={e.event_id}><Link to={link(`/stories/events?id=${e.event_id}`)}>{e.occurred_date} {e.title}</Link> <span className="muted small">{e.evidence_label}</span></li>)}</ul></>}
    </Card></div>
  );
}

function Basis({ s, st }: { s: Json; st: Json }) {
  return (
    <Card title="계산 기준과 한계">
      <ul className="plain small">{[...s.notes, ...(st?.notes || []).slice(1)].map((x: string) => <li key={x}>{x}</li>)}</ul>
      <details className="more"><summary>빠진 자료</summary>
        <ul className="plain small">{[...(st?.not_available || []).map((x: Json) => `${x.what}: ${x.reason}`), ...s.excluded.map((x: Json) => `${x.name}(비중 ${x.weight}%): ${x.reason}`), ...(st?.excluded || []).map((x: Json) => `${x.name}: ${x.reason}`), s.events_status].map((x: string, i: number) => <li key={i}>{x}</li>)}</ul></details>
      <details className="more"><summary>용어 도움말</summary>
        <KV items={[["유사도", "여러 지표의 최근 1·5·20일 변화, 흔들림, 평균과의 거리, 방향이 얼마나 닮았는지를 0~100점으로 나타낸 값입니다. 관계없는 날끼리도 보통 50~60점은 나옵니다."],
          ["충족률", "원래 정한 비중 가운데 실제로 비교에 쓴 지표의 비중입니다."], ["bp", "금리 단위입니다. 100bp가 1%p입니다."], ["중앙값", "크기순으로 세웠을 때 가운데 값입니다. 한두 번의 큰 움직임에 덜 흔들립니다."],
          ["최대 낙폭", "기간 중 고점에서 가장 많이 내려간 폭입니다."], ["보통 날", "같은 검색 기간의 모든 거래일을 똑같이 계산한 값입니다. 비슷한 날의 결과가 특별한지 견줄 때 씁니다."]]} /></details>
      <details className="more"><summary>계산 방식과 비중</summary>
        <p className="small">주 방식은 {s.algorithm.main}, 보조 방식은 {s.algorithm.aux}입니다. 섞는 비율은 {n1(s.algorithm.mix.w_distance * 100, 0)}:{n1(s.algorithm.mix.w_direction * 100, 0)}:{n1(s.algorithm.mix.w_path * 100, 0)}(거리:방향:경로)입니다.
          최근 {s.conditions.exclude_recent}거래일 제외, 사례 간격 {s.conditions.min_gap || "묶지 않음"}{s.conditions.min_gap ? "거래일" : ""}, 최소 충족률 {s.conditions.min_coverage}%, 버전 {s.algorithm.version}·{s.algorithm.calc}, 자료 버전 {s.data_version}.</p>
        <Table rows={s.weights} rowKey={(g) => g.group} cols={[{ k: "name", h: "그룹" }, { k: "weight", h: "비중", num: true, r: (g) => `${n1(g.weight)}%` }, { k: "items", h: "안에 든 지표", r: (g) => <span className="small">{g.items.map((i: Json) => `${i.name} ${n1(i.weight)}%`).join(", ")}</span> }]} /></details>
      <div className="muted small">출처 {st?.sources?.map((p: string) => <Pill key={p} s={p} />)} NAS 저장 자료로 계산, 외부 전송 없음</div>
    </Card>
  );
}
