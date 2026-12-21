// 데이터 관리 > 수집 관리 > 데이터 추출 검증(/data/extract, 관리자 전용, STOCK-05).
// 공급처별로 실제 데이터를 받을 수 있는지, 응답 기간·단위·품질·과거 범위가 어떤지 확인한다.
// 화면을 열거나 조건을 바꾸는 것만으로는 외부 공급처·NAS 에 연결하지 않는다(계획 보기도 외부 호출 0).
// 외부 호출은 '실행' 버튼에서만, 서버 허용 목록(조회 전용 경로)과 공급처별 호출 상한 안에서만 한다.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type ApiError } from "../api";
import { LineChart } from "../Chart";
import { useApi, useNarrow } from "../hooks";
import { Card, ErrorBox, KV, Loading, Pill, Table, fold, useFoldState } from "../ui";

const num = (v: any, d = 4) => (v == null || v === "" ? "—" : typeof v === "number" ? (Math.abs(v) >= 1000 ? v.toLocaleString(undefined, { maximumFractionDigits: 2 }) : String(+v.toFixed(d))) : String(v));
const PROV: Record<string, string> = { kis: "한국투자증권", kiwoom: "키움", toss: "토스", ecos: "한국은행 ECOS", datago: "공공데이터포털", fred: "FRED", yahoo: "야후" };
const prov = (p: string) => PROV[p] || p;
const ST_PILL: Record<string, string> = {
  ok: "성공", stored_ok: "성공", empty: "자료 없음", stored_empty: "자료 없음", no_cred: "미등록", auth_failed: "인증 실패", rate_limited: "주의",
  http200_error: "실패", provider_error: "실패", network: "연결 실패", invalid: "실패", not_allowed: "차단", not_supported: "해당 없음", needs_check: "확인 필요",
  worker_needed: "워커 연동 필요", unconfirmed: "미확인", needs_permission: "활용 신청 필요", blocked: "차단", nas_failed: "연결 실패", call_limit: "주의", stopped: "대기", pending: "대기", running: "수집 중",
};
const Q_PILL: Record<string, string> = { 통과: "정상", 주의: "주의", 실패: "실패", "확인 불가": "미확인", "해당 없음": "해당 없음" };

function Status({ it }: { it: any }) {
  return <span title={it.message || ""}><Pill s={ST_PILL[it.status] || it.status} /> <span className="small">{it.status_label}</span></span>;
}

type Sel = Record<string, boolean>;

export function DataExtract() {
  const cat = useApi<any>("/api/data/extract/catalog");
  const c = cat.data;
  const narrow = useNarrow(760);
  // ---- 조건(바꿔도 외부 호출 없음)
  const [sel, setSel] = useState<Sel>({});
  const [catF, setCatF] = useState("");
  const [provF, setProvF] = useState("");
  const [q, setQ] = useState("");
  const [onlyReg, setOnlyReg] = useState(false);
  const [preferStored, setPreferStored] = useState(true);
  const [useNas, setUseNas] = useState(false);
  const [period, setPeriod] = useState("20d");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [mode, setMode] = useState("external");
  const [asOf, setAsOf] = useState("");
  const [ecos, setEcos] = useState<{ table: string; item: string; cycle: string; name: string }[]>([]);
  const [probeSet, setProbeSet] = useState("default");
  const [kisIdx, setKisIdx] = useState<string[]>([]);
  const [kisIn, setKisIn] = useState("");
  // ---- 계획·실행
  const [plan, setPlan] = useState<any>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<ApiError | Error | null>(null);
  const [job, setJob] = useState<any>(null);
  const [detailCols, setDetailCols] = useState(false);
  const [pick, setPick] = useState<string | null>(null);
  const timer = useRef<number | null>(null);

  const series: any[] = c?.series || [];
  const allSources: any[] = useMemo(() => [...series.flatMap((s) => s.sources.map((x: any) => ({ ...x, s }))),
    ...(c?.fred_candidates || []).map((x: any) => ({ ...x, s: { series_id: x.series_id, name: x.name, category_ko: "FRED 후보", core: false } }))], [c]);
  const cats = useMemo(() => [...new Set(series.map((s) => s.category_ko))], [series]);
  const provs = useMemo(() => [...new Set(allSources.map((x) => x.provider_id))], [allSources]);
  const visible = allSources.filter((x) => (!catF || x.s.category_ko === catF) && (!provF || x.provider_id === provF)
    && (!q.trim() || `${x.s.name} ${x.series_id} ${x.code} ${prov(x.provider_id)}`.toLowerCase().includes(q.trim().toLowerCase()))
    && (!onlyReg || x.cap !== "external" || x.cred?.registered));
  const selKeys = Object.keys(sel).filter((k) => sel[k]);
  const setMany = (keys: string[], on = true) => { setSel((p) => { const n = { ...p }; keys.forEach((k) => (n[k] = on)); return n; }); setPlan(null); };
  // 주 공급처가 없으면(코드 미확인 등) 첫 매핑을 골라 결과에 '확인 필요'로 보이게 한다. 매핑이 아예 없는 지표(예: ICE DXY)는 고를 수 없음
  const primaryOf = (s: any) => s.sources.find((x: any) => x.provider_id === s.primary) || s.sources.find((x: any) => ["external", "stored"].includes(x.cap)) || s.sources[0];
  const coreNoSource = series.filter((s) => c?.core15?.includes(s.series_id) && s.sources.length === 0).map((s) => s.name);

  useEffect(() => () => { if (timer.current) window.clearTimeout(timer.current); }, []);
  const poll = (id: string) => {
    const tick = async () => {
      try {
        const r = await api<any>(`/api/data/extract/jobs/${encodeURIComponent(id)}`);
        setJob(r.data);
        if (r.data.state === "running") timer.current = window.setTimeout(tick, 1200);
        else cat.reload();
      } catch (e) { setErr(e as Error); }
    };
    tick();
  };
  const body = () => ({ keys: selKeys, ecos, mode, period, from: period === "custom" ? from : undefined, to: period === "custom" ? to : undefined,
    prefer_stored: preferStored, only_registered: onlyReg, use_nas: useNas, as_of: asOf || undefined,
    probe_set: mode === "range" ? probeSet : undefined, kis_index: kisIdx.length ? kisIdx : undefined });
  const doPlan = async () => {
    setBusy("plan"); setErr(null);
    try { setPlan((await api<any>("/api/data/extract/plan", { method: "POST", body: body() })).data); } catch (e) { setErr(e as Error); setPlan(null); }
    setBusy("");
  };
  const doRun = async () => {
    setBusy("run"); setErr(null); setPick(null); setJob(null);
    try { const r = await api<any>("/api/data/extract/run", { method: "POST", body: body() }); setJob(r.data); poll(r.data.id); } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  const doStop = async () => { if (!job) return; try { setJob((await api<any>(`/api/data/extract/jobs/${job.id}/stop`, { method: "POST", body: {} })).data); } catch (e) { setErr(e as Error); } };
  const doRetry = async () => {
    if (!job) return;
    setErr(null);
    try { const r = await api<any>(`/api/data/extract/jobs/${job.id}/retry`, { method: "POST", body: {} }); setJob(r.data); poll(r.data.id); } catch (e) { setErr(e as Error); }
  };

  if (cat.loading && !c) return <Loading />;
  if (!c) return <ErrorBox error={cat.error} what="추출 검증 목록" onRetry={cat.reload} />;
  const sm = c.summary || {};
  const running = job?.state === "running";
  const failed = (job?.items || []).filter((i: any) => !["ok", "stored_ok", "pending", "running", "empty", "stored_empty", "not_supported", "needs_check", "worker_needed", "unconfirmed", "no_cred", "needs_permission"].includes(i.status));
  const nSel = selKeys.length + ecos.length + kisIdx.length;
  const kisOk = /^\d{4}$/.test(kisIn.trim());

  return (
    <div className="data-home sysdiag extract">
      <div className="dstats" aria-label="데이터 추출 검증 안내">
        <span className="dstat muted small">관리자 전용 · 화면을 열거나 조건을 바꿔도 외부 공급처·NAS 에 연결하지 않음 · 외부 호출은 '실행'에서만(조회 전용 허용 목록, 공급처별 상한)</span>
        <span className="dstat muted small">기준 {c.now_kst}(서버 시각)</span>
        <button className="ghost small-btn" onClick={cat.reload} disabled={cat.loading}>다시 읽기</button>
      </div>
      {!c.external_allowed && <div className="notice notice-warn">외부 공급처 호출 막힘: {c.external_blocked_reason} — 저장 자료(야후·키움·토스) 확인과 계획 보기만 할 수 있습니다.</div>}
      {!c.has_history_table && <div className="notice notice-warn">검증 이력 표(extract_check)가 없습니다. 웹을 다시 시작하면 006 마이그레이션이 적용됩니다(결과는 화면에만 남음).</div>}

      <div className="stats" aria-label="지표 요약">
        {([["total", "전체 지표"], ["received", "최근 실제 수신 성공"], ["stored", "기존 DB 조회 가능"], ["no_cred", "인증정보 미등록"],
          ["unconfirmed", "공급처 미확정"], ["needs_check", "구현 확인 필요"], ["recent_fail", "최근 실제 호출 실패"]] as [string, string][]).map(([k, l]) => (
          <div className="stat" key={k} title={c.summary_rules?.[k] || ""}><div className="stat-l">{l}</div><div className="stat-v">{sm[k] ?? 0}</div></div>
        ))}
      </div>
      <Counts counts={c.counts} rules={c.count_rules} />
      <Candidates groups={c.groups || []} narrow={narrow} />

      <Card title="추출 조건" sub="조건을 바꿔도 외부 호출은 없습니다. '실행 계획 보기'로 예상 호출 수를 먼저 확인하세요">
        <div className="filters">
          <label>분류 <select value={catF} onChange={(e) => setCatF(e.target.value)}><option value="">전체</option>{cats.map((x) => <option key={x}>{x}</option>)}<option>FRED 후보</option></select></label>
          <label>공급처 <select value={provF} onChange={(e) => setProvF(e.target.value)}><option value="">전체</option>{provs.map((p) => <option key={p} value={p}>{prov(p)}</option>)}</select></label>
          <label>검색 <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="지표·코드·공급처" aria-label="지표 검색" /></label>
          <label className="chk"><input type="checkbox" checked={onlyReg} onChange={(e) => { setOnlyReg(e.target.checked); setPlan(null); }} />인증정보 등록된 공급처만</label>
          <label className="chk"><input type="checkbox" checked={preferStored} onChange={(e) => { setPreferStored(e.target.checked); setPlan(null); }} />저장 자료 우선</label>
          <label className="chk" title="토스 일별 지수·KRX 거래일 달력을 NAS 에서 읽기(실행 때만 접속)"><input type="checkbox" checked={useNas} disabled={!c.nas_configured} onChange={(e) => { setUseNas(e.target.checked); setPlan(null); }} />NAS 자료 사용{!c.nas_configured && "(NAS 미설정)"}</label>
        </div>
        <div className="filters">
          <span className="chips">
            <button className="chip" onClick={() => setMany(visible.map((x) => x.key))}>보이는 것 전체 선택</button>
            <button className="chip" onClick={() => { setSel({}); setEcos([]); setPlan(null); }}>선택 해제</button>
            <button className="chip" onClick={() => setMany(series.filter((s) => c.core15.includes(s.series_id)).map(primaryOf).filter(Boolean).map((x: any) => x.key))}>핵심 15개(주 공급처)</button>
            <button className="chip" onClick={() => setMany(c.yahoo9)}>야후 원자재 9개</button>
            <button className="chip" onClick={() => setMany(series.filter((s) => c.core15.includes(s.series_id)).flatMap((s) => s.sources.filter((x: any) => ["external", "stored"].includes(x.cap)).map((x: any) => x.key)))}>핵심 15개 전 공급처(비교용)</button>
          </span>
          <span className="muted small">선택 {nSel}개 / 최대 {c.limits.max_items}개{coreNoSource.length > 0 && ` · 핵심 지표 중 공급처 미확정 ${coreNoSource.length}개(${coreNoSource.join(", ")})는 고를 수 없음`}</span>
        </div>
        <div className="filters">
          <label>기간 <select value={period} onChange={(e) => { setPeriod(e.target.value); setPlan(null); }}>{c.periods.map((p: any) => <option key={p.id} value={p.id}>{p.label}</option>)}</select></label>
          {period === "custom" && <>
            <label>시작 <input type="date" value={from} onChange={(e) => { setFrom(e.target.value); setPlan(null); }} /></label>
            <label>끝 <input type="date" value={to} onChange={(e) => { setTo(e.target.value); setPlan(null); }} /></label>
          </>}
          <label>조회 방식 <select value={mode} onChange={(e) => { setMode(e.target.value); setPlan(null); }}>{c.modes.map((m: any) => <option key={m.id} value={m.id}>{m.label}</option>)}</select></label>
          <label title="FRED 지표를 그 날짜에 알 수 있던 발표판(ALFRED)으로 조회">발표판 시점(FRED) <input type="date" value={asOf} onChange={(e) => { setAsOf(e.target.value); setPlan(null); }} /></label>
          {mode === "range" && <label title={(c.crisis_probes || []).map((p: any) => `${p.label} ${p.center}`).join(" · ")}>탐색 표본 <select value={probeSet} onChange={(e) => { setProbeSet(e.target.value); setPlan(null); }}>
            {(c.probe_sets || []).map((p: any) => <option key={p.id} value={p.id}>{p.label}</option>)}</select></label>}
        </div>
        {mode === "range" && probeSet !== "default" && <p className="muted xs">위기 구간: {(c.crisis_probes || []).map((p: any) => `${p.label}(${p.center} 앞뒤)`).join(" · ")} — 표본 조회이며 전체 이력 수집이 아닙니다.</p>}
        <p className="muted xs">월·분기 통계는 '최근 N거래일' 대신 같은 개수의 통계 주기로 바꿔 조회합니다. 과거 범위 탐색은 최근·1·3·5·10·15·20년 전·2000년 무렵을 앞뒤 구간으로 표본 조회합니다(전체 이력 수집 아님).</p>
        <SourcePicker rows={visible} sel={sel} onToggle={(k, on) => setMany([k], on)} narrow={narrow} />
        <EcosPicker ok={c.external_allowed} onAdd={(x) => { setEcos((p) => [...p.filter((y) => !(y.table === x.table && y.item === x.item && y.cycle === x.cycle)), x]); setPlan(null); }} />
        <div className="filters" aria-label="한투 국내 업종코드 후보">
          <label title="한투 업종코드 마스터에서 확인한 4자리 코드만(코드를 짐작해 넣지 마세요). 0001 종합은 이미 등록됨">한투 국내 업종코드 후보 <input value={kisIn} onChange={(e) => setKisIn(e.target.value)} placeholder="예: 4자리" maxLength={4} inputMode="numeric" /></label>
          <button className="ghost small-btn" disabled={!kisOk || kisIdx.length >= 5} onClick={() => { const v = kisIn.trim(); setKisIdx((p) => (p.includes(v) ? p : [...p, v])); setKisIn(""); setPlan(null); }}>후보 추가</button>
          {kisIdx.length > 0 && <span className="small">후보: {kisIdx.join(" · ")} <button className="ghost small-btn" onClick={() => { setKisIdx([]); setPlan(null); }}>비우기</button></span>}
          {kisIn && !kisOk && <span className="muted xs">숫자 4자리만 넣을 수 있습니다</span>}
        </div>
        {ecos.length > 0 && <p className="small">ECOS 후보: {ecos.map((x) => `${x.name || x.table}(${x.table}/${x.item}, ${x.cycle})`).join(" · ")} <button className="ghost small-btn" onClick={() => setEcos([])}>비우기</button></p>}
        <div className="actions">
          <button onClick={doPlan} disabled={!!busy || running || nSel === 0}>{busy === "plan" ? "계산 중…" : "실행 계획 보기(외부 호출 없음)"}</button>
          <button onClick={doRun} disabled={!!busy || running || !plan} title={plan ? "" : "먼저 실행 계획을 확인하세요"}>{busy === "run" ? "시작 중…" : "실행"}</button>
          {running && <button className="ghost" onClick={doStop}>중지</button>}
          {job && !running && failed.length > 0 && <button className="ghost" onClick={doRetry}>실패 항목만 다시 검증({failed.length})</button>}
          <a className="btn-link small" href={`/api/data/extract/report?format=md${job ? `&job=${encodeURIComponent(job.id)}` : ""}`}>보고서 MD</a>
          <a className="btn-link small" href={`/api/data/extract/report?format=json${job ? `&job=${encodeURIComponent(job.id)}` : ""}`}>보고서 JSON</a>
        </div>
        <ErrorBox error={err} what="추출 검증" />
        {plan && <PlanView plan={plan} />}
      </Card>

      {job && <JobView job={job} detailCols={detailCols} setDetailCols={setDetailCols} pick={pick} setPick={setPick} />}
      <ProviderDims rows={c.providers} />
      <AllowList rows={c.allowlist} />
      <History />
    </div>
  );
}

function SourcePicker({ rows, sel, onToggle, narrow }: { rows: any[]; sel: Sel; onToggle: (k: string, on: boolean) => void; narrow: boolean }) {
  const fs = useFoldState();
  const f = fold(fs, rows, narrow ? 12 : 40, undefined, (r: any) => !!sel[r.key]);
  return (
    <div className="extract-pick">
      <Table caption="추출 대상(지표 × 공급처)" rows={f.shown} rowKey={(r) => r.key} cols={[
        { k: "c", h: "선택", r: (x) => <input type="checkbox" aria-label={`${x.s.name} ${prov(x.provider_id)} 선택`} checked={!!sel[x.key]} onChange={(e) => onToggle(x.key, e.target.checked)} /> },
        { k: "n", h: "지표", r: (x) => <span><b>{x.s.name || x.name}</b>{x.s.core && <span className="tag">핵심</span>}<div className="muted xs">{x.series_id} · {x.s.category_ko}</div></span> },
        { k: "p", h: "공급처·코드", r: (x) => <span className="small">{prov(x.provider_id)}<div className="muted xs">{x.code}</div></span> },
        ...(narrow ? [] : [{ k: "u", h: "단위·주기", r: (x: any) => <span className="small">{x.unit || "미확인"} · {x.frequency}</span> }]),
        { k: "st", h: "검증 상태", r: (x) => <span><Pill s={x.verify?.label || x.state || x.cap_label} title={[x.cap_note, x.verify?.note].filter(Boolean).join(" · ")} />{x.verify?.from_definition && <div className="muted xs">정의 기준(검증 기록 없음)</div>}{x.verify?.note && <div className="muted xs">{x.verify.note}</div>}</span> },
        ...(narrow ? [] : [{ k: "l", h: "마지막 성공 · 최근 시도", r: (x: any) => {
          const v = x.verify || {};
          if (!v.attempts) return <span className="muted small">기록 없음</span>;
          return <span className="small">{v.last_success_kst ? <>성공 {v.last_success_kst}</> : <span className="muted">성공 기록 없음</span>}
            {v.last_attempt_at !== v.last_success_at && <div className="muted xs">최근 시도 {v.last_attempt_kst} · {v.last_attempt_label}</div>}
            {x.latest?.stale && <div className="muted xs">인증정보 바뀜</div>}</span>;
        } }]),
      ]} />
      {f.ctl}
    </div>
  );
}

function EcosPicker({ ok, onAdd }: { ok: boolean; onAdd: (x: { table: string; item: string; cycle: string; name: string }) => void }) {
  const [kw, setKw] = useState("");
  const [table, setTable] = useState("");
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const call = async (path: string, b: any) => {
    setBusy(true); setErr(null);
    try { setRes({ kind: path, ...(await api<any>(path, { method: "POST", body: b })).data }); } catch (e) { setErr(e as Error); }
    setBusy(false);
  };
  return (
    <details className="extract-ecos">
      <summary className="small">ECOS 통계표·항목 찾기(버튼마다 외부 호출 1회 — 통계 코드를 미리 박아 두지 않고 확인해서 후보로 추가)</summary>
      <div className="filters">
        <label>통계표 이름 <input value={kw} onChange={(e) => setKw(e.target.value)} placeholder="예: 시장금리" /></label>
        <button className="ghost small-btn" disabled={!ok || busy || !kw.trim()} onClick={() => call("/api/data/extract/ecos/tables", { keyword: kw })}>통계표 찾기</button>
        <label>통계표 코드 <input value={table} onChange={(e) => setTable(e.target.value)} placeholder="예: 817Y002" /></label>
        <button className="ghost small-btn" disabled={!ok || busy || !table.trim()} onClick={() => call("/api/data/extract/ecos/items", { table })}>항목 보기</button>
        {!ok && <span className="muted small">외부 호출이 막혀 있어 찾기를 할 수 없습니다</span>}
      </div>
      <ErrorBox error={err} what="ECOS 찾기" />
      {res?.tables && (
        <>
          {res.note && <p className="muted xs">{res.note}</p>}
          <Table caption="ECOS 통계표" rows={res.tables} rowKey={(r: any) => r.table || r.name} empty="찾은 통계표가 없습니다" cols={[
            { k: "t", h: "통계표", r: (x: any) => <span className="small">{x.table} {x.name}</span> },
            { k: "c", h: "주기", r: (x: any) => x.cycle || "—" },
            { k: "a", h: "", r: (x: any) => x.table && x.searchable !== "N" ? <button className="ghost small-btn" onClick={() => setTable(x.table)}>코드 쓰기</button> : <span className="muted xs">분류 항목</span> },
          ]} />
        </>
      )}
      {res?.items && (
        <Table caption="ECOS 항목" rows={res.items.slice(0, 300)} rowKey={(r: any, i: number) => `${r.item}-${r.cycle}-${i}`} empty="항목이 없습니다" cols={[
          { k: "i", h: "항목", r: (x: any) => <span className="small">{x.item} {x.item_name}</span> },
          { k: "c", h: "주기", r: (x: any) => x.cycle || "—" },
          { k: "u", h: "단위", r: (x: any) => <span className="small">{x.unit || "—"}</span> },
          { k: "r", h: "기간·건수", r: (x: any) => <span className="small">{x.start || ""}~{x.end || ""} · {x.count ?? "—"}</span> },
          { k: "a", h: "", r: (x: any) => x.item ? <button className="ghost small-btn" onClick={() => onAdd({ table: x.table || table, item: x.item, cycle: x.cycle || "D", name: String(x.item_name || "").slice(0, 60) })}>후보로 추가</button> : null },
        ]} />
      )}
    </details>
  );
}

function PlanView({ plan }: { plan: any }) {
  const runs = plan.items.filter((i: any) => i.action === "run").length;
  return (
    <div className="extract-plan" aria-label="실행 계획">
      <p className="small"><b>{plan.mode_label}</b> · 대상 {plan.items.length}개(실행 {runs}개) · 예상 외부 호출 <b>{plan.est_total}회</b>
        {Object.entries(plan.est_calls).filter(([, n]) => (n as number) > 0).map(([p, n]) => ` · ${prov(p)} ${n}회(상한 ${plan.limits[p]}, 간격 ${plan.min_interval_s[p] ?? "—"}초)`).join("")}</p>
      {plan.warnings.map((w: string) => <div key={w} className="notice notice-warn">{w}</div>)}
      {plan.skipped_no_cred.length > 0 && <p className="muted small">인증정보 미등록으로 뺀 항목 {plan.skipped_no_cred.length}개</p>}
      <p className="muted xs">{plan.note}</p>
      <details>
        <summary className="small">계획 상세({plan.items.length}개)</summary>
        <Table caption="실행 계획" rows={plan.items} rowKey={(r) => r.key} cols={[
          { k: "n", h: "지표", r: (x: any) => <span className="small">{x.name}<div className="muted xs">{x.series_id}</div></span> },
          { k: "p", h: "공급처", r: (x: any) => prov(x.provider_id) },
          { k: "pd", h: "기간", r: (x: any) => <span className="small">{x.from}~{x.to}<div className="muted xs">{x.period_label}</div></span> },
          { k: "a", h: "처리", r: (x: any) => <span title={x.reason}><Pill s={x.action === "run" ? "실행 가능" : ST_PILL[x.action] || x.action} /> <span className="xs">{x.reason}</span></span> },
          { k: "c", h: "예상 호출", num: true, r: (x: any) => x.est_calls },
        ]} />
      </details>
    </div>
  );
}

function JobView({ job, detailCols, setDetailCols, pick, setPick }: { job: any; detailCols: boolean; setDetailCols: (v: boolean) => void; pick: string | null; setPick: (k: string | null) => void }) {
  const items: any[] = job.items;
  const ok = items.filter((i) => ["ok", "stored_ok"].includes(i.status)).length;
  const fs = useFoldState();
  const f = fold(fs, items, 40, (r: any, qq: string) => `${r.name} ${r.series_id} ${r.provider_id}`.toLowerCase().includes(qq), (r: any) => r.key === pick);
  return (
    <Card title={`실행 결과 · ${job.mode_label}`} sub={`${job.created_kst} 시작 · ${job.state_label} · ${job.progress.done}/${job.progress.total} · 성공 ${ok} · 외부 호출 ${Object.entries(job.calls).map(([p, n]) => `${prov(p)} ${n}`).join(", ") || "0"}`}
      right={<label className="chk small"><input type="checkbox" checked={detailCols} onChange={(e) => setDetailCols(e.target.checked)} />상세 열</label>}>
      {job.state === "running" && <progress max={job.progress.total} value={job.progress.done} aria-label="진행" style={{ width: "100%" }} />}
      <Table caption="추출 결과" rows={f.shown} rowKey={(r) => r.key} selected={pick || undefined} onRow={(r) => setPick(r.key === pick ? null : r.key)}
        rowLabel={(r) => `${r.name} ${prov(r.provider_id)} 상세`} cols={[
          { k: "n", h: "지표", r: (x) => <span><b className="small">{x.name || x.series_id}</b><div className="muted xs">{x.series_id}</div></span> },
          { k: "p", h: "공급처·코드", r: (x) => <span className="small">{prov(x.provider_id)}<div className="muted xs">{x.code}</div></span> },
          { k: "s", h: "상태", r: (x) => <Status it={x} /> },
          { k: "r", h: "요청 → 수신 기간", r: (x) => <span className="small nowrap">{x.from}~{x.to}<div className="muted xs">{x.first ? `${x.first}~${x.last}` : x.range?.oldest_seen ? `표본 최고 ${x.range.oldest_seen}` : "—"}</div></span> },
          { k: "c", h: "건수", num: true, r: (x) => x.n ?? "—" },
          { k: "v", h: "최신값(변화)", num: true, r: (x) => <span className="small">{num(x.latest)}<div className="muted xs">{x.change != null ? `${x.change >= 0 ? "+" : ""}${num(x.change)}${x.change_pct != null ? ` (${x.change_pct.toFixed(2)}%)` : ""}` : ""}</div></span> },
          { k: "u", h: "단위", r: (x) => <span className="small">{x.unit || "—"}<div className="muted xs">{x.unit_state || ""}</div></span> },
          { k: "q", h: "품질", r: (x) => x.quality ? <span title={x.quality.summary}><Pill s={Q_PILL[x.quality.overall] || x.quality.overall} /></span> : "—" },
          ...(detailCols ? [
            { k: "e", h: "오류 유형", r: (x: any) => <span className="small">{x.error_type || "—"}<div className="muted xs">{(x.message || "").slice(0, 80)}</div></span> },
            { k: "pg", h: "호출·페이지", r: (x: any) => <span className="small">{x.calls ?? 0}회 · {x.pages ?? "—"}쪽{x.has_more ? " · 더 있음" : ""}<div className="muted xs">1회 최대 {x.max_rows_per_call ?? "—"}행 · {x.raw_order || ""}</div></span> },
            { k: "t", h: "시간", num: true, r: (x: any) => x.duration_ms != null ? `${(x.duration_ms / 1000).toFixed(1)}초` : "—" },
          ] : []),
        ]} />
      {f.ctl}
      {pick && <ItemDetail key={`${job.id}-${pick}-${job.state}`} jid={job.id} k={pick} running={job.state === "running"} onClose={() => setPick(null)} />}
      {job.compare?.length > 0 && <CompareView rows={job.compare} />}
    </Card>
  );
}

function ItemDetail({ jid, k, running, onClose }: { jid: string; k: string; running: boolean; onClose: () => void }) {
  const d = useApi<any>(`/api/data/extract/jobs/${encodeURIComponent(jid)}/item?key=${encodeURIComponent(k)}`, running ? { poll: 3000 } : undefined);
  const x = d.data;
  const fs = useFoldState();
  if (!x) return d.error ? <ErrorBox error={d.error} what="항목 상세" /> : <Loading />;
  const it = x.item;
  const rows: any[] = x.rows || [];
  const f = fold(fs, [...rows].reverse(), 20);
  const q = it.quality;
  const rg = it.range;
  const base = `/api/data/extract/jobs/${encodeURIComponent(jid)}/download?key=${encodeURIComponent(k)}`;
  return (
    <div className="extract-detail" aria-label="항목 상세">
      <div className="card-h"><b>{it.name}</b> <span className="muted small">{prov(it.provider_id)} · {it.code}</span> <button className="ghost small-btn" onClick={onClose}>닫기</button></div>
      <KV items={[
        ["설명", x.series?.description || x.source?.name || "—"], ["표준 ID", it.series_id], ["공급처 코드", it.code],
        ["상태", <Status key="s" it={it} />], ["요청 기간", it.range ? "과거 범위 표본 조회(아래 표)" : `${it.from}~${it.to} (${it.period_label})`], ["실제 수신 기간", it.first ? `${it.first}~${it.last}` : "—"],
        ["건수", it.n ?? "—"], ["단위(등록)", it.unit || "미확인"], ["단위(응답)", it.unit_source || "응답에 없음"], ["단위 판정", it.unit_state || "—"],
        ["가격·값 기준", it.basis?.price_basis || "—"], ["상품·정의", [it.basis?.instrument, it.basis?.definition].filter(Boolean).join(" · ") || "—"],
        ["조정 여부", it.basis?.adjust || "—"], ["이용조건", `${x.terms.note}`],
        ...(it.message ? [["메시지", it.message] as [string, string]] : []),
        ...((it.notes || []).length ? [["참고", (it.notes || []).join(" / ")] as [string, string]] : []),
      ]} />
      {rows.length > 1 && <LineChart height={170} xLabels={rows.map((r) => r.date)} series={[{ name: it.name, color: "#2563eb", pts: rows.map((r) => (r.value == null ? null : Number(r.value))) }]} yFmt={(v) => num(v, 3)} ymin={Math.min(...rows.map((r) => r.value).filter((v) => v != null))} ymax={Math.max(...rows.map((r) => r.value).filter((v) => v != null))} />}
      {q && (
        <Table caption="품질 검사" rows={q.checks} rowKey={(r) => r.id} cols={[
          { k: "l", h: "검사", r: (c: any) => <span className="small">{c.label}</span> },
          { k: "s", h: "결과", r: (c: any) => <Pill s={Q_PILL[c.state] || c.state} /> },
          { k: "d", h: "내용", r: (c: any) => <span className="small">{c.detail}</span> },
        ]} />
      )}
      {q?.gaps?.length > 0 && <p className="small">누락 후보: {q.gaps.slice(0, 20).join(", ")}{q.gaps.length > 20 ? ` 외 ${q.gaps.length - 20}일` : ""} <span className="muted xs">({q.checks.find((c: any) => c.id === "calendar_gap")?.detail})</span></p>}
      {q?.duplicates?.length > 0 && <p className="small">중복: {q.duplicates.slice(0, 20).join(", ")}</p>}
      {rg && (
        <div>
          <KV items={[["공식 제공 시작", `${rg.official_start || "확인 못함"} (${rg.official_basis || "—"})`], ["표본에서 본 가장 오래된 날", rg.oldest_seen || "—"],
            ["DB 최초 저장일", rg.db_first || "—"], ["전체 이력", rg.full_history], ["요청 제한·추가 확인", rg.limited ? "추가 확인 필요" : "없음"]]} />
          <p className="muted xs">{rg.note}</p>
          {rg.probes?.length > 0 && <Table caption="범위 탐색 표본" rows={rg.probes} rowKey={(r) => r.label} cols={[
            { k: "l", h: "시점", r: (p: any) => p.label }, { k: "w", h: "조회 구간", r: (p: any) => <span className="small">{p.from ? `${p.from}~${p.to}` : "—"}</span> },
            { k: "s", h: "결과", r: (p: any) => <span className="small">{p.state}{p.error ? ` — ${p.error}` : ""}</span> },
            { k: "r", h: "받은 범위", r: (p: any) => <span className="small">{p.first ? `${p.first}~${p.last} (${p.n}건)` : "—"}</span> },
          ]} />}
        </div>
      )}
      {rows.length > 0 && (
        <>
          <Table caption="받은 자료" rows={f.shown} rowKey={(r) => r.date + (r.realtime_start || "")} cols={[
            { k: "d", h: "기준일", r: (r: any) => r.date }, { k: "v", h: `값(${it.unit || "단위 미확인"})`, num: true, r: (r: any) => r.value == null ? <span className="muted">결측(0 아님)</span> : num(r.value, 6) },
            ...(rows.some((r) => r.high != null) ? [{ k: "h", h: "고·저", num: true, r: (r: any) => `${num(r.high)} / ${num(r.low)}` }] : []),
            ...(rows.some((r) => r.volume != null) ? [{ k: "vo", h: "거래량", num: true, r: (r: any) => num(r.volume) }] : []),
            ...(rows.some((r) => r.realtime_start) ? [{ k: "rt", h: "발표판", r: (r: any) => <span className="xs">{r.realtime_start}~{r.realtime_end}</span> }] : []),
          ]} />
          {f.ctl}
          <div className="actions">
            {x.terms.download_allowed ? <>
              <a className="btn-link small" href={`${base}&format=csv`}>CSV 내려받기</a> <a className="btn-link small" href={`${base}&format=json`}>JSON 내려받기</a>
            </> : <span className="muted small">이용조건상 내려받기 막힘</span>}
          </div>
        </>
      )}
      {x.compare?.length > 0 && <CompareView rows={x.compare} />}
    </div>
  );
}

function CompareView({ rows }: { rows: any[] }) {
  return (
    <div className="extract-compare">
      <h4 className="small">공급처 비교(같은 표준 ID)</h4>
      <Table caption="공급처 비교" rows={rows} rowKey={(r, i) => `${r.series_id}-${r.a}-${r.b}-${i}`} cols={[
        { k: "s", h: "지표", r: (x: any) => <span className="small">{x.series_id}</span> },
        { k: "ab", h: "공급처", r: (x: any) => <span className="small">{prov(x.a)} ↔ {prov(x.b)}</span> },
        { k: "v", h: "판정", r: (x: any) => <Pill s={String(x.verdict).startsWith("일치") ? "일치" : x.verdict === "정합성 오류 후보" ? "실패" : x.verdict === "기준 다름" ? "주의" : "미확인"} title={x.reason} /> },
        { k: "d", h: "내용", r: (x: any) => <span className="small">{x.verdict} · 같은 기준일 {x.common_days ?? 0}일{x.exceed_days ? ` · 허용오차 초과 ${x.exceed_days}일` : ""}{x.tolerance ? ` · 허용오차 ${x.tolerance}` : ""}<div className="muted xs">{x.reason}</div></span> },
      ]} />
    </div>
  );
}

function ProviderDims({ rows }: { rows: any[] }) {
  const D: [string, string][] = [["cred", "인증정보"], ["conn_test", "연결 확인"], ["reception", "실제 수신"], ["holding", "저장 보유"], ["freshness", "최신성"], ["worker", "수집 상태"]];
  return (
    <Card title="공급처 상태(여섯 가지를 따로 판단)" sub="저장 자료가 있다는 것만으로 연결 성공으로 보지 않습니다. 워커 휴지 시간은 장애가 아닙니다. 데이터 공급처·시스템 진단 화면과 같은 계산">
      <Table caption="공급처 상태" rows={rows} rowKey={(r) => r.id} cols={[
        { k: "n", h: "공급처", r: (r: any) => <b className="small">{r.name}</b> },
        ...D.map(([k, h]) => ({ k, h, r: (r: any) => <span title={r.dims?.[k]?.detail || ""}><Pill s={r.dims?.[k]?.state} /><div className="muted xs">{(r.dims?.[k]?.detail || "").slice(0, 60)}</div></span> })),
      ]} />
    </Card>
  );
}

function AllowList({ rows }: { rows: any[] }) {
  return (
    <Card title="허용된 조회 경로(서버 허용 목록)" sub="이 목록 밖의 주소·주문·계좌 경로는 서버가 보내기 전에 막습니다. 화면에서 주소를 입력할 수 없습니다">
      <details>
        <summary className="small">경로 {rows.length}개 보기</summary>
        <Table caption="허용 목록" rows={rows} rowKey={(r, i) => `${r.provider}-${r.path}-${i}`} cols={[
          { k: "p", h: "공급처", r: (r: any) => prov(r.provider) },
          { k: "m", h: "경로", r: (r: any) => <span className="small">{r.method} {r.hosts[0]}{r.path}{r.tr.length ? ` (${r.tr.join(",")})` : ""}</span> },
          { k: "k", h: "용도", r: (r: any) => <span className="small">{r.purpose}<div className="muted xs">{r.code_format}</div></span> },
          { k: "l", h: "한도", r: (r: any) => <span className="xs">최대 {r.max_range_days ?? "—"}일 · 1회 {r.max_rows_per_call ?? "—"}행 · {r.max_pages ?? "—"}쪽 · 간격 {r.min_interval_s}초 · 실행당 {r.max_calls_per_run}회</span> },
          { k: "c", h: "근거", r: (r: any) => <span className="xs"><Pill s={r.confirmed ? "공식 문서 확인" : "확인 필요"} /> {r.basis}</span> },
        ]} />
      </details>
    </Card>
  );
}

function History() {
  const [open, setOpen] = useState(false);
  const h = useApi<any>(open ? "/api/data/extract/history?limit=100" : null);
  return (
    <Card title="검증 이력(메타데이터)" sub="운영 DB 에 남긴 결과 요약(시세 원본 값은 저장하지 않음). NAS 전송은 서버 CLI 'stockapp extract push-nas --yes'">
      <details onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
        <summary className="small">최근 100건</summary>
        {h.data ? <Table caption="검증 이력" rows={h.data.history} rowKey={(r) => String(r.id)} cols={[
          { k: "t", h: "시각", r: (r: any) => <span className="xs nowrap">{r.checked_kst}</span> },
          { k: "s", h: "지표·공급처", r: (r: any) => <span className="small">{r.series_id} · {prov(r.provider_id)}</span> },
          { k: "m", h: "방식", r: (r: any) => r.mode },
          { k: "st", h: "결과", r: (r: any) => <span className="small"><Pill s={ST_PILL[r.status] || r.status} /> {r.status_label}{r.stale ? " · 인증정보 바뀜" : ""}</span> },
          { k: "g", h: "수신 기간", r: (r: any) => <span className="xs">{r.got_from ? `${r.got_from}~${r.got_to}` : "—"}</span> },
          { k: "n", h: "NAS", r: (r: any) => <span className="xs">{r.nas_state}</span> },
        ]} /> : h.error ? <ErrorBox error={h.error} what="검증 이력" /> : open ? <Loading /> : null}
      </details>
    </Card>
  );
}

function Counts({ counts, rules }: { counts: any; rules: Record<string, string> }) {
  if (!counts) return null;
  const rows: [string, string][] = [["total_series", "표준 지표"], ["total_links", "공급처 연결"], ["received_series", "실제 수신 지표"], ["stored_series", "기존 자료 보유 지표"],
    ["multi_source_series", "복수 공급처 확인 지표"], ["usable_series", "사용 가능 고유 지표"], ["missing_series", "미확보 지표"]];
  return (
    <div className="stats" aria-label="지표 기준·연결 기준 집계">
      {rows.map(([k, l]) => (
        <div className="stat" key={k} title={rules?.[k] || ""}><div className="stat-l">{l}</div><div className="stat-v">{counts[k] ?? 0}</div><div className="muted xs">{k === "total_links" ? "연결 기준" : "지표 기준"}</div></div>
      ))}
    </div>
  );
}

function Candidates({ groups, narrow }: { groups: { id: string; label: string }[]; narrow: boolean }) {
  const [open, setOpen] = useState(false);
  const r = useApi<any>(open ? "/api/data/extract/candidates" : null);
  const [g, setG] = useState("");
  const [core, setCore] = useState(false);
  const [missing, setMissing] = useState(false);
  const [ready, setReady] = useState(false);
  const fs = useFoldState();
  const d = r.data;
  const rows: any[] = (d?.rows || []).filter((x: any) => (!g || x.group === g) && (!core || x.core) && (!missing || !(x.received || x.db_range)) && (!ready || x.ready === "READY"));
  const f = fold(fs, rows, narrow ? 10 : 30);
  return (
    <Card title="수집 대상 현황 · NAS 적재 준비" sub="지표별 주·보조 공급처, 수신 상태, 보유 기간, 장기 저장 허용, NAS 적재 준비 상태. 외부 호출·NAS 접속 없음(운영 DB 검증 이력만)">
      {!open ? <button className="ghost" onClick={() => setOpen(true)}>현황 보기</button> : <>
        {r.loading && !d && <Loading />}
        <ErrorBox error={r.error} what="수집 대상 현황" onRetry={r.reload} />
        {d && <>
          <p className="muted xs">{d.rule}</p>
          <div className="chips" aria-label="준비 상태 집계">{d.ready_states.map((s: any) => <span key={s.id} className="small"><Pill s={s.id} title={s.label} /> {s.label} {d.tally[s.id] ?? 0}</span>)}</div>
          <div className="filters">
            <label>분류 <select value={g} onChange={(e) => setG(e.target.value)}><option value="">전체</option>{groups.map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}</select></label>
            <label className="chk"><input type="checkbox" checked={core} onChange={(e) => setCore(e.target.checked)} />핵심 지표만</label>
            <label className="chk"><input type="checkbox" checked={missing} onChange={(e) => setMissing(e.target.checked)} />미확보만</label>
            <label className="chk"><input type="checkbox" checked={ready} onChange={(e) => setReady(e.target.checked)} />NAS 적재 가능(READY)만</label>
            <span className="muted small">{rows.length}개</span>
            <a className="btn-link small" href="/api/data/extract/candidates/export?format=md">후보 MD</a>
            <a className="btn-link small" href="/api/data/extract/candidates/export?format=json">후보 JSON</a>
          </div>
          <Table caption="수집 대상 현황" rows={f.shown} rowKey={(x: any) => x.series_id} empty="조건에 맞는 지표가 없습니다" cols={[
            { k: "n", h: "지표", r: (x: any) => <span><b>{x.name}</b>{x.core && <span className="tag">핵심</span>}{x.kind === "research" && <span className="tag">조사</span>}<div className="muted xs">{x.series_id} · {x.group_ko}</div></span> },
            { k: "p", h: "주 · 보조 공급처", r: (x: any) => <span className="small">{x.primary ? prov(x.primary) : "없음"}{x.secondary?.length > 0 && <div className="muted xs">{x.secondary.map(prov).join(", ")}</div>}</span> },
            { k: "rc", h: "수신 상태", r: (x: any) => <span className="small">{x.kind === "research" ? x.supply_status_label : x.reception}</span> },
            ...(narrow ? [] : [
              { k: "d", h: "첫 성공 · 최근 확인", r: (x: any) => <span className="small">{x.first_checked_kst || "—"}<div className="muted xs">{x.last_checked_kst || "—"}</div></span> },
              { k: "h", h: "DB 보유 기간", r: (x: any) => <span className="small">{x.db_range || "—"}{x.sample_from && <div className="muted xs">표본 {x.sample_from}~{x.sample_to}</div>}</span> },
              { k: "lt", h: "장기 저장", r: (x: any) => <Pill s={x.long_term ? "허용 확인" : "이용조건 확인 필요"} /> },
            ]),
            { k: "rd", h: "NAS 적재", r: (x: any) => <span><Pill s={x.ready} title={x.ready_label} /><div className="muted xs">{x.ready_label}</div></span> },
            { k: "why", h: "미확인 사유", r: (x: any) => <span className="small">{(x.reasons || []).join(" · ") || "—"}{x.pit_usable === false && <div className="muted xs">{x.pit_note || "발표일 미확인 — 과거 시점 분석 제외"}</div>}</span> },
          ]} />
          {f.ctl}
        </>}
      </>}
    </Card>
  );
}
