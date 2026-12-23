// 데이터 관리 > 수집 관리 > 누락 데이터 관리(/data/gaps, 관리자 전용, STOCK-07).
// 화면을 열면 수집 워커가 남긴 마지막 누락 요약(운영 DB)만 읽는다 — 외부 공급처·NAS 연결 없음.
// 탐색·재수집은 대기열에만 넣고 수집 워커가 실행한다. 무시·무시 해제는 운영 DB 에 메모로 남기고 워커가 NAS 누락 기록(md_gap)에 반영한다.
import { useMemo, useState } from "react";
import { api, type ApiError } from "../api";
import { useApi } from "../hooks";
import { Card, ErrorBox, Loading, Pill, Table } from "../ui";

const PROV: Record<string, string> = { kis: "한국투자증권", kiwoom: "키움", toss: "토스", ecos: "한국은행 ECOS", datago: "공공데이터포털", fred: "FRED", yahoo: "야후(기존 자료)" };
const prov = (p: string) => PROV[p] || p;
const EV: Record<string, string> = { gap_scan: "누락 탐색", gap_repair: "누락 복구", done: "완료", error: "오류", plan: "기간 계산" };
const gkey = (r: any) => `${r.series_id}|${r.provider_id}|${r.from}|${r.kind}`;
const PILL: Record<string, string> = {
  missing: "실패", suspect: "주의", retry_wait: "대기", filled: "완료", provider_absent: "해당 없음", limited: "보류", review: "주의", ignored: "꺼짐",
  holiday: "완료", before_release: "대기", delayed: "주의",
};

export function DataGaps() {
  const ov = useApi<any>("/api/data/gaps/overview", { poll: 15000 });
  const d = ov.data;
  const [sel, setSel] = useState<Record<string, boolean>>({});
  const [f, setF] = useState({ state: "", prov: "", q: "", open: "y" });
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<ApiError | Error | null>(null);
  const [msg, setMsg] = useState("");
  const [range, setRange] = useState({ start: "", end: "" });
  const [reason, setReason] = useState("");
  const [hist, setHist] = useState<any>(null);
  const [scanSel, setScanSel] = useState("");

  const rows: any[] = d?.rows || [];
  const opts = useMemo(() => ({ prov: [...new Set(rows.map((r) => r.provider_id))], state: [...new Set(rows.map((r) => r.code))] }), [rows]);
  const vis = rows.filter((r) => (!f.state || r.code === f.state) && (!f.prov || r.provider_id === f.prov) && (!f.open || (f.open === "y" ? r.state === "open" : true))
    && (!f.q.trim() || `${r.name} ${r.series_id}`.toLowerCase().includes(f.q.trim().toLowerCase())));
  const picked = rows.filter((r) => sel[gkey(r)]);
  const linksOf = (xs: any[]) => [...new Map(xs.map((r) => [`${r.series_id}|${r.provider_id}`, { series_id: r.series_id, provider_id: r.provider_id }])).values()];

  const post = async (label: string, path: string, body: any, done: (r: any) => string) => {
    setBusy(label); setErr(null); setMsg("");
    try { const r = (await api<any>(path, { method: "POST", body })).data; setMsg(done(r)); ov.reload(); } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  const refused = (r: any) => (r.refused?.length ? ` · 제외 ${r.refused.length}개(${r.refused.slice(0, 3).map((x: any) => `${x.series_id}/${prov(x.provider_id)}: ${x.reason}`).join("; ")})` : "");
  const scan = (body: any, what: string) =>
    post("scan", "/api/data/gaps/scan", { ...body, start: range.start || undefined, end: range.end || undefined },
      (r) => (r.job_id ? `${what} 누락 탐색 ${r.tasks}개를 대기열에 넣었습니다(외부 공급처 호출 0, 수집 워커가 NAS 만 읽음)` : r.note || "탐색할 대상 없음"));
  const notes = async (action: "ignore" | "unignore") => {
    if (action === "ignore" && !reason.trim()) { setErr(new Error("무시 사유를 적어 주세요")); return; }
    setBusy(action); setErr(null); setMsg("");
    try {
      for (const r of picked) await api<any>(`/api/data/gaps/${action}`, { method: "POST", body: { series_id: r.series_id, provider_id: r.provider_id, from: r.from, kind: r.kind, reason: reason.trim() || undefined } });
      setMsg(`${picked.length}건 ${action === "ignore" ? "무시" : "무시 해제"} 등록 — 수집 워커가 다음 확인 때 NAS 누락 기록에 반영합니다`);
      setSel({}); ov.reload();
    } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  const showHist = async (r: any) => {
    setErr(null);
    try { setHist({ row: r, ...(await api<any>(`/api/data/gaps/history?series_id=${encodeURIComponent(r.series_id)}&provider_id=${encodeURIComponent(r.provider_id)}`)).data }); } catch (e) { setErr(e as Error); }
  };

  if (ov.loading && !d) return <Loading />;
  if (!d) return <ErrorBox error={ov.error} what="누락 데이터 현황" onRetry={ov.reload} />;
  const sm = d.summary || {};

  return (
    <div className="data-home sysdiag backfill gaps">
      <div className="dstats" aria-label="누락 데이터 안내">
        <span className="dstat muted small">관리자 전용 · 화면을 열어도 외부 공급처·NAS 연결 없음 · 마지막 누락 요약 {sm.at_kst || "아직 없음"}(한국 시각, 수집 워커 기록)</span>
        <button className="ghost small-btn" onClick={ov.reload} disabled={ov.loading}>다시 읽기</button>
      </div>
      {!sm.at_kst && <div className="notice">아직 누락 요약이 없습니다. '전체 누락 탐색'을 누르거나 수집 워커(stockapp md-auto worker)가 자동 수집을 한 번 마치면 채워집니다.</div>}

      <div className="stats" aria-label="누락 데이터 요약">
        {([["links_with_gaps", "누락이 있는 지표"], ["missing", "확정 누락"], ["suspect", "누락 의심"], ["waiting_provider", "발표·제공 대기"],
          ["recollectable", "재수집 가능"], ["filled", "복구 완료"], ["review", "관리자 확인 필요"], ["absent", "원천 자료 없음(복구 불가)"]] as [string, string][]).map(([k, l]) => (
          <div className="stat" key={k}><div className="stat-l">{l}</div><div className="stat-v">{sm[k] ?? 0}</div></div>
        ))}
      </div>
      <ul className="small muted">{Object.values(d.rules || {}).map((t: any, i) => <li key={i}>{t}</li>)}</ul>

      <Card title="탐색·복구" sub="탐색은 NAS 에 저장된 자료와 거래일 달력만 대조합니다(공급처 호출 없음). 재수집은 공급처 제한·중복 작업 검사를 거쳐 누락 복구(4단계 우선순위)로 대기열에 들어갑니다">
        <div className="filters">
          <label>탐색 시작 <input type="date" aria-label="탐색 시작일" value={range.start} onChange={(e) => setRange({ ...range, start: e.target.value })} /></label>
          <label>탐색 끝 <input type="date" aria-label="탐색 종료일" value={range.end} onChange={(e) => setRange({ ...range, end: e.target.value })} /></label>
          <span className="small muted">비우면 최근 1년</span>
        </div>
        <div className="actions">
          <button onClick={() => scan({ scope: "all" }, "전체")} disabled={!!busy}>{busy === "scan" ? "등록 중…" : "전체 누락 탐색"}</button>
          <label className="small">지표 골라 탐색 <select aria-label="탐색할 지표" value={scanSel} onChange={(e) => setScanSel(e.target.value)}>
            <option value="">선택</option>{(d.links || []).filter((l: any) => l.last_date).map((l: any) => <option key={`${l.series_id}|${l.provider_id}`} value={`${l.series_id}|${l.provider_id}`}>{l.name} · {l.provider_ko}</option>)}
          </select></label>
          <button className="ghost" disabled={!scanSel || !!busy} onClick={() => scan({ links: [{ series_id: scanSel.split("|")[0], provider_id: scanSel.split("|")[1] }] }, "선택 지표")}>선택 지표 탐색</button>
          <button className="ghost" disabled={!picked.length || !!busy} onClick={() => scan({ links: linksOf(picked) }, "선택 누락의 지표")}>선택 누락 다시 탐색</button>
          <button className="ghost" disabled={!picked.length || !!busy}
            onClick={() => post("rec", "/api/data/gaps/recollect", { items: picked.map((r) => ({ series_id: r.series_id, provider_id: r.provider_id, from: r.from, to: r.to, kind: r.kind })) },
              (r) => `선택 누락 재수집 ${r.tasks}개 대기열에 넣음${refused(r)}`)}>선택 {picked.length}건 재수집</button>
          <button className="ghost" disabled={!picked.length || !!busy} onClick={() => post("ar", "/api/data/gaps/auto-repair", { enabled: true, links: linksOf(picked) }, (r) => `자동 복구 켜기 ${r.changed}개`)}>선택 지표 자동 복구 켜기</button>
          <button className="ghost" disabled={!picked.length || !!busy} onClick={() => post("ar", "/api/data/gaps/auto-repair", { enabled: false, links: linksOf(picked) }, (r) => `자동 복구 끄기 ${r.changed}개`)}>자동 복구 끄기</button>
        </div>
        <div className="filters">
          <label>무시 사유 <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="예: 공급처가 해당일 자료를 제공하지 않음" size={36} /></label>
          <button className="ghost small-btn" disabled={!picked.length || !!busy} onClick={() => notes("ignore")}>선택 무시</button>
          <button className="ghost small-btn" disabled={!picked.length || !!busy} onClick={() => notes("unignore")}>선택 무시 해제</button>
        </div>
        {msg && <div className="notice" role="status">{msg}</div>}
        {err && <ErrorBox error={err} what="요청" />}
      </Card>

      <Card title="누락 목록" sub="NAS 누락 기록(md_gap) 기준. 휴장일·주말·발표 전 기간은 목록에 넣지 않습니다">
        <div className="filters">
          <label>상태 <select aria-label="상태" value={f.state} onChange={(e) => setF({ ...f, state: e.target.value })}><option value="">전체</option>{opts.state.map((s) => <option key={s} value={s}>{d.states?.[s] || s}</option>)}</select></label>
          <label>공급처 <select aria-label="공급처" value={f.prov} onChange={(e) => setF({ ...f, prov: e.target.value })}><option value="">전체</option>{opts.prov.map((p) => <option key={p} value={p}>{prov(p)}</option>)}</select></label>
          <label>범위 <select aria-label="범위" value={f.open} onChange={(e) => setF({ ...f, open: e.target.value })}><option value="y">남은 누락만</option><option value="">처리 끝난 것 포함</option></select></label>
          <label>검색 <input value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} placeholder="지표 이름" size={12} /></label>
          <span className="small muted">{vis.length}건 · 선택 {picked.length}건</span>
          <button className="ghost small-btn" onClick={() => setSel(Object.fromEntries(vis.map((r) => [gkey(r), true])))}>보이는 것 모두 선택</button>
          <button className="ghost small-btn" onClick={() => setSel({})}>선택 해제</button>
        </div>
        <div className="bf-targets"><Table caption="누락 목록" rowKey={gkey} empty="남은 누락이 없습니다(또는 아직 탐색 전)."
          rows={vis.slice(0, 500)} cols={[
            { k: "sel", h: "선택", r: (r) => <input type="checkbox" aria-label={`${r.name} ${r.from} 선택`} checked={!!sel[gkey(r)]} onChange={(e) => setSel({ ...sel, [gkey(r)]: e.target.checked })} /> },
            { k: "n", h: "지표", r: (r) => <button className="ghost small-btn" title="처리 기록 보기" onClick={() => showHist(r)}>{r.name}</button> },
            { k: "p", h: "공급처", r: (r) => r.provider_ko },
            { k: "r", h: "누락 기간", r: (r) => (r.from === r.to ? r.from : `${r.from} ~ ${r.to}`) },
            { k: "d", h: "일수", num: true, r: (r) => r.days },
            { k: "s", h: "상태", r: (r) => <><Pill s={PILL[r.code] || "대기"} /> <span className="small">{r.label}{r.pending_note ? " · 반영 대기" : ""}</span></> },
            { k: "c", h: "원인", r: (r) => <span className="small">{r.cause}</span> },
            { k: "t", h: "발견 시각", r: (r) => <span className="small">{r.detected_kst || "—"}</span> },
            { k: "a", h: "재수집 시도", num: true, r: (r) => `${r.attempts}회` },
            { k: "nx", h: "다음 재시도", r: (r) => <span className="small">{r.next_retry || (r.state === "open" ? "자동 복구 꺼짐" : "—")}</span> },
            { k: "ar", h: "자동 복구", r: (r) => <Pill s={r.auto_repair ? "켜짐" : "꺼짐"} /> },
          ]} /></div>
        {vis.length > 500 && <p className="small muted">앞의 500건만 표시합니다. 상태·공급처로 좁혀 보세요.</p>}
      </Card>

      {hist && (
        <Card title={`${hist.row.name} · ${prov(hist.row.provider_id)} 처리 기록`} sub="운영 DB 기록(탐색·복구·오류)" right={<button className="ghost small-btn" onClick={() => setHist(null)}>닫기</button>}>
          <Table caption="처리 기록" rowKey={(e) => String(e.id)} empty="기록 없음"
            cols={[{ k: "t", h: "시각", r: (e) => e.at_kst }, { k: "k", h: "종류", r: (e) => EV[e.kind] || e.kind }, { k: "g", h: "구간", r: (e) => (e.seg_from ? `${e.seg_from} ~ ${e.seg_to}` : "—") },
              { k: "n", h: "건수", num: true, r: (e) => e.n ?? "—" }, { k: "m", h: "내용", r: (e) => <span className="small">{typeof e.detail === "string" ? e.detail.slice(0, 200) : ""}</span> }]}
            rows={hist.events || []} />
        </Card>
      )}

      <Card title="최근 탐색·복구 작업" sub="자세한 진행은 과거 데이터 적재 화면과 같은 대기열에서 볼 수 있습니다">
        <Table caption="최근 작업" rowKey={(j) => String(j.id)} empty="아직 작업이 없습니다."
          cols={[{ k: "l", h: "작업", r: (j) => j.label }, { k: "s", h: "상태", r: (j) => j.state_label || j.state }, { k: "t", h: "만든 시각", r: (j) => (j.created_at ? new Date(j.created_at * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" }) : "—") }]}
          rows={d.scans || []} />
      </Card>
    </div>
  );
}
