// 스마트폰: 시뮬레이션. 종목 실험(/m/experiment)과 일괄 검증(/m/batch). 실행·저장·결과 계산은 PC 화면과 같은 훅(useExperiment·useBatch)이고, 설정·결과·지난 실행을 한 부분씩 본다.
import { useEffect, useState } from "react";
import { useNavigationType } from "react-router-dom";
import { fmt, type Json } from "../api";
import { useSel } from "../ctx";
import { useMeta } from "../hooks";
import { ConceptButton } from "../learn/Concept";
import { BatchCompare, BatchDays, BatchForm, BatchGroups, BatchHead, BatchHistory, BatchNotice, BatchSummary, CASES, TABS, useBatch } from "../pages/Batch";
import { ExpForm, ExpHistory, ExpNotice, ExpReport, useExperiment } from "../pages/Experiment";
import { TradeDetail } from "../pages/SimParts";
import { Empty } from "../ui";
import { Chips, MCard, Pct, Row, Sheet } from "./parts";

type Part = "form" | "result" | "history";
const PARTS: [Part, string][] = [["form", "설정"], ["result", "결과"], ["history", "지난 실행"]];

/** 종목 실험과 일괄 검증 사이를 옮긴다 */
function Kind({ at }: { at: "/experiment" | "/batch" }) {
  const { go } = useSel();
  return <div className="seg m-seg" role="group" aria-label="시뮬레이션 종류">{([["/experiment", "종목 실험"], ["/batch", "일괄 검증"]] as const).map(([p, l]) => <button key={p} type="button" className={p === at ? "on" : ""} aria-pressed={p === at} onClick={() => p !== at && go(p, {}, { replace: true })}>{l}</button>)}</div>;
}

/** 실행하거나 지난 실행을 열면 결과로 넘긴다. 실패하면 그 자리에 둔다(오류는 어느 부분에서나 보인다) */
function usePart(res: unknown): [Part, (p: Part) => void] {
  const [part, setPart] = useState<Part>("form");
  useEffect(() => { if (res) { setPart("result"); window.scrollTo(0, 0); } }, [res]);
  return [part, setPart];
}

/** 거래 목록. 누르면 신호·체결·청산 시점이 아래에서 올라온다. 차트·재생에 다녀오면(뒤로 가기) 보던 거래를 다시 연다 */
function Trades({ rows, all, row, pick, toChart, toReplay }: { rows: Json[]; all: Json[]; row: string | null; pick: (key: string) => void; toChart: (t: Json, at: string) => void; toReplay: (t: Json, at: string) => void }) {
  const meta = useMeta();
  const pop = useNavigationType() === "POP";
  const [open, setOpen] = useState<string | null>(pop && rows.some((t) => t.key === row) ? row : null);
  const [n, setN] = useState(30);
  const cur = all.find((t) => t.key === open);
  const name = (s: string) => meta.data?.symbols?.[s]?.name || s;
  if (!rows.length) return <Empty>거래가 없습니다.</Empty>;
  return (
    <>
      <ul className="m-list">{rows.slice(0, n).map((t) => (
        <Row key={t.key} name={name(t.symbol)} value={t.net === undefined ? <span className="muted">{t.status}</span> : <Pct v={t.ret_net_pct} />} note={t.net === undefined ? undefined : fmt.won(t.net)}
          sub={<>{t.date.slice(5)} · 신호 {t.signal_t}{t.fill_t && ` · 체결 ${t.fill_t}`}{t.exit_t && ` · 청산 ${t.exit_t} ${t.exit_reason || ""}`}</>} onClick={() => { pick(t.key); setOpen(t.key); }} />))}</ul>
      {rows.length > n && <button type="button" className="ghost m-wide" onClick={() => setN(n + 50)}>더 보기 ({n}/{rows.length})</button>}
      {cur && <Sheet title={name(cur.symbol)} close={() => setOpen(null)}><div className="m-stack"><TradeDetail t={cur} onChart={toChart} onReplay={toReplay} /></div></Sheet>}
    </>
  );
}

export function MExperiment() {
  const x = useExperiment();
  const [part, setPart] = usePart(x.res);
  const done = x.res?.status === "완료";
  return (
    <div className="m-col m-stack">
      <Kind at="/experiment" />
      <Chips label="보기" value={part} onChange={setPart} options={PARTS} />
      {part === "form" && <>{x.err && <ExpNotice x={{ ...x, res: true }} />}<ExpForm x={x} /></>}
      {part === "history" && <ExpHistory x={x} />}
      {part === "result" && <>
        <ExpNotice x={x} />
        {done && <><ExpReport x={x} />
          <MCard title={`거래 ${x.trades.length}건`} sub="신호 시각(자료 도착)과 체결 시각(다음 봉 시가)은 다릅니다">
            <Trades key={x.res.exp_id} rows={x.trades} all={x.trades} row={x.view.row} pick={(row) => x.setView({ ...x.view, row })} toChart={x.toChart} toReplay={x.toReplay} />
            {x.res.skipped_days.length > 0 && <p className="small muted">제외한 날: {x.res.skipped_days.map((s: Json) => `${s.date}(${s.reason})`).join(", ")}</p>}
          </MCard></>}
      </>}
    </div>
  );
}

export function MBatch() {
  const x = useBatch();
  const [part, setPart] = usePart(x.res);
  const { res, view, setView, trades } = x;
  const list = { all: trades, row: view.row, pick: (row: string) => setView({ ...view, row }), toChart: x.toChart, toReplay: x.toReplay };
  return (
    <div className="m-col m-stack">
      <Kind at="/batch" />
      <Chips label="보기" value={part} onChange={setPart} options={PARTS} />
      {part === "form" && <>{x.err && <BatchNotice x={{ ...x, res: true }} />}<BatchForm x={x} /></>}
      {part === "history" && <BatchHistory x={x} />}
      {part === "result" && <>
        <BatchNotice x={x} />
        {res?.status === "완료" && <>
          <BatchHead x={x}><Chips label="일괄 검증 보기" value={view.tab} onChange={(tab) => setView({ ...view, tab })} options={TABS} /></BatchHead>
          {view.tab === "summary" && <BatchSummary res={res} />}
          {view.tab === "compare" && <BatchCompare x={x} />}
          {view.tab === "groups" && <BatchGroups res={res} />}
          {view.tab === "cases" && CASES.map(([k, l]) => <MCard key={k} title={l}><Trades key={`${res.run_id}${k}`} {...list} rows={(res.cases?.[k] || []).map((c: Json) => trades.find((t) => t.key === c.key) || c)} /></MCard>)}
          {view.tab === "detail" && <><MCard title={<>거래 {trades.length}건 <ConceptButton k="fill" /></>}><Trades key={res.run_id} {...list} rows={trades} /></MCard><BatchDays res={res} /></>}
        </>}
      </>}
    </div>
  );
}
