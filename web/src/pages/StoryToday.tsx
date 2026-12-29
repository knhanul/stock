// 오늘의 시장 이야기(/stories, STOCK-13). 저장된 이야기를 읽기만 한다: 화면을 열 때 NAS·외부 AI 를 부르지 않는다.
// 상단 기준 시각(시점 고정·재생)을 따르며, 그 시각보다 뒤에 만든 기준의 이야기는 보이지 않는다.
import { ConceptButton } from "../learn/Concept";
import type { ConceptKey } from "../learn/registry";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, qs, type Envelope, type Json } from "../api";
import { useSel } from "../ctx";
import { useApi } from "../hooks";
import { PathChart, type Line as PLine } from "../PathChart";
import { rankText } from "./SimilarMarket";
import { Agenda, DaySchedule, Headline } from "./StoryCalendar";
import { useViewer } from "../SideNav";
import { StoryDiag } from "../StoryDiag";
import { Chg, chg, day, EventItem, Line, LiveNote, num, PHASES, when } from "../storyparts";
import { Empty, ErrorBox, Loading, Pill, Stat, Table, Tabs } from "../ui";

const SCENES: [string, string][] = [["summary", "한마디로"], ["overnight", "간밤"], ["world", "세계시장"], ["korea", "우리 시장"], ["similar", "비슷했던 과거"], ["then", "그때의 사건"], ["after", "그 뒤 시장"], ["watch", "주목할 것"]];
/** 이번 이야기에서 보여 줄 장면(순서대로). 자료가 없는 장면은 빈 카드 대신 맨 아래에 한 번만 알린다. 예전 이야기에는 scene_status 가 없어 모두 보여 준다. */
export const shown = (o: Json) => SCENES.filter(([k]) => !["no_data", "error"].includes(o.scene_status?.[k]?.state));
/** 장면 순서. only 가 있으면 그 장면 하나만 그린다(스마트폰 화면은 한 장면씩 넘겨 본다) */
const Order = createContext<{ keys: string[]; only?: string }>({ keys: [] });
const C1 = "#1c64d1", C2 = "#c2570c", MED = "#c2570c", REST = "#c3c9d3";

export function StoryToday() {
  return <><Main /></>;
}

/** 이야기 조회와 고르기·만들기. PC(/stories)와 스마트폰(/m/story) 화면이 함께 쓴다. */
export function useStory() {
  const { sel } = useSel();
  const [q, setQ] = useSearchParams();
  const fixed = sel.mode !== "live";
  const id = q.get("id"), sd = q.get("sd"), sp = q.get("sp");
  const url = id ? `/api/market-stories/story${qs({ id, date: fixed ? sel.date : undefined, t: fixed ? sel.t : undefined })}`
    : `/api/market-stories/story${qs({ date: sd || (fixed ? sel.date : undefined), t: !sd || sd === sel.date ? (fixed ? sel.t : undefined) : undefined, phase: sp || undefined })}`;
  const r = useApi<Json>(url, { poll: !id && !sd && !fixed ? 60000 : undefined });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const [msg, setMsg] = useState("");
  const pick = (p: Record<string, string | null>) => {
    const n = new URLSearchParams(q);
    for (const [k, v] of Object.entries({ id: null, ...p })) if (v) n.set(k, v); else n.delete(k);
    setQ(n); setMsg("");
  };
  const o = r.data;
  const make = async (phase: string | undefined, date: string | undefined) => {
    setBusy(true); setErr(null); setMsg("");
    try {
      const x = (await api<Envelope<Json>>("/api/market-stories/build", { method: "POST", body: { date, phase } })).data;
      if (x.empty) setMsg(x.reason);
      else { setMsg(x.created ? "새 이야기를 만들었습니다." : "그사이 바뀐 자료가 없어 저장된 이야기 그대로입니다."); if (id) pick({ sd: date || null, sp: phase || null }); r.reload(); }
    } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  const latest = () => setQ(new URLSearchParams([...q].filter(([k]) => !["sd", "sp", "id"].includes(k))));
  return { r, o, id, sd, sp, busy, err, msg, pick, make, latest };
}

function Main() {
  const { link } = useSel();
  const { admin, member } = useViewer();
  const { r, o, id, sd, sp, busy, err, msg, pick, make, latest } = useStory();
  if (!o) return r.error ? <ErrorBox error={r.error} what="시장 이야기" onRetry={r.reload} /> : <Loading />;
  const nav = o.nav, date = o.date as string;

  return (
    <div className="story">
      <header className="st-head">
        <div>
          <h2>{o.empty ? "시장 이야기" : `${date.slice(0, 4)}년 ${day(date)} ${o.phase_ko} 이야기`}</h2>
          {!o.empty && <div className="muted small">{o.as_of_kst} 기준 · {when(o.created_at)}에 갱신 <Pill s={o.readiness.level_text || o.readiness.label} /> 자료 {o.readiness.ok}/{o.readiness.total}</div>}
          {!o.empty && <Headline h={o.scenes.watch.headline} />}
        </div>
        <div className="st-pick">
          <button type="button" className="ghost small-btn" onClick={() => pick({ sd: nav.prev })} aria-label={`이전 거래일 ${nav.prev}`}>← {day(nav.prev)}</button>
          <input type="date" aria-label="이야기 날짜" value={date} max={nav.today} onChange={(e) => e.target.value && pick({ sd: e.target.value })} />
          <button type="button" className="ghost small-btn" disabled={!nav.next} onClick={() => pick({ sd: nav.next })} aria-label="다음 거래일">{nav.next ? `${day(nav.next)} →` : "다음 →"}</button>
          <span className="seg" role="group" aria-label="장전·장중·장후">
            {PHASES.map(([k, l]) => <button key={k} type="button" className={(sp || o.phase) === k ? "on" : ""} aria-pressed={(sp || o.phase) === k} onClick={() => pick({ sd: sd || (o.empty ? sd : date), sp: k })}>{l}</button>)}
          </span>
          {(sd || sp || id) && <button type="button" className="ghost small-btn" onClick={latest}>최신으로</button>}
        </div>
      </header>
      <ErrorBox error={err || r.error} what="시장 이야기" />
      {msg && <div className="notice notice-muted" role="status">{msg}</div>}
      {o.live && <LiveNote live={o.live} />}
      {o.empty && <DaySchedule date={date} />}
      {o.empty ? (
        <Empty action={member && o.can_build && <button type="button" className="primary" disabled={busy} onClick={() => make(sp || o.phase || undefined, o.date)}>{busy ? "만드는 중…" : "이 시점의 이야기 만들기"}</button>}>{o.reason}</Empty>
      ) : <>
        {o.readiness.notice && <div className="notice notice-muted" role="status">{o.readiness.notice}</div>}
        {o.fresh?.text && <div className="notice notice-warn" role="status">{o.fresh.text}</div>}
        {o.warning && <div className="notice notice-warn">{o.warning}</div>}
        <div className="st-reading">
          <ChapterNav o={o} />
          <div className="st-reading-main">
            <Body o={o} reload={r.reload} similarLink={(d) => link(`/stories/similar?${new URLSearchParams({ key: o.sim_key, pick: d })}`)} />
          </div>
        </div>
        <footer className="st-foot">
          <div className="actions">
            {member && <button type="button" className="ghost" disabled={busy} onClick={() => make(o.phase, date)}>{busy ? "만드는 중…" : "새 자료로 다시 만들기"}</button>}
            {o.versions.length > 1 && <label className="small">저장된 버전 <select value={o.story_id} onChange={(e) => pick({ id: e.target.value })}>{o.versions.map((v: Json) => <option key={v.story_id} value={v.story_id}>{v.version}번째 · {when(v.created_at)} · {v.origin_label}</option>)}</select></label>}
          </div>
          <p className="muted small">{o.origin_label}.{member && " 다시 만들어도 이전 버전은 남습니다."}</p>
          <StoryBasis o={o} />
        </footer>
      </>}
      {admin && (o.empty || (o.readiness.level && o.readiness.level !== "FULL")) && <StoryDiag />}
    </div>
  );
}

/** 자료와 한계: 지표별 기준일·출처와 뺀 자료 */
export function StoryBasis({ o }: { o: Json }) {
  return (
    <details className="more"><summary>자료와 한계</summary>
    {o.session && <p className="small">국내 거래일 판단: {o.session.label}({o.session.basis})</p>}
    {(o.source_changes || []).map((x: string) => <p key={x} className="small">{x} 산출 기준이 달라 값이 조금 다를 수 있습니다.</p>)}
    {o.basis?.length > 0 && <Table caption="이 이야기에 쓴 지표의 기준일" rows={o.basis} rowKey={(x: Json) => x.series_id} cols={[{ k: "name", h: "지표" }, { k: "obs_date", h: "자료 기준일" },
      { k: "k", h: "알 수 있게 된 시각", r: (x: Json) => <span className="small">{x.known_at_kst}{x.estimated ? " (추정)" : ""}</span> }, { k: "status_ko", h: "최신성", r: (x: Json) => <span className="small">{x.status_ko}{x.holiday ? " · 사이에 휴장일 있음" : ""}</span> },
      { k: "p", h: "출처·산출", r: (x: Json) => <span className="small">{o.provider_names[x.provider_id] || x.provider_id} · {x.method_ko} · {x.certainty}</span> }]} />}
    <p className="small">쓴 자료: {o.sources.map((s: string) => o.provider_names[s] || s).join(", ")} · NAS 자료 확인 {o.data_checked_kst || "—"}</p>
    {o.readiness.excluded.length > 0 && <ul className="small">{o.readiness.excluded.map((x: Json) => <li key={x.name}>{x.name}: {x.reason}</li>)}</ul>}
    {o.readiness.notes.map((x: string) => <p key={x} className="muted small">{x}</p>)}
  </details>
  );
}

function ChapterNav({ o }: { o: Json }) {
  const items = shown(o);
  const key = items.map(([k]) => k).join(",");
  const [active, setActive] = useState(items[0]?.[0] || "summary");
  useEffect(() => {
    const keys = key.split(",").filter(Boolean);
    const update = () => {
      const root = getComputedStyle(document.documentElement);
      const offset = (parseFloat(root.getPropertyValue("--sticky-top")) || 150) + 80;
      let current = keys[0] || "summary";
      for (const k of keys) {
        const el = document.getElementById("st-" + k);
        if (el && el.getBoundingClientRect().top <= offset) current = k;
      }
      setActive(current);
    };
    update();
    window.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    return () => { window.removeEventListener("scroll", update); window.removeEventListener("resize", update); };
  }, [key]);
  return <nav className="st-toc" aria-label="이야기 장면 바로가기">
    <span className="st-toc-title">이야기의 흐름 · {items.length}개 장면</span>
    {items.map(([k, l], i) => <a key={k} href={"#st-" + k} aria-current={active === k ? "step" : undefined} onClick={(e) => {
      e.preventDefault(); setActive(k);
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      document.getElementById("st-" + k)?.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
    }}><span className="st-toc-n">{i + 1}</span>{l}</a>)}
  </nav>;
}

/** 저장된 이야기의 실제 수치로 만드는 시장 분위기 바. 별도 조회는 하지 않는다. */
function MarketMood({ s }: { s: Json }) {
  const now: Json[] = s.korea?.now?.rows || [];
  const korea: Json[] = (Array.isArray(s.korea?.rows) ? s.korea.rows : []).map((r: Json) => now.find((x) => x.series_id === r.series_id) || r);
  const world: Json[] = Array.isArray(s.world) ? s.world : [];
  const items = [
    ...korea.slice(0, 2).map((r) => ({
      key: "kr-" + r.series_id, name: String(r.name),
      tone: typeof r.d1 !== "number" ? "none" : r.d1 > 0 ? "up" : r.d1 < 0 ? "down" : "flat",
      value: <Chg v={r.d1} unit={r.change_unit || "%"} />,
      sub: num(r.value) + " · " + String(r.obs_date || "").slice(5) + (r.at ? ` ${r.at} 장중` : ""),
    })),
    ...world.map((t) => ({
      key: "w-" + t.key, name: String(t.title || ""),
      tone: ["up", "down", "flat"].includes(t.direction) ? String(t.direction) : "none",
      value: <>{t.direction === "up" ? "상승" : t.direction === "down" ? "하락" : t.direction === "flat" ? "큰 변화 없음" : "자료 확인"}</>,
      sub: "최근 5거래일",
    })),
  ];
  if (!items.length) return null;
  return <section className="st-mood" aria-label="시장 분위기">
    <div className="st-mood-h"><h3>이 이야기의 시장 분위기</h3><span className="small muted">국내 지수는 하루 변화, 세계시장은 최근 5거래일 변화입니다</span></div>
    <ul>{items.map((it) => <li key={it.key} className={"m-" + it.tone}><span className="st-mood-name">{it.name}</span><b>{it.value}</b><span className="st-mood-sub">{it.sub}</span></li>)}</ul>
  </section>;
}

function Scene({ k, title, sub, children }: { k: string; title: string; sub?: ReactNode; children: ReactNode }) {
  const { keys, only } = useContext(Order);
  const n = keys.indexOf(k) + 1;
  if (n === 0 || (only && only !== k)) return null;
  return <section id={`st-${k}`} className="st-scene"><h3><span className="st-n" aria-hidden="true">{n}</span>{title}</h3>{sub && <p className="muted small st-sub">{sub}</p>}{children}</section>;
}

function Figures({ rows }: { rows: Json[] }) {
  return <div className="stats st-figs">{rows.map((r) => <Stat key={r.series_id} label={r.name} value={<Chg v={r.d1} unit={r.change_unit} />} sub={`${num(r.value)} · ${r.obs_date.slice(5)}`} />)}</div>;
}

export function Body({ o, reload, similarLink, only }: { o: Json; reload: () => void; similarLink: (d: string) => string; only?: string }) {
  const s = o.scenes, names = o.provider_names;
  const left = SCENES.filter(([k]) => ["no_data", "error"].includes(o.scene_status?.[k]?.state));
  const why = [...new Set(left.map(([k]) => o.scene_status[k].reason as string))];
  return (
    <Order.Provider value={{ keys: shown(o).map(([k]) => k), only }}>
      {(!only || only === "summary") && <section id="st-summary" className="st-hero">
        <div className="muted small">오늘 시장을 한마디로{o.ai && " · AI 가 다듬은 글(근거 문장은 아래)"} <ConceptButton k="aicheck" /></div>
        <h3>{o.ai ? o.ai.title : s.summary.title}</h3>
        {o.ai ? <>{o.ai.lines.map((x: string) => <p key={x} className="st-line">{x}</p>)}
          <details className="more"><summary>바탕이 된 문장과 근거</summary>{s.summary.lines.map((x: Json) => <Line key={x.id} s={x} names={names} />)}</details></>
          : s.summary.lines.map((x: Json) => <Line key={x.id} s={x} names={names} />)}
      </section>}

      {!only && <MarketMood s={s} />}

      <Scene k="overnight" title="간밤에 무슨 일이 있었나" sub={s.overnight.stale || (s.overnight.us_date && `미국 ${s.overnight.us_date} 거래일 종가`)}>
        {s.overnight.rows.length ? <><Figures rows={s.overnight.rows} /><div className="cb-line small muted">용어 설명 미국과 우리 시장의 기준 시각 <ConceptButton k="uskr" /></div></> : <Empty>미국 시장 자료가 없습니다.</Empty>}
        {s.overnight.lines.map((x: Json) => <Line key={x.id} s={x} names={names} />)}
        {s.overnight.events.length ? <><h4>이 기간에 확인된 사건</h4><ul className="st-evs">{s.overnight.events.map((e: Json) => <EventItem key={e.event_id} e={e} />)}</ul>
          <p className="muted small">시장 변화와 사건을 나란히 놓은 것이며, 그 사건이 원인이라는 뜻은 아닙니다.</p></>
          : <p className="muted small">출처를 확인한 사건이 아직 없습니다. 확인되지 않은 이유를 지어내지 않습니다.</p>}
      </Scene>

      <Scene k="world" title="세계시장 이야기" sub="돈의 가격, 돈의 이동, 산업의 온도, 불안의 크기 순서로 봅니다">
        {s.world.length === 0 && <Empty>세계시장 자료가 없습니다.</Empty>}
        {s.world.length > 1 && <div className="cb-line small muted">용어 설명 엇갈리는 지표 읽기 <ConceptButton k="macromix" /></div>}
        <div className="st-themes">{s.world.map((t: Json) => <Theme key={t.key} t={t} names={names} />)}</div>
      </Scene>

      <Scene k="korea" title="그래서 우리 시장은" sub={s.korea.stale || s.korea.basis}>
        {s.korea.now && <><h4>오늘 장중(확정 아님)</h4><div className="stats st-figs">{s.korea.now.rows.map((r: Json) => <Stat key={r.series_id} label={r.name} value={<Chg v={r.d1} />} sub={`${num(r.value)} · ${r.obs_date.slice(5)} ${r.at}까지`} />)}</div>
          {s.korea.now.lines.map((x: Json) => <Line key={x.id} s={x} names={names} />)}<h4>직전 거래일 종가</h4></>}
        {s.korea.late && <div className="notice notice-muted">{s.korea.late}</div>}
        {s.korea.rows.length ? <div className="stats st-figs">
          {s.korea.rows.map((r: Json) => <Stat key={r.series_id} label={r.name} value={<Chg v={r.d1} />} sub={`${num(r.value)} · ${r.obs_date.slice(5)}${r.method === "minute" ? " · 분봉 집계" : ""}`} />)}
          {s.korea.flows.map((r: Json) => <Stat key={r.series_id} label={`${r.name}(코스피)`} value={<span className={r.direction === "순매수" ? "up" : "down"}>{r.direction}</span>} sub={`${r.streak}거래일 연속 · ${r.obs_date.slice(5)}`} />)}
        </div> : <Empty>국내 지수 자료가 없습니다.</Empty>}
        {s.korea.flows.length > 0 && <div className="cb-line small muted">용어 설명 투자자별 순매수 <ConceptButton k="netbuy" /></div>}
        {s.korea.lines.map((x: Json) => <Line key={x.id} s={x} names={names} />)}
        <div className="st-two">
          <Factors title="도움이 되는 조건" list={s.korea.good} names={names} none="지금 뚜렷하게 도움이 되는 조건은 보이지 않습니다." />
          <Factors title="부담이 되는 조건" list={s.korea.bad} names={names} none="지금 뚜렷하게 부담이 되는 조건은 보이지 않습니다." />
        </div>
        <p className="muted small">조건을 정리한 것이며 오늘 오르거나 내린다는 예상이 아닙니다.{s.korea.missing.length > 0 && ` 자료가 없어 뺀 것: ${s.korea.missing.join(", ")}.`}{s.korea.flow_note && ` ${s.korea.flow_note}`}</p>
      </Scene>

      <Similar o={o} reload={reload} names={names} similarLink={similarLink} />
      <After a={s.after} names={names} />

      <Scene k="watch" title="오늘 주목할 것" sub={s.watch.note}>
        {s.watch.items.length === 0 && <p>평소와 뚜렷하게 다른 움직임이 없어 따로 꼽을 것이 없습니다.</p>}
        <ol className="st-watch">{s.watch.items.map((w: Json) => <li key={w.title}><b>{w.title}</b><Line s={w.why} names={names} /><div className="muted small">{w.fact}</div></li>)}</ol>
        {s.watch.expiry && <div className="ev-exp"><h4>{s.watch.expiry.title}, 장 끝은 평소와 달랐나 <ConceptButton k="expiry" /></h4>{s.watch.expiry.lines.map((x: string) => <p key={x} className="st-line">{x}</p>)}<p className="muted small">{s.watch.expiry.note}</p></div>}
        <h4>예정된 일정</h4>
        {s.watch.calendar ? <Agenda list={s.watch.calendar} date={o.date} /> : s.watch.schedule.length ? <ul className="st-evs">{s.watch.schedule.map((e: Json) => <EventItem key={e.event_id} e={e} />)}</ul> : <p className="muted small">{s.watch.schedule_note}</p>}
      </Scene>
      {left.length > 0 && (!only || only === "summary") && <div className="notice notice-muted small">이번에는 뺀 장면: {left.map(([, l]) => l).join(", ")}. {why.join(" ")}</div>}
    </Order.Provider>
  );
}

const TERM: Record<string, ConceptKey> = { rates: "pvrate", fx: "fxexpo", energy: "commod", gold: "commod" };

function Theme({ t, names }: { t: Json; names: Record<string, string> }) {
  const bp = t.chart[0]?.mode === "bp";
  const lines: PLine[] = useMemo(() => t.chart.filter((c: Json) => c.mode === t.chart[0].mode).map((c: Json, i: number) => ({ name: c.name, color: i ? C2 : C1, width: 2.25, key: true, pts: c.y.map((y: number, k: number) => [c.from + k, y]) })), [t]);
  return (
    <article id={`st-${t.key}`} className="st-theme">
      <h4>{t.title} {TERM[t.key] && <ConceptButton k={TERM[t.key]} />}</h4>
      {t.lines.map((x: Json) => <Line key={x.id} s={x} names={names} />)}
      <p className="muted small">{t.what}</p>
      {lines.length > 0 && <PathChart lines={lines} label={`${t.title} 최근 20거래일 흐름`} unit={bp ? "bp" : ""} legend={lines.map((l) => [l.name, l.color])} />}
      <p className="muted small">{bp ? "마지막 날과의 금리 차이(bp)" : "마지막 날을 100으로 놓은 흐름"}, 0일이 가장 최근 거래일입니다.</p>
      <div className="st-path"><b>우리 시장으로 이어지는 길</b><Line s={t.path} names={names} /></div>
      <details className="more"><summary>숫자 자세히 보기</summary>
        <Table rows={t.rows} rowKey={(r) => r.series_id} cols={[{ k: "name", h: "지표" }, { k: "value", h: "값", num: true, r: (r) => num(r.value) }, ...["d1", "d5", "d20"].map((k) => ({ k, h: `${k.slice(1)}일`, num: true, r: (r: Json) => <Chg v={r[k]} unit={r.change_unit} /> })),
          { k: "o", h: "기준일·출처", r: (r) => <span className="small">{r.obs_date} · {names[r.provider_id] || r.provider_id}{r.estimated ? " · 공개시각 추정" : ""}</span> }]} /></details>
    </article>
  );
}

function Factors({ title, list, names, none }: { title: string; list: Json[]; names: Record<string, string>; none: string }) {
  return <div><h4>{title}</h4>{list.length === 0 ? <p className="muted small">{none}</p> : <ul className="st-factors">{list.map((f) => <li key={f.title}><Line s={f.fact} names={names} /><Line s={f.why} names={names} /></li>)}</ul>}</div>;
}

function Similar({ o, reload, names, similarLink }: { o: Json; reload: () => void; names: Record<string, string>; similarLink: (d: string) => string }) {
  const { member } = useViewer();
  const s = o.scenes.similar;
  const [msg, setMsg] = useState<Record<string, string>>({});
  const ask = async (d: string) => {
    try {
      const r = (await api<Envelope<Json>>("/api/market-stories/research", { method: "POST", body: { date: d } })).data;
      setMsg({ ...msg, [d]: r.created ? "조사를 요청했습니다. 끝나면 이야기에 자동으로 들어갑니다." : `이미 요청했거나 조사한 날입니다(${r.label}).` });
      reload();
    } catch (e) { setMsg({ ...msg, [d]: (e as Error).message }); }
  };
  return (
    <>
      <Scene k="similar" title="비슷한 때가 있었을까" sub={s.population.text ? `${s.population.text}과 비교했습니다. ${s.note}` : s.note}>
        {s.query_note && <div className="notice notice-warn">{s.query_note}</div>}
        {s.lines.map((x: Json) => <Line key={x.id} s={x} names={names} />)}
        {s.cases.length === 0 && !s.query_note && <Empty>자료가 모자라 비교할 수 있는 과거를 찾지 못했습니다.</Empty>}
        <ol className="st-cases">{s.cases.map((c: Json) => (
          <li key={c.date}>
            <h4>{c.title}</h4>
            <div className="muted small">{c.date} · {rankText(c.percentile)} · 유사도 {c.score.toFixed(0)}점 · 자료 충족 {c.coverage.toFixed(0)}%</div>
            {c.situation && <p>{c.situation}</p>}
            <div className="small"><b>닮은 점</b> {c.alike.join(", ") || "두드러진 항목 없음"}</div>
            <div className="small"><b>다른 점</b> {c.unlike.join(", ") || "두드러진 항목 없음"}</div>
            <div className="small"><b>그 뒤 코스피</b> 5거래일 <Chg v={c.after.d5} /> · 20거래일 <Chg v={c.after.d20} /></div>
            <Link to={similarLink(c.date)} className="small">지금과 자세히 비교하기</Link>
          </li>))}</ol>
      </Scene>
      <Scene k="then" title="그때는 무슨 일이 있었나" sub="그날 이미 알려진 것과 나중에야 알려진 것을 나누어 놓았습니다">
        {s.cases.map((c: Json) => {
          const r = o.research[c.date];
          const none = c.then.length + c.hindsight.length === 0;
          return (
            <div key={c.date} className="st-then">
              <h4>{c.date} 무렵 {r && <Pill s={r.label} />}</h4>
              {none ? <p className="muted small">{r?.no_clear_cause ? "조사했지만 시장 움직임을 설명할 뚜렷한 사건을 찾지 못했습니다." : "출처를 확인한 사건이 아직 없습니다."}{r?.reason && ` ${r.reason}.`}
                {member && r && ["none", "failed"].includes(r.state) && <> <button type="button" className="ghost small-btn" onClick={() => ask(c.date)}>이날 사건 조사 요청</button></>}</p> : (
                <div className="st-two">
                  <div className="st-known"><h5>그때 이미 알려진 일</h5>{c.then.length ? <ul className="st-evs">{c.then.map((e: Json) => <EventItem key={e.event_id} e={e} />)}</ul> : <p className="muted small">없음</p>}</div>
                  <div className="st-hind"><h5>나중에 알려진 일</h5>
                    {c.hindsight.length > 0 && <ul className="st-evs">{c.hindsight.map((e: Json) => <EventItem key={e.event_id} e={e} />)}</ul>}
                    {c.then.flatMap((e: Json) => e.aftermath.map((a: Json) => <p key={e.event_id + a.date + a.text} className="small"><b>{a.date}</b> {a.text}</p>))}
                    {c.hindsight.length === 0 && c.then.every((e: Json) => e.aftermath.length === 0) && <p className="muted small">없음</p>}</div>
                </div>)}
              {msg[c.date] && <p className="small" role="status">{msg[c.date]}</p>}
            </div>);
        })}
        {s.cases.length === 0 && <p className="muted small">비교할 과거가 없어 보여 드릴 사건도 없습니다.</p>}
      </Scene>
    </>
  );
}

function After({ a, names }: { a: Json; names: Record<string, string> }) {
  const [m, setM] = useState(0);
  const mk = a.markets[Math.min(m, a.markets.length - 1)];
  const lines: PLine[] = useMemo(() => !mk ? [] : [...mk.paths.map((p: number[], i: number) => ({ name: String(i), color: REST, width: 1.25, pts: p.map((y, k) => [k, y] as [number, number]) })),
    ...(mk.median.length ? [{ name: "가운데 값", color: MED, width: 2.5, key: true, pts: mk.median.map((y: number, k: number) => [k, y] as [number, number]) }] : [])], [mk]);
  return (
    <Scene k="after" title="그 뒤 시장은 어떻게 움직였나" sub={`닮았던 ${a.n}번의 기록${a.coverage ? `, 평균 자료 충족률 ${a.coverage}%` : ""}. ${a.note}`}>
      {!mk || a.n === 0 ? <Empty>셀 수 있는 과거 기록이 없습니다.</Empty> : <>
        {a.markets.length > 1 && <Tabs value={String(m)} options={a.markets.map((x: Json, i: number) => [String(i), x.name] as [string, string])} onChange={(v) => setM(Number(v))} />}
        {a.few && <div className="notice notice-warn">기록이 {a.n}번뿐이라 우연의 영향이 큽니다.</div>}
        {a.lines.map((x: Json) => <Line key={x.id} s={x} names={names} />)}
        <div className="st-bars">{mk.rows.map((r: Json) => (
          <div key={r.key} className="st-bar"><span>{r.label}</span>
            {r.valid ? <div className="st-split" role="img" aria-label={`오른 때 ${r.up}번, 내린 때 ${r.down}번, 보합 ${r.flat}번`}>
              {r.up > 0 && <i className="b-up" style={{ flexGrow: r.up }}>오름 {r.up}</i>}{r.flat > 0 && <i className="b-flat" style={{ flexGrow: r.flat }}>보합 {r.flat}</i>}{r.down > 0 && <i className="b-down" style={{ flexGrow: r.down }}>내림 {r.down}</i>}</div>
              : <span className="muted small">아직 결과가 없습니다</span>}
            <span className="small">{r.valid ? <>가운데 값 <Chg v={r.median} /> <span className="muted">(보통 날 {chg(r.base.median)})</span></> : ""}</span></div>))}</div>
        {mk.median.length > 0 && <PathChart lines={lines} label={`닮았던 시기 이후 20거래일 ${mk.name} 흐름, 시작점 100`} unit="" legend={[["가운데 값", MED], ["기록 하나하나", REST]]} />}
        <details className="more"><summary>평균·최고·최저 보기</summary>
          <Table rows={mk.rows} rowKey={(r: Json) => r.key} cols={[{ k: "label", h: "기간" }, { k: "valid", h: "센 기록", num: true, r: (r) => `${r.valid}/${r.n}` }, { k: "mean", h: "평균", num: true, r: (r) => <Chg v={r.mean} /> }, { k: "median", h: "가운데 값", num: true, r: (r) => <Chg v={r.median} /> },
            { k: "max", h: "가장 좋았던 때", num: true, r: (r) => <Chg v={r.max} /> }, { k: "min", h: "가장 나빴던 때", num: true, r: (r) => <Chg v={r.min} /> },
            { k: "b", h: "보통 날", num: true, r: (r) => r.base.valid ? <span className="muted">오른 비율 {r.base.up_ratio.toFixed(0)}%, 가운데 값 {chg(r.base.median)}</span> : "—" }]} />
          <p className="muted small">{a.measure}</p></details>
      </>}
    </Scene>
  );
}
