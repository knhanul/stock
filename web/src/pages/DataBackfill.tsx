// 데이터 관리 > 수집 관리 > 과거 데이터 수집(/data/backfill, 관리자 전용, STOCK-06).
// 지표별 과거 이력을 공급처에서 받아 NAS 장기 저장소(md_*)에 적재하는 작업을 계획·요청·감시한다.
// 화면을 열거나 조건을 바꾸거나 계획을 미리 봐도 외부 공급처·NAS 에 연결하지 않는다(운영 DB 의 작업 상태와 마지막 NAS 요약만 읽음).
// 실제 수신·적재는 웹과 분리된 수집 워커(stockapp md-backfill worker)가 한다 — 브라우저를 닫아도 계속되고, 재시작 뒤 이어받는다.
// NAS 를 읽는 것은 'NAS 요약 새로고침'·상세보기의 'NAS 자료 보기'·야후 이관 미리보기/검증 버튼뿐이다(읽기 전용).
import { useMemo, useState } from "react";
import { api, type ApiError } from "../api";
import { LineChart } from "../Chart";
import { useApi } from "../hooks";
import { Card, ErrorBox, KV, Loading, Pill, Table } from "../ui";

const PROV: Record<string, string> = { kis: "한국투자증권", kiwoom: "키움", toss: "토스", ecos: "한국은행 ECOS", datago: "공공데이터포털", fred: "FRED", yahoo: "야후 파이낸스" };
const prov = (p: string) => PROV[p] || p;
const n0 = (v: any) => (v == null ? "—" : Number(v).toLocaleString());
const bytes = (v: any) => (v == null ? "—" : v >= 1 << 30 ? `${(v / (1 << 30)).toFixed(2)} GB` : v >= 1 << 20 ? `${(v / (1 << 20)).toFixed(1)} MB` : `${Math.round(v / 1024)} KB`);
const dur = (s: number) => (s <= 0 ? "0분" : s >= 86400 ? `${(s / 86400).toFixed(1)}일` : s >= 3600 ? `${(s / 3600).toFixed(1)}시간` : `${Math.max(1, Math.round(s / 60))}분`);
const ST_PILL: Record<string, string> = { none: "대기", queued: "대기", running: "수집 중", paused: "보류", waiting_nas: "주의", stopped: "종료", done: "완료", partial: "주의", failed: "실패", skipped: "해당 없음" };
const JOB_PILL: Record<string, string> = { queued: "대기", running: "수집 중", paused: "보류", stopped: "종료", done: "완료", partial: "주의", failed: "실패" };
const key = (r: any) => `${r.series_id}|${r.provider_id}`;

type Sel = Record<string, boolean>;

export function DataBackfill() {
  const ov = useApi<any>("/api/data/backfill/overview", { poll: 8000 });
  const d = ov.data;
  const [sel, setSel] = useState<Sel>({});
  const [f, setF] = useState({ prov: "", country: "", cat: "", freq: "", state: "", able: "", core: false, notyet: false, gaps: false, q: "" });
  const [period, setPeriod] = useState("all");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [mode, setMode] = useState("full");
  const [plan, setPlan] = useState<any>(null);
  const [planReq, setPlanReq] = useState<any>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<ApiError | Error | null>(null);
  const [msg, setMsg] = useState("");
  const [pick, setPick] = useState<any>(null);

  const rows: any[] = d?.rows || [];
  const opts = useMemo(() => ({
    prov: [...new Set(rows.map((r) => r.provider_id))], country: [...new Set(rows.map((r) => r.country_ko))],
    cat: [...new Set(rows.map((r) => r.category_ko))], freq: [...new Set(rows.map((r) => r.frequency_ko))],
    state: [...new Set(rows.map((r) => r.state_label))],
  }), [rows]);
  const vis = rows.filter((r) => (!f.prov || r.provider_id === f.prov) && (!f.country || r.country_ko === f.country) && (!f.cat || r.category_ko === f.cat)
    && (!f.freq || r.frequency_ko === f.freq) && (!f.state || r.state_label === f.state) && (!f.able || (f.able === "y" ? r.collectable : !r.collectable))
    && (!f.core || r.core) && (!f.notyet || !r.nas_rows) && (!f.gaps || (r.gaps_open || 0) > 0)
    && (!f.q.trim() || `${r.name} ${r.series_id} ${r.code || ""} ${prov(r.provider_id)}`.toLowerCase().includes(f.q.trim().toLowerCase())));
  const selKeys = Object.keys(sel).filter((k) => sel[k]);
  const links = selKeys.map((k) => ({ series_id: k.split("|")[0], provider_id: k.split("|")[1] }));
  const setFF = (k: string, v: any) => setF((p) => ({ ...p, [k]: v }));

  const req = (scope: string, m = mode) => ({ scope, links: scope === "selected" ? links : undefined, period, mode: m,
    start: period === "custom" ? start : undefined, end: period === "custom" ? end : undefined });
  const doPlan = async (scope: string, m?: string) => {
    setBusy("plan"); setErr(null); setMsg("");
    const r = req(scope, m);
    try { setPlan((await api<any>("/api/data/backfill/plan", { method: "POST", body: r })).data); setPlanReq(r); } catch (e) { setErr(e as Error); setPlan(null); }
    setBusy("");
  };
  const doEnqueue = async () => {
    if (!planReq) return;
    setBusy("enqueue"); setErr(null);
    try {
      const r = (await api<any>("/api/data/backfill/jobs", { method: "POST", body: planReq })).data;
      setMsg(`작업 ${r.job_id} 요청: ${r.tasks}개 대기열에 넣음${r.skipped?.length ? `, ${r.skipped.length}개는 진행 중 작업이 있어 뺌` : ""}. ${r.note || "수집 워커가 순서대로 진행합니다."}`);
      setPlan(null); setSel({}); ov.reload();
    } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  const ctl = async (jid: string, action: string) => {
    setErr(null);
    try { const r = (await api<any>(`/api/data/backfill/jobs/${encodeURIComponent(jid)}/${action}`, { method: "POST", body: {} })).data; setMsg(`${jid}: ${r.tasks_changed}개 바뀜`); ov.reload(); } catch (e) { setErr(e as Error); }
  };
  const refreshNas = async () => {
    setBusy("nas"); setErr(null);
    try { const r = (await api<any>("/api/data/backfill/nas-refresh", { method: "POST", body: {} })).data; setMsg(`NAS 요약 새로고침: 연결 ${r.links}개(${r.at_kst})`); ov.reload(); } catch (e) { setErr(e as Error); }
    setBusy("");
  };

  if (ov.loading && !d) return <Loading />;
  if (!d) return <ErrorBox error={ov.error} what="과거 데이터 수집 현황" onRetry={ov.reload} />;
  const sm = d.summary || {};
  const w = d.worker || {};

  return (
    <div className="data-home sysdiag backfill">
      <div className="dstats" aria-label="과거 데이터 수집 안내">
        <span className="dstat muted small">관리자 전용 · 화면·조건·계획 보기는 외부 공급처·NAS 연결 없음 · 실제 수신·NAS 적재는 수집 워커(웹과 별도 프로세스)</span>
        <span className="dstat muted small">기준 {d.now_kst}(서버 시각)</span>
        <span className="dstat"><Pill s={w.alive ? "켜짐" : "꺼짐"} /> <span className="small">{w.label}{w.info?.quiet ? ` · 쉬는 시간 ${w.info.quiet}` : ""}{w.info?.intensity ? ` · 강도 ${w.info.intensity === "low" ? "낮음" : "보통"}` : ""}</span></span>
        <button className="ghost small-btn" onClick={ov.reload} disabled={ov.loading}>다시 읽기</button>
      </div>
      {!d.ready && <div className="notice notice-warn">운영 DB 마이그레이션 007(과거 데이터 수집 상태 표)이 아직 없습니다. 웹을 다시 시작하면 적용됩니다.</div>}
      {!d.enabled && <div className="notice notice-warn">과거 데이터 수집 요청이 꺼져 있습니다(STOCKAPP_MD_BACKFILL_ENABLED=0). 현황 조회만 됩니다.</div>}
      {!d.external_allowed && <div className="notice notice-warn">외부 공급처 호출 막힘: {d.external_blocked_reason} — 요청은 대기열에 남지만 워커가 외부 수집을 하지 않습니다(야후 기존 자료 이관은 가능).</div>}
      {!w.alive && <div className="notice">수집 워커가 꺼져 있습니다. 요청한 작업은 대기열에 남고, 운영자가 워커(stockapp md-backfill worker)를 켜면 시작합니다.</div>}

      <div className="stats" aria-label="수집 요약">
        {([["series_total", "전체 지표"], ["collectable", "수집 가능"], ["queued", "대기"], ["running", "진행 중"], ["done", "완료"], ["partial", "부분 완료"],
          ["failed", "오류"], ["terms_needed", "이용 제한·확인 필요"]] as [string, string][]).map(([k, l]) => (
          <div className="stat" key={k} title={d.summary_rules?.[k] || ""}><div className="stat-l">{l}</div><div className="stat-v">{sm[k] ?? 0}</div></div>
        ))}
        <div className="stat" title={d.summary_rules?.nas_rows}><div className="stat-l">NAS 저장 건수</div><div className="stat-v">{n0(sm.nas_rows)}</div></div>
        <div className="stat" title={d.summary_rules?.nas_bytes}><div className="stat-l">NAS 저장 용량</div><div className="stat-v">{bytes(sm.nas_bytes)}</div></div>
      </div>
      <div className="muted small">
        목록 {sm.links_total}개 = 표준 지표 {sm.series_total}개의 공급처 연결(공급처 미확보 {sm.series_without_source ?? 0}개 제외, 같은 지표도 공급처마다 따로 저장).
        NAS 건수·용량 기준: {sm.nas_at_kst || "아직 확인 전"} {d.nas_configured && <button className="ghost small-btn" onClick={refreshNas} disabled={busy === "nas"}>{busy === "nas" ? "확인 중…" : "NAS 요약 새로고침(읽기 전용)"}</button>}
      </div>

      <Card title="수집 대상" sub="조건을 바꿔도 외부 호출은 없습니다. 고른 뒤 '계획 미리보기'로 예상 호출·기간·용량을 먼저 확인하세요">
        <div className="filters">
          <label>공급처 <select value={f.prov} onChange={(e) => setFF("prov", e.target.value)}><option value="">전체</option>{opts.prov.map((p) => <option key={p} value={p}>{prov(p)}</option>)}</select></label>
          <label>국가 <select value={f.country} onChange={(e) => setFF("country", e.target.value)}><option value="">전체</option>{opts.country.map((x) => <option key={x}>{x}</option>)}</select></label>
          <label>분류 <select value={f.cat} onChange={(e) => setFF("cat", e.target.value)}><option value="">전체</option>{opts.cat.map((x) => <option key={x}>{x}</option>)}</select></label>
          <label>주기 <select value={f.freq} onChange={(e) => setFF("freq", e.target.value)}><option value="">전체</option>{opts.freq.map((x) => <option key={x}>{x}</option>)}</select></label>
          <label>수집 상태 <select value={f.state} onChange={(e) => setFF("state", e.target.value)}><option value="">전체</option>{opts.state.map((x) => <option key={x}>{x}</option>)}</select></label>
          <label>적재 가능 <select value={f.able} onChange={(e) => setFF("able", e.target.value)}><option value="">전체</option><option value="y">수집 가능</option><option value="n">수집 불가(사유 표시)</option></select></label>
          <label className="chk"><input type="checkbox" checked={f.core} onChange={(e) => setFF("core", e.target.checked)} />핵심만</label>
          <label className="chk"><input type="checkbox" checked={f.notyet} onChange={(e) => setFF("notyet", e.target.checked)} />미수집만</label>
          <label className="chk"><input type="checkbox" checked={f.gaps} onChange={(e) => setFF("gaps", e.target.checked)} />누락 존재만</label>
          <label>검색 <input type="search" value={f.q} onChange={(e) => setFF("q", e.target.value)} placeholder="지표·코드·공급처" aria-label="지표 검색" /></label>
        </div>
        <div className="muted small">{vis.length}개 표시 · {selKeys.length}개 선택
          {" "}<button className="ghost small-btn" onClick={() => setSel((p) => { const n = { ...p }; vis.filter((r) => r.collectable).forEach((r) => (n[key(r)] = true)); return n; })}>보이는 수집 가능 항목 모두 선택</button>
          {" "}<button className="ghost small-btn" onClick={() => setSel({})} disabled={!selKeys.length}>선택 해제</button></div>
        <div className="bf-targets"><Table caption="과거 데이터 수집 대상" rowKey={key} selected={pick ? key(pick) : undefined}
          empty="조건에 맞는 지표가 없습니다. 필터를 줄여 보세요."
          cols={[
            { k: "sel", h: "선택", r: (r) => <input type="checkbox" aria-label={`${r.name} ${prov(r.provider_id)} 선택`} checked={!!sel[key(r)]} disabled={!r.kind}
              onClick={(e) => e.stopPropagation()} onChange={(e) => setSel((p) => ({ ...p, [key(r)]: e.target.checked }))} /> },
            { k: "name", h: "지표명", r: (r) => <span title={r.series_id}>{r.core && <span className="pill pill-strong" title="핵심 지표">핵심</span>} {r.name}<span className="muted small"> P{r.priority}</span></span> },
            { k: "prov", h: "공급처", r: (r) => prov(r.provider_id) },
            { k: "code", h: "공급처 코드", r: (r) => <code className="small">{r.code || "—"}</code> },
            { k: "freq", h: "주기", r: (r) => r.frequency_ko },
            { k: "unit", h: "단위", r: (r) => <span className="small">{r.unit || "—"}</span> },
            { k: "os", h: "공식 제공 시작일", r: (r) => <span className="small">{r.official_start || "확인 필요"}</span> },
            { k: "fc", h: "최초 확인일", r: (r) => <span className="small">{r.first_checked_kst || "—"}</span> },
            { k: "nf", h: "NAS 보유 시작", r: (r) => r.nas_first || "—" },
            { k: "nl", h: "NAS 보유 종료", r: (r) => r.nas_last || "—" },
            { k: "nr", h: "저장 건수", num: true, r: (r) => n0(r.nas_rows) },
            { k: "gp", h: "누락 건수", num: true, r: (r) => (r.gaps_open == null ? "—" : r.gaps_open) },
            { k: "pg", h: "진행률", num: true, r: (r) => (r.state === "none" ? "—" : `${r.progress}%`) },
            { k: "lo", h: "최근 수집일", r: (r) => <span className="small">{r.last_ok_kst || "—"}</span> },
            { k: "st", h: "상태", r: (r) => <span title={(r.blocked || []).join(" / ") || r.error || ""}><Pill s={ST_PILL[r.state] || "대기"} /> <span className="small">{r.state_label}</span>
              {!r.collectable && <div className="muted small">{r.kind ? `수집 불가: ${(r.blocked || [])[0] || ""}` : (r.blocked || [])[0]}</div>}</span> },
            { k: "dt", h: "상세", r: (r) => <button className="ghost small-btn" onClick={(e) => { e.stopPropagation(); setPick(r); }}>상세보기</button> },
          ]}
          rows={vis} onRow={(r) => setPick(r)} rowLabel={(r) => `${r.name} ${prov(r.provider_id)} 상세`} /></div>
      </Card>

      <Card title="수집 요청" sub="모든 요청은 계획 미리보기를 먼저 보여 줍니다. 계획을 확인한 뒤 '이 계획으로 수집 요청'을 눌러야 대기열에 들어갑니다">
        <div className="filters">
          <label>기간 <select aria-label="수집 기간" value={period} onChange={(e) => { setPeriod(e.target.value); setPlan(null); }}>{(d.periods || []).map((p: any) => <option key={p.id} value={p.id}>{p.label}</option>)}</select></label>
          {period === "custom" && <><label>시작 <input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label><label>끝 <input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label></>}
          <label>방식 <select aria-label="수집 방식" value={mode} onChange={(e) => { setMode(e.target.value); setPlan(null); }}>{(d.modes || []).filter((m: any) => m.id !== "gaps").map((m: any) => <option key={m.id} value={m.id} title={m.label}>{{ full: "전체 수집", missing_only: "없는 데이터만", recollect: "특정 기간 다시 수집" }[m.id as string] || m.id}</option>)}</select></label>
        </div>
        <div className="muted small">{(d.modes || []).find((m: any) => m.id === mode)?.label}</div>
        <div className="actions">
          <button onClick={() => doPlan("selected")} disabled={!selKeys.length || !!busy}>선택 {selKeys.length}개 계획 미리보기</button>
          <button className="ghost" onClick={() => doPlan("collectable")} disabled={!!busy}>수집 가능 전체 수집(계획)</button>
          <button className="ghost" onClick={() => doPlan("missing", "missing_only")} disabled={!!busy}>없는 데이터만(계획)</button>
          <button className="ghost" onClick={() => doPlan("gaps", "gaps")} disabled={!!busy}>누락 구간만(계획)</button>
          <button className="ghost" onClick={() => doPlan("selected", "recollect")} disabled={!selKeys.length || !!busy}>선택 항목 특정 기간 다시 수집(계획)</button>
          <button className="ghost" onClick={() => doPlan("failed")} disabled={!!busy}>실패 다시 수집(계획)</button>
        </div>
        <ErrorBox error={err} what="요청" />
        {msg && <div className="notice">{msg}</div>}
        {plan && <PlanView p={plan} onGo={doEnqueue} busy={busy === "enqueue"} enabled={d.enabled && d.ready} />}
      </Card>

      <Jobs jobs={d.jobs || []} ctl={ctl} />
      <ConvertCard onDone={ov.reload} />
      <YahooCard onDone={ov.reload} />
      <Profiles p={d.profiles} calls={d.calls_today} />
      {pick && <Detail r={pick} onClose={() => setPick(null)} nasOk={d.nas_configured} />}
    </div>
  );
}

function PlanView({ p, onGo, busy, enabled }: { p: any; onGo: () => void; busy: boolean; enabled: boolean }) {
  const t = p.summary?.total || {};
  return (
    <div className="plan" aria-label="계획 미리보기">
      <h4>계획 미리보기 — {p.period_label} · {p.mode_label}</h4>
      <KV items={[["대상", `${p.items.length}개 연결(수집 불가 ${p.blocked.length}개 제외)`], ["예상 외부 호출", `${n0(t.calls)}회(지금은 0회 — 미리보기는 호출하지 않음)`],
        ["예상 구간", `${n0(t.segments)}개(구간마다 NAS 트랜잭션 1번)`], ["예상 행 수", `약 ${n0((t.rows_est || 0) + (p.summary?.migrate_rows || 0))}행`],
        ["예상 NAS 용량", bytes(p.summary?.bytes_est)], ["예상 소요", `${dur(t.seconds_est || 0)}(호출 간격 기준, 하루 상한 때문에 ${p.summary?.days_needed_by_cap || 0}일 이상 걸릴 수 있음)`]]} />
      <div className="muted small">{p.note}</div>
      <Table caption="계획 항목" rowKey={(r) => `${r.series_id}|${r.provider_id}`} empty="수집할 수 있는 항목이 없습니다."
        cols={[{ k: "n", h: "지표", r: (r) => r.name }, { k: "p", h: "공급처", r: (r) => prov(r.provider_id) },
          { k: "k", h: "방식", r: (r) => (r.kind === "migrate" ? "기존 자료 이관" : "외부 수집") },
          { k: "r", h: "기간", r: (r) => `${r.target_from} ~ ${r.target_to}${r.probe_end ? " (시작일 이전은 빈 구간으로 제공 범위 끝 판정)" : ""}` },
          { k: "s", h: "구간", num: true, r: (r) => r.estimate?.segments }, { k: "c", h: "호출", num: true, r: (r) => r.estimate?.calls },
          { k: "w", h: "예상 행", num: true, r: (r) => n0(r.estimate?.rows_est) },
          { k: "cd", h: "지킬 조건", r: (r) => <span className="small">{(r.conditions || []).join(" · ") || "—"}{r.note ? ` · ${r.note}` : ""}</span> }]}
        rows={p.items} />
      {p.blocked.length > 0 && <details><summary>수집 불가 {p.blocked.length}개(사유)</summary>
        <ul className="small">{p.blocked.map((b: any) => <li key={`${b.series_id}|${b.provider_id}`}>{b.name}({prov(b.provider_id)}): {(b.reasons || []).join(" / ")}</li>)}</ul></details>}
      <div className="actions"><button onClick={onGo} disabled={!p.items.length || busy || !enabled}>{busy ? "요청 중…" : `이 계획으로 수집 요청(${p.items.length}개)`}</button></div>
    </div>
  );
}

function Jobs({ jobs, ctl }: { jobs: any[]; ctl: (j: string, a: string) => void }) {
  return (
    <Card title="수집 작업" sub="일시정지·중지는 진행 중인 구간을 마친 뒤 반영됩니다. 저장이 끝난 구간은 그대로 남고, 이어받기는 마지막 성공 구간 다음부터입니다">
      <Table caption="수집 작업" rowKey={(j) => j.id} empty="아직 요청한 작업이 없습니다."
        cols={[{ k: "id", h: "작업", r: (j) => <span title={j.id}>{j.label}<div className="muted small">{j.id}</div></span> },
          { k: "s", h: "상태", r: (j) => <Pill s={JOB_PILL[j.state] || j.state_label} /> },
          { k: "c", h: "항목", r: (j) => <span className="small">{Object.entries(j.task_counts || {}).map(([k, v]) => `${ST_PILL[k] || k} ${v}`).join(" · ")}</span> },
          { k: "a", h: "제어", r: (j) => <span className="actions-inline">
            {["queued", "running"].includes(j.state) && <button className="ghost small-btn" onClick={() => ctl(j.id, "pause")}>일시정지</button>}
            {j.state === "paused" && <button className="ghost small-btn" onClick={() => ctl(j.id, "resume")}>이어받기</button>}
            {!["done", "failed", "partial", "stopped"].includes(j.state) && <button className="ghost small-btn" onClick={() => ctl(j.id, "stop")}>중지</button>}
            {["failed", "partial"].includes(j.state) && <button className="ghost small-btn" onClick={() => ctl(j.id, "retry")}>실패 재시도</button>}
          </span> }]}
        rows={jobs} />
    </Card>
  );
}

function ConvertCard({ onDone }: { onDone: () => void }) {
  const [f, setF] = useState({ mode: "new", start: "", end: "" });
  const [pv, setPv] = useState<any>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<Error | null>(null);
  const go = async (what: "preview" | "run") => {
    setBusy(what); setErr(null); setMsg("");
    try {
      const r = (await api<any>(`/api/data/backfill/convert/${what}`, { method: "POST", body: { mode: f.mode, start: f.start || null, end: f.end || null } })).data;
      if (what === "preview") setPv(r);
      else { setMsg(`변환 작업 ${r.tasks}개를 대기열에 넣었습니다. ${r.worker?.alive ? "" : "수집 워커가 꺼져 있어 켜면 시작합니다. "}${r.after}`); onDone(); }
    } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  const set = (k: string) => (e: { target: { value: string } }) => { setF({ ...f, [k]: e.target.value }); setPv(null); };
  return (
    <Card title="보유 분봉 → 일별 집계" sub="이미 저장된 토스·키움 지수 1분봉을 하루 한 값으로 모읍니다. 새로 받지 않고 원본 분봉은 그대로 둡니다. 시장 분석과 시장 이야기는 저장하지 않아도 이 집계를 씁니다">
      <div className="actions">
        <label className="small">방식 <select value={f.mode} onChange={set("mode")}><option value="new">마지막 저장일 뒤만</option><option value="full">기간 전체(다시 실행 포함)</option></select></label>
        <label className="small">시작 <input type="date" value={f.start} onChange={set("start")} /></label>
        <label className="small">끝 <input type="date" value={f.end} onChange={set("end")} /></label>
        <button className="ghost" onClick={() => go("preview")} disabled={!!busy}>{busy === "preview" ? "확인 중…" : "변환 미리보기"}</button>
        <button onClick={() => go("run")} disabled={!!busy || !pv?.storage_ok}>{busy === "run" ? "요청 중…" : "NAS 저장 요청"}</button>
      </div>
      <ErrorBox error={err} what="분봉 변환" />
      {msg && <div className="notice notice-muted" role="status">{msg}</div>}
      {pv && <>
        {!pv.storage_ok && <div className="notice notice-warn">저장할 수 있는 항목이 없습니다. {[...new Set(pv.items.flatMap((x: any) => x.storage_reasons))].join(" / ")} {pv.use_note}</div>}
        <Table caption="분봉 변환 미리보기" rowKey={key} rows={pv.items} cols={[
          { k: "n", h: "지표", r: (r) => <>{r.name}<div className="muted small">{prov(r.provider_id)} · {r.source}</div></> },
          { k: "p", h: "변환 기간", r: (r) => (r.ok ? <>{r.from} ~ {r.to}<div className="muted small">원본 {r.source_first} ~ {r.source_last}</div></> : r.reason) },
          { k: "d", h: "거래일", num: true, r: (r) => n0(r.days) }, { k: "f", h: "확정", num: true, r: (r) => n0(r.final) }, { k: "g", h: "종가만", num: true, r: (r) => n0(r.gaps) },
          { k: "x", h: "미완성(제외)", num: true, r: (r) => <span title={(r.partial_dates || []).join(", ")}>{n0(r.partial)}</span> },
          { k: "w", h: "새로 저장", num: true, r: (r) => n0(r.new) }, { k: "s", h: "같은 값", num: true, r: (r) => n0(r.same) }, { k: "c", h: "다른 값", num: true, r: (r) => n0(r.changed) },
          { k: "o", h: "공식·공급처 일봉", r: (r) => <span className="small">{(r.official || []).map((o: any) => `${prov(o.provider_id)} ${n0(o.rows)}행(~${o.last})${o.max_diff_pct != null ? `, 최대 차이 ${o.max_diff_pct}%` : ""}`).join(", ") || "없음"}</span> },
          { k: "t", h: "장기 저장", r: (r) => <Pill s={r.storage_ok ? "가능" : "제한"} title={(r.storage_reasons || []).join(" / ")} /> }]} />
        <div className="muted small">{pv.generated_kst} 확인 · {pv.note}</div>
      </>}
    </Card>
  );
}

function YahooCard({ onDone }: { onDone: () => void }) {
  const [pv, setPv] = useState<any>(null);
  const [vf, setVf] = useState<any>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<Error | null>(null);
  const go = async (what: "preview" | "verify") => {
    setBusy(what); setErr(null);
    try {
      const r = (await api<any>(`/api/data/backfill/yahoo/${what}`, { method: "POST", body: {} })).data;
      if (what === "preview") setPv(r); else setVf(r);
      onDone();
    } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  return (
    <Card title="야후 기존 자료 → NAS 이관" sub="OVH yahoo.db(원자재 9종)를 읽기 전용으로 NAS 에 옮깁니다. 야후에 새로 요청하지 않고 yahoo.db 를 지우지 않습니다. 외부 공개·외부 AI 전송 금지는 이관 뒤에도 그대로입니다">
      <div className="actions">
        <button className="ghost" onClick={() => go("preview")} disabled={!!busy}>{busy === "preview" ? "확인 중…" : "이관 미리보기"}</button>
        <button className="ghost" onClick={() => go("verify")} disabled={!!busy}>{busy === "verify" ? "검증 중…" : "이관 검증(건수·기간·값 비교)"}</button>
      </div>
      <div className="muted small">실행은 위 '수집 대상'에서 공급처 '야후 파이낸스' 항목을 골라 계획 → 요청합니다. 매일 자동 수집이 켜져 있으면 처음 실행할 때 저장된 자료를 함께 옮기므로 따로 하지 않아도 됩니다.</div>
      <ErrorBox error={err} what="야후 이관" />
      {pv && <>
        <div className="small">미리보기 {pv.generated_kst} · {pv.nas_checked ? "NAS 기존 건수 확인함" : `NAS 확인 안 함${pv.nas_error ? `(${pv.nas_error})` : ""}`} · 장기 저장 {pv.terms_ok ? <Pill s="가능" /> : <Pill s="제한" />}</div>
        <Table caption="야후 이관 미리보기" rowKey={(r) => r.symbol}
          cols={[{ k: "s", h: "종목", r: (r) => `${r.series_id} (${r.symbol})` }, { k: "n", h: "원본 건수", num: true, r: (r) => n0(r.source_rows) },
            { k: "r", h: "원본 기간", r: (r) => `${r.source_first || "—"} ~ ${r.source_last || "—"}` }, { k: "h", h: "NAS 기존", num: true, r: (r) => n0(r.nas_rows) },
            { k: "w", h: "새로 저장", num: true, r: (r) => n0(r.new) }, { k: "d", h: "같은 값", num: true, r: (r) => n0(r.same) }, { k: "c", h: "다른 값", num: true, r: (r) => n0(r.changed) },
            { k: "e", h: "오류(중복·NULL·날짜)", num: true, r: (r) => r.errors }, { k: "b", h: "예상 용량", num: true, r: (r) => bytes(r.bytes_est) }]}
          rows={pv.symbols} />
      </>}
      {vf && <>
        <div className="small">검증 {vf.generated_kst}: {vf.ok ? <Pill s="일치" /> : <Pill s="확인 필요" />} <span className="muted">{vf.basis}</span></div>
        <Table caption="야후 이관 검증" rowKey={(r) => r.symbol}
          cols={[{ k: "s", h: "종목", r: (r) => r.series_id }, { k: "o", h: "결과", r: (r) => <Pill s={r.ok ? "일치" : "확인 필요"} /> },
            { k: "n", h: "원본/NAS 건수", r: (r) => `${n0(r.source_rows)} / ${n0(r.nas_rows)}` }, { k: "r", h: "NAS 기간", r: (r) => `${r.nas_first || "—"} ~ ${r.nas_last || "—"}` },
            { k: "m", h: "NAS 에 없음", num: true, r: (r) => r.missing_in_nas }, { k: "v", h: "값 다름", num: true, r: (r) => r.value_diff },
            { k: "x", h: "NULL 종가", num: true, r: (r) => r.nas_null_close }, { k: "e", h: "예", r: (r) => <span className="small">{[...(r.examples?.missing || []), ...(r.examples?.diff || [])].slice(0, 5).join(", ")}</span> }]}
          rows={vf.symbols} />
      </>}
    </Card>
  );
}

function Profiles({ p, calls }: { p: any; calls: any }) {
  if (!p) return null;
  return (
    <Card title="공급처별 수집 성질" sub="구간 크기·호출 간격·하루 상한(수집 워커만, 웹 기능과 공유하는 한도를 넘지 않게). 공식 한도가 확인되지 않은 값은 설계 제안이며 운영 표본으로 조정합니다">
      <Table caption="공급처별 수집 성질" rowKey={(r) => r.id}
        cols={[{ k: "id", h: "공급처", r: (r) => prov(r.id) }, { k: "d", h: "일별 구간", num: true, r: (r) => `${r.seg_days_daily}일` }, { k: "l", h: "월·분기 구간", num: true, r: (r) => `${r.seg_days_low}일` },
          { k: "i", h: "호출 간격", num: true, r: (r) => `${r.min_interval_s}초` }, { k: "c", h: "하루 상한", num: true, r: (r) => n0(r.daily_cap) },
          { k: "t", h: "오늘 호출", num: true, r: (r) => (calls?.calls?.[r.id] ?? 0) }, { k: "n", h: "근거", r: (r) => <span className="small">{r.note}</span> }]}
        rows={Object.entries(p).map(([id, v]: [string, any]) => ({ id, ...v }))} />
    </Card>
  );
}

function Detail({ r, onClose, nasOk }: { r: any; onClose: () => void; nasOk: boolean }) {
  const loc = useApi<any>(`/api/data/backfill/detail?series_id=${encodeURIComponent(r.series_id)}&provider_id=${encodeURIComponent(r.provider_id)}`);
  const [nas, setNas] = useState<any>(null);
  const [chart, setChart] = useState<any>(null);
  const [page, setPage] = useState<any>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<Error | null>(null);
  const q = async (what: string, args: any = {}) => (await api<any>("/api/data/backfill/detail/nas", { method: "POST", body: { series_id: r.series_id, provider_id: r.provider_id, what, args } })).data;
  const loadNas = async () => {
    setBusy("nas"); setErr(null);
    try { const s = await q("summary"); setNas(s); if (s.rows) { setChart(await q("chart", { start: s.first, end: s.last, points: 400 })); setPage(await q("page", { limit: 30 })); } } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  const more = async (args: any) => { try { setPage(await q("page", { ...args, limit: 30 })); } catch (e) { setErr(e as Error); } };
  const l = loc.data;
  const pts = chart?.points || [];
  return (
    <Card title={`${r.name} · ${prov(r.provider_id)} 상세`} sub={`${r.series_id} · 공급처 코드 ${r.code || "—"} · ${r.frequency_ko} · ${r.unit || ""}`}
      right={<button className="ghost small-btn" onClick={onClose}>닫기</button>}>
      {loc.loading && !l && <Loading />}
      {l && <>
        <KV items={[["설명", l.series.purpose || l.series.description || "—"], ["가격 기준", l.series.price_type || "—"], ["참고", l.series.note || "—"],
          ["출처", `${prov(r.provider_id)} ${r.code || ""}${r.dataset ? ` (항목 ${r.dataset})` : ""}`],
          ["공급처 이용 정책", r.terms_ok ? `저장·수집 가능${(r.conditions || []).length ? `. 지킬 조건: ${r.conditions.join(" · ")}` : ""}` : (r.terms_reasons || []).join(" / ") || "—"],
          ["NAS 보유(마지막 요약)", r.nas_rows ? `${r.nas_first} ~ ${r.nas_last}, ${n0(r.nas_rows)}건, 열린 누락 ${r.gaps_open ?? 0}개 (${r.nas_at_kst})` : "없음·확인 전"],
          ["마지막 정상 수집", l.last_ok_kst || "—"], ["공급처 제공 범위 끝(판정)", r.provider_end || "—"]]} />
        <h4>수집 이력</h4>
        <Table caption="수집 이력" rowKey={(t) => String(t.id)} empty="수집 이력이 없습니다."
          cols={[{ k: "j", h: "작업", r: (t) => <span className="small">{t.job_id}</span> }, { k: "m", h: "방식", r: (t) => t.mode },
            { k: "r", h: "대상 기간", r: (t) => `${t.target_from} ~ ${t.target_to}` }, { k: "s", h: "상태", r: (t) => <Pill s={ST_PILL[t.state] || t.state_label} /> },
            { k: "g", h: "받은 기간", r: (t) => `${t.got_from || "—"} ~ ${t.got_to || "—"}` },
            { k: "n", h: "새로·같음·변경", r: (t) => `${n0(t.rows_new)} · ${n0(t.rows_same)} · ${n0(t.rows_changed)}` }, { k: "c", h: "호출", num: true, r: (t) => t.calls },
            { k: "e", h: "오류", r: (t) => <span className="small">{t.last_error || ""}</span> }]}
          rows={l.tasks} />
        {l.errors.length > 0 && <><h4>오류 이력</h4><ul className="small">{l.errors.map((e: any) => <li key={e.id}>{e.kind === "nas_down" ? "NAS 연결" : "오류"} · {e.seg_from ? `${e.seg_from}~${e.seg_to} · ` : ""}{e.detail}</li>)}</ul></>}
      </>}
      <ErrorBox error={loc.error || err} what="상세" />
      <div className="actions">
        <button className="ghost" onClick={loadNas} disabled={!nasOk || busy === "nas"}>{busy === "nas" ? "NAS 읽는 중…" : "NAS 자료 보기(읽기 전용)"}</button>
        {!nasOk && <span className="muted small">NAS 미설정</span>}
      </div>
      {nas && <>
        <KV items={[["저장 기간", `${nas.first || "—"} ~ ${nas.last || "—"}`], ["전체 건수", n0(nas.rows)], ["수정 이력", `${n0(nas.revisions)}건`],
          ["품질 표시", Object.entries(nas.quality || {}).map(([k, v]) => `${k} ${v}`).join(" · ") || "—"]]} />
        {pts.length > 1 && <LineChart height={180} xLabels={pts.map((x: any) => x.date)} series={[{ name: r.name, color: "#2563eb", pts: pts.map((x: any) => (x.value == null ? null : Number(x.value))) }]}
          ymin={Math.min(...pts.map((x: any) => x.value).filter((v: any) => v != null))} ymax={Math.max(...pts.map((x: any) => x.value).filter((v: any) => v != null))} />}
        {chart && <div className="muted small">차트: 원본 {n0(chart.source_rows)}행을 {pts.length}점으로 줄임({chart.basis}). 전체 자료는 브라우저로 보내지 않습니다.</div>}
        <h4>연도별 건수</h4>
        <div className="chips small">{(nas.years || []).map((y: any) => <span className="chip" key={y.year}>{y.year}: {n0(y.rows)}</span>)}</div>
        <h4>누락 구간</h4>
        <Table caption="누락 구간" rowKey={(g) => `${g.from}|${g.kind}`} empty="기록된 누락 구간이 없습니다."
          cols={[{ k: "f", h: "기간", r: (g) => `${g.from} ~ ${g.to}` }, { k: "k", h: "종류", r: (g) => (g.kind === "missing" ? "누락" : "달력 확인 불가(누락 여부 확인 불가)") },
            { k: "s", h: "상태", r: (g) => ({ open: "열림", filled: "채워짐", provider_absent: "공급처에 자료 없음" } as any)[g.state] || g.state }, { k: "a", h: "재시도", num: true, r: (g) => g.attempts },
            { k: "r", h: "사유", r: (g) => <span className="small">{g.reason || ""}</span> }]}
          rows={nas.gaps || []} />
        <h4>NAS 수집 기록</h4>
        <Table caption="NAS 수집 기록" rowKey={(x) => x.run_id}
          cols={[{ k: "k", h: "종류", r: (x) => x.job_kind }, { k: "r", h: "대상", r: (x) => `${x.target_from || ""} ~ ${x.target_to || ""}` }, { k: "s", h: "상태", r: (x) => x.state },
            { k: "n", h: "새로·같음·변경·실패", r: (x) => `${n0(x.n_ok)} · ${n0(x.n_dup)} · ${n0(x.n_changed)} · ${n0(x.n_fail)}` }, { k: "c", h: "위치", r: (x) => x.cursor_pos || "—" }]}
          rows={nas.runs || []} />
        {page && <>
          <h4>값 목록(최근부터, 한 번에 30행)</h4>
          <Table caption="값 목록" rowKey={(x) => `${x.date}|${x.vintage || ""}`}
            cols={[{ k: "d", h: "날짜", r: (x) => x.date }, ...(page.rows[0]?.vintage !== undefined ? [{ k: "vt", h: "발표판(알려진 날)", r: (x: any) => x.vintage }] : []),
              { k: "v", h: "값", num: true, r: (x) => (x.value == null ? "결측" : x.value) }, ...(page.rows[0]?.open !== undefined ? [{ k: "o", h: "시가·고가·저가", r: (x: any) => `${x.open ?? "—"} · ${x.high ?? "—"} · ${x.low ?? "—"}` }] : []),
              { k: "q", h: "품질", r: (x) => x.quality || x.release_basis || "—" }]}
            rows={page.rows} />
          <div className="actions">
            {page.prev_after && <button className="ghost small-btn" onClick={() => more({ after: page.prev_after })}>더 최근</button>}
            {page.next_before && <button className="ghost small-btn" onClick={() => more({ before: page.next_before })}>더 과거</button>}
          </div>
        </>}
      </>}
    </Card>
  );
}
