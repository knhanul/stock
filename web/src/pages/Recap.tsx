// 내 기록(/performance, 휴대폰 /m/record): 날짜별로 내 관찰 변화·가상 실험·읽은 개념·한 줄 메모를 모으고, 기법별 가상 실험을 견준다. 저장된 기록만 읽는다.
import { useState } from "react";
import { api, fmt, signClass, type Envelope, type Json } from "../api";
import { useSel } from "../ctx";
import { useApi, useGuest } from "../hooks";
import { PUBLISHED } from "../learn/articles";
import { useShelf } from "../learn/store";
import { kstToday } from "../marketclock";
import { day } from "../storyparts";
import { Card, Empty, ErrorBox, GuestNote, Loading, Pill, Table } from "../ui";

const FROM = { from: "내 기록" };
const dateOf = (ms: number) => new Date(ms + 9 * 3600e3).toISOString().slice(0, 10);

export function Recap() {
  const guest = useGuest();
  return guest ? <Card title="내 기록"><GuestNote>내 기록은 회원마다 따로 저장하므로 로그인이 필요해요.</GuestNote></Card> : <Main />;
}

function Main() {
  const { go } = useSel();
  const q = useApi<Json>("/api/recap?days=30");
  const { shelf } = useShelf();
  const d = q.data;
  if (!d) return q.error ? <ErrorBox error={q.error} what="내 기록" onRetry={q.reload} /> : <Loading />;
  const reads: Record<string, typeof PUBLISHED> = {};
  for (const r of shelf.recent) { const a = PUBLISHED.find((x) => x.id === r.id); if (a) (reads[dateOf(r.at)] ||= []).push(a); }
  const today = kstToday();
  const none = { note: null, watches: [], alerts: [], experiments: [] };
  const dates = [...new Set<string>([today, ...d.days.map((x: Json) => x.date), ...Object.keys(reads)])].sort().reverse();
  const days: Json[] = dates.map((k) => d.days.find((x: Json) => x.date === k) || { date: k, ...none });
  return (
    <div className="col">
      {days.map((x) => {
        const rd = reads[x.date] || [];
        const empty = !x.watches.length && !x.alerts.length && !x.experiments.length && !rd.length;
        return (
          <Card key={x.date} title={x.date === today ? `오늘 · ${day(x.date)}` : `${x.date.slice(0, 4)}년 ${day(x.date)}`}>
            <Note date={x.date} body={x.note} max={d.note_max} saved={q.reload} />
            {empty && <p className="small muted">이날 남은 관찰·실험·읽은 개념이 없습니다.{x.date === today && " 종목을 관찰하거나 가상 실험을 하면 여기에 모입니다."}</p>}
            {x.alerts.length > 0 && <><h4>관찰에서 일어난 일</h4><ul className="plain rc-list">{x.alerts.map((a: Json) => <li key={`${a.watch_id}${a.t}${a.state}`}><button type="button" className="link" onClick={() => go("/story", { mode: "fixed", date: x.date, t: a.t, symbol: a.symbol, sid: a.strategy_id, v: String(a.version) }, FROM)}>{a.t} {a.name}</button> <Pill s={a.state} /> <span className="small muted">{a.strategy_name}</span></li>)}</ul></>}
            {x.watches.length > 0 && <><h4>관찰을 시작한 종목</h4><p>{x.watches.map((w: Json, i: number) => <span key={w.watch_id}>{i > 0 && ", "}{w.active ? <button type="button" className="link" onClick={() => go(`/watch?watch_id=${w.watch_id}`, {}, FROM)}>{w.name}</button> : w.name} <span className="small muted">{w.strategy_name}{!w.active && ", 해제함"}</span></span>)}</p></>}
            {x.experiments.length > 0 && <><h4>가상 실험</h4><ul className="plain rc-list">{x.experiments.map((e: Json) => <li key={e.exp_id}><b>{e.name}</b> <span className="small muted">{e.strategy_name} v{e.version} · {e.date_from}~{e.date_to}</span> {e.trades ? <>거래 {e.trades}건 · 비용 후 <span className={signClass(e.total_net)}>{fmt.won(e.total_net)}</span></> : <span className="muted">거래 없음</span>}</li>)}</ul></>}
            {rd.length > 0 && <><h4>읽은 개념</h4><p>{rd.map((a, i) => <span key={a.id}>{i > 0 && ", "}<button type="button" className="link" onClick={() => go(`/learn/${a.slug}`, {}, FROM)}>{a.title}</button></span>)}</p></>}
          </Card>);
      })}
      <Card title="기법별 가상 실험 모음" sub="최근 가상 실험 100건에서 같은 종목·기간·버전은 마지막 것만 셉니다. 실제 투자 성과가 아닙니다">
        {d.strategies.length === 0 ? <Empty action={<button type="button" className="ghost" onClick={() => go("/experiment", {}, FROM)}>가상 실험 하러 가기</button>}>아직 실행한 가상 실험이 없어 견줄 기록이 없습니다.</Empty> : (
          <Table caption="기법별 가상 실험" rowKey={(r) => `${r.strategy_id}${r.version}`} cols={[
            { k: "n", h: "기법", r: (r) => <><b>{r.strategy_name}</b> <span className="small muted">v{r.version}</span></> },
            { k: "experiments", h: "실험", num: true },
            { k: "trades", h: "거래", num: true, r: (r) => <>{r.trades}{r.trades < 30 && <span className="small muted"> 표본 부족</span>}</> },
            { k: "pm", h: "이익 난 실험", num: true, r: (r) => `${r.plus}개` },
            { k: "mm", h: "손실·본전 실험", num: true, r: (r) => `${r.minus}개` },
            { k: "nt", h: "거래 없음", num: true, r: (r) => `${r.no_trade}개` },
          ]} rows={d.strategies} />)}
        <p className="small muted">거래가 30건보다 적으면 우연의 영향이 커서 어느 기법이 낫다고 말할 수 없습니다.</p>
      </Card>
      <p className="small muted">{d.basis}. 관찰과 가상 실험은 이 서비스에 함께 저장되는 목록이고, 메모는 내 계정에만 보입니다. 읽은 개념은 이 기기에 남은 최근 10편입니다.</p>
    </div>
  );
}

function Note({ date, body, max, saved }: { date: string; body: string | null; max: number; saved: () => void }) {
  const [edit, setEdit] = useState<string | null>(null);
  const [err, setErr] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true); setErr(null);
    try { await api<Envelope<Json>>("/api/recap/note", { method: "POST", body: { date, body: edit } }); setEdit(null); saved(); } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  if (edit === null) return <p className="rc-note">{body ? <>“{body}” </> : <span className="muted">한 줄 메모가 없습니다. </span>}<button type="button" className="link" onClick={() => setEdit(body || "")}>{body ? "고치기" : "메모 쓰기"}</button></p>;
  return (
    <form className="rc-form" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <input autoFocus aria-label={`${date} 한 줄 메모`} maxLength={max} value={edit} placeholder="오늘 배운 것이나 다음에 확인할 것" onChange={(e) => setEdit(e.target.value)} />
      <button type="submit" className="primary" disabled={busy}>{busy ? "저장 중…" : "저장"}</button>
      <button type="button" className="ghost" onClick={() => setEdit(null)}>취소</button>
      <ErrorBox error={err} what="메모 저장" />
    </form>
  );
}
