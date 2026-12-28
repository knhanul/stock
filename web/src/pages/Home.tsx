// 통합 홈(/home): 시장 해설과 투자 분석의 첫 화면. 이미 있는 조회 응답만 읽는다(수집·생성·알림·NAS 접속 없음).
// - 시장 숫자·변화·테마·포착 종목은 /api/market 응답 하나를 나눠 쓴다. 저장 해설은 회원 판정이 끝난 회원만 부른다.
// - 관찰 상태는 알림을 만들지 않는 /api/home 으로 받는다(/api/monitor 는 실시간에서 알림을 쓰므로 부르지 않는다).
// - 영역마다 따로 비거나 실패할 수 있고, 하나가 비어도 나머지는 그대로 쓴다.
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { fmt, qs, signClass, type Context, type Json } from "../api";
import { themeSwitch, useSel } from "../ctx";
import { headNumbers, isHeld, pickSummary, pp, recentChanges, storyUsable, topThemes, verdict } from "../homeview";
import { PriceCell, useQuotes } from "../live";
import { relatedArticle } from "../learn/registry";
import { useApi, useMeta, useTimed, type Loaded } from "../hooks";
import { useViewer } from "../SideNav";
import { day, Line, when } from "../storyparts";
import { Card, Empty, ErrorBox, Loading, Pill, StaleBar, Stat } from "../ui";
import { rankText } from "./SimilarMarket";
import { trendOk } from "./TrendParts";
import { remainText } from "./Watch";

const FROM = { from: "홈" };

export function Home() {
  const { sel, timeParams } = useSel();
  const v = useViewer();
  const live = sel.mode === "live";
  const mk = useTimed<Json>("/api/market");
  const hq = useApi<Json>(`/api/home${qs(timeParams)}`, { poll: live ? 15000 : undefined });
  // 오늘의 시장 이야기 화면과 같은 조회 규칙: 고정·재생이면 그 날짜·시각까지의 이야기만
  const st = useApi<Json>(v.ready ? `/api/market-stories/story${qs({ date: live ? undefined : sel.date, t: live ? undefined : sel.t })}` : null, { poll: live ? 60000 : undefined });
  const story = storyUsable(st.data) ? st.data : null;
  const held = isHeld(mk.env?.context);
  return (
    <div className="home">
      <StaleBar on={mk.stale || hq.stale} />
      <Verdict mk={mk} story={story} st={st} />
      <Summary mk={mk} session={hq.data?.session} st={st} story={story} />
      <Changes mk={mk} />
      <Themes mk={mk} />
      <Cands mk={mk} held={held} />
      <Watches hq={hq} />
      <SimilarOne story={story} />
      <Related m={mk.data} c={mk.env?.context} s={hq.data?.session} />
    </div>
  );
}

function Rows({ label, children }: { label: string; children: ReactNode }) {
  return <ul className="home-rows" aria-label={label}>{children}</ul>;
}

// ---------------- 0. 오늘의 결론: 시장 온도, 가장 강한 신호 1개, 오늘 확인할 것 2개(10초 안에 오늘 성격이 보이게)
const TONE_CLS: Record<string, string> = { 우호: "ok", 중립: "info", 주의: "warn" };
export function Verdict({ mk, story, st, compact }: { mk: Loaded<Json>; story: Json | null; st: Loaded<Json>; compact?: boolean }) {
  const { sel, go } = useSel();
  const meta = useMeta().data;
  const v = useViewer();
  if ((!mk.data && !mk.error) || (v.ready && !st.data && !st.error)) return null;   // 자료가 다 오기 전에는 결론을 바꿔 가며 보이지 않는다
  const d = verdict(mk.data, story);
  if (!d) return null;
  return (
    <section className={`card wide home-verdict tone-${TONE_CLS[d.tone]}`} aria-labelledby="home-verdict-h">
      <div className="hv-head"><h2 id="home-verdict-h">오늘의 결론</h2><span className={`pill pill-${TONE_CLS[d.tone]}`}>시장 온도 {d.tone}</span><span className="small muted">{d.why}</span></div>
      {d.signal && <p className="hv-signal"><span className="small muted">가장 강한 신호 · {d.signalFrom}</span><b>{d.signal}</b></p>}
      {d.aux && <p className="small muted hv-aux">닮은 과거 · {d.aux}</p>}
      <ol className="hv-checks" aria-label="오늘 확인할 것">{d.checks.map((c) => (
        <li key={c.text}><span>{c.text}</span>{!compact && <button type="button" className="ghost small-btn" onClick={() => go(c.path, c.theme ? themeSwitch(sel, c.theme, meta?.theme_members) : {}, { ...FROM, hash: c.hash })}>{c.label}</button>}</li>))}</ol>
      <p className="xs muted">{d.basis} 기준으로 정리한 설명용 판단입니다. 앞으로 오르거나 내린다는 예측이나 매매 권유가 아닙니다.</p>
    </section>
  );
}

// ---------------- 1·2. 시장 요약과 대표 숫자
function Summary({ mk, session: s, st, story }: { mk: Loaded<Json>; session?: Json; st: Loaded<Json>; story: Json | null }) {
  const { go, isLive } = useSel();
  const v = useViewer();
  const m = mk.data, c = mk.env?.context;
  const storyWait = v.ready === false || (!st.data && !st.error);
  // 장중이 아니면 어떤 해설을 쓸지 정해질 때까지 기다린다(문장이 바뀌며 깜빡이지 않게)
  const wait = (!m && !mk.error) || (s?.phase !== "intraday" && storyWait);
  const p = pickSummary(s || null, m, story);
  const nums = headNumbers(m, c, story, s?.today);
  const past = !!s && s.today !== s.date;
  return (
    <section className="card wide home-sum" aria-labelledby="home-h1">
      <div className="home-top">
        <div>
          <h1 id="home-h1">{s && s.phase === "closed" ? "최근 거래일의 시장 흐름" : "오늘의 시장 흐름"}</h1>
          {s && <div className="muted small">{day(s.today)} <b>{s.label}</b>
            {past && ` · 최근 거래일 ${day(s.date)}`}{s.waiting && " · 오늘 자료를 아직 받지 못했습니다"}{s.calendar === "unknown" && isLive && " · 거래일 여부 확인 전"}</div>}
        </div>
        <div className="actions">
          <button type="button" className="primary" onClick={() => go("/stories", {}, FROM)}>시장 이야기 보기</button>
          <button type="button" className="ghost" onClick={() => go("/market", {}, FROM)}>시장 현황 보기</button>
          {s && ["post", "closed"].includes(s.phase) && s.replayable && <button type="button" className="ghost" onClick={() => go("/replay", { mode: "replay", date: s.date, t: "09:05" }, FROM)}>이날 다시 보기</button>}
        </div>
      </div>
      {mk.error && !m && <ErrorBox error={mk.error} what="시장 요약" onRetry={mk.reload} />}
      {wait ? <Loading /> : p.kind === "market" ? <FromMarket m={m!} asOf={c?.as_of_kst} date={past ? s!.date : undefined} />
        : p.kind === "story" ? <FromStory o={story!} />
        : !mk.error && <p className="muted">{m?.status || "자료 없음"}: 이 시각에 쓸 수 있는 시장 집계와 해설이 아직 없습니다. 자료가 들어오면 이 자리에 표시합니다.</p>}
      {!wait && nums.length > 0 && (
        <div className="home-nums" role="group" aria-label="시장 숫자">
          {nums.map((n) => <Stat key={n.label} label={n.label} cls={n.pct != null ? signClass(n.pct) : undefined} value={<>{n.value}{n.pct != null && <> <span className="stat-pct">{fmt.pct(n.pct)}</span></>}</>} sub={n.sub} />)}
        </div>
      )}
      <div className="small muted">어제부터의 흐름을 글로 읽으려면 시장 이야기로, 지금 테마와 지수를 표로 견주려면 시장 현황으로 가세요.</div>
    </section>
  );
}

function FromMarket({ m, asOf, date }: { m: Json; asOf?: string; date?: string }) {
  const st = m.story;
  const ids: string[] = [...new Set<string>(st.reasons.flatMap((r: Json) => r.evidence))].filter((k) => m.evidence?.[k]);
  return (
    <>
      <p className="lede">{date && `${day(date)} `}{st.headline}</p>
      <ul className="home-why">{st.reasons.slice(0, 1).map((r: Json) => <li key={r.text}>{r.text}</li>)}</ul>
      <details className="more small">
        <summary>근거와 집계 범위 · {asOf && asOf.slice(11, 16) >= "15:30" ? "15:30 마감" : asOf?.slice(11, 16)} 기준</summary>
        <ul className="plain">{ids.map((k) => { const e = m.evidence[k]; return <li key={k}><b>{e.label}</b> {fmt.ev(e)} · {e.basis}{e.data_until && ` · ${e.data_until}분봉까지`}</li>; })}</ul>
        <p className="muted">{m.scope?.label} · 전일 같은 시각과 비교: {st.prev_compare} · {st.no_cause}</p>
      </details>
    </>
  );
}

function FromStory({ o }: { o: Json }) {
  const lines: Json[] = o.scenes.summary.lines;
  return (
    <>
      <p className="lede">{o.ai ? o.ai.title : o.scenes.summary.title}</p>
      <div className="home-why-story">{lines.slice(0, 1).map((x) => <Line key={x.id} s={x} names={o.provider_names} />)}</div>
      <div className="small muted">{day(o.date)} {o.phase_ko} 해설 · 자료 기준 {o.as_of_kst} · {when(o.created_at)}에 저장{o.fresh?.text && ` · ${o.fresh.text}`}</div>
    </>
  );
}

// ---------------- 3. 지금 달라진 것
function Changes({ mk }: { mk: Loaded<Json> }) {
  const { sel, go } = useSel();
  const meta = useMeta().data;
  const m = mk.data, c = mk.env?.context;
  const rows = recentChanges(m, 4);
  const open = (x: Json) => go("/market", { mode: "fixed", date: c?.date, t: x.avail_kst?.slice(11) || x.t, ...(x.theme_id ? themeSwitch(sel, x.theme_id, meta?.theme_members) : {}) }, FROM);
  return (
    <Card title="지금 달라진 것" sub="누르면 그 시각의 지수와 테마를 볼 수 있습니다" right={rows.length > 0 && <button type="button" className="ghost small-btn" onClick={() => go("/market", {}, { ...FROM, hash: "market-changes" })}>전체 보기</button>}>
      {!m ? (mk.error ? <p className="muted small">시장 자료를 받지 못했습니다.</p> : <Loading />) : rows.length === 0 ? <Empty>{m.status === "ok" ? "아직 기록된 변화가 없습니다." : "분봉이 들어오면 변화를 시간순으로 보여 드립니다."}</Empty> : (
        <Rows label="최근 변화">{rows.map((x) => (
          <li key={`${x.t}${x.label}`}><button type="button" className="home-row" onClick={() => open(x)}>
            <span><span className="t">{x.t}</span><b>{x.label}</b></span><span aria-hidden className="muted">›</span><span className="sub">{x.reason}</span>
          </button></li>))}</Rows>
      )}
    </Card>
  );
}

// ---------------- 4. 거래대금이 모이는 테마
function Themes({ mk }: { mk: Loaded<Json> }) {
  const { sel, go } = useSel();
  const meta = useMeta().data;
  const m = mk.data;
  const rows = topThemes(m, 3);
  return (
    <Card title="거래대금이 모이는 테마" sub="시장 거래대금 대비 비중입니다. 누르면 이끄는 종목이 나옵니다">
      {!m ? (mk.error ? <p className="muted small">시장 자료를 받지 못했습니다.</p> : <Loading />) : rows.length === 0 ? <Empty>이 시각에 집계할 수 있는 테마가 없습니다.</Empty> : (
        <Rows label="주도 테마">{rows.map((t) => {
          const n = t.members_priced ?? t.members_observed;
          return (
            <li key={t.theme_id}><button type="button" className="home-row" aria-label={`${t.name} 테마 열기`} onClick={() => go("/theme", themeSwitch(sel, t.theme_id, meta?.theme_members), FROM)}>
              <b>{t.name}</b><span className="num"><b>{fmt.ratio(t.share)}</b> <span className="muted small">10분 {pp(t.share_change_10m_pp)}</span></span>
              <span className="sub">{t.movement?.kind || t.state} · {n}종목 중 {t.up}종목 상승</span>
            </button></li>);
        })}</Rows>
      )}
    </Card>
  );
}

// ---------------- 5. 조건에 포착된 종목
function Cands({ mk, held }: { mk: Loaded<Json>; held: boolean }) {
  const { sel, go } = useSel();
  const m = mk.data;
  const ok = m?.status === "ok";
  const tr = ok && trendOk(m.trend) ? m.trend : null;
  // 전 종목 추세 자료가 없을 때만 기존 종목 찾기 조회(읽기 전용)를 쓴다
  const { timeParams } = useSel();
  const dq = useApi<Json>(ok && !tr && !held ? `/api/discovery${qs(timeParams)}` : null, { poll: sel.mode === "live" ? 30000 : undefined });
  const list: Json[] = (tr ? tr.candidates : dq.data?.candidates) || [];
  const wait = !m ? !mk.error : ok && !tr && !held && !dq.data && !dq.error;
  return (
    <div className="home-m-cands"><Card title="조건에 포착된 종목" sub="추천이 아닙니다. 누르면 채운 조건을 볼 수 있습니다" right={<button type="button" className="ghost small-btn" onClick={() => go("/symbol", {}, FROM)}>종목 찾기</button>}>
      {wait ? <Loading /> : held ? <Empty>자료가 늦어 새 포착 판단을 미루고 있습니다.</Empty>
        : !ok || (!tr && dq.error) ? <Empty>자료가 부족해 지금은 조건을 확인할 수 없습니다.</Empty>
        : list.length === 0 ? <Empty>지금 조건에 맞는 종목이 없습니다.</Empty> : (
          <Rows label="포착된 종목">{list.slice(0, 3).map((r) => {
            const d = tr ? r.day_pct : r.inputs?.change_pct;
            return (
              <li key={r.symbol}><button type="button" className="home-row" aria-label={`${r.name} 종목 열기`} onClick={() => go("/symbol", { symbol: r.symbol }, { ...FROM, why: (r.reasons || []).slice(0, 3).join(" · ") })}>
                <b>{r.name}</b><span className={`num ${signClass(d)}`}>당일 {fmt.pct(d)}</span>
                <span className="sub">{(r.reasons || []).slice(0, 3).join(" · ") || "포착 이유는 종목 화면에서 볼 수 있습니다"}</span>
              </button></li>);
          })}</Rows>)}
      {tr?.formula && list.length > 0 && <details className="more small"><summary>확인할 조건 · {tr.label}</summary><p className="muted">{tr.formula}</p></details>}
      {!tr && list.length > 0 && <p className="small muted">종목 화면에서 충족한 조건과 남은 조건을 확인할 수 있습니다.</p>}
    </Card></div>
  );
}

// ---------------- 6. 관찰 목록(읽기 전용)
function Watches({ hq }: { hq: Loaded<Json> }) {
  const { go } = useSel();
  const w = hq.data?.watch;
  const quotes = useQuotes((w?.items || []).map((x: Json) => x.symbol));
  const open = <button type="button" className="ghost small-btn" onClick={() => go("/watch", {}, FROM)}>관찰 목록 열기</button>;
  const n = (k: string) => w.summary[k] ?? 0;
  return (
    <div className="home-m-watch"><Card title="관찰 목록" sub="최근에 바뀐 순서입니다. 누르면 남은 조건이 나옵니다" right={w?.total !== 0 && open}>
      {!w ? (hq.error ? <ErrorBox error={hq.error} what="관찰 상태" onRetry={hq.reload} /> : <Loading />)
        : !w.allowed ? <Empty>관찰은 회원마다 따로 저장하므로 로그인하면 여기에서 볼 수 있습니다.</Empty>
        : w.error ? <Empty>{w.error}. 관찰 화면에서 확인해 주세요.</Empty>
        : w.total === 0 ? <Empty action={<button type="button" onClick={() => go("/symbol", {}, FROM)}>종목 찾기</button>}>이날 관찰 중인 종목이 없습니다.</Empty> : <>
          <div className="home-counts">{["충족", "근접", "무효", "지연", "관찰 중"].map((k) => <span key={k}>{k} <b>{n(k)}</b></span>)}</div>
          <Rows label="최근 관찰">{w.items.map((x: Json) => (
            <li key={x.watch_id}><button type="button" className="home-row" aria-label={`${x.name} ${x.strategy_name} 관찰 열기`} onClick={() => go(`/watch?watch_id=${x.watch_id}`, {}, FROM)}>
              <span><b>{x.name}</b> <span className="muted small">{x.strategy_name}</span> <PriceCell q={quotes[x.symbol]} price={x.last_price} pct={x.change_pct} /></span>
              <span><Pill s={x.state} />{x.bucket !== x.state && <span className="small muted"> {x.bucket}</span>}</span>
              <span className="sub">{[x.hold_reason || (remainText(x) !== "-" && `남은 조건: ${remainText(x)}`), x.last_change_kst && `${x.last_change_kst.slice(11, 16)}에 바뀜`].filter(Boolean).join(" · ") || "아직 상태 변화가 없습니다"}</span>
            </button></li>))}</Rows>
        </>}
    </Card></div>
  );
}

// ---------------- 7. 유사 시장(저장된 해설에 유효한 사례가 있을 때만)
function SimilarOne({ story: o }: { story: Json | null }) {
  const { go, link } = useSel();
  const s = o?.scenes.similar;
  const c = s && !s.query_note ? s.cases?.[0] : null;
  if (!o || !c) return null;
  return (
    <div className="wide home-m-sim"><Card title="비슷했던 시장이 있었을까?" sub={`${day(o.date)} ${o.phase_ko} 해설이 비교한 결과입니다. 앞으로의 방향이나 기법의 성공 확률이 아닙니다`}
      right={<button type="button" className="ghost small-btn" onClick={() => go(`/stories/similar?${new URLSearchParams({ key: o.sim_key, pick: c.date })}`, {}, FROM)}>자세히 비교하기</button>}>
      <p style={{ margin: "0 0 4px" }}><b>{c.date}</b> {c.title}</p>
      <p className="muted small" style={{ margin: "4px 0 0" }}>{[rankText(c.percentile), `자료 충족 ${c.coverage.toFixed(0)}%`, s.population?.text && `비교 대상 ${s.population.text}`].filter(Boolean).join(" · ")} · <Link to={link("/stories")}>해설 전체 보기</Link></p>
    </Card></div>
  );
}

// ---------------- 8. 관련 개념 배우기(상황이 정확히 맞을 때 한 줄)
function Related({ m, c, s }: { m: Json | null; c?: Context; s?: Json }) {
  const { go } = useSel();
  const a = relatedArticle(m, c, s);
  if (!a) return null;
  return <div className="wide home-learn"><span className="t">관련 개념</span><span>{a.homeCaption || a.title}</span><button type="button" className="link" aria-label={`${a.title} 읽어보기`} onClick={() => go(`/learn/${a.slug}`, {}, FROM)}>읽어보기</button></div>;
}
