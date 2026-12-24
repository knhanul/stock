// 일괄 검증: 요약(개발·검증 구간 분리) · 전략 비교(기준 차이 먼저, 조건 차이) · 시장·시간대별 · 사례 · 상세.
// 거래에서 차트·재생으로 갔다 돌아오면 같은 실행·같은 탭·같은 행을 다시 선택한다.
import { useEffect, useState, type ReactNode } from "react";
import { api, fmt, signClass } from "../api";
import { ConceptButton } from "../learn/Concept";
import { useSel } from "../ctx";
import { useApi, useGuest, useViewState } from "../hooks";
import { AnalysisBox, Card, Empty, ErrorBox, GuestNote, Table } from "../ui";
import { stratName, SummaryStats } from "./Experiment";
import { ReportView, TradeDetail, TradesTable } from "./SimParts";
import { DayOptions } from "../DayOptions";

export type Tab = "summary" | "compare" | "groups" | "cases" | "detail";
export const TABS: [Tab, string][] = [["summary", "요약"], ["compare", "전략 비교"], ["groups", "시장·시간대별"], ["cases", "사례"], ["detail", "상세"]];

function GroupTable({ g, caption }: { g: Record<string, any>; caption: string }) {
  const rows = Object.entries(g).map(([k, v]) => ({ k, ...v }));
  if (!rows.length) return <Empty>이 기간에 거래가 없어 나눠 볼 것이 없습니다.</Empty>;
  return (
    <Table caption={caption} cols={[
      { k: "k", h: "구분" },
      { k: "trades", h: "거래", num: true },
      { k: "tot", h: "비용 후 손익", num: true, r: (r) => <span className={signClass(r.total_net)}>{fmt.won(r.total_net)}</span> },
      { k: "win", h: "승률(참고)", num: true, r: (r) => (r.trades >= 2 ? fmt.ratio(r.win_rate) : "—") },
      { k: "s", h: "", r: (r) => (r.small_sample ? <span className="muted small">표본 부족</span> : "") },
    ]} rows={rows} />
  );
}

/** 일괄 검증의 상태와 실행. 휴대폰 화면(m/MSim)과 같이 쓴다 */
export function useBatch() {
  const guest = useGuest();
  const { sel, set, go, backRow } = useSel();
  const list = useApi<any[]>("/api/strategies");
  const cx = useApi<any>("/api/context").data;
  const days: string[] = cx?.days || [];
  const past: string[] = cx?.past_days || [];
  const hist = useApi<any[]>("/api/batch");
  const sid = sel.sid || "builtin:orb5";
  const sv = useApi<any>(`/api/strategy?sid=${encodeURIComponent(sid)}`);
  const [view, setView] = useViewState<{ runId: number | null; tab: Tab; row: string | null; f: any }>("batch",
    { runId: null, tab: "summary", row: null, f: { date_from: "2026-12-01", date_to: "2026-12-17", split_date: "2026-12-11", universe: "candidates" } });
  const f = view.f;
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const [cmp, setCmp] = useState<any>(null);
  const [other, setOther] = useState<string>("");

  // 기본 기간: 이용 가능한 날 안에서 앞 60%를 개발, 뒤 40%를 검증(겹치지 않게). 저장된 값이 목록에 없을 때만 다시 정한다.
  useEffect(() => {
    if (days.length < 3) return;
    const ok = [f.date_from, f.split_date, f.date_to].every((d: string) => days.includes(d) || past.includes(d));
    if (ok) return;
    const cut = Math.max(1, Math.min(days.length - 1, Math.round(days.length * 0.6)));
    setView({ ...view, f: { ...f, date_from: days[0], split_date: days[cut], date_to: days[days.length - 1] } });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [days.join(",")]);
  useEffect(() => {
    if (view.runId && !res) open(view.runId, backRow || view.row, !backRow);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function runBatch(version?: number): Promise<any> {
    const r = await api<any>("/api/batch", { method: "POST", body: { sid, version: version ?? (sel.v ? Number(sel.v) : undefined), ...f } });
    hist.reload();
    return r.data;
  }
  async function run() {
    setBusy(true);
    setErr(null);
    try {
      const d = await runBatch();
      setRes(d);
      setCmp(null);
      setView({ ...view, runId: d.run_id ?? null, row: null, tab: "summary" });
    } catch (e: any) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }
  async function open(id: number, row: string | null = null, onlySame = false) {
    try {
      const d = (await api<any>(`/api/batch/${id}`)).data;
      if (onlySame && d.params?.strategy_id !== sid) return;
      setRes(d);
      setCmp(null);
      setView({ ...view, runId: id, row });
    } catch (e: any) {
      setErr(e);
    }
  }
  async function compareWith(runB: number) {
    if (!res?.run_id) return;
    setCmp((await api<any>("/api/batch/compare", { method: "POST", body: { run_a: res.run_id, run_b: runB } })).data);
  }
  async function compareVersion(v: number) {
    setBusy(true);
    try {
      const d = await runBatch(v);
      await compareWith(d.run_id);
    } catch (e: any) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }
  const trades: any[] = res?.trades || [];
  const cur = trades.find((t) => t.key === view.row) || null;
  const toChart = (t: any, at: string) => go("/story", { symbol: t.symbol, sid: res.params.strategy_id, v: String(res.params.version), mode: "fixed", date: t.date, t: at }, { from: "일괄 검증", row: t.key });
  const toReplay = (t: any, at: string) => go("/replay", { mode: "replay", symbol: t.symbol, sid: res.params.strategy_id, v: String(res.params.version), date: t.date, t: at }, { from: "일괄 검증", row: t.key });
  const pick = (r: any) => setView({ ...view, row: r.key });
  const versions: number[] = (sv.data?.versions || []).map((x: any) => x.version);
  const splitOk = f.date_from < f.split_date && f.split_date <= f.date_to;

  return { guest, sel, set, list, days, past, hist, sid, view, setView, f, res, err, busy, cmp, other, setOther, run, open, compareWith, compareVersion, trades, cur, toChart, toReplay, pick, versions, splitOk };
}
type X = ReturnType<typeof useBatch>;

export function BatchForm({ x }: { x: X }) {
  const { guest, sel, set, list, days, past, sid, view, setView, f, busy, run, splitOk } = x;
  const span = new Set([...past, ...days].filter((d) => d >= f.date_from && d <= f.date_to)).size;
  return (
    <Card title="일괄 검증" sub="날짜마다 그 시점의 후보만 대상으로 합니다(생존 편향 방지)">
      <div className="form">
        <label>기법
          <select value={sid} onChange={(e) => set({ sid: e.target.value, v: undefined })}>
            {(list.data || []).map((s: any) => <option key={s.strategy_id} value={s.strategy_id}>{s.name} (v{s.latest}, {s.label})</option>)}
          </select>
        </label>
        {sel.v && <div className="small">버전 v{sel.v} 고정</div>}
        {(["date_from", "split_date", "date_to"] as const).map((k) => (
          <label key={k} title={k === "split_date" ? "이 날부터는 조건을 고를 때 보지 않은 날(검증 구간)로만 결과를 봅니다" : undefined}>{k === "date_from" ? "개발 구간 시작일" : k === "date_to" ? "검증 구간 종료일" : "검증 구간 시작일(분리일) ⓘ"}
            <select value={f[k]} onChange={(e) => setView({ ...view, f: { ...f, [k]: e.target.value } })}><DayOptions days={days} past={past} /></select>
          </label>
        ))}
        <div className="small muted">개발 구간에서 조건을 고르고, 분리일 이후 검증 구간(처음 보는 날)에서 같은 조건이 통하는지 확인합니다. 같은 날로 고르고 확인하면 성적이 부풀려집니다. <ConceptButton k="overfit" /></div>
        {!splitOk && <div className="notice notice-warn small" role="alert">기간이 겹칩니다: 개발 시작일 &lt; 분리일 ≤ 검증 종료일이 되게 고르세요.</div>}
        {splitOk && span < 20 && <div className="notice notice-warn small" role="note">고른 기간이 {span}거래일로 짧습니다. 거래가 적으면 우연히 좋거나 나쁘게 나올 수 있어, 이 결과만으로 기법을 판단하기 어렵습니다. <ConceptButton k="winrate" /></div>}
        <label>대상
          <select value={f.universe} onChange={(e) => setView({ ...view, f: { ...f, universe: e.target.value } })}>
            <option value="candidates">그 시점 후보(권장)</option>
            <option value="all">당일 상장 전 종목</option>
          </select>
        </label>
        <button className="primary" onClick={run} disabled={busy || guest || !splitOk} title={guest ? "로그인하면 실행할 수 있어요" : undefined}>{busy ? "계산 중…" : "일괄 검증 실행"}</button>
        {guest && <GuestNote>일괄 검증은 여러 날·여러 종목을 계산해 저장하므로 로그인한 사용자만 쓸 수 있어요.</GuestNote>}
      </div>
    </Card>
  );
}

export function BatchHistory({ x: { list, hist, view, open } }: { x: X }) {
  return (
    <Card title="지난 실행">
      {hist.data?.length ? (
        <Table caption="지난 실행" rowKey={(r) => String(r.run_id)} selected={view.runId ? String(view.runId) : undefined} onRow={(r) => open(r.run_id)}
          rowLabel={(r) => `실행 ${r.run_id} 열기`} cols={[
            { k: "id", h: "#", r: (r) => r.run_id },
            { k: "s", h: "기법", r: (r) => <span className="small">{stratName(list.data, r.params.strategy_id)} v{r.params.version}</span> },
            { k: "p", h: "기간", r: (r) => <span className="small">{r.params.date_from.slice(5)}~{r.params.date_to.slice(5)}</span> },
          ]} rows={hist.data} />
      ) : <Empty>아직 실행한 일괄 검증이 없습니다. 기간을 고르고 실행하면 여기에 남습니다.</Empty>}
    </Card>
  );
}

/** 오류, 아직 결과 없음, 실행 차단 */
export function BatchNotice({ x: { err, res } }: { x: X }) {
  return (
    <>
      <ErrorBox error={err} what="일괄 검증" />
      {!res && <Card title="결과"><Empty>실행하거나 지난 실행을 여세요</Empty></Card>}
      {res?.status === "차단" && <Card title="실행 차단"><p>{res.reason}</p><AnalysisBox an={res.analysis} /></Card>}
    </>
  );
}

export function BatchHead({ x: { res }, children }: { x: X; children: ReactNode }) {
  return (
    <Card className="hero" title={`일괄 검증 ${res.run_id ? `#${res.run_id}` : ""} · ${res.params.strategy_id} v${res.params.version}`}
      sub={`개발 ${res.params.date_from}~${res.params.split_date} 전 · 검증 ${res.params.split_date}~${res.params.date_to} · 자료 ${res.params.data_version}`}>
      {res.calc?.recalc_needed && <div className="note warn-text" role="status">{res.calc.note}</div>}
      {children}
    </Card>
  );
}

export function BatchSummary({ res }: { res: any }) {
  return (
    <>
      <div className="grid g2">
        {(["개발", "검증"] as const).map((p) => (
          <Card key={p} title={`${p} 구간`} sub={p === "개발" ? "기법을 만들고 고칠 때 본 구간" : "고친 뒤 처음 보는 구간(결론은 여기서)"}>
            <ReportView rp={res.period_reports?.[p]} title={`${p} 구간`} help={p === "개발"} />
          </Card>
        ))}
      </div>
      <Card title="주의"><ul className="small warn-text">{res.warnings.map((w: string) => <li key={w}>{w}</li>)}</ul></Card>
    </>
  );
}

export function BatchCompare({ x: { res, hist, sid, busy, cmp, other, setOther, compareWith, compareVersion, versions } }: { x: X }) {
  return (
    <Card title={<>전략 비교 <ConceptButton k="basis" /></>} sub="같은 기준(기간·분리일·대상·비용·자료)일 때만 직접 비교합니다">
      <div className="actions">
        <label className="small">같은 조건으로 다른 버전 실행
          <select value="" onChange={(e) => e.target.value && compareVersion(Number(e.target.value))} aria-label="비교할 버전" disabled={busy}>
            <option value="">버전 고르기…</option>
            {versions.filter((v) => v !== res.params.version || res.params.strategy_id !== sid).map((v) => <option key={v} value={v}>v{v}</option>)}
          </select>
        </label>
        <label className="small">지난 실행과 비교
          <select value={other} onChange={(e) => { setOther(e.target.value); if (e.target.value) compareWith(Number(e.target.value)); }} aria-label="비교할 지난 실행">
            <option value="">실행 고르기…</option>
            {(hist.data || []).filter((r: any) => r.run_id !== res.run_id).map((r: any) => <option key={r.run_id} value={r.run_id}>#{r.run_id} {r.params.strategy_id} v{r.params.version} ({r.params.date_from.slice(5)}~{r.params.date_to.slice(5)})</option>)}
          </select>
        </label>
        {busy && <span className="small muted">계산 중…</span>}
      </div>
      {!cmp ? <Empty>비교할 버전이나 실행을 고르세요</Empty> : <CompareView c={cmp} unknown={BASIS.filter(([k]) => res.params[k] === undefined || res.params[k] === null).map(([, l]) => l)} />}
    </Card>
  );
}

export function BatchGroups({ res }: { res: any }) {
  return (
    <div className="grid g3 groups">
      <Card title={<>시장 환경별 <ConceptButton k="envmix" /></>} sub="장이 끝난 뒤의 지수로 나눈 사후 분류입니다. 변화가 0이거나 지수 자료가 없는 날은 '하락장'에 들어갑니다"><GroupTable g={res.by_env} caption="시장 환경별" /></Card>
      <Card title="시간대별"><GroupTable g={res.by_time} caption="시간대별" /></Card>
      <Card title="테마별"><GroupTable g={res.by_theme} caption="테마별" /></Card>
    </div>
  );
}

export const CASES = [["best", "비용 후 상위"], ["worst", "비용 후 하위"], ["partial", "부분 체결"], ["unfilled", "미체결"]] as const;

export function BatchDays({ res }: { res: any }) {
  return (
    <>
      <Card title="날짜별 후보 수">
        <Table caption="날짜별 후보 수" cols={[{ k: "date", h: "날짜" }, { k: "candidates", h: "후보", num: true }, { k: "dropped_during_day", h: "장중 탈락", num: true }, { k: "note", h: "비고" }]} rows={res.candidates_per_day} />
      </Card>
      <Card title={<>비교: 사후 선택 편향 <ConceptButton k="lookahead" /></>} sub={res.biased_comparison.label}>
        <SummaryStats s={res.biased_comparison.summary} />
      </Card>
    </>
  );
}

export function Batch() {
  const x = useBatch();
  const { view, setView, res, trades, cur, toChart, toReplay, pick } = x;
  return (
    <div className="grid g-side-left">
      <div className="col side">
        <BatchForm x={x} />
        <BatchHistory x={x} />
      </div>
      <div className="col">
        <BatchNotice x={x} />
        {res?.status === "완료" && (
          <>
            <BatchHead x={x}>
              <div className="tabs" role="tablist" aria-label="일괄 검증 보기">
                {TABS.map(([k, l]) => <button key={k} role="tab" aria-selected={view.tab === k} className={view.tab === k ? "on" : ""} onClick={() => setView({ ...view, tab: k })}>{l}</button>)}
              </div>
            </BatchHead>
            {view.tab === "summary" && <BatchSummary res={res} />}
            {view.tab === "compare" && <BatchCompare x={x} />}
            {view.tab === "groups" && <BatchGroups res={res} />}
            {view.tab === "cases" && (
              <div className="grid g-main">
                <Card title="대표 사례" sub="표에서 고르면 오른쪽에서 신호·체결·청산 시점의 차트·재생으로 갈 수 있습니다">
                  {CASES.map(([k, l]) => (
                    <div key={k}>
                      <h4>{l}</h4>
                      {res.cases?.[k]?.length ? <TradesTable caption={l} rows={res.cases[k].map((c: any) => trades.find((t) => t.key === c.key) || c)} selected={view.row} onSelect={pick} /> : <Empty>이 유형에 드는 거래가 이 기간에 없습니다.</Empty>}
                    </div>
                  ))}
                </Card>
                <div className="col side"><TradeDetail t={cur} onChart={toChart} onReplay={toReplay} /></div>
              </div>
            )}
            {view.tab === "detail" && (
              <>
                <div className="grid g-main">
                  <Card title={`거래 ${trades.length}건`}>
                    {trades.length ? <TradesTable rows={trades} selected={view.row} onSelect={pick} /> : <Empty>이 기간에 신호가 체결된 거래가 없습니다. 기간을 늘리거나 대상을 넓혀 보세요.</Empty>}
                  </Card>
                  <div className="col side"><TradeDetail t={cur} onChart={toChart} onReplay={toReplay} /></div>
                </div>
                <BatchDays res={res} />
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}

/** 비교 기준 항목(서버 compare_runs 와 같은 목록) */
const BASIS: [string, string][] = [["date_from", "시작일"], ["date_to", "종료일"], ["split_date", "분리일"], ["universe", "대상"], ["filters", "필터"], ["capital", "투입 금액"], ["cost", "비용"], ["fill", "체결 가정"], ["data_version", "자료 버전"], ["calc_version", "계산 규칙"]];

/** unknown: 이 실행의 기록에 없는 기준. 두 기록에 모두 없으면 차이로 잡히지 않으므로 같다고 하지 않는다 */
function CompareView({ c, unknown }: { c: any; unknown: string[] }) {
  const row = (side: any, p: string) => {
    const r = side.periods?.[p];
    return r ? { signals: r.sample.signals, filled: r.sample.filled, net: r.perf?.net, cost: r.perf?.cost, win: r.perf?.win_rate, note: r.sample.note } : null;
  };
  const rows = (["개발", "검증"] as const).flatMap((p) => [
    { k: `${p}-a`, period: p, who: `A #${c.a.run_id} v${c.a.version}`, ...row(c.a, p) },
    { k: `${p}-b`, period: p, who: `B #${c.b.run_id} v${c.b.version}`, ...row(c.b, p) },
  ]);
  return (
    <div className="compare">
      {c.same_basis && unknown.length > 0
        ? <div className="notice notice-warn" role="status">두 실행의 기록에 {unknown.join("·")} 항목이 없어 같은 기준인지 확인할 수 없습니다. 기록된 나머지 기준은 같습니다</div>
        : <div className={c.same_basis ? "notice notice-ok" : "notice notice-warn"} role="status">{c.basis_note}</div>}
      {c.basis_diff.length > 0 && (
        <Table caption="기준 차이" cols={[{ k: "what", h: "기준" }, { k: "a", h: "A", r: (r) => <code className="small">{JSON.stringify(r.a)}</code> }, { k: "b", h: "B", r: (r) => <code className="small">{JSON.stringify(r.b)}</code> }]} rows={c.basis_diff} />
      )}
      <h4>조건 차이 {c.a.strategy_id !== c.b.strategy_id && <span className="small muted">(다른 기법)</span>}</h4>
      {c.condition_diff?.length ? <Table caption="조건 차이" cols={[{ k: "what", h: "항목" }, { k: "change", h: "변경" }, { k: "before", h: "A" }, { k: "after", h: "B" }]} rows={c.condition_diff} /> : <p className="small muted">조건이 같습니다</p>}
      <h4>구간별 결과(개발·검증 분리)</h4>
      <Table caption="구간별 비교" rowKey={(r) => r.k} cols={[
        { k: "period", h: "구간" }, { k: "who", h: "실행" },
        { k: "signals", h: "신호", num: true }, { k: "filled", h: "체결", num: true },
        { k: "net", h: "비용 후", num: true, r: (r) => (r.net !== undefined ? <span className={signClass(r.net)}>{fmt.won(r.net)}</span> : "—") },
        { k: "cost", h: "비용", num: true, r: (r) => (r.cost !== undefined ? fmt.won(r.cost) : "—") },
        { k: "win", h: "승률(참고)", num: true, r: (r) => (r.win !== null && r.win !== undefined ? fmt.ratio(r.win) : "—") },
        { k: "note", h: "표본", r: (r) => <span className="small muted">{r.note}</span> },
      ]} rows={rows} />
    </div>
  );
}
