// 가상 실험: 종목·기법·기간·자금을 먼저, 비용·유동성은 펼치는 설정. 결과는 표본 → 신호·체결·미체결 → 비용 전후 → 최대 손실 → 한계와 근거.
// 거래 행에서 신호·부분 체결·청산 시점의 차트·재생으로 가고, 돌아오면 같은 실험의 같은 행을 다시 선택한다.
import { ConceptButton, ConceptsFor } from "../learn/Concept";
import { useEffect, useState } from "react";
import { api, fmt, signClass } from "../api";
import { useSel } from "../ctx";
import { useApi, useGuest, useViewState } from "../hooks";
import { AnalysisBox, Card, Empty, ErrorBox, GuestNote, KV, Pill, Stat, Table } from "../ui";
import { ReportView, TradeDetail, TradesTable } from "./SimParts";
import { DayOptions } from "../DayOptions";

/** 기법 ID 대신 이름 */
export const stratName = (list: any[] | null | undefined, id: string) => list?.find((s) => s.strategy_id === id)?.name || id;

/** 일괄 검증 등에서 쓰는 짧은 요약(기존 화면 호환). 거래 0~1건은 승률을 보이지 않는다. */
export function SummaryStats({ s }: { s: any }) {
  if (!s || !s.trades) return <Empty>거래 없음(신호가 없거나 체결되지 않음)</Empty>;
  return (
    <div className="stats">
      <Stat label="거래 수" value={s.trades} sub={s.small_sample ? "표본 30건 미만: 결론 내리지 않음" : ""} />
      {s.trades >= 2 && <Stat label="승률(참고)" value={fmt.ratio(s.win_rate)} cls="small" />}
      <Stat label="총 순손익(비용 후)" value={fmt.won(s.total_net)} cls={signClass(s.total_net)} sub={`비용 전 ${fmt.won(s.total_gross)}`} />
      <Stat label="최대 연속 손실" value={`${s.max_consecutive_losses}회`} />
    </div>
  );
}
export { TradesTable };

const DEF = { symbol: "", date_from: "2026-12-01", date_to: "2026-12-17", capital: 10_000_000,
  commission_bps: 1.5, sell_tax_bps: 18, slippage_ticks: 1, latency_bars: 1, max_participation: 0.1, fill_bars: 3 };

/** 가상 실험의 상태와 실행. 휴대폰 화면(m/MSim)과 같이 쓴다 */
export function useExperiment() {
  const guest = useGuest();
  const { sel, set, go, backRow, isLive } = useSel();
  const list = useApi<any[]>("/api/strategies");
  const meta = useApi<any>("/api/meta");
  const cx = useApi<any>("/api/context").data;
  const days = cx?.days || [];
  const hist = useApi<any[]>("/api/experiments");
  const sid = sel.sid || "builtin:orb5";
  const [view, setView] = useViewState<{ expId: number | null; row: string | null; form: typeof DEF }>("experiment", { expId: null, row: null, form: DEF });
  const firstLiveSym = meta.data?.symbols ? (meta.data.symbols["005930"] ? "005930" : Object.keys(meta.data.symbols)[0] || "") : "";
  const defaultSym = isLive ? firstLiveSym : "900402";
  const form = { ...view.form, symbol: (isLive && view.form.symbol === "900402" ? "" : view.form.symbol) || sel.symbol || defaultSym };
  const setForm = (f: typeof DEF) => setView({ ...view, form: f });
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);

  // 돌아왔을 때: 같은 실험을 다시 열고 같은 행 선택
  useEffect(() => {
    if (view.expId && !res) open(view.expId, backRow || view.row, !backRow);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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
      setView({ ...view, form, expId: r.data.exp_id ?? null, row: null });
      hist.reload();
    } catch (e: any) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }
  async function open(id: number, row: string | null = null, onlySame = false) {
    try {
      const r = await api<any>(`/api/experiments/${id}`);
      // 새로 들어온 화면(돌아오기 아님)에서 다른 기법의 지난 결과는 자동으로 열지 않는다
      if (onlySame && r.data.params?.strategy_id !== sid) return;
      setRes(r.data);
      setView({ ...view, expId: id, row });
    } catch (e: any) {
      setErr(e);
    }
  }
  const selRow = view.row;
  const trades: any[] = res?.trades || [];
  const cur = trades.find((t) => t.key === selRow) || null;
  const toChart = (t: any, at: string) => go("/story", { symbol: t.symbol, sid: res.params.strategy_id, v: String(res.params.version), mode: "fixed", date: t.date, t: at }, { from: "가상 실험", row: t.key });
  const toReplay = (t: any, at: string) => go("/replay", { mode: "replay", symbol: t.symbol, sid: res.params.strategy_id, v: String(res.params.version), date: t.date, t: at }, { from: "가상 실험", row: t.key });
  const num = (k: keyof typeof DEF, label: string, step = 1) => (
    <label>{label} <input type="number" step={step} value={form[k] as number} onChange={(e) => setForm({ ...form, [k]: Number(e.target.value) })} /></label>
  );
  const symName = meta.data?.symbols?.[form.symbol]?.name;
  return { guest, sel, set, go, isLive, list, meta, cx, days, hist, sid, view, setView, form, setForm, res, err, busy, run, open, trades, cur, toChart, toReplay, num, symName };
}
type X = ReturnType<typeof useExperiment>;

export function ExpForm({ x }: { x: X }) {
  const { guest, sel, set, isLive, list, cx, days, sid, form, setForm, busy, run, num, symName, meta } = x;
  return (
    <Card title="가상 실험" sub={isLive ? "과거 분봉 기반 가상 손익 검증입니다" : "합성 손익은 기능 확인용입니다"}>
      <div className="form">
        <label>기법
          <select value={sid} onChange={(e) => set({ sid: e.target.value, v: undefined })}>
            {(list.data || []).map((s: any) => <option key={s.strategy_id} value={s.strategy_id}>{s.name} (v{s.latest}, {s.label})</option>)}
          </select>
        </label>
        <ConceptsFor text={(() => { const s = (list.data || []).find((x: any) => x.strategy_id === sid); return s ? `${s.name} ${s.description || ""}` : ""; })()} />
        {sel.v && <div className="small">버전 v{sel.v} 고정</div>}
        <label>종목 <input value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })} aria-describedby="symname" />
          <span id="symname" className="small muted">{symName || (meta.data ? "종목 목록에 없는 코드입니다" : "이름 확인 중")}</span></label>
        <label>시작일 <select value={form.date_from} onChange={(e) => setForm({ ...form, date_from: e.target.value })}><DayOptions days={days} past={cx?.past_days} /></select></label>
        <label>종료일 <select value={form.date_to} onChange={(e) => setForm({ ...form, date_to: e.target.value })}><DayOptions days={days} past={cx?.past_days} /></select></label>
        {num("capital", "거래당 투입 금액(원)", 1_000_000)}
        <details className="more">
          <summary>비용·유동성 가정 (수수료 {form.commission_bps}bp · 매도세 {form.sell_tax_bps}bp · 슬리피지 {form.slippage_ticks}틱 · 참여 {Math.round(form.max_participation * 100)}%)</summary>
          <fieldset><legend>비용 <ConceptButton k="cost" /></legend>
            {num("commission_bps", "수수료(bp, 양방향)", 0.5)}
            {num("sell_tax_bps", "매도세(bp)")}
            {num("slippage_ticks", "슬리피지(틱)")}
          </fieldset>
          <fieldset><legend>체결·유동성 <ConceptButton k="partial" /></legend>
            {num("latency_bars", "체결 지연(봉)")}
            {num("max_participation", "봉 거래량 참여 상한", 0.01)}
            {num("fill_bars", "체결 시도 봉 수")}
          </fieldset>
        </details>
        <button className="primary" onClick={run} disabled={busy || guest} title={guest ? "로그인하면 실행할 수 있어요" : undefined}>{busy ? "계산 중…" : "실험 실행"}</button>
        {guest && <GuestNote>실험 실행은 결과를 저장하고 계산이 길어 로그인한 사용자만 쓸 수 있어요.</GuestNote>}
      </div>
    </Card>
  );
}

export function ExpHistory({ x: { list, hist, view, open } }: { x: X }) {
  return (
    <Card title="지난 실험">
      {hist.data?.length ? (
        <Table caption="지난 실험" rowKey={(r) => String(r.exp_id)} selected={view.expId ? String(view.expId) : undefined} onRow={(r) => open(r.exp_id)}
          rowLabel={(r) => `실험 ${r.exp_id} 열기`} cols={[
            { k: "id", h: "#", r: (r) => r.exp_id },
            { k: "s", h: "기법", r: (r) => <span className="small">{stratName(list.data, r.params.strategy_id)} v{r.params.version}</span> },
            { k: "sym", h: "종목", r: (r) => r.params.symbol },
            { k: "c", h: "", r: (r) => (r.calc?.recalc_needed ? <span className="small warn-text">재계산 필요</span> : "") },
          ]} rows={hist.data} />
      ) : <Empty>아직 실행한 가상 실험이 없습니다. 종목·기법·기간을 고르고 실행하면 여기에 남습니다.</Empty>}
    </Card>
  );
}

/** 오류, 아직 결과 없음, 실행 차단 */
export function ExpNotice({ x: { err, res, go, sid } }: { x: X }) {
  return (
    <>
      <ErrorBox error={err} what="실험" />
      {!res && <Card title="결과"><Empty>종목·기법·기간을 고르고 실행하세요</Empty></Card>}
      {res && res.status === "차단" && (
        <Card title={<>실험 차단 <Pill s="차단" /></>}>
          <p>{res.reason}</p>
          <AnalysisBox an={res.analysis} />
          <button className="ghost" onClick={() => go("/lab", { sid }, { from: "가상 실험" })}>연구소에서 고치기</button>
        </Card>
      )}
    </>
  );
}

export function ExpReport({ x: { res, meta, list } }: { x: X }) {
  return (
    <Card className="hero" title={`결과 ${res.exp_id ? `#${res.exp_id}` : ""} · ${meta.data?.symbols?.[res.params.symbol]?.name ?? res.params.symbol}`}
      sub={`${stratName(list.data, res.params.strategy_id)} v${res.params.version} · ${res.params.date_from} ~ ${res.params.date_to} · 거래당 ${fmt.won(res.params.capital)}`}>
      {res.calc?.recalc_needed && <div className="note warn-text" role="status">{res.calc.note}</div>}
      <ReportView rp={res.report} />
      <details className="small muted"><summary>근거(재현 정보)</summary>
        <KV items={[
          ["조건 해시", res.params.spec_hash], ["결과 해시", `${res.result_hash} (같은 입력이면 같은 해시)`],
          ["자료", `${res.params.data_level} · ${res.params.data_version}`], ["계산 규칙", res.params.calc_version],
        ]} />
        <ul>{res.assumptions.map((a: string) => <li key={a}>{a}</li>)}</ul>
      </details>
    </Card>
  );
}

export function Experiment() {
  const x = useExperiment();
  const { view, setView, res, trades, cur, toChart, toReplay } = x;
  const selRow = view.row;
  return (
    <div className="grid g-side-left">
      <div className="col side">
        <ExpForm x={x} />
        <ExpHistory x={x} />
      </div>
      <div className="col">
        <ExpNotice x={x} />
        {res && res.status === "완료" && (
          <>
            <ExpReport x={x} />
            <div className="grid g-main">
              <Card title={`거래 ${trades.length}건`} sub="신호 시각(자료 도착)과 체결 시각(다음 봉 시가)은 다릅니다">
                {trades.length ? <TradesTable rows={trades} selected={selRow} onSelect={(r) => setView({ ...view, row: r.key })} /> : <Empty>거래 없음 — 이 기간에 신호가 없었습니다</Empty>}
                {res.skipped_days.length > 0 && <div className="small muted">제외한 날: {res.skipped_days.map((s: any) => `${s.date}(${s.reason})`).join(", ")}</div>}
              </Card>
              <div className="col side">
                <TradeDetail t={cur} onChart={toChart} onReplay={toReplay} />
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
