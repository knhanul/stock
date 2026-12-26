// 시장 일정(/stories/calendar, EVENT-01~05): 만기일·휴장·경제 발표·지수 변경. 화면을 열 때 외부 자료를 부르지 않고 서버가 가진 일정만 읽는다.
// 주소: cd=보고 있는 날, view=month, sid=고른 일정. 상단 기준 시각을 따르며 그때 알려지지 않은 일정은 보이지 않는다.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { qs, type ApiError, type Json } from "../api";
import { useSel } from "../ctx";
import { useApi, useNarrow, useViewState } from "../hooks";
import { ConceptButton } from "../learn/Concept";
import type { ConceptKey } from "../learn/registry";
import { day } from "../storyparts";
import { Card, Empty, ErrorBox, KV, Loading, Table } from "../ui";

const WD = ["월", "화", "수", "목", "금", "토", "일"];
const MK: Record<string, string> = { KR: "한국", US: "미국", JP: "일본", GL: "세계" };
const TERM: Record<string, ConceptKey> = { 만기: "expiry", 동시만기: "jointexpiry" };
const F0 = { market: "", kind: "", weekly: false };
const iso = (t: number) => new Date(t).toISOString().slice(0, 10);
const ms = (d: string) => Date.parse(`${d}T00:00:00Z`);
const plus = (d: string, n: number) => iso(ms(d) + n * 86400e3);
const wd = (d: string) => (new Date(ms(d)).getUTCDay() + 6) % 7;
const todayKst = () => iso(Date.now() + 9 * 3600e3);
const monthPlus = (d: string, n: number) => iso(Date.UTC(Number(d.slice(0, 4)), Number(d.slice(5, 7)) - 1 + n, 1));
const full = (d: string) => `${day(d)} ${WD[wd(d)]}요일`;
export const dday = (n: number) => (n === 0 ? "오늘" : n > 0 ? `${n}일 뒤` : `${-n}일 전`);

/** 확실한 정도. 색만으로 구분하지 않게 기호와 글자를 함께 쓴다 */
export function Sure({ k, ko }: { k: string; ko: string }) {
  return <span className={`ev-sure s-${k}`}><i aria-hidden>{k === "official" ? "✓" : k === "rule" ? "=" : "?"}</i>{ko}</span>;
}

export function StoryCalendar() {
  return <><Main /></>;
}

/** 이 일정이 열리는 주소 */
export const eventPath = (sid: string, date?: string) => `/stories/calendar?${new URLSearchParams({ sid, ...(date ? { cd: date } : {}) })}`;

function Main() {
  const { sel } = useSel();
  const [q, setQ] = useSearchParams();
  const narrow = useNarrow();
  const fixed = sel.mode !== "live" ? { date: sel.date, t: sel.t } : {};
  const now = (sel.mode !== "live" && sel.date) || todayKst();
  const cd = /^\d{4}-\d{2}-\d{2}$/.test(q.get("cd") || "") ? q.get("cd")! : now;
  const month = q.get("view") === "month", sid = q.get("sid");
  const [f, setF] = useViewState("story-calendar", F0);
  const [a, b] = month ? [`${cd.slice(0, 7)}-01`, plus(monthPlus(cd, 1), -1)] : [plus(cd, -wd(cd)), plus(cd, 6 - wd(cd))];
  const r = useApi<Json>(`/api/market-stories/calendar${qs({ start: a, end: b, ...fixed })}`);
  const y = useRef(0);
  const put = (p: Record<string, string | null>, replace = false) => {
    const n = new URLSearchParams(q);
    for (const [k, v] of Object.entries(p)) if (v) n.set(k, v); else n.delete(k);
    setQ(n, { replace });
  };
  const open = (x: Json) => { y.current = window.scrollY; put({ sid: x.sid, cd: x.date < a ? cd : x.date > b ? cd : x.date }); };
  // 휴대폰: 자세히는 화면 전체로 열고, 닫으면 보던 자리로 돌아온다
  const cover = narrow && !!sid;
  useEffect(() => { if (narrow) window.scrollTo(0, cover ? 0 : y.current); }, [cover]); // eslint-disable-line react-hooks/exhaustive-deps
  if (r.error && (r.error as ApiError).status === 404) return <Empty>시장 일정 기능이 꺼져 있습니다.</Empty>;
  const d = r.data;
  const its: Json[] = (d?.items || []).filter((x: Json) => (!f.market || x.market === f.market) && (!f.kind || x.kind === f.kind));
  const step = (n: number) => put({ cd: month ? monthPlus(cd, n) : plus(cd, 7 * n), sid: null });
  const detail = sid && <Detail key={sid} sid={sid} fixed={fixed} open={(s, dt) => put({ sid: s, cd: dt })} close={() => put({ sid: null })} narrow={narrow} />;
  if (cover) return <div className="story">{detail}</div>;
  const filtered = !!(f.market || f.kind);

  return (
    <div className="story">
      <div className="ev-bar">
        <span className="seg" role="group" aria-label="보는 방법">
          <button type="button" className={month ? "" : "on"} aria-pressed={!month} onClick={() => put({ view: null })}>주간</button>
          <button type="button" className={month ? "on" : ""} aria-pressed={month} onClick={() => put({ view: "month" })}>월간</button></span>
        <button type="button" className="ghost small-btn" aria-label={month ? "이전 달" : "이전 주"} onClick={() => step(-1)}>‹</button>
        <b>{month ? `${cd.slice(0, 4)}년 ${Number(cd.slice(5, 7))}월` : `${a.slice(0, 4)}년 ${day(a)} ~ ${day(b)}`}</b>
        <button type="button" className="ghost small-btn" aria-label={month ? "다음 달" : "다음 주"} onClick={() => step(1)}>›</button>
        <button type="button" className="ghost small-btn" onClick={() => put({ cd: null, sid: null })}>오늘로</button>
        <input type="date" aria-label="날짜로 이동" value={cd} onChange={(e) => e.target.value && put({ cd: e.target.value, sid: null })} />
      </div>
      <div className="ev-bar">
        <span className="chips" role="group" aria-label="나라">{[["", "모든 나라"], ["KR", "한국"], ["US", "미국"]].map(([k, l]) => <button key={k} type="button" className={`chip ${f.market === k ? "on" : ""}`} aria-pressed={f.market === k} onClick={() => setF({ ...f, market: k })}>{l}</button>)}</span>
        <span className="chips" role="group" aria-label="종류">{[["", "모든 종류"], ...Object.entries((d?.groups || {}) as Record<string, string>)].map(([k, l]) => <button key={k} type="button" className={`chip ${f.kind === k ? "on" : ""}`} aria-pressed={f.kind === k} onClick={() => setF({ ...f, kind: k })}>{l}</button>)}</span>
      </div>
      <ErrorBox error={r.error} what="시장 일정" onRetry={r.reload} />
      {!d ? !r.error && <Loading /> : <>
        {d.fixed && <div className="notice notice-muted">{d.as_of_kst}에 알 수 있던 일정만 보여 드립니다.</div>}
        {d.freshness.state === "stale" && <div className="notice notice-warn" role="status"><b>갱신 지연</b> {d.freshness.text} 마지막 확인 {d.freshness.last_ok_kst}</div>}
        {d.calendar_unknown.length > 0 && <div className="notice notice-warn" role="status"><b>달력 미확인</b> {day(d.calendar_unknown[0])}부터의 휴장일이 아직 공식으로 나오지 않아 이 기간의 만기일은 바뀔 수 있습니다.</div>}
        <div className={sid ? "ev-two" : ""}>
          <div>
            {its.length === 0 && <Empty>{filtered ? "고른 조건에 맞는 일정이 없습니다." : "확인된 일정이 없습니다."}{d.next && <> 다음 주요 일정은 {day(d.next.date)} {d.next.title}입니다({dday(d.next.dday)}). <button type="button" className="link" onClick={() => put({ sid: d.next.sid, cd: d.next.date })}>열어 보기</button></>}</Empty>}
            {month ? <Month d={d} its={its} cd={cd} pick={(x) => put({ cd: x, sid: null })} narrow={narrow} /> : null}
            {(month ? d.days.filter((x: Json) => x.date === cd) : d.days).map((g: Json) => <DayRow key={g.date} g={g} today={d.today} its={its.filter((x) => at(x, g.date))} sid={sid} open={open} weekly={f.weekly} setWeekly={(v) => setF({ ...f, weekly: v })} />)}
            <p className="muted small">{d.note} 시각은 한국 시각입니다. 미국 증시 휴장과 조기 폐장은 미국 현지 날짜에 표시합니다.{d.freshness.last_ok_kst ? ` 공식 일정 마지막 확인 ${d.freshness.last_ok_kst}.` : ` ${d.freshness.text || ""}`}</p>
          </div>
          {detail && <aside className="ev-side">{detail}</aside>}
        </div>
      </>}
    </div>
  );
}

const closeDay = (x: Json): string => x.date_kst || x.date;
const overnightClose = (x: Json) => x.type === "early_us" && !!x.time_kst && !!x.date_kst && x.date_kst !== x.date;
const closeLabel = (x: Json) => `한국 시각 ${day(closeDay(x))} ${x.time_kst} 마감`;

const at = (x: Json, d: string) => x.date === d || (x.end_date && x.date < d && x.end_date >= d);
const SES: Record<string, string> = { closed: "국내 휴장", unknown: "달력 미확인" };

function DayRow({ g, today, its, sid, open, weekly, setWeekly }: { g: Json; today: string; its: Json[]; sid: string | null; open: (x: Json) => void; weekly: boolean; setWeekly: (v: boolean) => void }) {
  const main = its.filter((x) => !x.minor || x.sid === sid), minor = its.filter((x) => x.minor && x.sid !== sid);
  return (
    <section className={`ev-day ${g.date === today ? "today" : ""} ${g.session === "closed" ? "off" : ""}`} aria-label={full(g.date)}>
      <h3><b>{Number(g.date.slice(8))}</b> {WD[g.weekday]}{g.date === today && <span className="ev-now">오늘</span>}{g.weekday < 5 && g.session === "closed" && <span className="muted small">{SES.closed}</span>}</h3>
      <div>
        {main.map((x) => <Item key={x.sid} x={x} on={x.sid === sid} open={open} />)}
        {minor.length > 0 && (weekly ? minor.map((x) => <Item key={x.sid} x={x} on={false} open={open} />) : null)}
        {minor.length > 0 && <button type="button" className="link small" aria-expanded={weekly} onClick={() => setWeekly(!weekly)}>{weekly ? "매주 있는 일정 접기" : `매주 있는 일정 ${minor.length}건 보기(${minor[0].title}${minor.length > 1 ? " 등" : ""})`}</button>}
        {its.length === 0 && <span className="muted small">{g.session === "unknown" ? "달력을 아직 확인하지 못했습니다" : "확인된 일정 없음"}</span>}
      </div>
    </section>
  );
}

function Item({ x, on, open }: { x: Json; on: boolean; open: (x: Json) => void }) {
  return (
    <button type="button" className={`ev-item g-${x.kind} ${on ? "on" : ""} ${x.state === "cancelled" ? "gone" : ""}`} aria-pressed={on} onClick={() => open(x)}>
      <span className={`ev-t${overnightClose(x) ? " ev-t-next" : ""}`}>{overnightClose(x) ? <><span>익일</span><span>{x.time_kst}</span></> : x.time_kst || "종일"}</span>
      <span className="ev-m"><b>{x.title}</b>{x.importance >= 4 && <span className="ev-key">주요</span>}{overnightClose(x) && <span className="small">{closeLabel(x)}</span>}<span className="muted small">{MK[x.market] || x.market} · {x.kind_ko}{x.end_date ? ` · ${day(x.end_date)}까지` : ""}{["cancelled", "postponed", "passed"].includes(x.state) ? ` · ${x.state_ko}` : ""}</span></span>
      <Sure k={x.confidence} ko={x.confidence_ko} />
    </button>
  );
}

function Month({ d, its, cd, pick, narrow }: { d: Json; its: Json[]; cd: string; pick: (d: string) => void; narrow: boolean }) {
  return (
    <div className="st-cal ev-cal" role="group" aria-label={`${cd.slice(0, 7)} 달력`}>
      {WD.map((w) => <b key={w} className="small muted">{w}</b>)}
      {Array.from({ length: d.days[0].weekday }, (_, i) => <span key={`b${i}`} />)}
      {d.days.map((g: Json) => {
        const x = its.filter((i) => at(i, g.date) && !i.minor).sort((p, q) => q.importance - p.importance);
        return (
          <button key={g.date} type="button" aria-pressed={g.date === cd} aria-label={`${full(g.date)}, ${x.length ? x.map((i) => i.title).join(", ") : "확인된 일정 없음"}${SES[g.session] ? `, ${SES[g.session]}` : ""}`}
            className={`${x.some((i) => i.importance >= 4) ? "has" : ""} ${g.date === cd ? "on" : ""} ${g.session === "closed" ? "off" : ""} ${g.date === d.today ? "now" : ""}`} onClick={() => pick(g.date)}>
            <span>{Number(g.date.slice(8))}</span>
            {narrow ? <small>{x.length ? `${x.length}건` : g.session === "unknown" ? "?" : ""}</small> : <>{x.slice(0, 2).map((i) => <small key={i.sid} className="ev-one">{i.title}</small>)}{x.length > 2 && <small>외 {x.length - 2}건</small>}</>}
          </button>);
      })}
    </div>
  );
}

// ------------------------------------------------------------------ 자세히
function Detail({ sid, fixed, open, close, narrow }: { sid: string; fixed: Json; open: (sid: string, date: string) => void; close: () => void; narrow: boolean }) {
  const { link } = useSel();
  const r = useApi<Json>(`/api/market-stories/calendar/detail${qs({ sid, ...fixed })}`);
  const d = r.data;
  const back = <button type="button" className="ghost small-btn" onClick={close}>{narrow ? "← 일정 목록" : "닫기"}</button>;
  if (!d) return r.error ? <Card title="일정 자세히" right={back}><ErrorBox error={r.error} what="일정" onRetry={r.reload} /></Card> : <Loading />;
  const x = d.item, open2 = d.kr_session, term = TERM[x.concept_key];
  return (
    <Card title={<>{x.title} {term && <ConceptButton k={term} />}</>} sub={<><Sure k={x.confidence} ko={x.confidence_ko} /> {x.state_ko} · {dday(x.dday)}{d.gap_sessions != null && ` · 국내 거래일로 ${d.gap_sessions}일`}</>} right={back}>
      {x.line && <p className="ev-lead">{x.line}</p>}
      {d.easy && <p>{d.easy}</p>}
      <KV items={[
        ...(overnightClose(x) ? [["미국 거래일", `${x.date.slice(0, 4)}년 ${full(x.date)}`] as [string, ReactNode]] : []),
        ["한국 시각", `${closeDay(x).slice(0, 4)}년 ${full(closeDay(x))}${x.time_kst ? ` ${x.time_kst}` : ""}${x.end_date ? ` ~ ${day(x.end_date)}` : ""}${x.type === "early_us" && x.time_kst ? " (조기 마감)" : ""}`],
        ...(d.local_time ? [["현지 시각", d.local_time] as [string, ReactNode]] : []),
        ...(open2 ? [["국내 장에 처음 반영되는 날", `${full(open2.date)}${open2.same_day ? "(당일)" : ""}${open2.sure ? "" : " · 달력 미확인"}`] as [string, ReactNode]] : []),
        ...(x.nominal_date && x.nominal_date !== x.local_date ? [["원래 날짜", `${day(x.nominal_date)}이 휴장이라 앞당겨졌습니다`] as [string, ReactNode]] : []),
        ...(x.components?.length ? [["함께 있는 일정", x.components.join(", ")] as [string, ReactNode]] : []),
        ...(d.tags.length ? [["그날의 이름표", d.tags.map((t: Json) => t.label + (t.sure ? "" : "(미확인)")).join(", ")] as [string, ReactNode]] : []),
        ["근거", <>{d.basis} {x.source_url && <a href={x.source_url} target="_blank" rel="noopener noreferrer nofollow">{x.source_name}</a>}</>],
      ]} />
      {x.note && !(overnightClose(x) && d.local_time) && <p className="small">{x.note}</p>}
      {d.stats_type && <Stats type={d.stats_type} day={x.date} fixed={fixed} open={open} />}
      <h4>이어서 보기</h4>
      <ul className="ev-links">
        {d.past && d.is_session && <><li><Link to={link(`/stories?${new URLSearchParams({ sd: closeDay(x), sp: "post" })}`)}>{day(closeDay(x))} 장후 이야기</Link></li>
          <li><Link to={link("/market", { mode: "fixed", date: closeDay(x), t: "15:30" })}>{day(closeDay(x))} 시장 현황(장 마감 기준)</Link></li></>}
        {x.event_id && <li><Link to={link(`/stories/events?id=${x.event_id}`)}>이 일정의 사건 기록</Link></li>}
        {d.previous && <li><button type="button" className="link" onClick={() => open(d.previous.sid, d.previous.date)}>지난번: {d.previous.date} {d.previous.title}</button></li>}
        {d.next && <li><button type="button" className="link" onClick={() => open(d.next.sid, d.next.date)}>다음번: {d.next.date} {d.next.title}</button></li>}
        {x.kind === "expiry" && <li><Link to={link("/learn/expiry-day-closing-orders")}>배우기: 악재가 없었는데 왜 장 끝에 주문이 몰렸을까?</Link></li>}
      </ul>
      {x.kind === "expiry" && <div className="cb-line small muted">용어 설명 롤오버 <ConceptButton k="rollover" /> 헤지 <ConceptButton k="hedge" /> 종가 단일가 <ConceptButton k="closeauction" /></div>}
      {d.history.length > 0 && <details className="more"><summary>바뀐 기록 {d.history.length}건</summary>
        <Table rows={d.history} rowKey={(h) => String(h.revision)} cols={[{ k: "known_kst", h: "알려진 날" }, { k: "date", h: "일정 날짜" }, { k: "status_ko", h: "상태" }, { k: "confidence_ko", h: "확인" }, { k: "source", h: "출처" }]} /></details>}
    </Card>
  );
}

const p2 = (v: number | null | undefined, sign = false) => (v == null ? "—" : `${sign && v > 0 ? "+" : ""}${v.toFixed(2)}%`);

/** 만기일에 장 끝의 움직임이 평소보다 컸는가? 서버가 그 시점까지의 자료로 계산한 값만 보여 준다 */
function Stats({ type, day: dt, fixed, open }: { type: string; day: string; fixed: Json; open: (sid: string, date: string) => void }) {
  const [v, setV] = useViewState("expiry-stats", { index: "KOSPI", years: 5 });
  const r = useApi<Json>(`/api/market-stories/calendar/stats${qs({ type, index: v.index, years: String(v.years), day: dt, ...fixed })}`);
  const s = r.data;
  const m = s?.metrics?.[0];
  return (
    <section className="ev-stats">
      <h4>만기일에 장 끝의 움직임이 평소보다 컸는가?</h4>
      <div className="ev-bar">
        <label className="small">지수 <select value={v.index} onChange={(e) => setV({ ...v, index: e.target.value })}><option value="KOSPI">코스피(참고 지수)</option><option value="KOSDAQ">코스닥(따로 보기)</option></select></label>
        <span className="seg" role="group" aria-label="비교 기간">{[1, 3, 5, 10].map((n) => <button key={n} type="button" className={v.years === n ? "on" : ""} aria-pressed={v.years === n} onClick={() => setV({ ...v, years: n })}>{n}년</button>)}</span>
      </div>
      <ErrorBox error={r.error} what="만기일 비교" onRetry={r.reload} />
      {!s ? !r.error && <Loading /> : s.empty ? <p className="muted">{s.reason}</p> : <>
        {s.lines.map((x: string) => <p key={x} className="st-line">{x}</p>)}
        {s.nearest && <p className="small">장 끝 자료가 있는 가장 가까운 사례: <button type="button" className="link" onClick={() => open(s.nearest.sid, s.nearest.date)}>{s.nearest.date} {s.nearest.title}</button></p>}
        {m?.enough && <Ranges m={m} />}
        <div className="muted small">비교한 날: {s.versus}</div>
        <details className="more"><summary>숫자 자세히 보기</summary>
          <Table rows={s.metrics} rowKey={(x) => x.key} cols={[{ k: "name", h: "항목" }, ...(["expiry", "normal"] as const).map((k) => ({ k, h: k === "expiry" ? "지난 만기일" : "비교한 날", num: true, r: (x: Json) => x[k].n ? <>{p2(x[k].median)}<div className="muted small">{p2(x[k].q25)}~{p2(x[k].q75)} · {x[k].n}번</div></> : "자료 없음" })),
            { k: "today", h: "이날", num: true, r: (x) => p2(x.today) }]} />
          <p className="small muted">큰 숫자는 중간값, 아래는 가운데 절반의 범위와 센 횟수입니다. 어느 한쪽이 {s.min_n}번보다 적으면 크다·작다를 말하지 않습니다.</p>
          {s.metrics.some((x: Json) => x.missing.expiry + x.missing.normal > 0) && <p className="small">자료가 빠져 세지 않은 날: {s.metrics.filter((x: Json) => x.missing.expiry + x.missing.normal > 0).map((x: Json) => `${x.name} 만기일 ${x.missing.expiry}번·비교한 날 ${x.missing.normal}번`).join(", ")}</p>}
          {s.excluded.length > 0 && <p className="small">조건이 달라 뺀 날: {s.excluded.map((x: Json) => `${x.reason} ${x.n}일`).join(", ")}</p>}
          <p className="small muted">{s.range && `하루 자료 ${s.range.from} ~ ${s.range.to}. `}{s.minute_range && `장 끝 1분 자료 ${s.minute_range.from} ~ ${s.minute_range.to}. `}{s.reference_note} {s.fixed && `${s.as_of_kst}까지의 자료만 썼습니다.`}</p>
        </details>
      </>}
    </section>
  );
}

/** 가운데 절반(막대)·중간값(굵은 줄)·이날(점) */
function Ranges({ m }: { m: Json }) {
  const max = Math.max(m.expiry.q75, m.normal.q75, m.today || 0) * 1.1 || 1, x = (v: number) => 92 + (v / max) * 330;
  const row = (o: Json, y: number, c: string, name: string) => <g><text x={0} y={y + 5} className="lab-ax strong">{name}</text><line x1={92} x2={422} y1={y} y2={y} stroke="#e3e7ee" /><rect x={x(o.q25)} width={Math.max(2, x(o.q75) - x(o.q25))} y={y - 8} height={16} rx={4} fill={c} opacity={.28} /><line x1={x(o.median)} x2={x(o.median)} y1={y - 11} y2={y + 11} stroke={c} strokeWidth={3} /><text x={x(o.median)} y={y - 15} textAnchor="middle" className="lab-ax strong">{p2(o.median)}</text></g>;
  return (
    <figure className="ev-range"><svg viewBox="0 0 460 128" role="img" aria-label={`마지막 30분 움직임 크기. 지난 만기일 중간값 ${p2(m.expiry.median)}, 비교한 날 중간값 ${p2(m.normal.median)}${m.today != null ? `, 이날 ${p2(m.today)}` : ""}`}>
      {row(m.expiry, 34, "#c2570c", "지난 만기일")}{row(m.normal, 82, "#1c64d1", "비교한 날")}
      {m.today != null && <><line x1={x(m.today)} x2={x(m.today)} y1={20} y2={98} stroke="#222b38" strokeDasharray="3 3" /><circle cx={x(m.today)} cy={102} r={5} fill="#222b38" /><text x={Math.min(x(m.today), 400)} y={122} textAnchor="middle" className="lab-ax strong">이날 {p2(m.today)}</text></>}
    </svg><figcaption className="muted small">마지막 30분 움직임 크기. 막대는 가운데 절반, 굵은 줄은 중간값입니다.</figcaption></figure>
  );
}

// ------------------------------------------------------------------ 시장 이야기에 넣는 조각
/** 날짜 바로 아래 한 줄. 오늘 주요 일정이 없으면 다음 주요 일정과 남은 날 */
export function Headline({ h }: { h: Json | null | undefined }) {
  const { link } = useSel();
  if (!h) return null;
  return (
    <Link className={`ev-head ${h.today ? "now" : ""}`} to={link(eventPath(h.sid, h.date))}>
      <span className="ev-now">{h.today ? "이날 일정" : `${h.dday}일 뒤`}</span><b>{h.title}</b>{h.line && <span>{h.line}</span>}{h.more > 0 && <span className="muted">외 {h.more}건</span>}{h.finished && <span className="muted">지난 일정</span>}
    </Link>
  );
}

/** 장면 8의 일정: 오늘 / 다음 국내 거래일 전까지 / 그 이후. 처음 3개, 펼치면 8개, 나머지는 달력에서 */
export function Agenda({ list: raw, date }: { list: Json[]; date: string }) {
  const { link, sel } = useSel();
  const [all, setAll] = useState(false);
  // 저장된 이야기의 '끝남' 표시는 만들 때 기준이다. 지금 보는 날보다 앞선 일정은 다시 보는 날 기준으로 끝난 일정으로 돌린다
  const now = sel.mode === "live" ? new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10) : sel.date || date;
  const list = useMemo(() => {
    const xs = raw.map((x) => (!x.finished && (x.end_date || x.date) < now ? { ...x, finished: true, state_ko: "지난 일정" } : x));
    return [...xs.filter((x) => !x.finished), ...xs.filter((x) => x.finished)];   // 남은 일정을 먼저(처음 3개에 지난 일정만 남지 않게)
  }, [raw, now]);
  const cut = useMemo(() => list.slice(0, all ? 8 : 3), [list, all]);
  if (!list.length) return <p className="muted small">앞으로 14일 안에 확인된 주요 일정이 없습니다. <Link to={link(`/stories/calendar?cd=${date}`)}>시장 일정 보기</Link></p>;
  const G = ["today", "next", "later"];
  const groups = [...new Set(cut.map((x) => x.group as string))].sort((a, b) => G.indexOf(a) - G.indexOf(b));
  const row = (x: Json) => <li key={x.sid}><Link to={link(eventPath(x.sid, x.date))} className="ev-item"><span className={`ev-t${overnightClose(x) && x.group === "today" ? " ev-t-next" : ""}`}>{overnightClose(x) ? (x.group === "today" ? <><span>익일</span><span>{x.time_kst}</span></> : <span>{day(x.date)}</span>) : x.group === "today" ? x.time_kst || "종일" : <>{day(x.date)}{x.time_kst && <br />}{x.time_kst}</>}</span>
    <span className="ev-m"><b>{x.title}</b>{overnightClose(x) && <span className="small">{closeLabel(x)}</span>}<span className="muted small">{MK[x.market] || x.market}{x.line ? ` · ${x.line}` : ""}{x.finished ? ` · ${x.state_ko || "지난 일정"}` : ""}</span></span><Sure k={x.confidence} ko={x.confidence_ko} /></Link></li>;
  return (
    <div className="ev-agenda">
      {groups.map((g) => {
        const xs = cut.filter((x) => x.group === g), done = xs.filter((x) => x.finished), left = xs.filter((x) => !x.finished);
        return <div key={g}><h5>{xs[0].group_ko}</h5>{done.length > 0 && left.length > 0 && <p className="muted small">남은 일정</p>}{left.length > 0 && <ul>{left.map(row)}</ul>}{done.length > 0 && <><p className="muted small">이미 끝난 일정</p><ul>{done.map(row)}</ul></>}</div>;
      })}
      <div className="actions">{list.length > 3 && <button type="button" className="ghost small-btn" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "접기" : `일정 ${Math.min(8, list.length) - 3}건 더 보기`}</button>}
        <Link className="small" to={link(`/stories/calendar?cd=${date}`)}>{list.length > 8 ? `전체 일정 ${list.length}건 달력에서 보기` : "시장 일정 달력 보기"}</Link></div>
    </div>
  );
}

/** 이야기가 없는 날(휴장·자료 없음)에도 보여 주는 일정 요약 */
export function DaySchedule({ date }: { date: string }) {
  const { sel } = useSel();
  const fixed = sel.mode !== "live" ? { date: sel.date, t: sel.t } : {};
  const r = useApi<Json>(`/api/market-stories/calendar${qs({ start: date, end: plus(date, 14), ...fixed })}`);
  if (!r.data) return null;
  const xs: Json[] = r.data.items.filter((x: Json) => !x.minor && x.kind !== "corp" && x.date >= date);
  const list = xs.map((x) => ({ ...x, group: x.date === date ? "today" : "later", group_ko: x.date === date ? day(date) : "그 이후", finished: ["done", "passed"].includes(x.state) }));
  return <section className="st-scene"><h3>일정만 먼저 보기</h3><p className="muted small st-sub">시세 분석이 없어 일정만 표시합니다.</p><Agenda list={list} date={date} /></section>;
}
