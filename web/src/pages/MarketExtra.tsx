// 오늘의 시장에 덧붙이는 두 묶음: 넥스트레이드 장전·장후 시세, 과거 같은 시각과의 비교. 실시간 화면에서만 부른다.
import { fmt, signClass, type Json } from "../api";
import { useApi } from "../hooks";
import { Card, Table } from "../ui";

export const useMarketExtra = (on: boolean) => useApi<Json>(on ? "/api/market/context" : null, { poll: 30000 }).data;

const Pct = ({ v }: { v: number | null }) => <span className={signClass(v)}>{fmt.pct(v)}</span>;

export function ExtCard({ e, onPick }: { e: Json | null | undefined; onPick: (symbol: string) => void }) {
  if (!e) return null;
  const table = (title: string, rows: Json[]) => (
    <div>
      <h4>{title}</h4>
      <Table caption={`${e.label} ${title}`} rowKey={(r) => r.symbol} onRow={(r) => onPick(r.symbol)} rowLabel={(r) => `${r.name} 종목 열기`} empty="해당 종목이 없습니다."
        cols={[
          { k: "name", h: "종목", r: (r) => <b>{r.name}</b> },
          { k: "price", h: "가격", num: true, r: (r) => `${r.price.toLocaleString("ko-KR")}원` },
          { k: "c", h: "등락", num: true, r: (r) => <Pct v={r.change_pct} /> },
          { k: "t", h: "체결", num: true },
        ]} rows={rows.slice(0, 5)} />
    </div>
  );
  return (
    <Card id="market-ext" title={`${e.label} 시세${e.open ? "" : " (끝남)"}`} sub={`${e.date} ${e.window} 넥스트레이드 · ${e.as_of_kst.slice(11, 16)}까지 받음 · 토스 현재가`}>
      <p>{e.basis} 오른 종목 <b className="up">{e.up.toLocaleString()}</b> · 내린 종목 <b className="down">{e.down.toLocaleString()}</b>{e.median_pct != null && <> · 가운데 값 <b><Pct v={e.median_pct} /></b></>} <span className="small muted">(보통주 중 체결이 있던 {e.traded.toLocaleString()}종목)</span></p>
      {e.traded > 0 && <div className="grid g2">{table("많이 오른 종목", e.gainers)}{table("많이 내린 종목", e.losers)}</div>}
      <p className="small muted">순위는 {e.session === "pre" ? "전일" : "오늘"} 거래대금 {fmt.big(e.min_value)}원 이상인 {e.ranked.toLocaleString()}종목에서 뽑았습니다. 정규장보다 거래가 적어 적은 수량으로도 가격이 크게 움직일 수 있습니다.{e.no_base > 0 && ` 기준 종가를 확인하지 못한 ${e.no_base}종목은 뺐습니다.`}</p>
    </Card>
  );
}

const RATIO = new Set(["up30", "above_vwap"]);
const val = (k: string, v: number) => (RATIO.has(k) ? fmt.ratio(v) : fmt.pct(v));

export function PastCard({ p }: { p: Json | null | undefined }) {
  if (!p) return null;
  const s = p.similar;
  return (
    <Card id="market-past" title="과거 같은 시각과 비교" sub={p.status === "ok" ? `${p.t} 기준 · ${p.from}~${p.to} 거래일 ${p.days}일` : undefined}>
      {p.status !== "ok" ? <p className="small muted">{p.message}</p> : <>
        <ul className="past-l">
          {p.features.map((f: Json) => (
            <li key={f.key}>
              <span>{f.name}</span><b>{val(f.key, f.value)}</b>
              <span className="past-bar" aria-hidden><i style={{ left: `${f.higher_than * 100}%` }} /></span>
              <span className="small">과거 {Math.round(f.higher_than * 100)}%의 날보다 높음 <span className="muted">(보통 {val(f.key, f.median)})</span></span>
            </li>
          ))}
        </ul>
        {s && <>
          <h4>이 시각 흐름이 가장 비슷했던 {s.n}일은 그 뒤 어떻게 끝났나</h4>
          <p>{p.t}부터 마감까지 코스피가 오른 날 <b>{s.n}일 중 {s.up}일</b>, 가운데 값 <b><Pct v={s.median} /></b>, 범위 {fmt.pct(s.min)}~{fmt.pct(s.max)}</p>
          <p className="small muted">비교: 전체 {s.all_n}일은 오른 날 {Math.round(s.all_up_ratio * 100)}%, 가운데 값 {fmt.pct(s.all_median)}. 비슷한 날은 {s.used.join("·")}만으로 골랐고, 그 뒤 결과는 고르는 데 쓰지 않았습니다.</p>
          <details className="more small"><summary>가장 비슷한 5일</summary>
            <ul className="plain">{s.days.map((d: Json) => <li key={d.date}>{d.date} · 그 시각 코스피 {fmt.pct(d.idx_pct)} · 마감까지 {fmt.pct(d.to_close)}</li>)}</ul>
          </details>
        </>}
        <p className="small muted">표본이 적어 예측으로 쓸 수 없습니다. 과거 값은 지금 상장된 종목으로 다시 계산했고(상장폐지 종목 빠짐), 오늘 값은 분봉이 최대 10분 늦을 수 있습니다.</p>
      </>}
    </Card>
  );
}
