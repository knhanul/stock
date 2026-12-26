// 개념 배우기: 필요할 때 찾아 보는 체험형 설명(/learn, /learn/:slug). 시장 자료를 자동으로 부르지 않는다.
// 진도·점수·정해진 순서는 두지 않는다. 실제 화면 연결은 사용자가 고른 종목·기법·날짜로만 이어진다.
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useSel } from "../ctx";
import { useApi, useMeta, useViewState } from "../hooks";
import { bySlug, PUBLISHED, searchArticles, TOPICS, type Article, type Talk, type TargetKey } from "../learn/articles";
import { CONCEPTS, type ConceptKey } from "../learn/registry";
import { comicsAt } from "../learn/comics";
import { Comics } from "../learn/ComicView";
import { Lab } from "../learn/Labs";
import { useShelf } from "../learn/store";
import { DayOptions } from "../DayOptions";
import { Empty, ErrorBox, Loading } from "../ui";

const PARTS: [string, string][] = [["ask", "궁금증"], ["talk", "짧은 대화"], ["why", "왜 보는가"], ["try", "직접 바꿔 보기"], ["limits", "항상 그럴까?"], ["one", "한 문장으로"], ["real", "실제 화면에서 확인하기"]];

/** 도입부 만화가 있으면 글 대화는 대본 보기로 접어 둔다 */
const hasIntro = (id: string) => comicsAt(id, "intro").length > 0;
const partName = (id: string, [k, l]: [string, string]) => (k === "talk" && hasIntro(id) ? "만화" : l);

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
              <Link to={link(`/learn/${a.slug}`)}><span className="small muted">{a.topic}</span><b>{a.title}</b><span className="small">{a.summary}</span></Link>
              <button type="button" className="ghost fav" aria-pressed={on} aria-label={`${a.title} 즐겨찾기`} title={on ? "즐겨찾기 해제" : "즐겨찾기"} onClick={() => toggleFav(a.id)}>{on ? "★" : "☆"}</button>
            </li>);
        })}</ul>
      )}
      {recent.length > 0 && <p className="small muted learn-recent">최근 읽은 이야기: {recent.map(({ r, a }, i) => {
        const part = PARTS.find(([k]) => k === r.section);
        return <span key={a.id}>{i > 0 && " · "}<Link to={link(`/learn/${a.slug}`) + (part ? `#${part[0]}` : "")}>{a.title}</Link>{part && ` (${partName(a.id, part)})`}</span>;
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
  if (!a) return <Empty action={<Link to={link("/learn")}>개념 배우기 목록으로</Link>}>없는 이야기입니다.</Empty>;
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
  const more = PUBLISHED.filter((x) => a.related.includes(x.id));
  const jump = (k: string) => document.getElementById(k)?.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  return (
    <article className="learn learn-d">
      <div className="learn-h"><div><Link className="small" to={link("/learn")}>개념 배우기</Link> <span className="small muted">· {a.topic}</span><h1>{a.title}</h1></div>
        <button type="button" className="ghost fav" aria-pressed={on} aria-label="즐겨찾기" title={on ? "즐겨찾기 해제" : "즐겨찾기"} onClick={() => toggleFav(a.id)}>{on ? "★" : "☆"}</button></div>
      <nav className="st-toc" aria-label="이야기 바로가기">{PARTS.map((x) => <a key={x[0]} href={`#${x[0]}`} onClick={(e) => { e.preventDefault(); jump(x[0]); }}>{partName(a.id, x)}</a>)}</nav>
      <section id="ask"><p className="learn-q">{a.opening}</p></section>
      {hasIntro(a.id) ? <section id="talk" aria-label="만화"><Comics id={a.id} at="intro" />
          <details className="learn-script"><summary>대본 보기</summary><p className="small muted">만화의 바탕이 된 대화 원문입니다. 숫자는 교육용 가상 사례입니다.</p><Says talk={a.talk} /></details></section>
        : <section id="talk"><h2>짧은 대화 <span className="pill pill-warn">교육용 가상 사례</span></h2><Says talk={a.talk} /></section>}
      <section id="why"><h2>왜 보는가</h2><p>{a.why}</p>{a.sections.map((x, i) => (
        <div key={x.heading}><h3>{x.heading}</h3><p>{x.body}</p>{x.formula && <p className="learn-f">{x.formula}</p>}
          {x.table && <div className="learn-tb"><table className="lab-cmp small"><caption className="sr-only">{x.heading}(교육용 가상 사례)</caption><thead><tr>{x.table.columns.map((c) => <th key={c} scope="col">{c}</th>)}</tr></thead>
            <tbody>{x.table.rows.map((r) => <tr key={r[0]}>{r.map((c, i) => i ? <td key={i}>{c}</td> : <th key={i} scope="row">{c}</th>)}</tr>)}</tbody></table></div>}
          <Comics id={a.id} at={`why:${i + 1}`} last={i === a.sections.length - 1} /></div>))}</section>
      <section id="try"><h2>직접 바꿔 보기</h2><Lab t={a.lab} /><Comics id={a.id} at="try" /></section>
      <section id="limits"><h2>항상 그럴까?</h2><p>{a.limits.body}</p><Says talk={a.limits.talk} /><Comics id={a.id} at="limits" /></section>
      <section id="one"><h2>한 문장으로 기억하기</h2><p>{a.takeaway}</p><Comics id={a.id} at="one" /></section>
      <section id="real"><h2>실제 화면에서 확인하기</h2><Real a={a} />
        {more.length > 0 && <p className="small muted learn-recent">이어볼 이야기: {more.map((m, i) => <span key={m.id}>{i > 0 && " · "}<Link to={link(`/learn/${m.slug}`)}>{m.title}</Link></span>)}</p>}</section>
    </article>
  );
}

function Says({ talk }: { talk: Talk[] }) {
  return <dl className="talk">{talk.map((t) => <div key={t.text}><dt>{t.who}</dt><dd>{t.text}</dd></div>)}</dl>;
}

type Link1 = Article["links"][number];
const FROM = { from: "개념 배우기" };

function Real({ a }: { a: Article }) {
  return <>{a.links.map((l) => l.to === "story-rsi" ? <RsiStory key={l.to} l={l} /> : <div key={l.to} className="learn-to"><p>{l.purpose}</p>
    {SCREENS[l.to] ? <ToScreen l={l} first={l === a.links[0]} /> : l.to.startsWith("replay-") ? <ToReplay l={l} kind={l.to.slice(7) as ReplayKind} /> : l.to === "lab-rsi" ? <ToLabInd l={l} ind="rsi" name="RSI" /> : l.to === "lab-atr" ? <ToLabInd l={l} ind="atr" name="ATR" />
      : l.to === "lab-themebreadth" ? <><p className="small">{l.label}: 비율(%) 조건과 시장 대비(%p) 조건은 서로 다른 기법이라 따로 엽니다.</p><p><ToLab l={{ ...l, label: "테마 동반 상승 조건 보기" }} k="themebreadth" first={false} /></p><p><ToLab l={{ ...l, label: "테마 상대강도 조건 보기" }} k="themers" first={false} /></p></>
      : STORY[l.to] ? <ToStory l={l} by={STORY[l.to]!} /> : <ToLab l={l} k={l.to.replace("lab-", "") as TechKey} first={l === a.links[0]} />}</div>)}</>;
}

const STORY: Partial<Record<TargetKey, keyof typeof isBy>> = { "story-vwap": "vwap", "story-orb": "orb", "story-pullback": "pullback", "story-signal": "any" };

/** 고를 것 없이 바로 여는 화면. 지금 선택·날짜·시각은 그대로 이어지고 체험의 가상 숫자는 넘기지 않는다 */
const SCREENS: Partial<Record<TargetKey, { path: string; hash?: string; note?: string }>> = {
  "market-numbers": { path: "/market", hash: "market-numbers" },
  "market-themes": { path: "/market", hash: "market-themes" },
  "theme-share": { path: "/theme", hash: "theme-numbers", note: "고른 테마가 없으면 첫 테마가 열리고, 화면에서 바꿀 수 있습니다." },
  "theme-members": { path: "/theme", hash: "theme-members", note: "고른 테마가 없으면 첫 테마가 열리고, 화면에서 바꿀 수 있습니다." },
  "symbol-find": { path: "/symbol", note: "종목 찾기의 조건은 '최근 15분' 상대 거래량이라 위 체험의 누적 배수와 다릅니다. 조건은 바꾸지 않습니다." },
  "symbol-strength": { path: "/symbol", note: "종목 찾기의 '시장 대비(%p)' 조건과 종목별 판정 이유에 나오는 값입니다. 비교 지수는 코스피이고 코스닥 종목도 같습니다. 조건과 고른 종목은 바꾸지 않습니다." },
  "symbol-exec": { path: "/symbol", note: "체결강도는 키움 실시간 체결을 구독한 종목에만 있습니다. 자료가 없으면 0이 아니라 '자료 없음'입니다. 빠른 필터 '체결강도 증가'는 120% 이상이면서 5분 전보다 높은 종목을 찾습니다. 필터와 고른 종목은 바꾸지 않습니다." },
  "theme-strength": { path: "/theme", hash: "theme-numbers", note: "테마 화면의 '시장 대비'는 구성 종목의 평균 등락률에서 지수 등락률을 뺀 값입니다. 고른 테마가 없으면 첫 테마가 열립니다." },
  "symbol-rank": { path: "/symbol", note: "종목 찾기의 '상승률 1위·거래대금 1위'는 지금 고른 종목 유형과 거래정지 제외 조건 안에서 뽑고, 후보 표의 '대금순위'는 그날 상장된 보통주 전체의 순위입니다. 조건과 고른 종목은 바꾸지 않습니다." },
  "theme-roles": { path: "/theme", hash: "theme-roles", note: "역할 카드의 거래대금 1위와 상승률 1위는 이 테마의 구성 종목 안에서만 비교합니다. 고른 테마가 없으면 첫 테마가 열립니다." },
  "theme-ratio": { path: "/theme", hash: "theme-numbers", note: "배수는 그날 장 시작 때의 구성 종목으로, 최근 10분 비중은 기준 시각의 구성 종목으로 계산합니다. 일부 종목만 관측하는 설정이거나 직전 거래일 분봉이 없는 종목이 있으면 배수 대신 '—'로 표시합니다. 고른 테마가 없으면 첫 테마가 열립니다." },
  "theme-average": { path: "/theme", hash: "theme-numbers", note: "'상승 종목'의 분모는 등락률이 확인된 종목 수입니다. 확인하지 못한 종목은 넣지 않고 관측 종목 수를 따로 적습니다. 고른 테마가 없으면 첫 테마가 열립니다." },
  "similar-score": { path: "/stories/similar", note: "로그인한 회원에게 보입니다. 마지막으로 저장된 결과와 전에 고른 조건을 그대로 열고, 분석을 새로 실행하지 않습니다." },
  "similar-compare": { path: "/stories/similar", hash: "sim-compare", note: "저장된 결과가 있을 때 '현재와 과거 비교'로 갑니다. 현재의 이후는 비워 두고, 아직 확인할 수 없는 값은 '계산 불가'로 표시합니다." },
  "experiment-fill": { path: "/experiment", note: "지난 실험을 고르면 거래마다 신호 확정, 부분 체결, 미체결 사유와 계산 규칙 버전을 볼 수 있습니다. 실험을 자동으로 실행하지 않고 설정도 바꾸지 않습니다. 실험의 처음 설정은 체결 시도 3봉, 슬리피지 1틱이라 위 체험과 다릅니다." },
  "experiment-report": { path: "/experiment", note: "지난 실험의 보고서에서 표본과 비용 전후 손익을 봅니다. 완료 거래가 1건 이하이면 승률을 보여 주지 않습니다. 실험을 자동으로 실행하지 않습니다." },
  "batch-compare": { path: "/batch", note: "지난 실행을 연 뒤 '전략 비교'에서 기간·대상·비용·자료가 같은 실행끼리 비교합니다. 검증을 자동으로 실행하지 않습니다." },
  "lab-exit": { path: "/lab", hash: "lab-exit", note: "보던 기법과 버전, 고치던 초안을 그대로 엽니다. '가상 실험 청산 가정'의 손절·목표·시간 칸이며 값은 바꾸지 않습니다. 화면에 있는 +3%, -2%는 실험용 기본값이고 추천 값이 아닙니다." },
  "experiment-net": { path: "/experiment", note: "지난 실험을 고르면 거래마다 비용 전후 손익을 볼 수 있습니다. 실현 손익비는 이 이야기의 체험용 계산이고 실험 화면에는 따로 나오지 않습니다. 실험을 자동으로 실행하지 않습니다." },
  "experiment-drawdown": { path: "/experiment", note: "지난 실험 보고서의 '3. 최대 손실'에서 봅니다. 그곳의 '최대 낙폭' %는 고점이 아니라 투입 금액으로 나눈 값입니다. 거래의 보유 시간이 겹쳐 자금 배분을 정할 수 없으면 낙폭과 자산 곡선을 만들지 않습니다. 실험을 자동으로 실행하지 않습니다." },
  "batch-curve": { path: "/batch", note: "일괄 검증은 여러 종목을 함께 다루고 종목 간 자금 배분 규칙이 없어 자산 곡선과 낙폭을 만들지 않습니다. 비어 있는 것은 0이라는 뜻이 아닙니다. 지난 실행의 '3. 최대 손실'에서 그 이유를 볼 수 있습니다." },
  "batch-split": { path: "/batch", note: "지난 실행을 열면 개발 구간과 검증 구간의 결과가 따로 나옵니다. 분리일은 검증 구간에 들어갑니다. 검증을 자동으로 실행하지 않고, 과최적화를 자동으로 판정하지도 않습니다." },
  "lab-versions": { path: "/lab", hash: "lab-versions", note: "보던 기법의 버전 목록으로 갑니다. 저장이나 복원은 하지 않고 고치던 초안도 그대로 둡니다." },
  "replay-view": { path: "/replay", note: "보던 날짜와 시각, 마지막에 고른 재생 방식을 그대로 엽니다. 처음 여는 경우는 모의훈련이고, 전체 복기는 화면에서 직접 골라야 켜집니다. 전체 복기를 본 날짜와 기법에는 '사전 노출' 안내가 나옵니다." },
  "batch-biased": { path: "/batch", note: "지난 실행을 연 뒤 '상세' 탭 맨 아래의 '비교: 사후 선택 편향'에서 봅니다. 그날 많이 오른 종목만 고른 비교용 결과이고 검증 결과에 합치지 않습니다. 검증을 자동으로 실행하지 않습니다." },
  "experiment-sample": { path: "/experiment", note: "지난 실험 보고서의 '1. 표본'에서 신호, 체결, 미체결 건수를 승률과 함께 봅니다. 완료 거래가 1건 이하이면 승률을 보여 주지 않고 30건 미만이면 표본 안내가 붙습니다. 실험을 자동으로 실행하지 않습니다." },
  "batch-sample": { path: "/batch", note: "지난 실행을 열면 '요약'에 개발·검증 구간별 표본이, '시장·시간대별'에 그룹별 거래 수가 나옵니다. 검증을 자동으로 실행하지 않습니다." },
  "batch-groups": { path: "/batch", note: "지난 실행을 연 뒤 '시장·시간대별' 탭에서 봅니다. 개발과 검증을 합친 전체 기간의 집계이고, 시장 환경은 장이 끝난 뒤의 지수로 나눈 사후 분류입니다. '하락장(지수 −)'에는 변화가 0이거나 지수 자료가 없는 날도 들어갈 수 있습니다. 검증을 자동으로 실행하지 않습니다." },
  "experiment-cost": { path: "/experiment", note: "왼쪽 '비용·유동성 가정'을 펼치면 지금 비용 설정이, 지난 실험 보고서의 '2. 비용 전후 성과'에 비용 전 손익, 비용, 비용 후 손익이 나옵니다. 체험의 가상 비용은 넘기지 않고 설정도 바꾸지 않습니다. 실험을 자동으로 실행하지 않습니다." },
  "batch-cost": { path: "/batch", note: "지난 실행의 '요약'에서 구간별 비용 전후 성과를, '전략 비교'에서 두 실행의 비용 기준이 같은지 봅니다. 검증을 자동으로 실행하지 않습니다." },
  "experiment-partial": { path: "/experiment", note: "지난 실험의 거래 표에서 수량이 '체결/주문'으로 나뉘어 있으면 부분 체결입니다. 그 거래를 고르면 나누어 체결된 시각과 취소된 잔량이 나옵니다. 참여 상한과 체결 시도 봉 수는 바꾸지 않습니다." },
  "batch-partial": { path: "/batch", note: "지난 실행을 연 뒤 '사례' 탭의 '부분 체결'과 '미체결'에서 봅니다. 그런 거래가 없으면 '없음'으로 나옵니다. 검증을 자동으로 실행하지 않습니다." },
  "experiment-intrabar": { path: "/experiment", note: "지난 실험의 거래 표에서 '표시' 칸의 '순서 불명'과 '낙관적 대안'을 봅니다. 결과에는 손절로 본 보수적 값만 들어가고 대안은 합치지 않습니다. 그런 거래가 없으면 표시도 없습니다." },
  "batch-intrabar": { path: "/batch", note: "지난 실행을 연 뒤 '상세' 탭의 거래 표에서 '표시' 칸을 봅니다. 순서 불명 거래가 없으면 표시가 없고, 위 체험은 실제 거래가 아닌 예시입니다. 검증을 자동으로 실행하지 않습니다." },
  "batch-alloc": { path: "/batch", note: "지난 실행의 '3. 최대 손실'에서 자산 곡선과 낙폭을 만들지 않는 이유를 봅니다. 일괄 검증은 거래가 실제로 겹치지 않았더라도 여러 종목을 다루는 한 같은 이유로 생략합니다. 검증을 자동으로 실행하지 않습니다." },
  "experiment-curve": { path: "/experiment", note: "지난 실험 보고서의 '3. 최대 손실'에서 봅니다. 거래마다 같은 금액을 넣고 청산한 순서대로 이은 모형이며 실제 계좌 평가액이 아닙니다. 거래가 2건 미만이거나 보유가 겹치면 곡선 대신 이유가 나옵니다." },
  "experiment-signals": { path: "/experiment", note: "지난 실험 보고서의 '1. 표본'에서 봅니다. 그곳의 '신호'는 거래 기록이 만들어진 신호의 수라서, 보유 중이라 건너뛴 신호는 들어 있지 않습니다. 건너뛴 신호의 수는 화면에 따로 나오지 않습니다." },
  "replay-state": { path: "/replay", note: "보던 날짜와 시각, 기법, 마지막에 고른 재생 방식을 그대로 엽니다. 재생은 그 시각 후보 종목의 신호 상태를 보여 주므로 실험의 신호 건수와 같지 않을 수 있습니다." },
  "batch-basis": { path: "/batch", note: "지난 실행을 연 뒤 '전략 비교'에서 다른 실행을 고르면 기준 차이, 조건 차이, 구간별 결과가 차례로 나옵니다. 비교는 저장된 결과로만 하고, 이 연결은 검증을 자동으로 실행하지 않습니다." },
  "market-share": { path: "/market", hash: "market-themes", note: "'거래대금 점유' 칸의 작은 글씨가 10분 전과의 차이(%p)입니다. 분모는 분봉을 관측한 종목을 한 번씩만 더한 합계라, 전 종목 시세로 적는 '시장 숫자'의 누적 거래대금과 다를 수 있습니다. 비교할 10분 전 자료가 없으면 '—'입니다." },
  "theme-sharechange": { path: "/theme", hash: "theme-numbers", note: "'거래대금 점유율' 옆 괄호가 10분 전과의 차이(%p)입니다. 관측한 구성 종목 수는 '관측'에서 봅니다. 고른 테마가 없으면 첫 테마가 열립니다." },
  "theme-leader": { path: "/theme", hash: "theme-detail", note: "'대장주 교체'는 5분 간격으로 최근 10분 1위가 바뀐 기록이고(바뀐 적이 없으면 이 줄은 없음), '거래대금 1위'는 누적 기준입니다. 장 시작 뒤 10분이 안 됐으면 그때까지의 누적으로 정하고, 동률이면 종목 코드 순서로 하나를 보여 줍니다. 고른 테마가 없으면 첫 테마가 열립니다." },
  "market-leader": { path: "/market", hash: "market-themes", note: "'대장주' 칸은 최근 10분 거래대금 1위이고, 10분 전과 다르면 '교체'가 붙습니다. 최근 10분 거래가 없으면 순위를 정하지 않고 '—'로 둡니다." },
  "symbol-history": { path: "/symbol", note: "'이력'에서 편입, 탈락, 재진입과 그때의 이유를 봅니다. 판단 보류 종목은 '미선정'에 이유와 함께 나옵니다. 최근 체결이 없어 '제외'된 종목은 그 시각의 판정에서 빠져 탈락 기록이 남지 않을 수 있습니다. 필터와 고른 종목은 바꾸지 않습니다." },
  "replay-history": { path: "/replay", note: "보던 날짜와 시각, 마지막에 고른 재생 방식을 그대로 엽니다. 사건 목록에 후보 편입, 탈락, 재진입이 나옵니다. 모의훈련에서는 고른 시각 이후의 사건을 보여 주지 않습니다." },
  "watch-near": { path: "/watch", note: "'근접'은 '집계 기준'의 규칙으로 정합니다. 무효나 충족인 관찰과 근접을 정할 수 없는 기법에는 남은 조건 수가 나오지 않을 수 있습니다. 마지막에 고른 관찰을 그대로 열고 새로 등록하지 않습니다. 실시간으로 볼 때는 평소처럼 새 전환이 서비스 안 알림으로 기록될 수 있습니다." },
  "lab-structure": { path: "/lab", note: "보던 기법과 고치던 초안을 그대로 엽니다. '조건 편집'에서 '모두', '하나 이상', '순서대로' 구조와 무효 조건을 봅니다. 저장이나 실행은 하지 않습니다." },
  "watch-alerts": { path: "/watch", note: "'상태 이력'은 전환을, '알림 이력'은 기록을 보여 줍니다. 알림 이력에는 억제된 전환도 '(억제)' 행으로 남아 전체 행 수가 신규 기록 수와 다릅니다. 외부로 보내는 알림은 없습니다. 새 기록은 실시간으로 볼 때만 생기고 과거나 고정 시각에서는 읽기만 합니다." },
  "replay-watch": { path: "/replay", note: "보던 날짜와 시각, 마지막에 고른 재생 방식을 그대로 엽니다. 재생은 그 시각 후보 종목의 신호 상태를 보여 주며, 내 관찰 목록의 알림 이력은 나오지 않고 새 알림도 만들지 않습니다." },
  "watch-data": { path: "/watch", note: "자료가 정상이 아니면 상세에 상태와 이유, 마지막 분봉이 나옵니다. 요약의 '지연' 칸에는 지연, 끊김, 수신 공백만 들어가고 '분봉 늦음'은 다른 칸에 있을 수 있으니 '보류' 문구를 함께 봅니다." },
  "symbol-data": { path: "/symbol", note: "종목을 골랐다면 '자료 상태'와 '지금(시각)'에서 마지막 분봉을 봅니다. 현재가 시각은 분봉이 늦을 때 그 이유에만 나옵니다. 고른 종목과 필터는 바꾸지 않습니다." },
  "replay-data": { path: "/replay", note: "보던 날짜와 시각, 마지막에 고른 재생 방식을 그대로 엽니다. 그 시각까지 도착한 자료만 쓰고, 수신 공백은 비어 있는 그대로 둡니다." },
  "similar-rank": { path: "/stories/similar", note: "로그인한 회원에게 보입니다. 사례마다 '상위 몇 %'와 유사도 점수가 함께 나오고, 비교일이 적으면 '순위 판단 어려움'으로 나옵니다. 화면 점수는 반올림한 값이라 같아 보여도 실제 점수는 다를 수 있습니다. 저장된 결과와 전에 고른 조건을 그대로 열고, 분석을 새로 실행하지 않습니다." },
  "similar-cover": { path: "/stories/similar", note: "로그인한 회원에게 보입니다. 사례의 '충족률'과 '비교에서 빠진 지표', 순위에서 뺀 날의 '제한 이유'를 봅니다. 화면의 유사도는 조정 점수이고, 원점수와 비교 가능 비중은 따로 나오지 않습니다. 저장된 결과만 열고 분석을 새로 실행하지 않습니다." },
  "similar-after": { path: "/stories/similar", hash: "sim-after", note: "로그인한 회원에게 보입니다. 저장된 결과가 있으면 '과거에는 어떻게 움직였을까'로 갑니다. 표의 '사례' 칸이 유효 사례 수입니다. 표는 기준 종가에서 시작하고, 비교 그래프의 0일은 그 시각에 알 수 있던 마지막 값이라 날짜가 다를 수 있습니다. 분석을 새로 실행하지 않습니다." },
  "similar-weight": { path: "/stories/similar", hash: "sim-compare", note: "로그인한 회원에게 보입니다. 저장된 결과가 있으면 '현재와 과거 비교'의 '그룹별 닮은 정도'에서 그룹 점수와 비중을 봅니다. 비중을 바꾸는 곳은 위쪽 '고급 설정'이고, 전에 고른 비중은 그대로 둡니다. 체험에서 고른 값은 보내지 않으며 분석을 새로 실행하지 않습니다." },
  "similar-span": { path: "/stories/similar", note: "로그인한 회원에게 보입니다. 사례 카드의 '비슷한 시기'와 위쪽의 '비교한 날' 수를 함께 봅니다. 사례 간격은 '고급 설정'과 '계산 방식과 비중'에 있습니다. 카드 수는 화면에서 고른 사례 수까지만 나오고, 비슷한 시기에 든 날이 며칠인지는 따로 나오지 않습니다. 분석을 새로 실행하지 않습니다." },
  "similar-spread": { path: "/stories/similar", hash: "sim-after", note: "로그인한 회원에게 보입니다. 저장된 결과가 있으면 표에서 오른 비율·중앙값·평균·최저와 최고를 나란히 보고, '흩어진 정도와 사례별 결과'를 펼치면 날짜별 값이 나옵니다. '보통 날' 칸은 검색 기간 전체의 집계라 대표 사례와 대상이 다르고, 오른 비율과 중앙값만 나옵니다. 분석을 새로 실행하지 않습니다." },
  "stories-fx": { path: "/stories", hash: "st-fx", note: "로그인한 회원에게 보입니다. '돈의 이동: 환율'에서 원·달러 환율의 변화와 기준일을 봅니다. 한국은행 매매기준율은 다른 줄로 나옵니다. 국내 지수는 아래 '그래서 우리 시장은'에 있습니다. 보던 날짜와 시각을 그대로 쓰고, 저장된 이야기가 없으면 안내만 나옵니다." },
  "stories-rates": { path: "/stories", hash: "st-rates", note: "로그인한 회원에게 보입니다. '돈의 가격: 금리'에서 국채 금리의 수준과 변화(bp)를 봅니다. 실제 금리를 체험의 할인율로 넣지 않습니다. 보던 날짜와 시각을 그대로 쓰고, 저장된 이야기가 없으면 안내만 나옵니다." },
  "stories-energy": { path: "/stories", hash: "st-energy", note: "로그인한 회원에게 보입니다. '에너지와 산업: 원유·구리'로 가고, 금은 바로 다음 '안전자산: 금'에 따로 있습니다. '숫자 자세히 보기'에서 1일·5일·20일 변화율을 같은 기간끼리 비교합니다. 가격은 가장 가까운 만기의 선물 기준입니다. 보던 날짜와 시각을 그대로 쓰고, 저장된 이야기가 없으면 안내만 나옵니다." },
  "stories-overnight": { path: "/stories", hash: "st-overnight", note: "로그인한 회원에게 보입니다. '간밤에 무슨 일이 있었나'에서 미국 지수와 거래일을, '그래서 우리 시장은'에서 코스피·코스닥을 봅니다. 지표마다 알 수 있게 된 시각은 맨 아래 '자료와 한계'에 있습니다. 보던 날짜와 시각을 그대로 쓰고, 저장된 이야기가 없으면 안내만 나옵니다." },
  "similar-timing": { path: "/stories/similar", note: "로그인한 회원에게 보입니다. 분석한 기준 시각과 장전·장중·장후 구분이 결과 맨 위에 나옵니다. 그 시각에 알 수 있던 자료만 비교에 씁니다. 전에 고른 조건을 그대로 두고 분석을 새로 실행하지 않습니다." },
  "stories-world": { path: "/stories", hash: "st-world", note: "로그인한 회원에게 보입니다. '세계시장 이야기'에서 금리, 환율, 원자재를 각자의 단위와 기준일로 봅니다. 보던 날짜와 시각을 그대로 쓰고, 저장된 이야기가 없으면 안내만 나옵니다." },
  "similar-items": { path: "/stories/similar", hash: "sim-compare", note: "로그인한 회원에게 보입니다. 저장된 결과가 있으면 '현재와 과거 비교'의 '지표별 비교'에서 지표마다 단위와 비중을 봅니다. 전에 고른 조건을 그대로 두고 분석을 새로 실행하지 않습니다." },
  "events-list": { path: "/stories/events", note: "로그인한 회원에게 보입니다. 사건을 고르면 확인된 사실, 해석, 불확실한 점, 알려진 때가 나뉘어 나옵니다. '사건 앞뒤 시장 변화'는 직접 눌러야 계산합니다. 전에 고른 찾기 조건을 그대로 둡니다." },
  "stories-events": { path: "/stories", hash: "st-overnight", note: "로그인한 회원에게 보입니다. '간밤에 무슨 일이 있었나'의 '이 기간에 확인된 사건'을 봅니다. 출처를 확인한 사건이 없으면 없다고 나옵니다. 보던 날짜와 시각을 그대로 쓰고, 저장된 이야기가 없으면 안내만 나옵니다." },
  "stories-ai": { path: "/stories", hash: "st-summary", note: "로그인한 회원에게 보입니다. AI가 다듬은 글이면 그렇다고 적혀 있고, '바탕이 된 문장과 근거'를 펼치면 규칙으로 만든 문장이 나옵니다. AI 글이 없으면 규칙 문장만 나옵니다. AI를 새로 부르지 않습니다. 보던 날짜와 시각을 그대로 쓰고, 저장된 이야기가 없으면 안내만 나옵니다." },
  "events-source": { path: "/stories/events", note: "로그인한 회원에게 보입니다. 사건마다 근거 수준이 붙어 있고, 고르면 출처와 불확실한 점이 나옵니다. 출처 주소가 열렸다는 것이 내용이 모두 맞다는 뜻은 아닙니다." },
  "calendar": { path: "/stories/calendar", note: "로그인한 회원에게 보입니다. 이번 주 일정이 열리고, 만기일을 고르면 그날의 근거와 '만기일에 장 끝의 움직임이 평소보다 컸는가?' 비교가 나옵니다. 자료가 적으면 크다·작다를 말하지 않습니다." },
  "calendar-story": { path: "/stories", hash: "st-watch", note: "로그인한 회원에게 보입니다. '오늘 주목할 것'의 '예정된 일정'에서 오늘 일정과 다음 국내 거래일 전까지의 일정을 봅니다. 저장된 이야기가 없으면 일정만 나옵니다." },
  "flow-stories": { path: "/stories", note: "로그인한 회원에게 보입니다. 보던 날짜와 시각을 그대로 쓰고, 저장된 이야기가 없으면 안내만 나옵니다." },
  "flow-theme": { path: "/theme", note: "보던 테마와 시각을 그대로 엽니다. 고른 테마가 없으면 첫 테마가 열립니다." },
  "flow-symbol": { path: "/symbol", note: "보던 종목과 조건을 그대로 엽니다. 체험의 가상 종목 A는 전달하지 않습니다." },
  "flow-watch": { path: "/watch", note: "내 관찰 목록을 엽니다. 관찰을 새로 등록하거나 지우지 않습니다." },
  "flow-lab": { path: "/lab", note: "보던 기법과 고치던 초안을 그대로 엽니다. 저장하거나 새 버전을 만들지 않습니다." },
  "flow-replay": { path: "/replay", note: "보던 날짜와 시각, 마지막에 고른 재생 방식을 그대로 엽니다. 재생을 자동으로 시작하지 않습니다." },
  "flow-experiment": { path: "/experiment", note: "지난 실험의 보고서를 볼 수 있습니다. 실험을 자동으로 실행하지 않고 설정도 바꾸지 않습니다." },
  "flow-similar": { path: "/stories/similar", note: "로그인한 회원에게 보입니다. 저장된 결과와 전에 고른 조건을 그대로 열고, 분석을 새로 실행하지 않습니다." },
  "replay-outcome": { path: "/replay", note: "보던 날짜와 시각, 마지막에 고른 재생 방식을 그대로 엽니다. 모의훈련에서는 고른 시각 이후의 자료를 보여 주지 않습니다." },
  "stories-korea": { path: "/stories", hash: "st-korea", note: "로그인한 회원에게 보입니다. 수급은 일별 자료의 방향과 연속 거래일만 기준일과 함께 표시합니다." },
};

function ToScreen({ l, first }: { l: Link1; first: boolean }) {
  const { go } = useSel();
  const s = SCREENS[l.to]!;
  return <>{s.note && <p className="small muted">{s.note}</p>}<button type="button" className={first ? "primary" : "ghost"} onClick={() => go(s.path, {}, { ...FROM, hash: s.hash })}>{l.label}</button></>;
}

/** 이름·설명이 이 개념인 기법 */
const isTech = (k: ConceptKey | "themers") => (s: any) => (k === "themers" ? /테마 상대강도|theme_rel_strength/ : CONCEPTS[k].match).test(`${s.name} ${s.description || ""}`);
const isOrb = isTech("orb");
/** 종목 장면 차트로 열 수 있는 기법 */
const isBy: Record<"any" | "vwap" | "orb" | "rsi" | "pullback", (s: any) => boolean> = { any: () => true, vwap: () => true, orb: isOrb, pullback: isTech("pullback"), rsi: (s) => s.status === "valid" && s.chart_ind === "rsi" };

/** 개념에 맞는 기법: 보던 기법이 같은 개념이면 그 버전 그대로, 아니면 이름을 밝힌 기본 기법. 체결강도는 자료가 없는 날에도 조건은 볼 수 있게 한다 */
const TECH = { vwap: "vwap_cross", orb: "orb_story", exec: "exec_strength", pullback: "pullback_rebound", failed: "failed_breakout", valuerank: "value_top", valueratio: "theme_value_up", themebreadth: "theme_corise", themers: "theme_rs" } as const;
type TechKey = keyof typeof TECH;
function useTech(k: TechKey) {
  const { sel } = useSel();
  const st = useApi<any[]>("/api/strategies");
  const ok = (st.data || []).filter((s) => s.status === "valid" || (k === "exec" && s.status === "data_missing"));
  const now = ok.find((s) => s.strategy_id === sel.sid && isTech(k)(s));
  const s = now || ok.find((x) => x.strategy_id === `builtin:${TECH[k]}`);
  return { st, s, pick: s && { sid: s.strategy_id as string, v: now && sel.v ? sel.v : String(s.latest) } };
}

/** 연구소: 편집 초안은 연구소가 그대로 불러온다 */
function ToLab({ l, k, first }: { l: Link1; k: TechKey; first: boolean }) {
  const { go } = useSel();
  const { st, s, pick } = useTech(k);
  if (st.error) return <ErrorBox error={st.error} what="기법 목록" onRetry={st.reload} />;
  if (!st.data) return <Loading />;
  if (!s) return null;
  return <><button type="button" className={first ? "primary" : "ghost"} onClick={() => go("/lab", pick, FROM)}>{l.label}</button> <span className="small muted">'{s.name}' 기법을 엽니다. {s.status === "data_missing" && "지금 자료로는 '자료 없음'으로 표시되지만 조건은 볼 수 있습니다. "}편집하던 초안은 바꾸지 않습니다.</span></>;
}

/** 연구소의 지표 설명으로: 그 지표를 쓰는 기법이 있으면 함께 열고, 없으면 보던 기법 그대로 둔다. 기법이나 조건을 만들거나 바꾸지 않는다 */
function ToLabInd({ l, ind, name }: { l: Link1; ind: string; name: string }) {
  const { sel, go } = useSel();
  const st = useApi<any[]>("/api/strategies");
  if (st.error) return <ErrorBox error={st.error} what="기법 목록" onRetry={st.reload} />;
  if (!st.data) return <Loading />;
  const has = st.data.filter((s) => (s.inds || []).includes(ind));
  const s = has.find((x) => x.strategy_id === sel.sid) || has[0];
  const keep = !s || s.strategy_id === sel.sid;
  return <><button type="button" className="primary" onClick={() => go("/lab", keep ? {} : { sid: s.strategy_id, v: String(s.latest) }, { ...FROM, hash: s ? undefined : "lab-inds" })}>{l.label}</button>{" "}
    <span className="small muted">{s ? `${name} 조건을 쓰는 '${s.name}' 기법을 엽니다. 단위와 계산 기준은 아래쪽 '지표 설명'에 있습니다.` : `${name} 조건을 쓰는 기법이 아직 없어 연구소의 '지표 설명'을 엽니다.`} 편집하던 초안은 바꾸지 않습니다.</span></>;
}

/** RSI 를 지표 칸에 그리는 저장된 기법이 있을 때만 종목 장면 차트 연결을 낸다 */
function RsiStory({ l }: { l: Link1 }) {
  const st = useApi<any[]>("/api/strategies");
  if (!st.data?.some(isBy.rsi)) return null;
  return <div className="learn-to"><p>{l.purpose}</p><ToStory l={l} by="rsi" /></div>;
}

/** 종목과 저장된 기법을 직접 고른 뒤에만 연다: 고르지 않으면 종목 장면 차트가 예시 종목·5분 ORB 로 열리기 때문이다 */
function ToStory({ l, by }: { l: Link1; by: keyof typeof isBy }) {
  const orb = by === "orb", pullback = by === "pullback", rsi = by === "rsi", any = by === "any";
  const { sel, set, go } = useSel();
  const meta = useMeta();
  const st = useApi<any[]>("/api/strategies");
  const [q, setQ] = useState("");
  const [pick, setPick] = useState(false);
  if (st.error || meta.error) return <ErrorBox error={st.error || meta.error} what="종목·기법 목록" onRetry={() => { st.reload(); meta.reload(); }} />;
  if (!st.data || !meta.data) return <Loading />;
  const names: Record<string, any> = meta.data.symbols || {};
  const symbol = sel.symbol && names[sel.symbol] ? sel.symbol : undefined;
  const usable = st.data.filter((s) => s.status === "valid" && isBy[by](s));
  const strat = usable.find((s) => s.strategy_id === sel.sid);
  const w = q.trim().toLowerCase();
  const hits = w ? Object.entries(names).filter(([c, x]) => c.includes(w) || String(x.name || "").toLowerCase().includes(w)).slice(0, 8) : [];
  // 고른 종목이 지금 테마에 없으면 테마 선택은 이어받지 않는다
  const choose = (s: string) => { set({ symbol: s, theme: sel.theme && (meta.data.theme_members?.[sel.theme] || []).includes(s) ? sel.theme : undefined }, { replace: true }); setQ(""); setPick(false); };
  return (
    <>
      <p className="small muted">{orb ? "볼 종목과 기법을 골라 주세요. 저장된 기법의 유지 시간과 기준선 판정은 위 체험의 '두 종가 모두 초과'와 다를 수 있습니다." : pullback ? "볼 종목과 눌림목 반등 기법을 골라 주세요. 기준 시각까지 나온 봉과 그때까지 확인된 단계만 보입니다." : rsi ? "볼 종목과 RSI 조건을 쓰는 기법을 골라 주세요. 기법은 저장된 최신 버전으로 열고, RSI는 차트의 지표 칸에 나옵니다." : any ? "볼 종목과 기법을 골라 주세요. 차트의 신호는 조건이 충족된 시각이며 매수나 체결을 뜻하지 않습니다." : "볼 종목과 기법을 골라 주세요."}</p>
      <div className="learn-pick">
        <div><b>종목</b> {symbol && !pick ? <>{names[symbol].name} <button type="button" className="ghost small-btn" onClick={() => setPick(true)}>바꾸기</button></> : <>
          <input type="search" aria-label="종목 이름이나 코드" placeholder="종목 이름이나 코드" value={q} onChange={(e) => setQ(e.target.value)} />
          {w && (hits.length ? <ul className="learn-hits">{hits.map(([c, x]) => <li key={c}><button type="button" className="link" onClick={() => choose(c)}>{x.name} <span className="muted small">{c}</span></button></li>)}</ul> : <span className="small muted">맞는 종목이 없습니다.</span>)}</>}</div>
        <div><b>기법</b> {usable.length ? (
          <select aria-label="기법" value={strat?.strategy_id || ""} onChange={(e) => set({ sid: e.target.value || undefined, v: String(usable.find((s) => s.strategy_id === e.target.value)?.latest ?? "") || undefined }, { replace: true })}>
            <option value="">기법 고르기</option>{usable.map((s) => <option key={s.strategy_id} value={s.strategy_id}>{s.name}</option>)}
          </select>) : <button type="button" className="ghost small-btn" onClick={() => go("/lab", {}, FROM)}>기법 연구소에서 만들기</button>}</div>
      </div>
      <button type="button" className={by === "vwap" ? "primary" : "ghost"} disabled={!symbol || !strat} onClick={() => go(orb || pullback || any ? "/story" : rsi ? "/story?view=indicator" : "/story?view=vwap", { symbol, sid: strat.strategy_id, v: (!rsi && sel.v) || String(strat.latest) }, FROM)}>{l.label}</button>
      {(!symbol || !strat) && <span className="small muted"> 종목과 기법을 모두 고르면 열 수 있습니다.</span>}
    </>
  );
}

type ReplayKind = "training" | "failed" | "signal" | "case";
function ToReplay({ l, kind }: { l: Link1; kind: ReplayKind }) {
  const failed = kind === "failed";
  const { sel, go } = useSel();
  const tech = useTech("failed");
  const c = useApi<any>("/api/context");
  const [d, setD] = useState<string | null>(null);
  const [t, setT] = useState(kind !== "training" && sel.mode !== "live" && sel.t ? sel.t : "09:05");
  if (kind === "case" && !(sel.mode !== "live" && sel.date && sel.symbol)) return <p className="small muted">보던 사례가 없어 바로 열 수 없습니다. 일괄 검증의 '대표 사례'에서 거래를 고르면 그 종목과 시각으로 시장 다시보기를 열 수 있습니다.</p>;
  if (c.error) return <ErrorBox error={c.error} what="재생할 수 있는 날" onRetry={c.reload} />;
  if (!c.data) return <Loading />;
  const days: string[] = c.data.days || [], past: string[] = c.data.past_days || [];
  if (!days.length && !past.length) return <Empty>재생할 수 있는 날이 아직 없습니다.</Empty>;
  const date = d || (sel.date && days.includes(sel.date) ? sel.date : days[days.length - 1] || past[past.length - 1]);
  const open = () => {
    try { sessionStorage.setItem("stockapp.view.replay", JSON.stringify({ reveal: "training" })); } catch { /* 저장 불가: 기본값이 모의훈련 */ }
    go("/replay", { mode: "replay", date, t, ...(failed ? tech.pick : {}) }, FROM);
  };
  return (
    <>
      <p className="small muted">지난 하루를 골라 모의훈련으로 열면, 그 시각까지 나온 봉만 보이고 다음 봉은 차례로 나타납니다.</p>
      {failed && tech.s && <p className="small muted">'{tech.s.name}' 기법을 함께 열어 후보 종목의 진행 단계를 봅니다. 전일 고가 선과 종가는 같은 시각의 종목 장면 차트에서 볼 수 있습니다. 거래가 없던 분은 직전 종가로 이어 판단합니다.</p>}
      {(kind === "signal" || kind === "case") && <p className="small muted">보던 종목과 기법은 그대로 둡니다. '다음 봉'은 봉 이름이 아니라 그 봉의 자료가 실제로 이용 가능해진 시각으로 넘어갑니다.</p>}
      <div className="learn-pick">
        <label><b>재생할 날</b> <select value={date} onChange={(e) => setD(e.target.value)}><DayOptions days={days} past={past} /></select></label>
        <label><b>시작 시각</b> <input type="time" min="09:01" max="15:30" step={60} value={t} onChange={(e) => e.target.value && setT(e.target.value)} /></label>
      </div>
      <button type="button" className={failed || kind === "case" ? "ghost" : "primary"} disabled={failed && !tech.s} onClick={open}>{l.label}</button>
    </>
  );
}
