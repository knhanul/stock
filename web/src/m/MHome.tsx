// 스마트폰 홈. 고르는 규칙과 조회는 PC 홈과 같다(homeview.ts, /api/market·/api/home, 회원만 저장된 해설). 새 알림을 만드는 /api/monitor 는 부르지 않는다.
import { fmt, qs, signClass, type Json } from "../api";
import { themeSwitch, useSel } from "../ctx";
import { headNumbers, isHeld, pickSummary, pp, recentChanges, storyUsable, topThemes } from "../homeview";
import { PriceCell, useQuotes } from "../live";
import { useApi, useMeta, useScrollMemory, useTimed } from "../hooks";
import { PUBLISHED } from "../learn/articles";
import { relatedArticle } from "../learn/registry";
import { useShelf } from "../learn/store";
import { useViewer } from "../SideNav";
import { Chg, day } from "../storyparts";
import { Empty, ErrorBox, GuestNote, Loading, Pill } from "../ui";
import { trendOk } from "../pages/TrendParts";
import { remainText } from "../pages/Watch";
import { MCard, Pct, Row } from "./parts";

export function MHome() {
  const { sel, go, timeParams } = useSel();
  const v = useViewer();
  const live = sel.mode === "live";
  const meta = useMeta().data;
  const mk = useTimed<Json>("/api/market");
  const hq = useApi<Json>(`/api/home${qs(timeParams)}`, { poll: live ? 15000 : undefined });
  const st = useApi<Json>(v.ready && v.member ? `/api/market-stories/story${qs({ date: live ? undefined : sel.date, t: live ? undefined : sel.t })}` : null, { poll: live ? 60000 : undefined });
  const m = mk.data, c = mk.env?.context, s = hq.data?.session, w = hq.data?.watch;
  const quotes = useQuotes((w?.items || []).map((x: Json) => x.symbol));
  const story: Json | null = storyUsable(st.data) ? st.data : null;
  useScrollMemory("m.home", !!m);
  const held = isHeld(c), ok = m?.status === "ok";
  const tr = ok && trendOk(m.trend) ? m.trend : null;
  const dq = useApi<Json>(ok && !tr && !held ? `/api/discovery${qs(timeParams)}` : null, { poll: live ? 30000 : undefined });
  const cands: Json[] = (tr ? tr.candidates : dq.data?.candidates) || [];

  const storyWait = !v.ready || (v.member && !st.data && !st.error);
  const wait = (!m && !mk.error) || (s?.phase !== "intraday" && storyWait) || (!s && !hq.error);
  const p = pickSummary(s || null, m, story);
  const nums = headNumbers(m, c, story, s?.today);
  const changes = recentChanges(m, 3), themes = topThemes(m, 4);
  const openTheme = (id: string) => go("/theme", themeSwitch(sel, id, meta?.theme_members));
  const art = relatedArticle(m, c, s);
  return (
    <div className="m-col">
      <section className="m-hero" aria-labelledby="m-h1">
        <h1 id="m-h1">{s?.phase === "closed" ? "최근 거래일의 시장 흐름" : "오늘의 시장 흐름"}{s && <span className="m-phase">{s.label}</span>}</h1>
        {mk.error && !m && <ErrorBox error={mk.error} what="시장 요약" onRetry={mk.reload} />}
        {wait ? <Loading /> : p.kind === "market" ? <><p className="m-lede">{m!.story.headline}</p><p className="m-why">{m!.story.reasons[0]?.text}</p></>
          : p.kind === "story" ? <><p className="m-lede">{story!.ai ? story!.ai.title : story!.scenes.summary.title}</p><p className="m-why">{p.label} · 자료 기준 {story!.as_of_kst}</p></>
          : !mk.error && <p className="m-why">{m?.status || "자료 없음"}: 이 시각에 쓸 수 있는 시장 집계와 해설이 아직 없습니다.</p>}
        {!wait && s && s.today !== s.date && <p className="m-why">최근 거래일 {day(s.date)} 기준입니다.{s.waiting && " 오늘 자료를 아직 받지 못했습니다."}</p>}
        <button type="button" className="m-wide ghost" onClick={() => go("/market")}>시장 현황 자세히 보기</button>
      </section>

      {!wait && nums.length > 0 && <div className="m-nums" role="group" aria-label="시장 숫자">{nums.map((n) => (
        <div key={n.label} className="m-num"><span>{n.label}</span><b>{n.value}</b>{n.pct != null && <em className={signClass(n.pct)}>{fmt.pct(n.pct)}</em>}<small>{n.sub}</small></div>))}</div>}

      <MCard title="지금 달라진 것" sub="최근 것부터입니다" more={changes.length ? ["전체", () => go("/market", {}, { hash: "market-changes" })] : undefined}>
        {!m ? (mk.error ? <p className="muted small">시장 자료를 받지 못했습니다.</p> : <Loading />) : changes.length === 0 ? <Empty>{ok ? "아직 기록된 변화가 없습니다." : "분봉이 들어오면 변화를 시간순으로 보여 드립니다."}</Empty> : <Changes rows={changes} />}
      </MCard>
      <MCard title="시장 이야기" more={story ? ["읽기", () => go("/stories")] : undefined}>
        {!v.ready ? <Loading /> : !v.member ? <><GuestNote>공급처 자료 이용조건 때문에 로그인한 회원에게 보여 드립니다.</GuestNote><button type="button" className="link" onClick={() => go("/stories")}>여덟 장면 구성 미리 보기</button></>
          : story ? <button type="button" className="m-story" onClick={() => go("/stories")}><span className="small muted">{day(story.date)} {story.phase_ko} 이야기</span><b>{story.ai ? story.ai.title : story.scenes.summary.title}</b>
              {story.scenes.overnight?.rows?.length > 0 && <span className="small">간밤 {story.scenes.overnight.rows.slice(0, 3).map((r: Json, i: number) => <span key={r.series_id}>{i > 0 && " · "}{r.name} <Chg v={r.d1} unit={r.change_unit} /></span>)}</span>}</button>
          : st.error ? <ErrorBox error={st.error} what="시장 이야기" onRetry={st.reload} /> : !st.data ? <Loading /> : <Empty>아직 저장된 이야기가 없습니다.</Empty>}
      </MCard>

      <MCard title="거래대금이 모이는 테마" sub="시장 거래대금에서 차지하는 비중입니다. 종목이 겹쳐 합이 100%를 넘을 수 있습니다" more={["전체", () => go("/market", {}, { hash: "market-themes" })]}>
        {!m ? (mk.error ? <p className="muted small">시장 자료를 받지 못했습니다.</p> : <Loading />) : themes.length === 0 ? <Empty>이 시각에 집계할 수 있는 테마가 없습니다.</Empty> : (
          <ul className="m-swipe" aria-label="주도 테마">{themes.map((t) => (
            <li key={t.theme_id}><button type="button" className="m-tcard" onClick={() => openTheme(t.theme_id)}><b>{t.name}</b><span className="m-big">{fmt.ratio(t.share)}</span><span>평균 <Pct v={t.avg_change_pct} /></span><span className="small muted">10분 {pp(t.share_change_10m_pp)} · {t.up}/{t.members_priced ?? t.members_observed} 상승</span></button></li>))}</ul>)}
      </MCard>

      <MCard title="조건에 포착된 종목" sub="추천이 아니라 정해 둔 조건에 걸린 종목입니다" more={["종목 찾기", () => go("/symbol")]}>
        {(!m && !mk.error) || (ok && !tr && !held && !dq.data && !dq.error) ? <Loading /> : held ? <Empty>자료가 늦어 새 포착 판단을 미루고 있습니다.</Empty>
          : !ok || (!tr && dq.error) ? <Empty>자료가 부족해 지금은 조건을 확인할 수 없습니다.</Empty>
          : cands.length === 0 ? <Empty>지금 조건에 맞는 종목이 없습니다.</Empty>
          : <ul className="m-list">{cands.slice(0, 3).map((r) => <Row key={r.symbol} name={r.name} value={<Pct v={tr ? r.day_pct : r.inputs?.change_pct} />} sub={(r.reasons || []).slice(0, 2).join(" · ")} onClick={() => go("/symbol", { symbol: r.symbol }, { from: "홈", why: (r.reasons || []).slice(0, 3).join(" · ") })} />)}</ul>}
      </MCard>

      <MCard title="내 관찰" more={w?.total ? ["전체", () => go("/watch")] : undefined}>
        {!w ? (hq.error ? <ErrorBox error={hq.error} what="관찰 상태" onRetry={hq.reload} /> : <Loading />) : !w.allowed ? <GuestNote>관찰 상태는 내 목록이라 로그인이 필요해요.</GuestNote>
          : w.error ? <Empty>{w.error}. 관찰 화면에서 확인해 주세요.</Empty> : w.total === 0 ? <Empty>이날 관찰 중인 종목이 없습니다.</Empty> : <>
            <div className="m-counts">{["충족", "근접", "무효", "지연", "관찰 중"].map((k) => <span key={k}><b>{w.summary[k] ?? 0}</b>{k}</span>)}</div>
            <ul className="m-list">{w.items.map((x: Json) => <Row key={x.watch_id} name={x.name} tag={<Pill s={x.state} />} value={<PriceCell q={quotes[x.symbol]} price={x.last_price} pct={x.change_pct} />} sub={`${x.strategy_name} · ${x.hold_reason || (remainText(x) !== "-" ? `남은 조건: ${remainText(x)}` : "아직 상태 변화가 없습니다")}`} onClick={() => go(`/watch?watch_id=${x.watch_id}`)} />)}</ul></>}
      </MCard>

      <Learning art={art} />
    </div>
  );
}

/** 변화 기록(시간순 줄) */
export function Changes({ rows }: { rows: Json[] }) {
  return <ol className="m-tl">{rows.map((x, i) => <li key={`${x.t}${x.label}${i}`}><time>{x.t}</time><div><b>{x.label}</b>{x.reason && <span>{x.reason}</span>}</div></li>)}</ol>;
}

/** 지금 상황과 맞는 이야기가 있으면 그것을, 없으면 읽던 이야기를 한 줄로 */
function Learning({ art }: { art: ReturnType<typeof relatedArticle> }) {
  const { go } = useSel();
  const { shelf } = useShelf();
  const last = PUBLISHED.find((a) => a.id === shelf.recent[0]?.id);
  const a = art || last;
  return (
    <MCard title="개념 배우기" more={["전체", () => go("/learn")]}>
      {a ? <button type="button" className="m-story" onClick={() => go(`/learn/${a.slug}`)}><span className="small muted">{art ? "지금 시장과 관련된 개념" : "읽던 개념"}</span><b>{a.title}</b><span className="small">{a.summary}</span></button>
        : <p className="small muted">낯선 투자 용어를 만화와 체험으로 쉽게 풀었습니다. {PUBLISHED.length}편이 있습니다.</p>}
    </MCard>
  );
}
