// 수급 분석: 실시간으로 받은 종목의 매수·매도 체결대금 순위. 외국인·기관 일별 방향은 오늘의 시장 이야기에 있다.
import { Link } from "react-router-dom";
import { fmt, signClass, type Json } from "../api";
import { useSel } from "../ctx";
import { useTimed, useViewState } from "../hooks";
import { PriceCell, useQuotes } from "../live";
import { Card, Empty, ErrorBox, Loading, StaleBar, Stat, Table, Tabs } from "../ui";

type Span = "day" | "last";
const signed = (v: number) => <b className={signClass(v)}>{v > 0 ? "+" : ""}{fmt.big(v)}</b>;

export function Flows() {
  const { go, link } = useSel();
  const q = useTimed<Json>("/api/flows");
  const [{ span }, setView] = useViewState<{ span: Span }>("flows", { span: "day" });
  const d = q.data;
  const lists: Json = d?.status === "ok" ? d[span] : { buy: [], sell: [] };
  const quotes = useQuotes([...lists.buy, ...lists.sell].map((r: Json) => r.symbol));
  if (q.error && !d) return <ErrorBox error={q.error} what="수급" onRetry={q.reload} />;
  if (!d) return <Loading />;
  const table = (title: string, rows: Json[]) => (
    <Card title={title}>
      <Table caption={title} rowKey={(r) => r.symbol} onRow={(r) => go("/symbol", { symbol: r.symbol }, { from: "수급 분석", row: r.symbol })} rowLabel={(r) => `${r.name} 종목 열기`}
        empty="해당 종목이 없습니다."
        cols={[
          { k: "name", h: "종목", r: (r) => <><b>{r.name}</b><div className="xs muted w-sub">{r.from_t}~{r.until_t} 체결</div></> },
          { k: "px", h: "현재가", num: true, r: (r) => <PriceCell q={quotes[r.symbol]} /> },
          { k: "net", h: "매수−매도", num: true, r: (r) => signed(span === "day" ? r.net : r.recent) },
          { k: "ratio", h: "매수 비율(오늘)", num: true, r: (r) => fmt.ratio(r.buy_ratio) },
        ]} rows={rows} />
    </Card>
  );
  return (
    <div className="col">
      <StaleBar on={q.stale} />
      <Card title="매수·매도 체결대금" sub="사는 쪽이 먼저 응한 거래(매수 체결)와 파는 쪽이 먼저 응한 거래(매도 체결)의 차이입니다">
        {d.status !== "ok" ? <Empty>{d.message}</Empty> : <>
          <div className="stats">
            <Stat label="매수−매도 합계" value={signed(d.net)} sub={`매수 ${fmt.big(d.buy)} · 매도 ${fmt.big(d.sell)}`} />
            <Stat label={`최근 ${d.recent_min}분`} value={signed(d.recent)} sub={`${d.until_t}까지`} />
            <Stat label="매수가 더 많은 종목" value={`${d.buy_side}개`} sub={`매도가 더 많은 종목 ${d.sell_side}개`} />
          </div>
          <p className="small muted">전 종목이 아니라 키움에서 실시간으로 받은 {d.symbols}종목의 합입니다. 종목마다 받기 시작한 시각이 달라 하루 전체 합계와 다를 수 있습니다.</p>
        </>}
        <p className="small muted">외국인·기관 순매수와는 다른 값입니다. 외국인·기관의 일별 방향은 <Link to={link("/stories")}>오늘의 시장 이야기</Link>의 국내 시장 장면에서 봅니다.</p>
      </Card>
      {d.status === "ok" && <>
        <Tabs<Span> value={span} options={[["day", "오늘 받은 전체"], ["last", `최근 ${d.recent_min}분`]]} onChange={(v) => setView({ span: v })} />
        <div className="grid g2">{table("매수 체결이 더 많은 종목", lists.buy)}{table("매도 체결이 더 많은 종목", lists.sell)}</div>
      </>}
    </div>
  );
}
