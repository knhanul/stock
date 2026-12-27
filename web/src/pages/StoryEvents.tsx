// 시장 사건 기록(/stories/events, STOCK-12·13): 저장된 사건 찾기와 상세. 앞뒤 시장 변화는 버튼을 눌렀을 때만 계산한다(NAS 읽기).
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, qs, type Envelope, type Json } from "../api";
import { ConceptButton } from "../learn/Concept";
import { useSel } from "../ctx";
import { useViewer } from "../SideNav";
import { useApi, useViewState } from "../hooks";
import { Chg, Sources } from "../storyparts";
import { StoryCalendar } from "./StoryCalendar";
import { Card, Empty, ErrorBox, KV, Loading, Pill, Table } from "../ui";

const F0 = { year: "", country: "", category: "", market: "", importance: "", q: "", page: 1 };

export function StoryEvents() {
  const [q] = useSearchParams();
  const id = q.get("id");
  if (q.get("tab") === "calendar" && !id) return <StoryCalendar />;
  return <>{id ? <Detail key={id} id={id} /> : <List />}</>;
}

function List() {
  const { link } = useSel();
  const [f, setF] = useViewState("story-events", F0);
  const [word, setWord] = useState(f.q);
  const r = useApi<Json>(`/api/market-stories/events${qs({ ...f, page: String(f.page) })}`);
  const d = r.data, o = d?.options;
  const up = (p: Partial<typeof F0>) => setF({ ...f, page: 1, ...p });
  const Sel = ({ k, label, opts }: { k: "country" | "category" | "market"; label: string; opts?: Record<string, string> }) => (
    <label>{label} <select value={f[k]} onChange={(e) => up({ [k]: e.target.value })}><option value="">전체</option>{Object.entries(opts || {}).map(([a, b]) => <option key={a} value={a}>{b}</option>)}</select></label>);
  return (
    <div className="story">
    <div className="story-intro"><p className="story-kicker">시장 사건 아카이브</p><h2>시장의 흐름을 바꾼 순간들</h2><p>날짜를 따라 사건을 읽고, 각 기록을 뒷받침하는 출처와 확인 수준을 함께 살펴보세요.</p></div>
    <Card title={<>시장 사건 기록 <ConceptButton k="newscause" /></>} sub="조사해서 저장한 사건입니다. 근거 수준은 실제로 열어 확인한 출처로만 정합니다">
      <p className="small"><Link to={link("/stories/calendar")}>앞으로 있을 일정은 시장 일정에서 봅니다</Link></p>
      <form className="filters" onSubmit={(e) => { e.preventDefault(); up({ q: word }); }}>
        <label>연도 <select value={f.year} onChange={(e) => up({ year: e.target.value })}><option value="">전체</option>{(d?.years || []).map((y: number) => <option key={y} value={y}>{y}</option>)}</select></label>
        {Sel({ k: "country", label: "국가", opts: o?.countries })}{Sel({ k: "category", label: "유형", opts: o?.categories })}{Sel({ k: "market", label: "관련 시장", opts: o?.markets })}
        <label>중요도 <select value={f.importance} onChange={(e) => up({ importance: e.target.value })}><option value="">전체</option>{[5, 4, 3, 2].map((n) => <option key={n} value={n}>{n} 이상</option>)}</select></label>
        <label>찾을 말 <input type="search" value={word} maxLength={60} onChange={(e) => setWord(e.target.value)} /></label>
        <button type="submit">찾기</button>
      </form>
      <ErrorBox error={r.error} what="시장 사건" onRetry={r.reload} />
      {!d ? !r.error && <Loading /> : d.total === 0 ? <Empty>{JSON.stringify(f) === JSON.stringify(F0) ? "아직 저장된 사건이 없습니다. 시장 이야기의 '그때는 무슨 일이 있었나'에서 조사를 요청할 수 있습니다." : "조건에 맞는 사건이 없습니다."}</Empty> : <>
        <p className="muted small">{d.total.toLocaleString()}건</p>
        <ul className="st-evs st-list">{d.items.map((e: Json) => (
          <li key={e.event_id} className="st-ev"><div className="st-ev-t"><span className="muted small">{e.occurred_date} · {e.country_names.join(", ")} · {e.category_name} · 중요도 {e.importance}</span> <Pill s={e.evidence_label} /></div>
            <h4><Link to={link(`/stories/events?id=${e.event_id}`)}>{e.title}</Link></h4><p className="small">{e.facts}</p></li>))}</ul>
        {d.total > d.size && <div className="actions"><button className="ghost" disabled={f.page <= 1} onClick={() => setF({ ...f, page: f.page - 1 })}>이전</button><span className="small">{f.page} / {Math.ceil(d.total / d.size)}</span>
          <button className="ghost" disabled={f.page * d.size >= d.total} onClick={() => setF({ ...f, page: f.page + 1 })}>다음</button></div>}
      </>}
    </Card>
    </div>
  );
}

function Detail({ id }: { id: string }) {
  const { link } = useSel();
  const { member } = useViewer();
  const r = useApi<Json>(`/api/market-stories/events/${encodeURIComponent(id)}`);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const [why, setWhy] = useState("");
  const d = r.data;
  if (!d) return r.error ? <ErrorBox error={r.error} what="시장 사건" onRetry={r.reload} /> : <Loading />;
  const e = d.event;
  const calc = async () => {
    setBusy(true); setErr(null); setWhy("");
    try {
      const x = (await api<Envelope<Json>>(`/api/market-stories/events/${encodeURIComponent(id)}/market`, { method: "POST" })).data;
      if (x.empty) setWhy(x.reason); else r.reload();
    } catch (z) { setErr(z as Error); } finally { setBusy(false); }
  };
  return (
    <div className="story">
      <Link to={link("/stories/events")} className="small">← 사건 목록</Link>
      <Card title={e.title} sub={<>{e.occurred_date}{e.occurred_time && ` ${e.occurred_time.slice(0, 5)} (${e.tz})`} · {e.country_names.join(", ")} · {e.category_name} · 중요도 {e.importance} <Pill s={e.evidence_label} /></>}>
        <h4>{e.confirmed ? "확인된 사실" : "조사된 내용(출처 확인 전)"}</h4><p>{e.facts}</p>
        {e.background && <><h4>배경</h4><p>{e.background}</p></>}
        <div className="st-hind"><h5>해석</h5><KV items={[["시장과의 연결", e.market_link || "—"], ["풀이", e.interpretation || "—"], ["불확실한 점", e.uncertain || "—"]]} /></div>
        {e.aftermath.length > 0 && <><h4>나중에 알려진 일</h4>{e.aftermath.map((a: Json) => <p key={a.date + a.text} className="small"><b>{a.date}</b> {a.text}</p>)}</>}
        <Sources list={e.sources} />
        <p className="muted small">알려진 때: {e.known_basis} · 관련 시장: {e.markets.map((m: Json) => m.name).join(", ") || "—"}</p>
      </Card>
      <Card title="사건 앞뒤 시장 변화" right={member ? <button className="ghost small-btn" disabled={busy} onClick={calc}>{busy ? "계산 중…" : d.market ? "다시 계산" : "계산하기"}</button> : undefined}>
        <ErrorBox error={err} what="시장 변화" />{why && <div className="notice notice-warn" role="status">{why}</div>}
        {d.market ? <><Table rows={d.market.rows} rowKey={(x) => x.series_id} cols={[{ k: "name", h: "지표" }, { k: "day0", h: "0일", r: (x) => x.ok ? x.day0 : <span className="muted small">{x.reason}</span> },
          ...([["before5", "직전 5일"], ["d0", "당일"], ["d5", "5일"], ["d20", "20일"]] as [string, string][]).map(([k, h]) => ({ k, h, num: true, r: (x: Json) => x.ok ? <Chg v={x[k]} unit={x.unit} /> : "—" }))]} />
          <p className="muted small">{d.market.note}</p></> : <Empty>{member ? "저장된 시세로 앞뒤 변화를 계산해 볼 수 있습니다." : "아직 저장된 시장 변화 계산 결과가 없습니다."}</Empty>}
        <Link to={link("/stories/similar")} className="small">과거 유사 시장 보기</Link>
      </Card>
      {(d.stories.length > 0 || d.same_kind.length > 0) && <Card title="이어서 보기">
        {d.stories.length > 0 && <><h4>이 사건이 나오는 이야기</h4><ul>{d.stories.map((s: Json) => <li key={s.story_id}><Link to={link(`/stories?id=${s.story_id}`)}>{s.date} {s.phase_ko}: {s.title}</Link></li>)}</ul></>}
        {d.same_kind.length > 0 && <><h4>같은 유형의 다른 사건</h4><ul>{d.same_kind.map((x: Json) => <li key={x.event_id}><Link to={link(`/stories/events?id=${x.event_id}`)}>{x.occurred_date} {x.title}</Link> <span className="muted small">{x.evidence_label}</span></li>)}</ul></>}
      </Card>}
    </div>
  );
}
