// 추세 백테스트(지연 재현): 토스 과거 1분봉으로 장중 추세 지표를 실제 지연(t−15분 분봉 + t 현재가)대로 다시 만들어
// 국면·유동성·추세 조건을 시험한다. 결과는 같은 시각 유동성 통과 전 종목(기준선)과 비교하고 표본 수를 함께 보인다.
import { useEffect, useState } from "react";
import { api, fmt, signClass } from "../api";
import { useApi, useViewState } from "../hooks";
import { Card, Empty, ErrorBox, Loading, Pill, Table } from "../ui";

const REG = ["허용", "주의", "차단", "알 수 없음"];
const HZ: [string, string][] = [["30", "30분 뒤"], ["60", "60분 뒤"], ["close", "장 마감"]];
const CONDS: [string, string, string][] = [
  ["ret30_min", "30분 상승률 ≥ (%)", "1.0"],
  ["rv_min", "평소 같은 시각 대비 거래량 ≥ (배)", "1.5"],
  ["acc_min", "직전 30분 대비 거래 ≥ (배)", "1.5"],
  ["vwap_gap_min", "VWAP 대비 ≥ (%)", "0"],
  ["hod_gap_min", "당일 고점 대비 ≥ (%)", "-1"],
  ["rs_mkt_min", "시장 대비 30분 ≥ (%p)", "0.5"],
  ["rs_theme_min", "가장 강한 소속 테마 대비 ≥ (%p)", "0"],
  ["day_pct_max", "당일 등락률 ≤ (%)", "15"],
];
type Form = Record<string, any>;
const DEF: Form = { delay_min: 15, step_min: 10, start: "09:40", end: "14:30", liq_mn: 30, cost_pct: 0.21, regimes: ["허용", "주의"],
  ret30_min: "1.0", vwap_gap_min: "0", top_n: "", min_ref_days: "", new_high: false, once_per_day: true, date_from: "", date_to: "" };

const pct = (v: number | null | undefined) => <span className={signClass(v)}>{fmt.pct(v, 2)}</span>;

export function TrendLab() {
  const days = useApi<any>("/api/lab/trend-bt/days");
  const [f, setF] = useViewState<Form>("trendlab", DEF);
  const [run, setRun] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const D: string[] = (days.data?.days || []).map((d: any) => d.date);
  useEffect(() => {
    if (!run || run.status !== "running") return;
    const h = setTimeout(async () => {
      try {
        setRun((await api<any>(`/api/lab/trend-bt/${run.id}`)).data);
      } catch (e: any) {
        setErr(e.message);
      }
    }, 800);
    return () => clearTimeout(h);
  }, [run]);
  async function start() {
    setErr(null);
    const body: any = { ...f, liquidity_min: Number(f.liq_mn) * 1e6 };
    delete body.liq_mn;
    for (const k of Object.keys(body)) if (body[k] === "") delete body[k];
    try {
      setRun((await api<any>("/api/lab/trend-bt", { method: "POST", body })).data);
    } catch (e: any) {
      setErr(e.message);
    }
  }
  const set = (k: string, v: any) => setF({ ...f, [k]: v });
  const R = run?.result;
  const from = f.date_from || D[Math.max(0, D.length - 10)] || "";
  const to = f.date_to || D[D.length - 1] || "";
  return (
    <div className="grid g-side-left wide-side">
      <div className="col side">
        <Card title="추세 백테스트(지연 재현)" sub="시점 t 의 지표는 t−지연 분까지의 1분봉과 t 의 현재가로만 계산합니다(실시간 추세와 같은 식)">
          {days.error && <ErrorBox error={days.error} what="기간" onRetry={days.reload} />}
          {!days.data ? <Loading /> : D.length === 0 ? <Empty>토스 1분봉이 아직 없습니다</Empty> : (
            <div className="filters">
              <label>시작일 <select value={from} onChange={(e) => set("date_from", e.target.value)}>{D.map((d) => <option key={d}>{d}</option>)}</select></label>
              <label>끝일 <select value={to} onChange={(e) => set("date_to", e.target.value)}>{D.map((d) => <option key={d}>{d}</option>)}</select></label>
              <label>지연(분) <input type="number" min={10} max={30} value={f.delay_min} onChange={(e) => set("delay_min", Number(e.target.value))} /></label>
              <label>평가 간격(분) <input type="number" min={5} max={60} value={f.step_min} onChange={(e) => set("step_min", Number(e.target.value))} /></label>
              <label>평가 시각 <input value={f.start} size={5} onChange={(e) => set("start", e.target.value)} /> ~ <input value={f.end} size={5} onChange={(e) => set("end", e.target.value)} /></label>
              <label>유동성 하한(분당 백만 원) <input type="number" min={0} value={f.liq_mn} onChange={(e) => set("liq_mn", Number(e.target.value))} /></label>
              <fieldset className="regs"><legend>국면</legend>
                {REG.map((r) => (
                  <label key={r} className="chk"><input type="checkbox" checked={f.regimes.includes(r)}
                    onChange={(e) => set("regimes", e.target.checked ? [...f.regimes, r] : f.regimes.filter((x: string) => x !== r))} /> {r}</label>
                ))}
              </fieldset>
              {CONDS.map(([k, l, ph]) => (
                <label key={k}>{l} <input type="number" step="0.1" placeholder={`예: ${ph}`} value={f[k] ?? ""} onChange={(e) => set(k, e.target.value)} /></label>
              ))}
              <label className="chk"><input type="checkbox" checked={!!f.new_high} onChange={(e) => set("new_high", e.target.checked)} /> 당일 신고가만</label>
              <label>점수 상위 N(시각마다) <input type="number" min={1} placeholder="비우면 조건만" value={f.top_n} onChange={(e) => set("top_n", e.target.value)} /></label>
              <label>과거 일수 ≥ <input type="number" min={0} max={20} placeholder="비우면 제한 없음" value={f.min_ref_days} onChange={(e) => set("min_ref_days", e.target.value)} /></label>
              <label className="chk"><input type="checkbox" checked={!!f.once_per_day} onChange={(e) => set("once_per_day", e.target.checked)} /> 종목당 하루 한 번</label>
              <label>왕복 비용(%) <input type="number" step="0.01" value={f.cost_pct} onChange={(e) => set("cost_pct", Number(e.target.value))} /></label>
              <div className="actions">
                <button className="primary" disabled={run?.status === "running"} onClick={start}>실행</button>
                <button className="ghost" onClick={() => setF(DEF)}>초기화</button>
              </div>
            </div>
          )}
          {err && <div className="note warn-text">{err}</div>}
          <div className="xs muted">진입: 신호 다음 분 봉 종가 · 청산: 30·60분 뒤, 장 마감 정규장 마지막 봉 종가. 거래대금은 종가×거래량 추정. 상장폐지 종목은 없어 결과가 좋게 나올 수 있습니다(생존 편향).</div>
        </Card>
      </div>
      <div className="col">
        {!run && <Card title="결과"><Empty>왼쪽에서 조건을 정하고 실행하세요. 같은 기간·지연·간격·유동성이면 두 번째부터는 바로 나옵니다.</Empty></Card>}
        {run?.status === "running" && <Card title="계산 중"><div>{run.done}/{run.days.length}일 · {run.days[run.done] || ""}</div><Loading /></Card>}
        {run?.status === "error" && <Card title="실패"><div className="warn-text">{run.error}</div></Card>}
        {R && <Result R={R} P={run.params} />}
      </div>
    </div>
  );
}

function Result({ R, P }: { R: any; P: any }) {
  const [more, setMore] = useState(false);
  const samples = [...R.samples].reverse();
  const rows = HZ.map(([k, l]) => ({ k, l, s: R.summary[k], b: R.baseline[k] }));
  return (
    <>
      <Card title={`결과: 신호 ${R.signals.toLocaleString()}건 · 종목 ${R.symbols} · ${R.days}거래일`}
        sub={`${P.date_from}~${P.date_to} · 지연 ${P.delay_min}분 · ${P.start}~${P.end} ${P.step_min}분마다 · 유동성 분당 ${fmt.big(P.liquidity_min)} · 국면 ${(P.regimes || REG).join("·")} · 계산 ${R.seconds}초`}>
        {R.signals === 0 ? <Empty>조건에 맞는 신호가 없습니다</Empty> : (
          <Table caption="수익률 요약" rowKey={(r) => r.k} cols={[
            { k: "l", h: "보유" },
            { k: "n", h: "표본", num: true, r: (r) => r.s.n ?? 0 },
            { k: "avg", h: "평균", num: true, r: (r) => pct(r.s.avg) },
            { k: "med", h: "중앙값", num: true, r: (r) => pct(r.s.median) },
            { k: "win", h: "승률", num: true, r: (r) => fmt.ratio(r.s.win) },
            { k: "net", h: `비용 뒤 평균(−${R.cost_pct}%)`, num: true, r: (r) => pct(r.s.avg_net) },
            { k: "p10", h: "하위 10%", num: true, r: (r) => pct(r.s.p10) },
            { k: "base", h: "기준선 평균(같은 시각 유동성 전 종목)", num: true, r: (r) => <>{pct(r.b.avg)} <span className="xs muted">n={r.b.n}</span></> },
          ]} rows={rows} />
        )}
        <div className="small" style={{ marginTop: 8 }}>
          표본의 과거 일수(평소 대비 거래량·20일 고점 계산용): {Object.entries(R.history_days).map(([k, v]) => `${k} ${v}건`).join(" · ")}
          {R.rv_missing > 0 && <> · 평소 대비 거래량 없음 {R.rv_missing}건(과거 5일 미만)</>}
        </div>
        <div className="xs muted">표본이 적거나(수십 건) 하루에 몰리면 우연일 수 있습니다. 아래 날짜별 표와 함께 보세요.</div>
      </Card>
      {Object.keys(R.by_state).length > 0 && (
        <Card title="국면별" sub="신호 시각의 국면(허용·주의·차단)으로 나눈 60분 뒤·장 마감 결과">
          <Table caption="국면별" rowKey={(r) => r.s} cols={[
            { k: "s", h: "국면", r: (r) => <Pill s={r.s} /> },
            { k: "n", h: "표본", num: true, r: (r) => r.v["60"].n },
            { k: "a60", h: "60분 평균", num: true, r: (r) => pct(r.v["60"].avg) },
            { k: "w60", h: "60분 승률", num: true, r: (r) => fmt.ratio(r.v["60"].win) },
            { k: "ac", h: "마감 평균", num: true, r: (r) => pct(r.v.close.avg) },
          ]} rows={Object.entries(R.by_state).map(([s, v]) => ({ s, v }))} />
        </Card>
      )}
      <Card title="날짜별" sub="그날 토스 분봉이 있는 종목 수(백필 진행 중이면 적음)와 국면 분포">
        <Table caption="날짜별" rowKey={(r) => r.date} cols={[
          { k: "date", h: "날짜" },
          { k: "signals", h: "신호", num: true },
          { k: "a", h: "60분 평균", num: true, r: (r) => pct(r.avg60) },
          { k: "st", h: "국면(평가 시각 수)", r: (r) => <span className="small">{Object.entries(r.states).map(([k, v]) => `${k} ${v}`).join(" · ")}</span> },
          { k: "sym", h: "분봉 종목", num: true, r: (r) => r.symbols_with_bars.toLocaleString() },
          { k: "pd", h: "과거 일수", num: true, r: (r) => r.prev_days },
        ]} rows={R.per_day} />
      </Card>
      <Card title="신호 목록" sub={`최근 ${R.samples.length}건(전체 ${R.signals}건) · 새것부터`}>
        <Table caption="신호 목록" rowKey={(r, i) => `${r.date}${r.t}${r.symbol}${i}`} cols={[
          { k: "d", h: "시각", r: (r) => <span className="small">{r.date.slice(5)} {r.t}</span> },
          { k: "n", h: "종목", r: (r) => <><b>{r.name || r.symbol}</b> <Pill s={r.state} /></> },
          { k: "r30", h: "30분", num: true, r: (r) => pct(r.ret30) },
          { k: "rv", h: "평소 대비", num: true, r: (r) => (r.rv != null ? fmt.x(r.rv) : <span className="muted xs">—({r.ref_days}일)</span>) },
          { k: "f60", h: "60분 뒤", num: true, r: (r) => pct(r.fwd["60"]) },
          { k: "fc", h: "마감", num: true, r: (r) => pct(r.fwd.close) },
        ]} rows={more ? samples : samples.slice(0, 50)} />
        {samples.length > 50 && <button className="ghost" onClick={() => setMore(!more)}>{more ? "접기" : `더 보기(${samples.length}건)`}</button>}
      </Card>
    </>
  );
}
