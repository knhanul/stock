// 스마트폰: 시장 이야기(/m/story). 여덟 장면을 한 장면씩 넘겨 읽는다. 조회·만들기·장면 내용은 PC 화면(StoryToday)과 같은 조각이다.
import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { type Json } from "../api";
import { useSel } from "../ctx";
import { useViewer } from "../SideNav";
import { Body, shown, StoryBasis, useStory } from "../pages/StoryToday";
import { DaySchedule, Headline } from "../pages/StoryCalendar";
import { day, num, PHASES } from "../storyparts";
import { Empty, ErrorBox, Loading } from "../ui";
import { Chips, MCard, Row } from "./parts";

export function MStory() {
  return <><Main /></>;
}

/** 주소의 구역(#st-fx 등)이 들어 있는 장면 */
const sceneOf = (hash: string) => { const k = hash.replace("#st-", ""); return ["rates", "fx", "energy", "gold"].includes(k) ? "world" : k; };

function Main() {
  const { go, link } = useSel();
  const { member } = useViewer();
  const { hash } = useLocation();
  const { r, o, id, sd, sp, busy, err, msg, pick, make, latest } = useStory();
  const [at, setAt] = useState(() => sceneOf(hash) || "summary");
  // 다른 날·구분의 이야기로 바꾸면 첫 장면부터
  const key = o && !o.empty ? `${o.date}${o.phase}` : "";
  const [prev, setPrev] = useState("");
  useEffect(() => { if (!key) return; if (prev && prev !== key) setAt("summary"); setPrev(key); }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!o) return r.error ? <ErrorBox error={r.error} what="시장 이야기" onRetry={r.reload} /> : <Loading />;
  const scenes = o.empty ? [] : shown(o);
  const i = Math.max(0, scenes.findIndex(([k]) => k === at));
  const move = (k: string) => { setAt(k); window.scrollTo(0, 0); };
  const phase = sp || o.phase;
  return (
    <div className="m-col m-st">
      <div className="m-day">
        <button type="button" className="m-ib" aria-label={`이전 거래일 ${o.nav.prev}`} onClick={() => pick({ sd: o.nav.prev })}>‹</button>
        <label className="m-date"><b>{day(o.date)}</b><input type="date" aria-label="이야기 날짜" value={o.date} max={o.nav.today} onChange={(e) => e.target.value && pick({ sd: e.target.value })} /></label>
        <button type="button" className="m-ib" aria-label="다음 거래일" disabled={!o.nav.next} onClick={() => pick({ sd: o.nav.next })}>›</button>
        <span className="seg" role="group" aria-label="장전·장중·장후">{PHASES.map(([k, l]) => <button key={k} type="button" className={phase === k ? "on" : ""} aria-pressed={phase === k} onClick={() => pick({ sd: sd || (o.empty ? sd : o.date), sp: k })}>{l}</button>)}</span>
      </div>
      {!o.empty && <Headline h={o.scenes.watch.headline} />}
      {(sd || sp || id) && <button type="button" className="link small" onClick={latest}>가장 최근 이야기로</button>}
      <ErrorBox error={err || r.error} what="시장 이야기" />
      {msg && <div className="notice notice-muted" role="status">{msg}</div>}
      {o.live && <div className="notice notice-muted">장중 {o.live.name} <b>{num(o.live.value)}</b> ({o.live.known_at_kst}, {o.live.source})</div>}
      {o.empty && <DaySchedule date={o.date} />}
      {o.empty ? <section className="m-card"><Empty action={member && o.can_build && <button type="button" className="primary" disabled={busy} onClick={() => make(sp || o.phase || undefined, o.date)}>{busy ? "만드는 중…" : "이 시점의 이야기 만들기"}</button>}>{o.reason}</Empty></section> : <>
        <Chips label="이야기 장면" value={scenes[i][0]} onChange={move} options={scenes.map(([k, l], n) => [k, `${n + 1}. ${l}`])} />
        {i === 0 && <>{o.readiness.notice && <div className="notice notice-muted">{o.readiness.notice}</div>}{o.fresh?.text && <div className="notice notice-warn">{o.fresh.text}</div>}{o.warning && <div className="notice notice-warn">{o.warning}</div>}</>}
        <article className="m-card m-scene"><Body o={o} reload={r.reload} only={scenes[i][0]} similarLink={(d) => link(`/stories/similar?${new URLSearchParams({ key: o.sim_key, pick: d })}`)} /></article>
        <div className="m-next">
          {i > 0 && <button type="button" className="ghost" onClick={() => move(scenes[i - 1][0])}>‹ 이전</button>}
          {i < scenes.length - 1 ? <button type="button" onClick={() => move(scenes[i + 1][0])}>다음: {scenes[i + 1][1]} ›</button> : <button type="button" className="ghost" onClick={() => move("summary")}>처음부터 다시</button>}
        </div>
        <section className="m-card"><p className="small muted">{o.as_of_kst} 기준 · 자료 {o.readiness.ok}/{o.readiness.total} · {o.origin_label}</p>
          <StoryBasis o={o} />
          {o.versions.length > 1 && <select className="m-pick" aria-label="저장된 버전" value={o.story_id} onChange={(e) => pick({ id: e.target.value })}>{o.versions.map((v: Json) => <option key={v.story_id} value={v.story_id}>{v.version}번째 · {v.origin_label}</option>)}</select>}
          {member && <button type="button" className="ghost m-wide" disabled={busy} onClick={() => make(o.phase, o.date)}>{busy ? "만드는 중…" : "새 자료로 다시 만들기"}</button>}</section>
      </>}
      <MCard title="함께 볼 것"><ul className="m-list">
        <Row name="시장 일정" sub="만기일·휴장·경제 발표를 주간·월간으로 보기" onClick={() => go("/stories/calendar", {}, { from: "시장 이야기" })} />
        <Row name="과거 유사 시장" sub="지금과 닮은 과거를 찾아 비교하기" onClick={() => go("/stories/similar", {}, { from: "시장 이야기" })} />
        <Row name="시장 사건 기록" sub="출처를 확인한 과거 사건 찾기" onClick={() => go("/stories/events", {}, { from: "시장 이야기" })} />
        <Row name="지난 이야기" sub="날짜별로 저장한 이야기" onClick={() => go("/stories/archive", {}, { from: "시장 이야기" })} />
      </ul></MCard>
    </div>
  );
}
