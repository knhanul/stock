// 데이터 관리 > 수집 관리 > 자동 수집 관리(/data/schedule, 관리자 전용, STOCK-07).
// 지표별 자동 수집 켜기·일정·상태·실패 원인과 '오늘의 시장 이야기 준비 현황'을 본다.
// 화면을 열거나 계획을 미리 봐도 외부 공급처·NAS 에 연결하지 않는다(운영 DB 상태와 수집 워커가 남긴 요약만).
// 실제 수집 여부는 앱이 판단하고(n8n 은 신호만), 수신·NAS 적재는 수집 워커(stockapp md-auto worker)가 한다.
import { useMemo, useState } from "react";
import { api, type ApiError } from "../api";
import { useApi } from "../hooks";
import { MarketCalendarCard } from "../MarketCalendarCard";
import { StoryDiag } from "../StoryDiag";
import { Card, ErrorBox, KV, Loading, Pill, Table } from "../ui";

const PROV: Record<string, string> = { kis: "한국투자증권", kiwoom: "키움", toss: "토스", ecos: "한국은행 ECOS", datago: "공공데이터포털", fred: "FRED", yahoo: "야후 파이낸스" };
const prov = (p: string) => PROV[p] || p;
const n0 = (v: any) => (v == null ? "—" : Number(v).toLocaleString());
const key = (r: any) => `${r.series_id}|${r.provider_id}`;
const PILL: Record<string, string> = {
  unsupported: "해당 없음", disabled: "꺼짐", blocked: "주의", paused: "보류", queued: "대기", running: "수집 중", nas_wait: "주의", failed: "실패",
  retry_wait: "주의", due: "대기", up_to_date: "완료", holiday: "완료", waiting_provider: "대기", delayed: "주의", no_data: "대기", cap: "보류",
};
const RD_PILL: Record<string, string> = { fresh: "완료", holiday: "완료", waiting: "대기", stale: "주의", failed: "실패", lacking: "해당 없음", terms: "보류" };

type Sel = Record<string, boolean>;

export function DataSchedule() {
  const ov = useApi<any>("/api/data/autocollect/overview", { poll: 10000 });
  const d = ov.data;
  const [sel, setSel] = useState<Sel>({});
  const [f, setF] = useState({ group: "", prov: "", status: "", on: "", q: "" });
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<ApiError | Error | null>(null);
  const [msg, setMsg] = useState("");
  const [pv, setPv] = useState<any>(null);
  const [pick, setPick] = useState<any>(null);
  const [bulkProv, setBulkProv] = useState("");
  const [bulkGroup, setBulkGroup] = useState("");
  const [cal, setCal] = useState<any>(null);
  const [ch, setCh] = useState({ kind: "", fixed_times: "", delay_min: "", avail_local: "", lag_sessions: "", interval_h: "", overlap: "" });

  const rows: any[] = d?.rows || [];
  const opts = useMemo(() => ({ prov: [...new Set(rows.map((r) => r.provider_id))], status: [...new Set(rows.map((r) => r.status_label))] }), [rows]);
  const vis = rows.filter((r) => (!f.group || r.group === f.group) && (!f.prov || r.provider_id === f.prov) && (!f.status || r.status_label === f.status)
    && (!f.on || (f.on === "y" ? r.enabled : !r.enabled))
    && (!f.q.trim() || `${r.name} ${r.series_id} ${prov(r.provider_id)}`.toLowerCase().includes(f.q.trim().toLowerCase())));
  const selKeys = Object.keys(sel).filter((k) => sel[k]);
  const links = selKeys.map((k) => ({ series_id: k.split("|")[0], provider_id: k.split("|")[1] }));
  const setFF = (k: string, v: any) => setF((p) => ({ ...p, [k]: v }));

  const post = async (label: string, path: string, body: any, done: (r: any) => string) => {
    setBusy(label); setErr(null); setMsg("");
    try { const r = (await api<any>(path, { method: "POST", body })).data; setMsg(done(r)); ov.reload(); } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  const refused = (r: any) => (r.refused?.length ? ` · 제외 ${r.refused.length}개(${r.refused.slice(0, 3).map((x: any) => `${x.series_id}/${prov(x.provider_id)}: ${x.reason}`).join("; ")}${r.refused.length > 3 ? " …" : ""})` : "");
  const enable = (flag: boolean, target: any, what: string) =>
    post("en", "/api/data/autocollect/enable", { enabled: flag, ...target }, (r) => `${what} ${flag ? "활성화" : "중지"}: ${r.changed}개 변경${refused(r)}`);
  const preview = async () => {
    setBusy("pv"); setErr(null);
    try { setPv((await api<any>("/api/data/autocollect/preview", { method: "POST", body: {} })).data); } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  const change = () => {
    const c: any = {};
    if (ch.kind) c.kind = ch.kind;
    if (ch.fixed_times.trim()) c.fixed_times = ch.fixed_times.split(",").map((x) => x.trim()).filter(Boolean);
    for (const k of ["delay_min", "lag_sessions", "interval_h", "overlap"] as const) if (ch[k] !== "") c[k] = Number(ch[k]);
    if (ch.avail_local.trim()) c.avail_local = ch.avail_local.trim();
    return c;
  };
  const loadCal = async () => {
    setBusy("cal"); setErr(null);
    try { setCal((await api<any>("/api/data/autocollect/calendar")).data); } catch (e) { setErr(e as Error); }
    setBusy("");
  };

  if (ov.loading && !d) return <Loading />;
  if (!d) return <ErrorBox error={ov.error} what="자동 수집 현황" onRetry={ov.reload} />;
  const sm = d.summary || {};
  const w = d.worker || {};
  const rd = d.readiness || {};
  const paused = !!d.paused?.paused;

  return (
    <div className="data-home sysdiag backfill schedule">
      <div className="dstats" aria-label="자동 수집 안내">
        <span className="dstat muted small">관리자 전용 · 화면을 열어도 외부 공급처·NAS 연결 없음 · 수집 여부는 앱이 판단, 실제 수신·NAS 적재는 수집 워커</span>
        <span className="dstat muted small">기준 {d.now_kst}(한국 시각)</span>
        <span className="dstat"><Pill s={w.alive ? "켜짐" : "꺼짐"} /> <span className="small">{w.label}</span></span>
        <span className="dstat small">실행 신호: {d.scheduler === "n8n" ? `n8n(${d.tick_min}분마다)` : `수집 워커(${d.tick_min}분마다)`} · 마지막 {d.last_tick?.at_kst || "없음"}</span>
        <button className="ghost small-btn" onClick={ov.reload} disabled={ov.loading}>다시 읽기</button>
      </div>
      {!d.ready && <div className="notice notice-warn">운영 DB 마이그레이션 007·008(수집 상태 표)이 아직 없습니다. 웹을 다시 시작하면 적용됩니다.</div>}
      {paused && <div className="notice notice-warn">자동 수집 전체 일시정지 중입니다({d.paused.reason || "관리자"}). 새 수집을 만들지 않습니다.</div>}
      {d.tick_stale && <div className="notice notice-warn">마지막 실행 신호가 {d.last_tick?.at_kst} 이후 없습니다. n8n 작업(md-auto)을 확인하세요 — 신호가 돌아오면 빠진 기간을 자동으로 따라잡습니다.</div>}
      {!w.alive && <div className="notice">수집 워커가 꺼져 있습니다. 실행 신호가 만든 작업은 대기열에 남고, 워커(stockapp md-auto worker)를 켜면 이어서 진행합니다.</div>}

      <div className="stats" aria-label="자동 수집 요약">
        {([["enabled", "자동 수집 활성 지표"], ["due_today", "오늘 수집 예정"], ["done_today", "오늘 수집 완료"], ["running", "현재 수집 중"], ["failed", "실패"],
          ["retry_wait", "재시도 예정"], ["waiting_provider", "공급처 발표 대기"], ["gaps", "데이터 누락"]] as [string, string][]).map(([k, l]) => (
          <div className="stat" key={k}><div className="stat-l">{l}</div><div className="stat-v">{sm[k] ?? 0}</div></div>
        ))}
        <div className="stat"><div className="stat-l">NAS 연결 상태</div><div className="stat-v small">{sm.nas}</div></div>
        <div className="stat"><div className="stat-l">다음 수집 예정</div><div className="stat-v small">{sm.next_run_kst || "—"}</div></div>
      </div>

      <MarketCalendarCard />

      <Card title="오늘의 시장 이야기 준비 현황" sub="장전 시장 이야기 핵심 지표의 자료 확보 상태(일부가 없어도 서비스는 계속 동작합니다)">
        <div className="rd-summary" aria-label="준비 현황 요약"><strong>{rd.summary}</strong></div>
        <Table caption="핵심 지표 준비 상태" rowKey={(r) => r.series_id} empty="핵심 지표 없음"
          cols={[{ k: "l", h: "지표", r: (r) => r.label }, { k: "s", h: "상태", r: (r) => <><Pill s={RD_PILL[r.state] || "대기"} /> <span className="small">{r.label_state || ({ fresh: "최신 자료 확보", holiday: "정상 휴장", waiting: "공급처 발표 대기", stale: "이전 자료만 보유", failed: "수집 실패", lacking: "자료 부족", terms: "이용 제한·확인 필요" } as any)[r.state]}</span></> },
            { k: "d", h: "보유 최종일", r: (r) => r.last_date || "—" }, { k: "e", h: "기대 최신일", r: (r) => r.expected_date || "—" },
            { k: "p", h: "공급처", r: (r) => (r.provider_id ? prov(r.provider_id) : "—") }, { k: "w", h: "사유", r: (r) => <span className="small">{r.reason}</span> }]}
          rows={rd.items || []} />
      </Card>

      <StoryDiag />

      <Card title="관리" sub="전체 활성화는 인증정보가 있고 실제 수신이 확인된 지표만 켭니다. 공급처가 저장·수집을 제한한 지표는 켜지지 않습니다">
        <div className="actions">
          <button onClick={() => enable(true, { scope: "all" }, "전체")} disabled={!!busy}>전체 활성화</button>
          <button className="ghost" onClick={() => post("pause", "/api/data/autocollect/pause", { paused: !paused }, (r) => (r.paused ? "전체 일시정지" : "전체 재개") + `(대기 작업 ${r.tasks_changed}개)`)} disabled={!!busy}>{paused ? "전체 재개" : "전체 일시정지"}</button>
          <button className="ghost" onClick={() => enable(true, { links }, "선택")} disabled={!selKeys.length || !!busy}>선택 {selKeys.length}개 활성화</button>
          <button className="ghost" onClick={() => enable(false, { links }, "선택")} disabled={!selKeys.length || !!busy}>선택 중지</button>
          <button className="ghost" onClick={() => post("now", "/api/data/autocollect/run-now", { links }, (r) => `즉시 수집 ${r.tasks}개 대기열에 넣음${refused(r)}`)} disabled={!selKeys.length || !!busy}>선택 즉시 수집</button>
          <button className="ghost" onClick={() => post("retry", "/api/data/autocollect/retry-failed", {}, (r) => `실패 항목 다시 수집 ${r.tasks}개${refused(r)}`)} disabled={!!busy}>실패 항목 다시 수집</button>
          <button className="ghost" onClick={preview} disabled={!!busy}>{busy === "pv" ? "계산 중…" : "실행 계획 미리보기"}</button>
          <button className="ghost" onClick={() => post("tick", "/api/data/autocollect/tick", {}, (r) => (typeof r.skipped === "string" ? `건너뜀: ${r.message || "다른 판단이 진행 중"}` : `지금 판단 실행: 수집 ${r.enqueued}개·누락 복구 ${r.repair_enqueued}개 대기열(외부 호출 0)${r.skipped?.length ? ` · 제외 ${r.skipped.length}개` : ""}`))} disabled={!!busy}>지금 자동 수집 판단 실행</button>
          <button className="ghost" onClick={() => post("rs", "/api/data/autocollect/restore", { links }, (r) => `기본 설정 복원 ${r.restored}개(활성화 여부는 유지)`)} disabled={!selKeys.length || !!busy}>선택 기본 설정 복원</button>
        </div>
        <div className="filters">
          <label>공급처별 일괄 <select aria-label="일괄 공급처" value={bulkProv} onChange={(e) => setBulkProv(e.target.value)}><option value="">선택</option>{opts.prov.map((p) => <option key={p} value={p}>{prov(p)}</option>)}</select></label>
          <button className="ghost small-btn" disabled={!bulkProv || !!busy} onClick={() => enable(true, { provider: bulkProv }, prov(bulkProv))}>켜기</button>
          <button className="ghost small-btn" disabled={!bulkProv || !!busy} onClick={() => enable(false, { provider: bulkProv }, prov(bulkProv))}>끄기</button>
          <label>데이터 분류별 일괄 <select aria-label="일괄 분류" value={bulkGroup} onChange={(e) => setBulkGroup(e.target.value)}><option value="">선택</option>{(d.groups || []).map((g: any) => <option key={g.id} value={g.id}>{g.id}. {g.label}</option>)}</select></label>
          <button className="ghost small-btn" disabled={!bulkGroup || !!busy} onClick={() => enable(true, { group: bulkGroup }, `분류 ${bulkGroup}`)}>켜기</button>
          <button className="ghost small-btn" disabled={!bulkGroup || !!busy} onClick={() => enable(false, { group: bulkGroup }, `분류 ${bulkGroup}`)}>끄기</button>
        </div>
        <details className="sched-edit"><summary>수집 시간·주기 변경(선택 {selKeys.length}개 또는 위 공급처·분류에 적용)</summary>
          <div className="filters">
            <label>주기 방식 <select aria-label="주기 방식" value={ch.kind} onChange={(e) => setCh({ ...ch, kind: e.target.value })}><option value="">그대로</option>{Object.entries(d.kinds || {}).map(([k, v]) => <option key={k} value={k}>{String(v)}</option>)}</select></label>
            <label>확인 시각(한국, 쉼표) <input value={ch.fixed_times} onChange={(e) => setCh({ ...ch, fixed_times: e.target.value })} placeholder="08:10" size={10} /></label>
            <label>마감 뒤 지연(분) <input value={ch.delay_min} onChange={(e) => setCh({ ...ch, delay_min: e.target.value })} size={4} inputMode="numeric" /></label>
            <label>공개 시각(현지) <input value={ch.avail_local} onChange={(e) => setCh({ ...ch, avail_local: e.target.value })} placeholder="17:30" size={6} /></label>
            <label>거래일 지연 <input value={ch.lag_sessions} onChange={(e) => setCh({ ...ch, lag_sessions: e.target.value })} size={3} inputMode="numeric" /></label>
            <label>간격(시간) <input value={ch.interval_h} onChange={(e) => setCh({ ...ch, interval_h: e.target.value })} size={3} inputMode="numeric" /></label>
            <label>중첩 조회(일·기간) <input value={ch.overlap} onChange={(e) => setCh({ ...ch, overlap: e.target.value })} size={3} inputMode="numeric" /></label>
          </div>
          <div className="actions">
            <button className="ghost" disabled={!!busy || !Object.keys(change()).length || !(selKeys.length || bulkProv || bulkGroup)}
              onClick={() => post("ch", "/api/data/autocollect/schedule", { change: change(), ...(selKeys.length ? { links } : bulkProv ? { provider: bulkProv } : { group: bulkGroup }) },
                (r) => `일정 변경 ${r.changed}개: ${Object.keys(r.change).join(", ")} — 다음 실행부터 반영`)}>일정 변경 적용</button>
          </div>
        </details>
        <ErrorBox error={err} what="요청" />
        {msg && <div className="notice" role="status">{msg}</div>}
        {pv && <div className="plan" aria-label="실행 계획 미리보기">
          <h4>실행 계획 미리보기 — 지금 수집 {pv.due}개 · 과거 누락 복구 {pv.repair?.length || 0}개 · 예상 호출 약 {pv.est_calls}회 (지금은 외부 호출 {pv.external_calls}회)</h4>
          <Table caption="지금 실행 대상" rowKey={key} empty="지금 수집할 지표가 없습니다(최신이거나 공개 시각 전)."
            cols={[{ k: "n", h: "지표", r: (r) => r.name }, { k: "p", h: "공급처", r: (r) => prov(r.provider_id) }, { k: "r", h: "기간", r: (r) => `${r.target_from} ~ ${r.target_to}` },
              { k: "l", h: "우선순위", r: (r) => `${r.lane}단계` }, { k: "w", h: "이유", r: (r) => <span className="small">{r.reason}</span> }]} rows={pv.items || []} />
          <details><summary>다음 실행 예정 {pv.upcoming?.length || 0}개</summary>
            <ul className="small">{(pv.upcoming || []).map((u: any) => <li key={key(u)}>{u.next_run_kst} · {u.name}({prov(u.provider_id)}) — {u.status_label}</li>)}</ul></details>
          <button className="ghost small-btn" onClick={() => setPv(null)}>닫기</button>
        </div>}
      </Card>

      <Card title="자동 수집 목록" sub="지표 × 공급처 단위. 수집 예정 시간은 현지 마감 기준을 오늘 한국 시각으로 바꾼 값(서머타임 반영)">
        <div className="filters">
          <label>데이터 분류 <select value={f.group} onChange={(e) => setFF("group", e.target.value)}><option value="">전체</option>{(d.groups || []).map((g: any) => <option key={g.id} value={g.id}>{g.id}. {g.label}</option>)}</select></label>
          <label>공급처 <select value={f.prov} onChange={(e) => setFF("prov", e.target.value)}><option value="">전체</option>{opts.prov.map((p) => <option key={p} value={p}>{prov(p)}</option>)}</select></label>
          <label>상태 <select value={f.status} onChange={(e) => setFF("status", e.target.value)}><option value="">전체</option>{opts.status.map((x) => <option key={x}>{x}</option>)}</select></label>
          <label>자동 수집 <select value={f.on} onChange={(e) => setFF("on", e.target.value)}><option value="">전체</option><option value="y">켜짐</option><option value="n">꺼짐</option></select></label>
          <label>검색 <input type="search" value={f.q} onChange={(e) => setFF("q", e.target.value)} placeholder="지표·공급처" aria-label="지표 검색" /></label>
        </div>
        <div className="muted small">{vis.length}개 표시 · {selKeys.length}개 선택
          {" "}<button className="ghost small-btn" onClick={() => setSel((p) => { const n = { ...p }; vis.filter((r) => r.collectable).forEach((r) => (n[key(r)] = true)); return n; })}>보이는 수집 가능 항목 선택</button>
          {" "}<button className="ghost small-btn" onClick={() => setSel({})} disabled={!selKeys.length}>선택 해제</button></div>
        <div className="bf-targets"><Table caption="자동 수집 목록" rowKey={key} selected={pick ? key(pick) : undefined} empty="조건에 맞는 지표가 없습니다."
          cols={[
            { k: "sel", h: "선택", r: (r) => <input type="checkbox" aria-label={`${r.name} ${prov(r.provider_id)} 선택`} checked={!!sel[key(r)]} onClick={(e) => e.stopPropagation()}
              onChange={(e) => setSel((p) => ({ ...p, [key(r)]: e.target.checked }))} /> },
            { k: "on", h: "자동 수집", r: (r) => <Pill s={r.enabled ? "켜짐" : "꺼짐"} /> },
            { k: "g", h: "데이터 분류", r: (r) => <span className="small">{r.group}. {r.group_label}</span> },
            { k: "n", h: "지표명", r: (r) => <span title={r.series_id}>{r.core && <span className="pill pill-strong" title="시장 이야기 핵심 지표">핵심</span>} {r.name}</span> },
            { k: "p", h: "공급처", r: (r) => prov(r.provider_id) },
            { k: "f", h: "주기", r: (r) => r.frequency_ko || r.frequency },
            { k: "t", h: "수집 예정 시간", r: (r) => <span className="small">{r.schedule_text}{r.customized?.length ? " ✎" : ""}</span> },
            { k: "ld", h: "최종 데이터 기준일", r: (r) => <span title={`기대 최신일 ${r.expected_date || "—"}`}>{r.last_date || "—"}</span> },
            { k: "lo", h: "최종 정상 수집", r: (r) => <span className="small">{r.last_ok_kst || "—"}</span> },
            { k: "nx", h: "다음 실행 예정", r: (r) => <span className="small">{r.enabled ? r.next_run_kst || "—" : "—"}</span> },
            { k: "rc", h: "최근 수집 건수", num: true, r: (r) => (r.last_rows_new == null ? "—" : `${n0(r.last_rows_new)}${r.last_rows_changed ? ` (+수정 ${r.last_rows_changed})` : ""}`) },
            { k: "cf", h: "연속 실패", num: true, r: (r) => r.consec_fail || 0 },
            { k: "st", h: "현재 상태", r: (r) => <span title={r.reason}><Pill s={PILL[r.status] || "대기"} /> <span className="small">{r.status_label}</span>
              {r.status === "blocked" || r.status === "unsupported" || r.status === "failed" ? <div className="muted small">{r.reason}</div> : null}</span> },
            { k: "dt", h: "상세 설정", r: (r) => <button className="ghost small-btn" onClick={(e) => { e.stopPropagation(); setPick(r); }}>상세</button> },
          ]}
          rows={vis} onRow={(r) => setPick(r)} rowLabel={(r) => `${r.name} ${prov(r.provider_id)} 상세`} /></div>
      </Card>

      {pick && <LinkDetail r={pick} onClose={() => setPick(null)} />}

      <Card title="최근 실행 신호" sub="n8n·관리자·CLI 의 실행 기록(할 일이 없으면 바로 끝남). 보관 일수가 지나면 이 기록만 정리">
        <Table caption="최근 실행 신호" rowKey={(r) => String(r.id)} empty="아직 실행 신호가 없습니다."
          cols={[{ k: "a", h: "시각", r: (r) => new Date(r.at * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" }) }, { k: "t", h: "신호", r: (r) => r.trigger_by },
            { k: "d", h: "대상", num: true, r: (r) => r.due }, { k: "e", h: "등록", num: true, r: (r) => r.enqueued }, { k: "s", h: "건너뜀", num: true, r: (r) => r.skipped },
            { k: "n", h: "내용", r: (r) => <span className="small">{(r.note?.skipped || []).slice(0, 2).join(" / ") || (r.note?.due || []).slice(0, 3).join(", ") || "할 일 없음"}</span> }]}
          rows={d.runs || []} />
      </Card>

      <Card title="보고서·거래일 달력" sub="보고서에는 인증정보·토큰·접속 문자열·회원 ID·IP 를 넣지 않습니다">
        <div className="actions">
          {(["today", "yesterday", "7d", "30d"] as const).map((p) => <a key={p} className="btn ghost small-btn" href={`/api/data/autocollect/report?period=${p}&format=md`}>{({ today: "오늘", yesterday: "어제", "7d": "최근 7일", "30d": "최근 30일" } as any)[p]} 보고서(Markdown)</a>)}
          <a className="btn ghost small-btn" href="/api/data/autocollect/report?period=7d&format=json">최근 7일(JSON)</a>
          <button className="ghost small-btn" onClick={loadCal} disabled={!!busy}>시장별 거래일·마감 시각 보기</button>
        </div>
        {cal && <div aria-label="거래일 달력">
          <div className="muted small">{cal.rule} 달력 요약 기준 {cal.at_kst || "아직 없음(워커가 NAS 에서 읽어 옴)"}</div>
          <Table caption="시장별 달력" rowKey={(m) => m.market} cols={[{ k: "m", h: "시장", r: (m) => `${m.name}(${m.tz})` }, { k: "c", h: "정규장 마감(현지)", r: (m) => m.close_local },
            { k: "o", h: "공식 달력 행", num: true, r: (m) => m.official_days },
            { k: "r", h: "최근 판정(현지 날짜 → 한국 마감 시각)", r: (m) => <span className="small">{m.recent.slice(0, 5).map((x: any) => `${x.trade_date.slice(5)} ${({ open: "개장", closed: "휴장", unknown: "확인 불가" } as any)[x.status]}${x.status !== "closed" ? ` ${x.close_kst.slice(11)}${x.dst ? "(서머타임)" : ""}` : ""}`).join(" · ")}</span> },
            { k: "s", h: "휴장일 공식 자료", r: (m) => <span className="small">{m.holiday_source}</span> }]} rows={cal.markets || []} />
        </div>}
      </Card>
    </div>
  );
}

function LinkDetail({ r, onClose }: { r: any; onClose: () => void }) {
  const q = useApi<any>(`/api/data/autocollect/link?series_id=${encodeURIComponent(r.series_id)}&provider_id=${encodeURIComponent(r.provider_id)}`);
  const c = r.config || {};
  return (
    <Card title={`${r.name} · ${prov(r.provider_id)}`} sub="상세 설정·최근 처리 기록(운영 DB)" right={<button className="ghost small-btn" onClick={onClose}>닫기</button>}>
      <KV items={[["지표 ID", r.series_id], ["데이터 분류", `${r.group}. ${r.group_label}`], ["거래일 기준 시장", `${r.market}(${r.market_tz})`], ["수집 예정 시간", r.schedule_text],
        ["주기 방식", c.kind], ["거래일 지연·공개 시각", `${c.lag_sessions || 0}거래일 · ${c.avail_local || "마감"} + ${c.delay_min || 0}분`],
        ["확인 시각(한국)", (c.fixed_times || []).join(", ") || "—"], ["중첩 조회", `${c.overlap}${r.frequency === "D" ? "일" : "기간"}`], ["누락 탐색 구간", `최근 ${c.lookback_days}일`],
        ["최초 수집 범위", `${c.initial_days}일`], ["재시도 간격", (c.retry_min || []).map((x: number) => `${x}분`).join(" → ") + " → 다음 수집 주기"],
        ["누락 자동 복구", c.auto_repair ? "켜짐" : "꺼짐"], ["바꾼 항목", (r.customized || []).join(", ") || "없음(기본값)"],
        ["기대 최신일", r.expected_date || "—"], ["보유 최종일", r.last_date || "—"], ["마지막 시도", r.last_attempt_kst || "—"],
        ["마지막 오류", r.last_error_label ? `${r.last_error_label}: ${r.last_error || ""}` : "—"], ["상태 사유", r.reason || "—"]]} />
      {q.data && <Table caption="최근 처리 기록" rowKey={(e) => String(e.id)} empty="기록 없음"
        cols={[{ k: "a", h: "시각", r: (e) => new Date(e.at * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" }) }, { k: "k", h: "종류", r: (e) => e.kind },
          { k: "s", h: "구간", r: (e) => (e.seg_from ? `${e.seg_from}~${e.seg_to}` : "—") }, { k: "n", h: "건수", num: true, r: (e) => e.n ?? "—" },
          { k: "d", h: "내용", r: (e) => <span className="small">{String(e.detail || "").slice(0, 160)}</span> }]} rows={q.data.events || []} />}
    </Card>
  );
}
