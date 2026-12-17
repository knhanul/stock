import { useState } from "react";
import { api, fmt, signClass } from "../api";
import { useSel } from "../ctx";
import { useApi } from "../hooks";
import { AnalysisBox, Card, Empty, ErrorBox, Table } from "../ui";
import { SummaryStats, TradesTable } from "./Experiment";

function GroupTable({ g }: { g: Record<string, any> }) {
  const rows = Object.entries(g).map(([k, v]) => ({ k, ...v }));
  if (!rows.length) return <Empty>거래 없음</Empty>;
  return (
    <Table cols={[
      { k: "k", h: "구분" },
      { k: "trades", h: "거래", num: true },
      { k: "win", h: "승률", num: true, r: (r) => fmt.ratio(r.win_rate) },
      { k: "exp", h: "기대값", num: true, r: (r) => <span className={signClass(r.expectancy)}>{fmt.won(r.expectancy)}</span> },
      { k: "tot", h: "순손익", num: true, r: (r) => fmt.won(r.total_net) },
      { k: "s", h: "", r: (r) => (r.small_sample ? <span className="muted small">표본 부족</span> : "") },
    ]} rows={rows} />
  );
}

export function Batch() {
  const { sel, set } = useSel();
  const list = useApi<any[]>("/api/strategies");
  const days: string[] = useApi<any>("/api/context").data?.days || [];
  const hist = useApi<any[]>("/api/batch");
  const sid = sel.sid || "builtin:orb5";
  const [f, setF] = useState({ date_from: "2026-12-01", date_to: "2026-12-17", split_date: "2026-12-11", universe: "candidates" });
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const [showTrades, setShowTrades] = useState(false);

  async function run() {
    setBusy(true);
    setErr(null);
    try {
      const r = await api<any>("/api/batch", { method: "POST", body: { sid, version: sel.v ? Number(sel.v) : undefined, ...f } });
      setRes(r.data);
      hist.reload();
    } catch (e: any) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }
  async function open(id: number) {
    setRes((await api<any>(`/api/batch/${id}`)).data);
  }
  return (
    <div className="grid g-side-left">
      <div className="col side">
        <Card title="일괄 검증 설정" sub="날짜마다 그 시점의 후보만 대상으로 합니다(생존 편향 방지)">
          <div className="form">
            <label>전략
              <select value={sid} onChange={(e) => set({ sid: e.target.value, v: undefined })}>
                {(list.data || []).map((s: any) => <option key={s.strategy_id} value={s.strategy_id}>{s.name} (v{s.latest}, {s.label})</option>)}
              </select>
            </label>
            {(["date_from", "date_to", "split_date"] as const).map((k) => (
              <label key={k}>{k === "date_from" ? "시작일" : k === "date_to" ? "종료일" : "검증 구간 시작일"}
                <select value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })}>{days.map((d) => <option key={d}>{d}</option>)}</select>
              </label>
            ))}
            <label>대상
              <select value={f.universe} onChange={(e) => setF({ ...f, universe: e.target.value })}>
                <option value="candidates">그 시점 후보(권장)</option>
                <option value="all">당일 상장 전 종목</option>
              </select>
            </label>
            <button onClick={run} disabled={busy}>{busy ? "계산 중…" : "일괄 검증 실행"}</button>
          </div>
        </Card>
        <Card title="지난 실행">
          {hist.data?.length ? (
            <Table onRow={(r) => open(r.run_id)} cols={[
              { k: "id", h: "#", r: (r) => r.run_id },
              { k: "s", h: "전략", r: (r) => <span className="small">{r.params.strategy_id} v{r.params.version}</span> },
              { k: "h", h: "해시", r: (r) => <code className="small">{r.result_hash}</code> },
            ]} rows={hist.data} />
          ) : <Empty>없음</Empty>}
        </Card>
      </div>
      <div className="col">
        <ErrorBox error={err} what="일괄 검증" />
        {!res && <Card title="결과"><Empty>왼쪽에서 실행하세요</Empty></Card>}
        {res?.status === "차단" && <Card title="실행 차단"><p>{res.reason}</p><AnalysisBox an={res.analysis} /></Card>}
        {res?.status === "완료" && (
          <>
            <Card title={`결과 ${res.run_id ? `#${res.run_id}` : ""}`} sub={`결과 해시 ${res.result_hash} · ${res.params.strategy_id} v${res.params.version} · 자료 ${res.params.data_version}`}>
              {res.calc?.recalc_needed && <div className="note warn-text" role="status">{res.calc.note}</div>}
              <ul className="small warn-text">{res.warnings.map((w: string) => <li key={w}>{w}</li>)}</ul>
              <div className="grid g2">
                {(["개발", "검증"] as const).map((p) => (
                  <div key={p}>
                    <h4>{p} 구간 {p === "개발" ? `(~${res.params.split_date} 전)` : `(${res.params.split_date}~)`}</h4>
                    <SummaryStats s={res.periods[p]} />
                    {res.periods[p].before_cost && <div className="small muted">비용 전: 승률 {fmt.ratio(res.periods[p].before_cost.win_rate)}, 손익 {fmt.won(res.periods[p].before_cost.total_net)}</div>}
                  </div>
                ))}
              </div>
            </Card>
            <div className="grid g3 groups">
              <Card title="시장 환경별"><GroupTable g={res.by_env} /></Card>
              <Card title="시간대별"><GroupTable g={res.by_time} /></Card>
              <Card title="테마별"><GroupTable g={res.by_theme} /></Card>
            </div>
            <Card title="비교: 사후 선택 편향" sub={res.biased_comparison.label}>
              <SummaryStats s={res.biased_comparison.summary} />
            </Card>
            <Card title="날짜별 후보 수">
              <Table cols={[{ k: "date", h: "날짜" }, { k: "candidates", h: "후보", num: true }, { k: "dropped_during_day", h: "장중 탈락", num: true }, { k: "note", h: "비고" }]} rows={res.candidates_per_day} />
            </Card>
            <Card title={`거래 ${res.trades.length}건`} right={<button className="ghost" onClick={() => setShowTrades(!showTrades)}>{showTrades ? "접기" : "펼치기"}</button>}>
              {showTrades && <TradesTable rows={res.trades} />}
            </Card>
          </>
        )}
      </div>
    </div>
  );
}
