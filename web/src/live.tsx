// 실시간 현재가와 새 알림 표시. 실시세·실시간 모드에서만 쓰고, 과거 시각 화면과 합성 자료에서는 분봉 가격을 그대로 보여 준다.
// 현재가는 보기 전용이다. 조건과 알림은 서버가 완성된 분봉으로만 판정한다.
import { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { api, fmt, qs, signClass, type Json } from "./api";
import { LineChart } from "./Chart";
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
  minute: "실시간 구독 밖 종목이라 1분마다 받는 토스 현재가입니다. 종목 화면을 열어 두면 빈자리가 있을 때 실시간으로 바뀝니다",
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

/** 종목 화면을 열어 둔 동안 1분마다 알려, 실시간 구독 밖 종목이면 빈자리에서 잠깐 실시간으로 받게 한다(회원만) */
export function useViewing(symbol: string | null | undefined) {
  const { sel, isLive } = useSel();
  const v = useViewer();
  const on = isLive && v.ready && v.member && sel.mode === "live" && !!symbol;
  useEffect(() => {
    if (!on) return;
    let timer = 0;
    const ping = () => {
      if (document.hidden) return;
      api<Json>("/api/live/view", { method: "POST", body: { symbol } }).then((r) => { if (!r.data.enabled) window.clearInterval(timer); }).catch(() => { /* 임시 구독 없이 1분 시세로 본다 */ });
    };
    ping();
    timer = window.setInterval(ping, 60000);
    document.addEventListener("visibilitychange", ping);
    return () => { window.clearInterval(timer); document.removeEventListener("visibilitychange", ping); };
  }, [on, symbol]);
}

/** 큰 가격 줄에 쓸 마지막 분봉. 차트가 토스 분봉이면 가격·등락률·시각도 그 봉으로 맞춘다 */
export function barOf(d: Json | null | undefined, live: { price?: number | null; pct?: number | null; t?: string | null }) {
  const b = d?.source === "toss" ? d.bars.at(-1) : null;
  return b ? { price: b.c, pct: d!.change_pct, t: b.t } : live;
}

/** 어느 공급처의 분봉인지. 실시간 분봉이면 따로 적지 않는다 */
export const BarSource = ({ d }: { d: Json | null | undefined }) => (d?.source === "toss" ? <p className="small muted bar-src">실시간 구독 밖 종목이라 {d.source_label} 자료로 그렸습니다.</p> : null);

const signed = (v: number) => `${v > 0 ? "+" : ""}${fmt.big(v)}`;

/** 관찰 종목의 호가 5단계. 서버 설정으로 켰을 때만 온다 */
function Book({ b }: { b: Json }) {
  const n = (v: number | null) => (v == null ? "—" : v.toLocaleString("ko-KR"));
  const sum = (b.ask_total || 0) + (b.bid_total || 0);
  return (
    <>
      <h4>호가</h4>
      {sum > 0 && <>
        <div className="flow-bar" aria-hidden><i style={{ width: `${(b.bid_total / sum) * 100}%` }} /></div>
        <div className="flow-l small"><span className="up">살 주문 {n(b.bid_total)}주</span><span className="down">팔 주문 {n(b.ask_total)}주</span></div>
      </>}
      <table className="tbl book"><caption className="sr-only">호가 5단계</caption>
        <thead><tr><th className="num">살 수량</th><th className="num">살 가격</th><th className="num">팔 가격</th><th className="num">팔 수량</th></tr></thead>
        <tbody>{b.levels.map((x: (number | null)[], i: number) => <tr key={i}><td className="num">{n(x[3])}</td><td className="num up">{n(x[2])}</td><td className="num down">{n(x[0])}</td><td className="num">{n(x[1])}</td></tr>)}</tbody>
      </table>
      <p className="small muted">{b.kst.slice(11, 19)} 키움 호가(한국거래소) · 15초마다 갱신. 주문은 언제든 취소될 수 있어 실제 거래와 다릅니다.</p>
    </>
  );
}

/** 매수·매도 체결대금과 전 종목 추세. 자료가 없으면 그 이유를 적고, 과거 시각·합성에서 둘 다 없으면 아무것도 그리지 않는다 */
export function SymbolExtra({ symbol }: { symbol: string }) {
  const { sel, isLive, timeParams } = useSel();
  const live = sel.mode === "live";
  const q = useApi<Json>(isLive ? `/api/live/detail/${symbol}${qs(timeParams)}` : null, { poll: live ? 15000 : undefined });
  const f = q.data?.flow, t = q.data?.trend, r = t?.item;
  if (!q.data) return q.error ? <p className="small muted">체결대금과 추세를 받지 못했습니다.</p> : null;
  return (
    <div className="sym-extra">
      {q.data.ext?.length > 0 && <>
        <h4>장전·장후 시세</h4>
        {q.data.ext.map((e: Json) => (
          <div key={e.session} className="ext-row">
            <div className="flow-n">
              <span>{e.label} <b>{e.price.toLocaleString("ko-KR")}원</b></span>
              <span>{e.basis} <b className={signClass(e.change_pct)}>{fmt.pct(e.change_pct)}</b></span>
              <span className="muted">{e.t} 체결{e.value_est != null && ` · 거래대금 약 ${fmt.big(e.value_est)}(추정)`}</span>
            </div>
            {e.bars.length > 2 && <LineChart height={90} xLabels={e.bars.map((x: Json) => x.t)} yFmt={(v) => v.toLocaleString("ko-KR")}
              ymin={Math.min(...e.bars.map((x: Json) => x.c))} ymax={Math.max(...e.bars.map((x: Json) => x.c))}
              series={[{ name: `${e.label} 가격`, color: "#1c64d1", pts: e.bars.map((x: Json) => x.c) }]} />}
          </div>
        ))}
        <p className="small muted">넥스트레이드 장전 08:00~08:50, 장후 15:40~20:00의 토스 시세입니다. 기법 평가와 알림에는 쓰지 않습니다.</p>
      </>}
      {q.data.book && <Book b={q.data.book} />}
      {f ? <>
        <h4>매수·매도 체결대금</h4>
        <div className="flow-n">
          <span>매수−매도 <b className={signClass(f.net)}>{signed(f.net)}</b></span>
          <span>최근 30분 <b className={signClass(f.net30)}>{signed(f.net30)}</b></span>
          <span>최근 5분 <b className={signClass(f.net5)}>{signed(f.net5)}</b></span>
        </div>
        {f.buy_ratio != null && <>
          <div className="flow-bar" aria-hidden><i style={{ width: `${f.buy_ratio * 100}%` }} /></div>
          <div className="flow-l small"><span className="up">매수 체결 {fmt.big(f.buy)} ({(f.buy_ratio * 100).toFixed(0)}%)</span><span className="down">매도 체결 {fmt.big(f.sell)}</span></div>
        </>}
        {f.series.length > 1 && <LineChart height={120} xLabels={f.series.map((x: Json) => x.t)} yFmt={(v) => (v / 1e8).toLocaleString("ko-KR", { maximumFractionDigits: 1 })}
          ymin={Math.min(0, ...f.series.map((x: Json) => x.net))} ymax={Math.max(0, ...f.series.map((x: Json) => x.net))}
          series={[{ name: "누적 매수−매도(억 원)", color: "#1c64d1", pts: f.series.map((x: Json) => x.net) }]} />}
        <p className="small muted">{f.from_t}~{f.until_t} 키움 실시간 체결 기준{f.missing_min > 0 && <b> · 실시간으로 받지 못했거나 일부만 받은 {f.missing_min}분이 있어 하루 전체 합계가 아닙니다</b>}. 매수 체결은 사는 쪽이, 매도 체결은 파는 쪽이 먼저 가격에 응한 거래입니다. 외국인·기관 순매수와는 다릅니다.</p>
      </> : live && <p className="small muted">매수·매도 체결대금은 실시간으로 받기 시작한 뒤부터 표시합니다.</p>}
      {t && (t.status === "ok" || t.status === "stale") && <>
        <h4>오늘 추세</h4>
        {r ? <>
          <div className="flow-n">
            <span>30분 <b className={signClass(r.ret30)}>{fmt.pct(r.ret30)}</b></span>
            <span>60분 <b className={signClass(r.ret60)}>{fmt.pct(r.ret60)}</b></span>
            <span>당일 고점 대비 <b className={signClass(r.hod_gap)}>{fmt.pct(r.hod_gap)}</b></span>
            {r.rv != null && <span>평소 같은 시각 거래의 <b>{r.rv.toFixed(1)}배</b></span>}
          </div>
          {r.reasons.length > 0 && <p className="small">{r.reasons.join(" · ")}</p>}
        </> : <p className="small muted">분봉이 늦거나 거래가 적어 이 종목은 추세 계산에서 빠졌습니다.</p>}
        <p className="small muted">{t.label}</p>
      </>}
    </div>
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
