// 시장 이야기 화면(오늘·지난 이야기·사건 기록)이 함께 쓰는 조각: 문장과 근거, 사건, 숫자 표시.
import { useId, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Json } from "./api";
import { signClass } from "./api";
import { useSel } from "./ctx";
import { useViewer } from "./SideNav";
import { Card, GuestNote, Loading, Pill } from "./ui";

export const PHASES: [string, string][] = [["pre", "장전"], ["intraday", "장중"], ["post", "장후"]];
const KIND: Record<string, [string, string]> = { fact: ["데이터 사실", "k-fact"], event: ["출처 확인 사건", "k-event"], interp: ["해석", "k-interp"] };
const UP = "▲", DOWN = "▼";

export const chg = (v: number | null | undefined, unit = "%") => (v === null || v === undefined ? "—" : `${v > 0 ? UP : v < 0 ? DOWN : ""}${Math.abs(v).toFixed(unit === "bp" ? 0 : 1)}${unit}`);
export const Chg = ({ v, unit = "%" }: { v: number | null | undefined; unit?: string }) => <span className={signClass(v)}>{chg(v, unit)}</span>;
export const num = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v.toLocaleString("ko-KR", { maximumFractionDigits: 2 }));
export const when = (ts: number | null | undefined) => (ts ? new Date(ts * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");
export const day = (d: string) => `${Number(d.slice(5, 7))}월 ${Number(d.slice(8, 10))}일`;

/** 회원 전용(공급처 자료 이용조건) */
export function MemberOnly({ title, outline, children }: { title: string; outline?: [string, string][]; children: ReactNode }) {
  const v = useViewer();
  if (v.ready === false) return <Loading />;
  return v.member ? <>{children}</> : (
    <Card title={title}>
      {outline && <><p>거래일마다 장전·장중·장후에 시장을 여덟 장면으로 정리한 글입니다. 내용은 로그인하면 읽을 수 있습니다.</p>
        <ol className="st-outline">{outline.map(([n, d]) => <li key={n}><b>{n}</b> <span className="muted">{d}</span></li>)}</ol></>}
      <GuestNote>글에 쓴 지수·환율·금리·사건 자료는 공급처가 외부 공개를 허용하지 않아 로그인한 회원에게만 보여 드립니다.</GuestNote>
    </Card>);
}

/** 문장 하나 + 종류 표시. 표시를 누르면 근거(지표 출처·기준일)가 열린다 */
export function Line({ s, names }: { s: Json; names?: Record<string, string> }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const [label, cls] = KIND[s.kind] || KIND.fact;
  const src = [...new Set((s.src || []).map((x: string[]) => names?.[x[1]] || x[1]))].join(", ");
  return (
    <p className="st-line">{s.text}{" "}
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
