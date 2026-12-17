import { useState } from "react";
import { api, fmt, signClass } from "../api";
import { useSel } from "../ctx";
import { useApi } from "../hooks";
import { AnalysisBox, Card, Empty, ErrorBox, KV, Pill, Stat, Table } from "../ui";

export function SummaryStats({ s }: { s: any }) {
  if (!s || !s.trades) return <Empty>거래 없음(신호가 없거나 체결되지 않음)</Empty>;
  return (
    <>
      <div className="stats">
        <Stat label="거래 수" value={s.trades} sub={s.small_sample ? "표본 30건 미만: 결론 내리지 않음" : ""} />
        <Stat label="승률" value={fmt.ratio(s.win_rate)} />
        <Stat label="손익비" value={s.payoff_ratio ?? "—"} />
        <Stat label="기대값(건당 순손익)" value={fmt.won(s.expectancy)} cls={signClass(s.expectancy)} />
        <Stat label="총 순손익(비용 후)" value={fmt.won(s.total_net)} cls={signClass(s.total_net)} sub={`비용 전 ${fmt.won(s.total_gross)}`} />
        <Stat label="최대 낙폭" value={fmt.won(s.max_drawdown)} />
        <Stat label="최대 연속 손실" value={`${s.max_consecutive_losses}회`} />
        <Stat label="평균 보유" value={`${s.avg_hold_min}분`} sub={`순서 불명 봉 ${s.ambiguous_bars} · 부분 체결 ${s.partial_fills}`} />
      </div>
    </>
  );
}

export function TradesTable({ rows }: { rows: any[] }) {
  return (
    <Table cols={[
      { k: "date", h: "날짜" },
      { k: "symbol", h: "종목" },
      { k: "sig", h: "신호 시각", r: (r) => r.signal_t },
      { k: "fill", h: "체결 시각", r: (r) => r.fill_t || "—" },
      { k: "qty", h: "수량", num: true, r: (r) => `${fmt.num(r.qty)}${r.qty !== r.qty_wanted ? `/${fmt.num(r.qty_wanted)}` : ""}` },
      { k: "entry", h: "매수가", num: true, r: (r) => fmt.num(r.entry, 1) },
      { k: "exit", h: "청산", r: (r) => `${r.exit_t || "—"} ${r.exit_reason || ""}` },
      { k: "net", h: "순손익", num: true, r: (r) => <span className={signClass(r.net)}>{fmt.won(r.net)}</span> },
      { k: "ret", h: "수익률(비용 후)", num: true, r: (r) => <span className={signClass(r.ret_net_pct)}>{fmt.pct(r.ret_net_pct)}</span> },
      { k: "a30", h: "신호 후 30분", num: true, r: (r) => fmt.pct(r.after_signal_30m_pct) },
      { k: "flags", h: "표시", r: (r) => <span className="small">{[...(r.flags || []), r.alternative ? `낙관적 대안 ${fmt.won(r.alternative.net)}` : ""].filter(Boolean).join(" · ")}</span> },
    ]} rows={rows} />
  );
}

export function Experiment() {
  const { sel, set, go } = useSel();
  const list = useApi<any[]>("/api/strategies");
  const days = useApi<any>("/api/context").data?.days || [];
  const hist = useApi<any[]>("/api/experiments");
  const sid = sel.sid || "builtin:orb5";
  const [form, setForm] = useState({ symbol: sel.symbol || "900402", date_from: "2026-12-01", date_to: "2026-12-17", capital: 10_000_000,
    commission_bps: 1.5, sell_tax_bps: 18, slippage_ticks: 1, latency_bars: 1, max_participation: 0.1, fill_bars: 3 });
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);

  async function run() {
    setBusy(true);
    setErr(null);
    try {
      const r = await api<any>("/api/experiments", { method: "POST", body: {
        sid, version: sel.v ? Number(sel.v) : undefined, symbol: form.symbol, date_from: form.date_from, date_to: form.date_to, capital: form.capital,
        cost: { commission_bps: form.commission_bps, sell_tax_bps: form.sell_tax_bps, slippage_ticks: form.slippage_ticks },
        fill: { latency_bars: form.latency_bars, max_participation: form.max_participation, fill_bars: form.fill_bars },
      } });
      setRes(r.data);
      hist.reload();
    } catch (e: any) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }
  async function open(id: number) {
    const r = await api<any>(`/api/experiments/${id}`);
    setRes(r.data);
  }
  const num = (k: keyof typeof form, step = 1) => (
    <input type="number" step={step} value={form[k] as number} onChange={(e) => setForm({ ...form, [k]: Number(e.target.value) })} />
  );
  return (
    <div className="grid g-side-left">
      <div className="col side">
        <Card title="가상 실험 설정" sub="합성 손익은 기능 확인용입니다">
          <div className="form">
            <label>전략
              <select value={sid} onChange={(e) => set({ sid: e.target.value, v: undefined })}>
                {(list.data || []).map((s: any) => <option key={s.strategy_id} value={s.strategy_id}>{s.name} (v{s.latest}, {s.label})</option>)}
              </select>
            </label>
            {sel.v && <div className="small">버전 v{sel.v} 고정</div>}
            <label>종목 <input value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })} /></label>
            <label>시작일 <select value={form.date_from} onChange={(e) => setForm({ ...form, date_from: e.target.value })}>{days.map((d: string) => <option key={d}>{d}</option>)}</select></label>
            <label>종료일 <select value={form.date_to} onChange={(e) => setForm({ ...form, date_to: e.target.value })}>{days.map((d: string) => <option key={d}>{d}</option>)}</select></label>
            <label>투입 금액(원) {num("capital", 1_000_000)}</label>
            <fieldset><legend>비용 가정</legend>
              <label>수수료(bp, 양방향) {num("commission_bps", 0.5)}</label>
              <label>매도세(bp) {num("sell_tax_bps", 1)}</label>
              <label>슬리피지(틱) {num("slippage_ticks")}</label>
            </fieldset>
            <fieldset><legend>체결 가정</legend>
              <label>체결 지연(봉) {num("latency_bars")}</label>
              <label>봉 거래량 참여 상한 {num("max_participation", 0.01)}</label>
              <label>체결 시도 봉 수 {num("fill_bars")}</label>
            </fieldset>
            <button onClick={run} disabled={busy}>{busy ? "계산 중…" : "실험 실행"}</button>
          </div>
        </Card>
        <Card title="지난 실험">
          {hist.data?.length ? (
            <Table onRow={(r) => open(r.exp_id)} cols={[
              { k: "id", h: "#", r: (r) => r.exp_id },
              { k: "s", h: "전략", r: (r) => <span className="small">{r.params.strategy_id} v{r.params.version}</span> },
              { k: "sym", h: "종목", r: (r) => r.params.symbol },
              { k: "h", h: "결과 해시", r: (r) => <code className="small">{r.result_hash}</code> },
            ]} rows={hist.data} />
          ) : <Empty>없음</Empty>}
        </Card>
      </div>
      <div className="col">
        <ErrorBox error={err} what="실험" />
        {!res && <Card title="결과"><Empty>왼쪽에서 실행하세요</Empty></Card>}
        {res && res.status === "차단" && (
          <Card title={<>실험 차단 <Pill s="차단" /></>}>
            <p>{res.reason}</p>
            <AnalysisBox an={res.analysis} />
            <button className="ghost" onClick={() => go("/lab", { sid })}>연구소에서 고치기</button>
          </Card>
        )}
        {res && res.status === "완료" && (
          <>
            <Card title={`결과 ${res.exp_id ? `#${res.exp_id}` : ""}`} sub={`결과 해시 ${res.result_hash} · 같은 입력이면 같은 해시`}>
              <KV items={[
                ["전략", `${res.params.strategy_id} v${res.params.version} (조건 해시 ${res.params.spec_hash})`],
                ["기간·종목", `${res.params.date_from} ~ ${res.params.date_to} · ${res.params.symbol}`],
                ["자료", `${res.params.data_level} · ${res.params.data_version}`],
              ]} />
              {res.calc?.recalc_needed && <div className="note warn-text" role="status">{res.calc.note}</div>}
              <SummaryStats s={res.summary} />
            </Card>
            <Card title="거래 내역" sub="신호 시각(봉 완성)과 체결 시각(다음 봉 시가)은 다릅니다">
              {res.trades.length ? <TradesTable rows={res.trades} /> : <Empty>거래 없음</Empty>}
              {res.skipped_days.length > 0 && <div className="small muted">제외한 날: {res.skipped_days.map((s: any) => `${s.date}(${s.reason})`).join(", ")}</div>}
            </Card>
            <Card title="가정">
              <ul className="small">{res.assumptions.map((a: string) => <li key={a}>{a}</li>)}</ul>
              <button className="ghost" onClick={() => go("/replay", { mode: "replay", date: res.trades[0]?.date || res.params.date_to, t: res.trades[0]?.signal_t || "09:30", symbol: res.params.symbol })}>첫 거래 시점 재생</button>
            </Card>
          </>
        )}
      </div>
    </div>
  );
}
