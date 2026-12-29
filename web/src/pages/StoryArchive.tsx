// 지난 이야기(/stories/archive, STOCK-13): 달력과 목록. 그때 실제로 만든 이야기와 나중에 다시 만든 이야기를 구분한다.
import { useState } from "react";
import { Link } from "react-router-dom";
import type { Json } from "../api";
import { useSel } from "../ctx";
import { useApi } from "../hooks";
import { Chg, day, when } from "../storyparts";
import { Card, Empty, ErrorBox, Loading } from "../ui";

const WD = ["월", "화", "수", "목", "금", "토", "일"];
const shift = (m: string, n: number) => { const [y, k] = m.split("-").map(Number); const t = y * 12 + k - 1 + n; return `${Math.floor(t / 12)}-${String((t % 12) + 1).padStart(2, "0")}`; };

const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;

/** 특징은 하루 등락이 아니라 최근 흐름이다. 변동성만 '지금 수준'이라 나누어 적는다 */
function Features({ list }: { list: string[] }) {
  const vol = list.filter((x) => x.startsWith("시장 변동성")), move = list.filter((x) => !vol.includes(x));
  return <>
    {move.length > 0 && <div className="small muted">최근 5·20거래일 흐름: {move.join(", ")}</div>}
    {vol.length > 0 && <div className="small muted">최근 1년과 비교한 수준: {vol.join(", ")}</div>}
  </>;
}

export function StoryArchive() {
  return <><Main /></>;
}

function Main() {
  const { link } = useSel();
  const [month, setMonth] = useState("");
  const [pick, setPick] = useState("");
  const r = useApi<Json>(`/api/market-stories/archive${month ? `?month=${month}` : ""}`);
  const d = r.data;
  if (!d) return r.error ? <ErrorBox error={r.error} what="지난 이야기" onRetry={r.reload} /> : <Loading />;
  const go = (m: string) => { setMonth(m); setPick(""); };
  const shown: Json[] = pick ? d.days.filter((x: Json) => x.date === pick) : d.days;
  return (
    <div className="story">
      <div className="story-intro"><p className="story-kicker">지난 이야기 모음</p><h2>날짜를 따라 다시 읽는 시장 이야기</h2><p>달력에서 하루를 고르면 그날 저장한 시장 이야기를 다시 펼쳐 볼 수 있습니다.</p></div>
      <Card title="지난 이야기" sub="날짜를 고르면 그날의 이야기만 보입니다. 괄호는 그 값의 자료 기준일이며, 미국은 현지 거래일입니다" right={<span className="st-pick">
        <button type="button" className="ghost small-btn" onClick={() => go(shift(d.month, -1))}>← 이전 달</button>
        <input type="month" aria-label="달 고르기" value={d.month} onChange={(e) => /^\d{4}-\d{2}$/.test(e.target.value) && go(e.target.value)} />
        <button type="button" className="ghost small-btn" onClick={() => go(shift(d.month, 1))}>다음 달 →</button></span>}>
        <div className="st-cal" role="group" aria-label={`${d.month} 달력`}>
          {WD.map((w) => <b key={w} className="small muted">{w}</b>)}
          {Array.from({ length: d.grid[0].weekday }, (_, i) => <span key={`b${i}`} />)}
          {d.grid.map((x: Json) => {
            const n = x.phases.length;
            return <button key={x.date} type="button" disabled={!n} aria-pressed={pick === x.date} className={`${n ? "has" : ""} ${pick === x.date ? "on" : ""} ${x.session ? "" : "off"}`} onClick={() => setPick(pick === x.date ? "" : x.date)}
              aria-label={`${day(x.date)}${n ? `, 이야기 ${n}개` : x.session ? ", 이야기 없음" : ", 휴장"}`}>{Number(x.date.slice(8))}<small>{n ? `${n}개` : x.session ? "" : "휴장"}</small></button>;
          })}
        </div>
      </Card>
      {shown.length === 0 && <Empty>이 달에 저장된 이야기가 없습니다.{d.first && ` 가장 오래된 이야기는 ${d.first}입니다.`}</Empty>}
      {shown.map((x) => (
        <section key={x.date} className="st-day"><h3>{x.date}</h3>
          <ul>{x.stories.map((s: Json) => (
            <li key={s.story_id}>
              <div><span className="muted small">{s.phase_ko}</span> <Link to={link(`/stories?id=${s.story_id}`)}><b>{s.title}</b></Link></div>
              <div className="small">{s.changes.map((c: Json) => <span key={c.series_id} className="st-chg">{c.name} <Chg v={c.d1} unit={c.change_unit} /> <span className="muted">({md(c.obs_date)}{c.at && ` ${c.at} 장중`})</span></span>)}</div>
              {s.late && <div className="small muted">{s.late}</div>}
              <Features list={s.features} />
              {s.events.length > 0 && <div className="small">사건: {s.events.join(", ")}</div>}
              <div className="muted small"><span className={`st-origin ${s.origin}`}>{s.origin_label}</span> · {when(s.created_at)}{s.version > 1 && ` · ${s.version}번째 버전`}</div>
            </li>))}</ul>
        </section>))}
    </div>
  );
}
