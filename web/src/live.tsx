// 실시간 현재가와 새 알림 표시. 실시세·실시간 모드에서만 쓰고, 과거 시각 화면과 합성 자료에서는 분봉 가격을 그대로 보여 준다.
// 현재가는 보기 전용이다. 조건과 알림은 서버가 완성된 분봉으로만 판정한다.
import { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { fmt, signClass, type Json } from "./api";
import { useSel } from "./ctx";
import { useApi, useMeta } from "./hooks";
import { Icon } from "./icons";
import { useViewer } from "./SideNav";

export interface Quote {
  price: number; change: number | null; change_pct: number | null; kst: string | null;
  kind: "live" | "minute" | "bar" | "late" | "closed"; label: string; strength: number | null;
}

const KIND_HELP: Record<Quote["kind"], string> = {
  live: "키움 실시간 체결가입니다(약 2초마다 갱신)",
  minute: "실시간 구독 밖 종목이라 1분마다 받는 토스 현재가입니다",
  bar: "마지막으로 완성된 분봉의 종가입니다",
  late: "새 시세가 늦게 들어오고 있습니다. 표시한 시각의 가격입니다",
  closed: "정규장이 끝났습니다. 마지막으로 받은 가격입니다",
};

/** 보이는 종목의 현재가. 장중에는 2초, 장이 닫히면 30초마다 받는다(간격은 서버가 알려 준다). */
export function useQuotes(symbols: (string | null | undefined)[]): Record<string, Quote> {
  const { sel, isLive } = useSel();
  const [ms, setMs] = useState(2000);
  const list = [...new Set(symbols.filter((s): s is string => !!s))].sort().slice(0, 100);
  const on = isLive && sel.mode === "live" && list.length > 0 && ms > 0;
  const q = useApi<Json>(on ? `/api/live/quotes?symbols=${list.join(",")}` : null, { poll: ms || undefined });
  const d = q.data;
  useEffect(() => { if (d) setMs(d.enabled ? d.poll_ms : 0); }, [d]);
  if (!on || !d) return {};
  if (!q.error) return d.items;
  // 응답이 끊기면 멈춘 값을 실시간이라고 하지 않는다
  return Object.fromEntries(Object.entries<Quote>(d.items).map(([k, v]) => [k, v.kind === "closed" ? v : { ...v, kind: "late", label: "지연" }]));
}

/** 종목 화면의 큰 가격 줄. 현재가가 없으면 마지막 분봉 가격(bar)을 쓴다 */
export function PriceLine({ q, bar }: { q?: Quote; bar?: { price?: number | null; pct?: number | null; t?: string | null } }) {
  const price = q?.price ?? bar?.price, pct = q ? q.change_pct : bar?.pct;
  if (price == null) return null;
  const t = q ? q.kind === "bar" ? `${q.kst?.slice(11, 16)}까지의 분봉` : q.kst ? `${q.kst.slice(11)} 체결` : "" : bar?.t ? `${bar.t} 분봉` : "";
  return (
    <div className="price-line">
      <b className="num">{fmt.won(price)}</b>
      <span className={`num ${signClass(pct)}`}>{q?.change != null && `${q.change > 0 ? "+" : ""}${q.change.toLocaleString("ko-KR")}원 `}{fmt.pct(pct)}</span>
      {q && <span className={`q-tag q-${q.kind}`} title={KIND_HELP[q.kind]}>{q.label}</span>}
      <span className="small muted num">{[t, q?.strength != null && `체결강도 ${q.strength.toFixed(1)}%`].filter(Boolean).join(" · ")}</span>
    </div>
  );
}

/** 목록 한 칸용 작은 가격 */
export function PriceCell({ q, price, pct }: { q?: Quote; price?: number | null; pct?: number | null }) {
  const p = q?.price ?? price, c = q ? q.change_pct : pct;
  if (p == null) return <span className="muted">—</span>;
  return (
    <span className="price-cell num" title={q ? `${KIND_HELP[q.kind]}${q.kst ? ` · ${q.kst.slice(11)}` : ""}` : KIND_HELP.bar}>
      <b>{fmt.won(p)}</b> <span className={signClass(c)}>{fmt.pct(c)}</span>{q?.kind === "live" && <i className="q-dot" aria-label="실시간" />}{q?.kind === "late" && <span className="small warn-text"> 지연</span>}
    </span>
  );
}

/** 종목 이름·코드로 찾기(PC). 엔터를 누르면 첫 번째 종목을 연다 */
export function SymbolSearch({ onPick }: { onPick: (symbol: string) => void }) {
  const [word, setWord] = useState("");
  const meta = useMeta().data;
  const k = word.trim().toLowerCase();
  const all = Object.entries<Json>(meta?.symbols || {});
  // 이름이 그 말로 시작하는 종목을 먼저
  const rank = (code: string, name: string) => (code === k || name === k ? 0 : name.startsWith(k) || code.startsWith(k) ? 1 : 2);
  const hits = k ? all.filter(([c, s]) => s.name.toLowerCase().includes(k) || c.toLowerCase().startsWith(k))
    .sort(([a, x], [b, y]) => rank(a.toLowerCase(), x.name.toLowerCase()) - rank(b.toLowerCase(), y.name.toLowerCase())).slice(0, 10) : [];
  const pick = (c: string) => { setWord(""); onPick(c); };
  return (
    <form className="sym-search" role="search" onSubmit={(e) => { e.preventDefault(); if (hits[0]) pick(hits[0][0]); }}
      onKeyDown={(e) => { if (e.key === "Escape") setWord(""); }}>
      <input type="search" value={word} onChange={(e) => setWord(e.target.value)} placeholder="종목 이름이나 코드로 찾기" aria-label="종목 찾기" autoComplete="off" />
      {k && <div className="sym-hits">{hits.length ? <ul aria-label="찾은 종목">{hits.map(([c, s]) => <li key={c}><button type="button" onClick={() => pick(c)}><b>{s.name}</b> <span className="muted small">{c} · {s.market}</span></button></li>)}</ul>
        : <p className="small muted" role="status">{meta ? "찾는 종목이 없습니다." : "종목 목록을 불러오는 중입니다."}</p>}</div>}
    </form>
  );
}

const SEEN = "stockapp.alertSeen";
const readSeen = () => { try { return Number(localStorage.getItem(SEEN) || 0); } catch { return 0; } };

/** 오늘 기록된 충족·무효 알림 중 이 기기에서 아직 관찰 화면으로 확인하지 않은 것 */
export function useNewAlerts(): Json[] {
  const v = useViewer();
  const { sel } = useSel();
  const { pathname } = useLocation();
  const q = useApi<Json>(v.ready && v.member ? "/api/alerts/recent" : null, { poll: 15000 });
  const [seen, setSeen] = useState(readSeen);
  const rows: Json[] = q.data?.alerts || [];
  const last = rows.reduce((m, a) => Math.max(m, a.created_at), 0);
  const watching = sel.mode === "live" && /^(\/m)?\/watch(\/|$)/.test(pathname);
  useEffect(() => {
    if (!watching || last <= seen) return;
    try { localStorage.setItem(SEEN, String(last)); } catch { /* 저장하지 못하면 이 화면에서만 */ }
    setSeen(last);
  }, [watching, last, seen]);
  return watching ? [] : rows.filter((a) => a.created_at > seen);
}

/** PC 상단의 새 알림 단추. 새 알림이 있을 때만 보인다 */
export function AlertBell() {
  const { link } = useSel();
  const rows = useNewAlerts();
  const a = rows.at(-1);
  return (
    <span role="status">{a && (
      <NavLink to={link("/watch", { mode: "live", date: undefined, t: undefined })} className="btn-alert" title={`${a.name} ${a.state} ${a.kst.slice(11, 16)}`}>
        <Icon name="eye" size={16} /> 새 알림 {rows.length}<span className="lbl"> · {a.name} {a.state}</span>
      </NavLink>)}</span>
  );
}
