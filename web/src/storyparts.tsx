// 시장 이야기 화면(오늘·지난 이야기·사건 기록)이 함께 쓰는 조각: 문장과 근거, 사건, 숫자 표시.
import { useId, useState } from "react";
import { Link } from "react-router-dom";
import type { Json } from "./api";
import { signClass } from "./api";
import { useSel } from "./ctx";
import { Pill } from "./ui";

export const PHASES: [string, string][] = [["pre", "장전"], ["intraday", "장중"], ["post", "장후"]];
const KIND: Record<string, [string, string]> = { fact: ["데이터 사실", "k-fact"], event: ["출처 확인 사건", "k-event"], interp: ["해석", "k-interp"] };
const UP = "▲", DOWN = "▼";

export const chg = (v: number | null | undefined, unit = "%") => (v === null || v === undefined ? "—" : `${v > 0 ? UP : v < 0 ? DOWN : ""}${Math.abs(v).toFixed(unit === "bp" ? 0 : 1)}${unit}`);
export const Chg = ({ v, unit = "%" }: { v: number | null | undefined; unit?: string }) => <span className={signClass(v)}>{chg(v, unit)}</span>;
export const num = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v.toLocaleString("ko-KR", { maximumFractionDigits: 2 }));
export const when = (ts: number | null | undefined) => (ts ? new Date(ts * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");
export const day = (d: string) => `${Number(d.slice(5, 7))}월 ${Number(d.slice(8, 10))}일`;

/** 장중 지수 한 줄(확정 전). 예전 응답에는 items·d1 이 없어 코스피 값만 나온다 */
export function LiveNote({ live }: { live: Json }) {
  const items: Json[] = live.items || [live];
  return <div className="notice notice-muted">장중 {items.map((x, i) => <span key={x.series_id}>{i > 0 && " · "}{x.name} <b>{num(x.value)}</b>{x.d1 != null && <> <Chg v={x.d1} /></>} ({x.at ? `${x.at}까지` : x.known_at_kst}, {x.source})</span>)}</div>;
}

/** 문장 하나 + 종류 표시. 표시를 누르면 근거(지표 출처·기준일)가 열린다 */
/** 예전에 저장된 장후 이야기는 '오늘 코스피는…'으로 시작한다. 기준일이 오늘이 아니면 날짜로 바꿔 읽는다(휴장일·다음 날에 다시 볼 때) */
export function sayDay(text: string, obs?: string | null): string {
  const today = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
  return obs && obs !== today && text.startsWith("오늘 ") ? `${day(obs)} ${text.slice(3)}` : text;
}

export function Line({ s, names }: { s: Json; names?: Record<string, string> }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const [label, cls] = KIND[s.kind] || KIND.fact;
  const src = [...new Set((s.src || []).map((x: string[]) => names?.[x[1]] || x[1]))].join(", ");
  return (
    <p className="st-line">{sayDay(s.text, s.obs)}{" "}
      <button type="button" className={`st-kind ${cls}`} aria-expanded={open} aria-controls={id} title="근거 보기" onClick={() => setOpen(!open)}>{label}</button>
      {open && <span id={id} className="st-src">{s.kind === "event" ? "아래 장면의 사건 목록에서 원문 출처를 볼 수 있습니다." : `${s.kind === "interp" ? "특정한 날의 원인이 아니라 일반적인 설명입니다. 바탕 자료: " : "계산에 쓴 자료: "}${src || "—"}${s.obs ? ` · 기준일 ${s.obs}` : ""}`}</span>}
    </p>
  );
}

/** 사건 하나: 사실과 해석을 나누고 출처를 바로 연다 */
export function EventItem({ e, detail = true }: { e: Json; detail?: boolean }) {
  const { link } = useSel();
  const tz = e.occurred_time ? `${e.occurred_time.slice(0, 5)} (현지)` : "시각 미상";
  return (
    <li className="st-ev">
      <div className="st-ev-t"><span className="muted small">{e.occurred_date} {tz}</span> <Pill s={e.evidence_label} /></div>
      <h4>{detail ? <Link to={link(`/stories/events?id=${e.event_id}`)}>{e.title}</Link> : e.title}</h4>
      <p>{e.facts}</p>
      <div className="muted small">{[...(e.markets || []).map((m: Json) => m.name), e.category_name].filter(Boolean).join(" · ")}</div>
      {(e.interpretation || e.market_link) && <details className="more"><summary>시장과의 연결(해석)</summary>{e.market_link && <p>{e.market_link}</p>}{e.interpretation && <p>{e.interpretation}</p>}{e.uncertain && <p className="muted small">불확실한 점: {e.uncertain}</p>}</details>}
      <Sources list={e.sources} />
    </li>
  );
}

export function Sources({ list }: { list: Json[] }) {
  if (!list?.length) return <div className="muted small">출처 없음</div>;
  return <div className="small st-srcs">출처 {list.map((s, i) => <span key={s.url}>{i > 0 && ", "}<a href={s.url} target="_blank" rel="noopener noreferrer nofollow">{s.publisher || s.title || s.host}</a> <span className="muted">({s.check_label})</span></span>)}</div>;
}
