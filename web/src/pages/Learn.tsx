// 투자 이야기: 필요할 때 찾아 보는 체험형 설명(/learn, /learn/:slug). 시장 자료를 자동으로 부르지 않는다.
// 진도·점수·정해진 순서는 두지 않는다. 실제 화면 연결은 사용자가 고른 종목·기법·날짜로만 이어진다.
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useSel } from "../ctx";
import { useApi, useMeta, useViewState } from "../hooks";
import { bySlug, PUBLISHED, searchArticles, TOPICS, type Article } from "../learn/articles";
import { Lab } from "../learn/Labs";
import { useShelf } from "../learn/store";
import { DayOptions } from "../DayOptions";
import { Empty, ErrorBox, Loading } from "../ui";

const PARTS: [string, string][] = [["ask", "궁금증"], ["talk", "짧은 대화"], ["why", "왜 보는가"], ["try", "직접 바꿔 보기"], ["limits", "항상 그럴까?"], ["real", "실제 화면에서 확인하기"]];

// ---------------- 목록
export function LearnList() {
  const { link } = useSel();
  const { shelf, kept, ready, toggleFav } = useShelf();
  const [v, setV] = useViewState("learn", { q: "", topic: "", fav: false });
  const list = searchArticles(v.q, v.topic).filter((a) => !v.fav || shelf.fav.includes(a.id));
  const recent = shelf.recent.map((r) => ({ r, a: PUBLISHED.find((a) => a.id === r.id) })).filter((x): x is { r: typeof x.r; a: Article } => !!x.a).slice(0, 3);
  return (
    <div className="learn">
      <p className="muted">낯선 말이 나왔을 때 찾아 보세요. 숫자를 직접 바꿔 보며 이해하고, 실제 화면에서 이어서 확인할 수 있습니다.</p>
      <div className="learn-find">
        <input type="search" aria-label="제목·용어 찾기" placeholder="제목이나 용어로 찾기 (예: VWAP, 돌파)" value={v.q} onChange={(e) => setV({ ...v, q: e.target.value })} />
        <div className="chips" role="group" aria-label="주제">
          {["", ...TOPICS].map((t) => <button key={t} type="button" className={`chip ${v.topic === t ? "on" : ""}`} aria-pressed={v.topic === t} onClick={() => setV({ ...v, topic: t })}>{t || "전체"}</button>)}
          <button type="button" className={`chip ${v.fav ? "on" : ""}`} aria-pressed={v.fav} onClick={() => setV({ ...v, fav: !v.fav })}>★ 즐겨찾기</button>
        </div>
      </div>
      {list.length === 0 ? <Empty action={<button type="button" className="ghost" onClick={() => setV({ q: "", topic: "", fav: false })}>전체 보기</button>}>{v.fav && shelf.fav.length === 0 ? "아직 즐겨찾기한 이야기가 없습니다." : "찾는 말이 들어 있는 이야기가 없습니다."}</Empty> : (
        <ul className="learn-list">{list.map((a) => {
          const on = shelf.fav.includes(a.id);
          return (
            <li key={a.id}>
              <Link to={link(`/learn/${a.slug}`)}><span className="small muted">{a.topic}</span><b>{a.title}</b><span className="small">{a.question}</span></Link>
              <button type="button" className="ghost fav" aria-pressed={on} aria-label={`${a.title} 즐겨찾기`} title={on ? "즐겨찾기 해제" : "즐겨찾기"} onClick={() => toggleFav(a.id)}>{on ? "★" : "☆"}</button>
            </li>);
        })}</ul>
      )}
      {recent.length > 0 && <p className="small muted learn-recent">최근 읽은 이야기: {recent.map(({ r, a }, i) => {
        const part = PARTS.find(([k]) => k === r.section);
        return <span key={a.id}>{i > 0 && " · "}<Link to={link(`/learn/${a.slug}`) + (part ? `#${part[0]}` : "")}>{a.title}</Link>{part && ` (${part[1]})`}</span>;
      })}</p>}
      {ready && <p className="small muted">{kept ? "즐겨찾기와 읽은 기록은 이 기기에서만 유지됩니다." : "즐겨찾기와 읽은 기록은 이 창을 닫을 때까지만 유지됩니다."}</p>}
    </div>
  );
}

// ---------------- 상세
export function LearnDetail() {
  const { slug } = useParams();
  const { link } = useSel();
  const a = bySlug(slug);
  if (!a) return <Empty action={<Link to={link("/learn")}>투자 이야기 목록으로</Link>}>없는 이야기입니다.</Empty>;
  return <Detail key={a.id} a={a} />;
}

function Detail({ a }: { a: Article }) {
  const { link } = useSel();
  const { shelf, ready, toggleFav, visit } = useShelf();
  useEffect(() => { if (ready) visit(a.id); }, [a.id, ready, visit]);
  // 읽던 위치: 화면 위쪽에 걸린 부분을 기억한다(목록에서 이어 볼 수 있게)
  useEffect(() => {
    if (!ready || typeof IntersectionObserver === "undefined") return;
    const io = new IntersectionObserver((es) => { for (const e of es) if (e.isIntersecting && window.scrollY > 0) visit(a.id, e.target.id); }, { rootMargin: "-25% 0px -65% 0px" });
    for (const [k] of PARTS) { const el = document.getElementById(k); if (el) io.observe(el); }
    return () => io.disconnect();
  }, [a.id, ready, visit]);
  const on = shelf.fav.includes(a.id);
  const jump = (k: string) => document.getElementById(k)?.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  return (
    <article className="learn learn-d">
      <div className="learn-h"><div><Link className="small" to={link("/learn")}>투자 이야기</Link> <span className="small muted">· {a.topic}</span><h1>{a.title}</h1></div>
        <button type="button" className="ghost fav" aria-pressed={on} aria-label="즐겨찾기" title={on ? "즐겨찾기 해제" : "즐겨찾기"} onClick={() => toggleFav(a.id)}>{on ? "★" : "☆"}</button></div>
      <nav className="st-toc" aria-label="이야기 바로가기">{PARTS.map(([k, l]) => <a key={k} href={`#${k}`} onClick={(e) => { e.preventDefault(); jump(k); }}>{l}</a>)}</nav>
      <section id="ask"><p className="learn-q">{a.question}</p></section>
      <section id="talk"><h2>짧은 대화</h2><dl className="talk">{a.talk.map((t) => <div key={t.text}><dt>{t.who}</dt><dd>{t.text}</dd></div>)}</dl></section>
      <section id="why"><h2>왜 보는가</h2>{a.why.map((x) => <p key={x}>{x}</p>)}</section>
      <section id="try"><h2>직접 바꿔 보기</h2><Lab kind={a.lab} /></section>
      <section id="limits"><h2>항상 그럴까?</h2><ul>{a.limits.map((x) => <li key={x}>{x}</li>)}</ul></section>
      <section id="real"><h2>실제 화면에서 확인하기</h2><Real a={a} /></section>
    </article>
  );
}

function Real({ a }: { a: Article }) {
  return a.target === "market-numbers" ? <ToMarket /> : a.target === "story-vwap" ? <ToStory /> : <ToReplay />;
}
const FROM = { from: "투자 이야기" };

function ToMarket() {
  const { go } = useSel();
  return <><p>오늘의 시장 화면에서 지수와 상승 종목 비율을 나란히 볼 수 있습니다. 어떤 종목들을 세었는지도 함께 적혀 있습니다.</p>
    <button type="button" className="primary" onClick={() => go("/market", {}, { ...FROM, hash: "market-numbers" })}>시장 숫자 보기</button></>;
}

/** 종목과 저장된 기법을 직접 고른 뒤에만 연다: 고르지 않으면 이야기 차트가 예시 종목·5분 ORB 로 열리기 때문이다 */
function ToStory() {
  const { sel, set, go } = useSel();
  const meta = useMeta();
  const st = useApi<any[]>("/api/strategies");
  const [q, setQ] = useState("");
  const [pick, setPick] = useState(false);
  if (st.error || meta.error) return <ErrorBox error={st.error || meta.error} what="종목·기법 목록" onRetry={() => { st.reload(); meta.reload(); }} />;
  if (!st.data || !meta.data) return <Loading />;
  const names: Record<string, any> = meta.data.symbols || {};
  const symbol = sel.symbol && names[sel.symbol] ? sel.symbol : undefined;
  const usable = st.data.filter((s) => s.status === "valid");
  const strat = usable.find((s) => s.strategy_id === sel.sid);
  const w = q.trim().toLowerCase();
  const hits = w ? Object.entries(names).filter(([c, x]) => c.includes(w) || String(x.name || "").toLowerCase().includes(w)).slice(0, 8) : [];
  // 고른 종목이 지금 테마에 없으면 테마 선택은 이어받지 않는다
  const choose = (s: string) => { set({ symbol: s, theme: sel.theme && (meta.data.theme_members?.[sel.theme] || []).includes(s) ? sel.theme : undefined }, { replace: true }); setQ(""); setPick(false); };
  return (
    <>
      <p>이야기 차트에서 실제 가격과 VWAP 선을 함께 볼 수 있습니다. 볼 종목과 기법을 골라 주세요.</p>
      <div className="learn-pick">
        <div><b>종목</b> {symbol && !pick ? <>{names[symbol].name} <button type="button" className="ghost small-btn" onClick={() => setPick(true)}>바꾸기</button></> : <>
          <input type="search" aria-label="종목 이름이나 코드" placeholder="종목 이름이나 코드" value={q} onChange={(e) => setQ(e.target.value)} />
          {w && (hits.length ? <ul className="learn-hits">{hits.map(([c, x]) => <li key={c}><button type="button" className="link" onClick={() => choose(c)}>{x.name} <span className="muted small">{c}</span></button></li>)}</ul> : <span className="small muted">맞는 종목이 없습니다.</span>)}</>}</div>
        <div><b>기법</b> {usable.length ? (
          <select aria-label="기법" value={strat?.strategy_id || ""} onChange={(e) => set({ sid: e.target.value || undefined, v: String(usable.find((s) => s.strategy_id === e.target.value)?.latest ?? "") || undefined }, { replace: true })}>
            <option value="">기법 고르기</option>{usable.map((s) => <option key={s.strategy_id} value={s.strategy_id}>{s.name}</option>)}
          </select>) : <button type="button" className="ghost small-btn" onClick={() => go("/lab", {}, FROM)}>기법 연구소에서 만들기</button>}</div>
      </div>
      <button type="button" className="primary" disabled={!symbol || !strat} onClick={() => go("/story?view=vwap", { symbol, sid: strat.strategy_id, v: sel.v || String(strat.latest) }, FROM)}>이야기 차트에서 VWAP 보기</button>
      {(!symbol || !strat) && <span className="small muted"> 종목과 기법을 모두 고르면 열 수 있습니다.</span>}
    </>
  );
}

function ToReplay() {
  const { sel, go } = useSel();
  const c = useApi<any>("/api/context");
  const [d, setD] = useState<string | null>(null);
  const [t, setT] = useState("09:05");
  if (c.error) return <ErrorBox error={c.error} what="재생할 수 있는 날" onRetry={c.reload} />;
  if (!c.data) return <Loading />;
  const days: string[] = c.data.days || [], past: string[] = c.data.past_days || [];
  if (!days.length && !past.length) return <Empty>재생할 수 있는 날이 아직 없습니다.</Empty>;
  const date = d || (sel.date && days.includes(sel.date) ? sel.date : days[days.length - 1] || past[past.length - 1]);
  const open = () => {
    try { sessionStorage.setItem("stockapp.view.replay", JSON.stringify({ reveal: "training" })); } catch { /* 저장 불가: 기본값이 모의훈련 */ }
    go("/replay", { mode: "replay", date, t }, FROM);
  };
  return (
    <>
      <p>지난 하루를 골라 모의훈련으로 열면, 그 시각까지 나온 봉만 보이고 다음 봉은 차례로 나타납니다.</p>
      <div className="learn-pick">
        <label><b>재생할 날</b> <select value={date} onChange={(e) => setD(e.target.value)}><DayOptions days={days} past={past} /></select></label>
        <label><b>시작 시각</b> <input type="time" min="09:01" max="15:30" step={60} value={t} onChange={(e) => e.target.value && setT(e.target.value)} /></label>
      </div>
      <button type="button" className="primary" onClick={open}>모의훈련으로 열기</button>
    </>
  );
}
