// 데이터 사전(STOCK-09, 관리자 전용): 보유 목록·상세 도움말·연도별 보유·관리 정책 도움말.
// 화면은 서버가 미리 만들어 둔 집계만 읽는다(NAS·외부 접속 없음). '보유 현황 다시 집계'를 눌렀을 때만 서버가 뒤에서 NAS 를 읽는다.
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, qs } from "../api";
import { useApi } from "../hooks";
import { Card, ErrorBox, KV, Loading, Pill, Stat, Table, Tabs } from "../ui";
import { bytes, num } from "./DataStorage";

const P = "/api/data/catalog";
type Tab = "list" | "years" | "help";
const TABS: [Tab, string][] = [["list", "데이터 목록"], ["years", "연도별 보유"], ["help", "관리 도움말"]];
const FRESH: Record<string, string> = { latest: "최신", delayed: "지연", none: "미보유", na: "해당 없음" };
const DAY_KO: Record<string, string> = { have: "보유", missing: "누락", closed: "휴장·대상 아님", unknown: "확인 불가", off: "판정 기간 밖" };
const dash = (v: any) => (v === null || v === undefined || v === "" ? "—" : v);
const period = (r: any) => (r.first ? `${r.first} ~ ${r.last}` : "—");
const rowsKo = (v: number | null | undefined, held = true) => (v === null || v === undefined ? (held ? "세지 않음" : "—") : `${num(v)}건`);
const FILTERS: [string, string, (r: any) => boolean][] = [
  ["all", "전체", () => true], ["held", "보유", (r) => r.held], ["none", "미보유", (r) => !r.held], ["on", "자동 수집 중", (r) => !!r.collecting], ["delayed", "지연", (r) => r.freshness === "delayed"],
  ["gap", "누락 있음", (r) => r.gap_state === "yes"], ["limit", "이용 제한", (r) => r.limits.length > 0],
];

export function DataCatalog() {
  const [sp, setSp] = useSearchParams();
  const item = sp.get("item");
  const tab = (TABS.some(([k]) => k === sp.get("tab")) ? sp.get("tab") : "list") as Tab;
  const go = (p: Record<string, string | null>) => {
    const n = new URLSearchParams(sp);
    Object.entries(p).forEach(([k, v]) => (v === null ? n.delete(k) : n.set(k, v)));
    setSp(n);
    window.scrollTo(0, 0);
  };
  if (item) return <Detail id={item} onBack={() => go({ item: null })} onItem={(i) => go({ item: i })} />;
  return (
    <>
      <Tabs<Tab> value={tab} options={TABS} onChange={(t) => go({ tab: t })} />
      {tab === "list" && <List onItem={(i) => go({ item: i })} />}
      {tab === "years" && <Years onItem={(i) => go({ item: i })} />}
      {tab === "help" && <Help />}
    </>
  );
}

function RefreshBar({ st, reload }: { st: any; reload: () => void }) {
  const [err, setErr] = useState<Error | null>(null);
  const [started, setStarted] = useState(false);
  const running = !!st?.running || started;
  useEffect(() => {
    if (!running) return;
    const t = setInterval(async () => {
      try {
        const r = (await api<any>(P + "/status")).data;
        if (!r.running) { setStarted(false); reload(); }
      } catch (e) { setErr(e as Error); setStarted(false); }
    }, 3000);
    return () => clearInterval(t);
  }, [running, reload]);
  const run = async (full: boolean) => {
    setErr(null);
    try { await api(P + "/refresh", { method: "POST", body: { full } }); setStarted(true); } catch (e) { setErr(e as Error); }
  };
  const errs = Object.keys(st?.errors || {});
  return (
    <>
      <div className="dc-bar">
        <span className="small muted">
          {running ? "보유 현황을 집계하고 있습니다. 끝나면 화면이 바뀝니다." : st?.at_kst ? `마지막 집계 ${st.at_kst} · NAS ${st.nas}` : "아직 집계한 적이 없어 모두 미보유로 보입니다. 먼저 집계를 실행해 주세요."}
        </span>
        <button className="ghost small-btn" disabled={running} onClick={() => run(false)}>보유 현황 다시 집계</button>
        <button className="ghost small-btn" disabled={running} onClick={() => run(true)} title="바뀐 달만이 아니라 전체 기간을 다시 읽습니다">처음부터 집계</button>
      </div>
      {!running && errs.length > 0 && <div className="notice notice-warn">읽지 못한 자료: {errs.join(", ")}. 이전 집계를 그대로 보여 줍니다.</div>}
      <ErrorBox error={err} what="집계" />
    </>
  );
}

function List({ onItem }: { onItem: (id: string) => void }) {
  const q = useApi<any>(P);
  const [cat, setCat] = useState("");
  const [f, setF] = useState("all");
  const [text, setText] = useState("");
  const d = q.data;
  if (!d) return q.error ? <ErrorBox error={q.error} what="데이터 사전" onRetry={q.reload} /> : <Loading />;
  const s = d.summary, def = d.definitions;
  const t = text.trim().toLowerCase();
  const rows = d.items.filter((r: any) => (!cat || r.categories.includes(cat)) && FILTERS.find((x) => x[0] === f)![2](r) && (!t || `${r.name} ${r.id} ${r.providers.map((p: any) => p.name).join(" ")}`.toLowerCase().includes(t)));
  return (
    <>
      <RefreshBar st={d.status} reload={q.reload} />
      <Card title="한눈에 보기" sub="등록된 데이터와 실제로 받은 데이터를 나눠서 셉니다">
        <div className="stats">
          <Stat label="등록 데이터" value={`${s.registered}개`} sub={`표준 지표 ${s.series} · 저장 자료 묶음 ${s.datasets}`} />
          <Stat label="실제 보유" value={`${s.held}개`} sub={`표준 지표 ${s.series_held}개 포함`} />
          <Stat label="미수집" value={`${s.not_held}개`} />
          <Stat label="자동 수집 중" value={`${s.collecting}개`} sub="표준 지표 기준" />
          <Stat label="최신" value={`${s.latest}개`} />
          <Stat label="지연" value={`${s.delayed}개`} cls={s.delayed ? "warn-text" : ""} />
          <Stat label="누락 있음" value={`${s.gaps}개`} cls={s.gaps ? "warn-text" : ""} sub={s.gap_unknown ? `누락 여부 확인 불가 ${s.gap_unknown}개` : undefined} />
          <Stat label="이용 제한" value={`${s.limited}개`} sub="저장·자동 수집 허용 확인 전 포함" />
          <Stat label="전체 저장 건수" value={s.nas_rows === null || s.nas_rows === undefined ? "확인 전" : `약 ${num(s.nas_rows)}건`} sub={s.nas_checked_kst ? `NAS 추정치 · ${s.nas_checked_kst}` : "NAS 상태 확인 필요"} />
          <Stat label="저장공간" value={bytes(s.nas_bytes)} sub={`NAS · OVHCloud ${bytes(s.ovh_bytes)}`} />
        </div>
        <details className="small dc-def">
          <summary>표준 지표 {s.series}개, 공급처 연결 {s.links}개, 수집 후보 {dash(s.candidates)}개는 서로 다른 수입니다</summary>
          <ul><li>표준 지표: {def.series}</li><li>공급처 연결: {def.links}</li><li>수집 후보: {def.candidates}</li><li>등록 데이터: {def.registered}</li><li>전체 저장 건수: {def.rows}</li></ul>
        </details>
      </Card>
      <Card title="데이터 목록" sub={`${rows.length}개`}>
        <div className="dc-filter">
          <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="이름이나 공급처로 찾기" aria-label="데이터 찾기" />
          <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="분류">
            <option value="">모든 분류</option>
            {d.categories.map((c: any) => <option key={c.name} value={c.name}>{c.name} (보유 {c.held}/{c.registered})</option>)}
          </select>
          <select value={f} onChange={(e) => setF(e.target.value)} aria-label="상태">
            {FILTERS.map(([k, l, fn]) => <option key={k} value={k}>{l} ({d.items.filter(fn).length})</option>)}
          </select>
        </div>
        <Table caption="데이터 목록" rows={rows} rowKey={(r) => r.id} onRow={(r) => onItem(r.id)} rowLabel={(r) => `${r.name} 상세 보기`} empty="조건에 맞는 데이터가 없습니다."
          cols={[
            { k: "name", h: "데이터", r: (r) => <>{r.name}{r.core && <span className="muted small"> · 핵심</span>}</> },
            { k: "categories", h: "분류", r: (r) => <span className="small">{r.categories.join(", ")}</span> },
            { k: "frequency", h: "주기" },
            { k: "providers", h: "공급처", r: (r) => <span className="small">{r.providers.map((p: any) => p.name).join(", ") || "정해지지 않음"}</span> },
            { k: "held", h: "상태", r: (r) => (r.held ? <Pill s={r.freshness === "na" ? "보유" : FRESH[r.freshness]} /> : <Pill s="미보유" />) },
            { k: "period", h: "보유 기간", r: (r) => <span className="small nowrap">{period(r)}</span> },
            { k: "missing_days", h: "누락", num: true, r: (r) => (r.gap_state === "yes" ? <span className="warn-text">{r.missing_days}일</span> : r.gap_state === "unknown" ? "확인 불가" : r.gap_state === "no" ? "없음" : "—") },
            { k: "stores", h: "저장 위치", r: (r) => (r.stores.length ? r.stores.map((x: string) => (x === "nas" ? "NAS" : "OVHCloud")).join(", ") : "—") },
            { k: "collecting", h: "자동 수집", r: (r) => (r.collecting === null ? (r.providers[0].id === "internal" ? "—" : <span className="muted small nowrap">전용 수집기</span>) : r.collecting ? "켜짐" : "꺼짐") },
          ]} />
      </Card>
    </>
  );
}

function Mark({ s, legend, label }: { s: string | null; legend: any[]; label?: string }) {
  const l = legend.find((x) => x.id === s);
  return l ? <span className={`dc-mark dc-${s}`} title={label || l.label}><i aria-hidden="true">{l.icon}</i><span className="sr-only">{label || l.label}</span></span> : <span className="muted" aria-label="해당 없음">·</span>;
}

function Legend({ legend }: { legend: any[] }) {
  return <div className="dc-legend small">{legend.map((l) => <span key={l.id}><Mark s={l.id} legend={legend} /> {l.label}</span>)}</div>;
}

function Years({ onItem }: { onItem: (id: string) => void }) {
  const now = new Date().getFullYear();
  const [span, setSpan] = useState("all");
  const [from, setFrom] = useState(2000);
  const [to, setTo] = useState(now);
  const [cat, setCat] = useState("");
  const [sel, setSel] = useState<{ id: string; year: number } | null>(null);
  const [y0, y1] = span === "all" ? [2000, now] : span === "custom" ? [from, to] : [now - Number(span) + 1, now];
  const ok = y0 >= 1950 && y1 >= y0 && y1 <= now;
  const q = useApi<any>(ok ? P + "/years" + qs({ y0, y1, category: cat || undefined }) : null);
  const d = q.data;
  return (
    <>
      {d && <RefreshBar st={d.status} reload={q.reload} />}
      <Card title="연도별 보유 현황" sub="칸을 누르면 월별, 일별로 볼 수 있습니다">
        <div className="dc-filter">
          <select value={span} onChange={(e) => setSpan(e.target.value)} aria-label="기간">
            <option value="all">2000년부터 현재까지</option><option value="5">최근 5년</option><option value="10">최근 10년</option><option value="20">최근 20년</option><option value="custom">직접 지정</option>
          </select>
          {span === "custom" && <><input type="number" min={1950} max={now} value={from} onChange={(e) => setFrom(Number(e.target.value))} aria-label="시작 연도" /><span>~</span><input type="number" min={1950} max={now} value={to} onChange={(e) => setTo(Number(e.target.value))} aria-label="끝 연도" /></>}
          <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="분류"><option value="">모든 분류</option>{CATS.map((c) => <option key={c}>{c}</option>)}</select>
        </div>
        {!ok && <div className="notice notice-warn">연도를 1950년부터 {now}년 사이로, 시작이 끝보다 늦지 않게 적어 주세요.</div>}
        {ok && !d && (q.error ? <ErrorBox error={q.error} what="연도별 보유" onRetry={q.reload} /> : <Loading />)}
        {ok && d && (
          <>
            <Legend legend={d.legend} />
            {sel && <Months id={sel.id} year={sel.year} legend={d.legend} onClose={() => setSel(null)} />}
            <div className="tablewrap dc-years">
              <table className="tbl">
                <caption className="sr-only">지표별 연도별 보유 상태</caption>
                <thead><tr><th>데이터</th>{d.years.map((y: number) => <th key={y} className="dc-y">{y}</th>)}</tr></thead>
                <tbody>
                  {d.rows.map((r: any) => (
                    <tr key={r.id}>
                      <th scope="row"><button className="rowlink" onClick={() => onItem(r.id)}>{r.name}</button> <span className="muted small">{r.frequency}</span></th>
                      {r.years.map((y: any) => (
                        <td key={y.year} className="dc-y">
                          {y.status ? <button className={`dc-cell${sel?.id === r.id && sel?.year === y.year ? " on" : ""}`} onClick={() => { setSel({ id: r.id, year: y.year }); document.querySelector(".dc-legend")?.scrollIntoView({ block: "start" }); }} aria-label={`${r.name} ${y.year}년 월별 보기`}>
                            <Mark s={y.status} legend={d.legend} label={`${y.year}년 ${d.legend.find((l: any) => l.id === y.status)?.label} · 보유 ${y.days}일${y.missing ? ` · 빠짐 ${y.missing}일` : ""}`} />
                          </button> : <span className="muted">·</span>}
                        </td>
                      ))}
                    </tr>
                  ))}
                  {d.rows.length === 0 && <tr><td colSpan={d.years.length + 1} className="muted small">이 분류에는 날짜별로 판정하는 자료가 없습니다.</td></tr>}
                </tbody>
              </table>
            </div>
            <p className="small muted">{d.note}</p>
          </>
        )}
      </Card>
    </>
  );
}
const CATS = ["국내 주식", "국내 시장지수", "해외 시장지수", "개별 종목", "분봉", "일봉", "투자자 수급", "환율", "금리", "원자재", "경제통계", "거래일 달력", "분석지표"];

function Months({ id, year, legend, onClose }: { id: string; year: number; legend: any[]; onClose: () => void }) {
  const q = useApi<any>(`${P}/items/${id}/months?year=${year}`);
  const [m, setM] = useState<string | null>(null);
  useEffect(() => setM(null), [id, year]);
  const d = q.data;
  if (!d || d.id !== id || d.year !== year) return q.error ? <ErrorBox error={q.error} what="월별 보유" onRetry={q.reload} /> : <Loading />;
  const mon = d.months.find((x: any) => x.month === m);
  const lab = (s: string | null) => legend.find((l) => l.id === s)?.label || "나올 자료 없음";
  return (
    <section className="dc-months" aria-label={`${d.name} ${year}년`}>
      <div className="dc-head"><h4>{d.name} {year}년</h4><button className="ghost small-btn" onClick={onClose}>닫기</button></div>
      <div className="dc-mgrid">
        {d.months.map((x: any) => (
          <button key={x.month} className={`dc-m${m === x.month ? " on" : ""}`} onClick={() => setM(m === x.month ? null : x.month)} aria-pressed={m === x.month}>
            <b>{Number(x.month.slice(5))}월</b><Mark s={x.status} legend={legend} /><span className="small">{lab(x.status)}</span>
            <span className="small muted">{x.expected !== null && x.expected > 0 ? `${x.expected - x.missing.length}/${x.expected}` : x.days ? `${x.days}일` : ""}</span>
          </button>
        ))}
      </div>
      {mon && (
        <div className="dc-days">
          <h5>{Number(mon.month.slice(5))}월 날짜별</h5>
          <div className="dc-cal">
            {["월", "화", "수", "목", "금", "토", "일"].map((w) => <b key={w} className="small muted">{w}</b>)}
            {Array.from({ length: (new Date(mon.month + "-01T00:00:00").getDay() + 6) % 7 }, (_, i) => <span key={`e${i}`} />)}
            {mon.cells.map((c: any) => <span key={c.date} className={`dc-d d-${c.state}`} title={`${c.date} ${DAY_KO[c.state]}`}>{Number(c.date.slice(8))}<small>{c.state === "have" ? "●" : c.state === "missing" ? "▲" : c.state === "unknown" ? "?" : ""}</small></span>)}
          </div>
          <p className="small muted">● 보유 · ▲ 누락 · ? 확인 불가 · 표시 없음은 휴장이거나 대상이 아닌 날</p>
        </div>
      )}
      <p className="small muted">판정 기준: {d.basis.map((b: string) => d.basis_label[b]).join(", ") || "—"}{d.market ? ` · ${d.market}` : ""}. {d.upto}까지 있어야 할 자료만 판정합니다.{d.official_start ? ` 공식 제공 시작 ${d.official_start}.` : ""}</p>
    </section>
  );
}

function Detail({ id, onBack, onItem }: { id: string; onBack: () => void; onItem: (id: string) => void }) {
  const q = useApi<any>(`${P}/items/${encodeURIComponent(id)}`);
  const [year, setYear] = useState<number | null>(null);
  useEffect(() => setYear(null), [id]);
  const d = q.data;
  if (!d || d.id !== id) return q.error ? <><button className="ghost small-btn" onClick={onBack}>목록으로</button><ErrorBox error={q.error} what="데이터 상세" onRetry={q.reload} /></> : <Loading />;
  const m = d.management, r = m.retention, series = d.kind === "series";
  return (
    <div className="dc-detail">
      <div className="dc-head"><button className="ghost small-btn" onClick={onBack}>목록으로</button><h2>{d.name}</h2><Pill s={d.held ? (d.freshness === "na" ? "보유" : FRESH[d.freshness]) : "미보유"} /><span className="muted small">{d.categories.join(" · ")}</span></div>
      <p className="dc-lead">{d.meaning}</p>
      <div className="grid g2">
        <Card title="기본 정보">
          <KV items={[
            ["한글명", d.name], ["영문명", d.name_en], ["표준 코드", <code>{d.id}</code>], ["측정 단위", d.unit], ["데이터 주기", d.frequency], ["제공기관", d.providers.map((p: any) => p.name).join(", ") || "정해지지 않음"],
            ...(series ? [["공급처 코드", d.sources.map((s: any) => `${s.provider} ${s.code || "확인 필요"}`).join(", ") || "확인 필요"], ["발표 시점", dash(d.release)], ["값 수정", dash(d.revisable)]] as [any, any][] : []),
            ["거래일 기준", dash(d.calendar)],
          ]} />
        </Card>
        <Card title="활용 방법" sub={series ? d.general_note : undefined}>
          <KV items={[
            ["중요한 이유", d.why], ...(d.up ? [["오를 때", d.up], ["내릴 때", d.down]] as [any, any][] : []),
            ...(d.related.length ? [["함께 볼 지표", <span className="dc-links">{d.related.map((x: any) => <button key={x.id} className="rowlink" onClick={() => onItem(x.id)}>{x.name}</button>)}</span>]] as [any, any][] : []),
            ["주의할 점", <>{dash(d.caution)}{d.note && <><br /><span className="small muted">{d.note}</span></>}</>],
            ["쓰이는 기능", d.used.length ? <span className="dc-links">{d.used.map((u: any) => <Link key={u.label} to={u.path}>{u.label}</Link>)}</span> : "아직 이 자료를 쓰는 화면이 없습니다"],
          ]} />
        </Card>
      </div>
      <Card title="자료가 흘러가는 길" sub="실선은 소스에서 확인한 연결, 점선은 앞으로 쓸 예정">
        <ol className="dc-flow">{d.flow.map((f: any) => (
          <li key={f.stage} className={f.stage === "활용 예정" ? "plan" : ""}><b className="small">{f.stage}</b>{f.nodes.map((n: any) => <span key={n.label} className={`dc-node n-${n.state}`}>{n.path ? <Link to={n.path}>{n.label}</Link> : n.label}{n.note && <small>{n.note}</small>}</span>)}</li>
        ))}</ol>
      </Card>
      <Card title="보유 현황" sub={d.refresh.at_kst ? `마지막 집계 ${d.refresh.at_kst}` : "아직 집계하지 않음"}>
        <KV items={[
          ["최초 저장일", dash(d.first)], ["최종 저장일", dash(d.last)], ["공식 제공 시작일", d.official_start || "확인 필요"], ["NAS 저장", rowsKo(d.nas_rows, d.stores.includes("nas"))], ["OVHCloud 저장", rowsKo(d.ovh_rows, d.stores.includes("ovh"))],
          ["누락", d.gap_state === "yes" ? `${d.missing_days}일` : d.gap_state === "unknown" ? "거래일을 확인할 수 없어 판정하지 못한 달이 있음" : d.gap_state === "no" ? "없음" : "판정 대상 아님"], ["최근 변경", dash(d.changed_kst)], ["최신성", FRESH[d.freshness]],
        ]} />
        {d.years.length > 0 && <>
          <Legend legend={d.legend} />
          <div className="dc-yrow">{d.years.map((y: any) => <button key={y.year} className={`dc-m${year === y.year ? " on" : ""}`} onClick={() => setYear(year === y.year ? null : y.year)} aria-pressed={year === y.year}><b>{y.year}</b><Mark s={y.status} legend={d.legend} /><span className="small muted">{y.days}일</span></button>)}</div>
        </>}
        {year && <Months id={id} year={year} legend={d.legend} onClose={() => setYear(null)} />}
        {d.gap_ranges.length > 0 && <p className="small">빠진 구간: {d.gap_ranges.slice(0, 8).map((g: any) => (g.from === g.to ? g.from : `${g.from} ~ ${g.to}`)).join(", ")}{d.gap_ranges.length > 8 && ` 외 ${d.gap_ranges.length - 8}곳`}. <Link to="/data/gaps">누락 데이터 관리로 이동</Link></p>}
        {d.holdings.length > 0 && <Table caption="공급처·저장 위치별 보유" rows={d.holdings} rowKey={(x) => x.provider + x.store} cols={[
          { k: "provider", h: "공급처" }, { k: "store", h: "저장 위치" }, { k: "rows", h: "건수", num: true, r: (x) => rowsKo(x.rows) }, { k: "period", h: "기간", r: (x) => period(x) }, { k: "basis", h: "센 방법", r: (x) => <span className="small muted">{x.basis}</span> },
        ]} />}
      </Card>
      <Card title="저장과 관리 정책" className="dc-policy">
        <KV items={[
          ["저장 위치", m.location], ["보관기간", r.now_nas ? <>NAS {r.now_nas}<br />OVHCloud {r.now_ovh}<br /><span className="small muted">권장: NAS {r.reco_nas} · OVHCloud {r.reco_ovh}</span></> : "정해진 기간 없음"], ["다시 받기", m.recollect], ["NAS 이관", m.transfer],
          ["삭제 조건", m.delete_rule], ["장기 저장 조건", m.long_term], ["외부 AI 활용", m.ai_rule],
        ]} />
        {series ? <Table caption="공급처별 수집 상태와 외부 제공" rows={d.sources} rowKey={(x) => x.provider_id} cols={[
          { k: "provider", h: "공급처" }, { k: "auto", h: "자동 수집", r: (x) => (x.auto === null ? "—" : x.auto ? "켜짐" : "꺼짐") }, { k: "auto_state", h: "상태", r: (x) => <span title={x.blocked.join(" / ")}>{dash(x.auto_state)}</span> },
          { k: "next_kst", h: "다음 예정", r: (x) => <span className="small">{x.next_kst || dash(x.schedule)}</span> }, { k: "can", h: "수집 가능", r: (x) => (x.collectable === null ? "—" : x.collectable ? "가능" : <span className="small">불가: {x.blocked[0] || "조건 미충족"}</span>) },
          { k: "ext", h: "외부 제공", r: (x) => <span className="small">{dash(x.external)}</span> },
        ]} /> : <p className="small">수집 방법: {d.sources[0].supply}</p>}
        {series && <ul className="small">{d.sources.filter((x: any) => x.guide).map((x: any) => <li key={x.provider_id}><b>{x.provider}</b> {x.guide}
          {x.conditions.length > 0 && <div className="muted">저장할 때 지킬 조건: {x.conditions.join(" · ")}</div>}
          {x.restricted.map((t: string) => <div key={t}>{t}</div>)}{x.to_confirm.map((t: string) => <div key={t}>{t}</div>)}</li>)}</ul>}
        <p className="small"><Link to="/data/schedule">자동 수집 관리</Link> · <Link to="/data/retention">보관정책</Link> · <Link to="/data/providers">공급처 이용안내</Link></p>
      </Card>
      <details className="card dc-tech">
        <summary>기술 정보 펼치기</summary>
        <KV items={[["자료 구분", d.tech.origin], ["계산식", d.tech.formula], ["수집 모듈", d.tech.collect_modules.join(", ") || "—"], ["분석 모듈", d.tech.analysis_modules.join(", ") || "—"]]} />
        <Table caption="테이블" rows={d.tech.tables} rowKey={(x) => x.db + x.table} cols={[
          { k: "db", h: "DB" }, { k: "table", h: "테이블", r: (x) => <code>{x.table}</code> }, { k: "key", h: "고유 키", r: (x) => <span className="small">{x.key.join(", ")}</span> }, { k: "columns", h: "주요 컬럼", r: (x) => <span className="small dc-wrap">{x.columns.join(", ")}</span> },
        ]} />
      </details>
    </div>
  );
}

function Help() {
  const q = useApi<any>(P + "/help");
  const d = q.data;
  if (!d) return q.error ? <ErrorBox error={q.error} what="관리 도움말" onRetry={q.reload} /> : <Loading />;
  return (
    <div className="dc-help">
      <nav className="dc-toc" aria-label="도움말 목차">{d.topics.map((t: any) => <a key={t.id} href={`#h-${t.id}`} onClick={(e) => { e.preventDefault(); document.getElementById(`h-${t.id}`)?.scrollIntoView({ behavior: "smooth" }); }}>{t.title}</a>)}</nav>
      <div>
        <p className="small muted">{d.note} {d.generated_kst} 기준.</p>
        {d.topics.map((t: any) => (
          <section key={t.id} id={`h-${t.id}`} className="dc-topic">
            <h3>{t.title}</h3>
            <p className="dc-lead">{t.summary}</p>
            <ul>{t.points.map((p: string) => <li key={p}>{p}</li>)}</ul>
            <div className="dc-two">
              <div><h5>지금 적용</h5><KV items={t.current} /></div>
              <div><h5>권장</h5><KV items={t.recommended} /></div>
            </div>
            <p className="small">{t.links.map((l: any, i: number) => <span key={l.path}>{i > 0 && " · "}<Link to={l.path}>{l.label}</Link></span>)}</p>
          </section>
        ))}
      </div>
    </div>
  );
}
