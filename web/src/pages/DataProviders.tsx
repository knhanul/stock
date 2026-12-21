// 데이터 관리 > 데이터 공급처(/data/providers, 관리자 전용, STOCK-03).
// 공급처 목록·상태는 서버 레지스트리(/api/data/providers)에서 받는다(이 파일에 공급처 목록을 적지 않음).
// 화면을 열거나 새로고침해도 외부 공급처에 연결하지 않는다. 외부 연결은 '연결 확인' 버튼을 눌렀을 때만.
// 인증정보 원문은 서버가 돌려주지 않는다. 입력 중인 값만 브라우저에 있고 저장 후 지운다(localStorage 에 저장하지 않음).
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useApi } from "../hooks";
import { Card, ErrorBox, Loading, Pill, Table, Tabs } from "../ui";
import { SecretInput } from "./Providers";

type Row = {
  id: string; name: string; summary: string; auth_method: string; management: string; management_label: string;
  cred_state: string; cred_detail: string; needs_setup: boolean; registered: boolean | null; server_label: string | null;
  auth: string; data: string; error_type: string | null; error: string | null; checked_at: number | null; checked_kst: string | null;
  age_s: number | null; age_label: string | null; stale: boolean; note: string; outcome: string | null; outcome_label: string | null;
  verdict: "ok" | "fail" | "unknown"; verdict_label: string; terms: { overall: string; counts: Record<string, number> }; services?: Svc[];
};
type Svc = { id: string; name: string; page: string | null; endpoint: string | null; check: boolean; support: string; note: string; application: string;
  data: string; stale: boolean; outcome_label: string | null; message: string | null; checked_kst: string | null; age_label: string | null };
type Result = { outcome: string; outcome_label: string; auth: string; data: string; auth_state: string; data_state: string; message: string; hint?: string;
  error_type: string | null; requested_at: number; responded_at: number; duration_ms: number; detail?: any; service?: string };

const TABS = [["info", "기본 정보"], ["cred", "인증정보"], ["data", "제공 데이터"], ["check", "연결 확인"], ["history", "최근 이력"], ["terms", "이용조건"], ["docs", "문서·도움말"]] as const;
type TabKey = (typeof TABS)[number][0];
const tkst = (t?: number | null) => (t ? new Date(t * 1000).toLocaleString("ko-KR", { hour12: false, timeZone: "Asia/Seoul" }) : "—");

function useProviderLink() {
  const [sp, setSp] = useSearchParams();
  const pid = sp.get("p");
  const tab = (sp.get("tab") as TabKey) || "info";
  const open = (id: string | null, t: TabKey = "info") => {
    const n = new URLSearchParams(sp);
    if (id) { n.set("p", id); n.set("tab", t); } else { n.delete("p"); n.delete("tab"); }
    setSp(n, { replace: false });
  };
  return { pid, tab, open };
}

export function DataProviders() {
  const q = useApi<any>("/api/data/providers");
  const [data, setData] = useState<any>(null);
  const D = data || q.data;
  const { pid, tab, open } = useProviderLink();
  const [busy, setBusy] = useState<string | null>(null);
  const [rowMsg, setRowMsg] = useState<Record<string, { r?: Result; e?: Error }>>({});
  useEffect(() => { if (q.data) setData(null); }, [q.data]);
  if (!D && q.error) return <ErrorBox error={q.error} what="데이터 공급처" onRetry={q.reload} />;
  if (!D) return <Loading />;
  const rows: Row[] = D.providers;
  const sm = D.summary;
  async function check(id: string) {
    if (busy) return;
    setBusy(id);
    setRowMsg((m) => ({ ...m, [id]: {} }));
    try {
      const d = (await api<any>(`/api/data/providers/${id}/check`, { method: "POST", body: {} })).data;
      setRowMsg((m) => ({ ...m, [id]: { r: d.result } }));
      q.reload();
    } catch (e: any) {
      setRowMsg((m) => ({ ...m, [id]: { e } }));
    } finally { setBusy(null); }
  }
  const stat = (label: string, n: number, rule: string, cls = "") => (
    <div className={`pv-stat ${cls}`} title={rule}><span className="muted small">{label}</span><b>{n}</b></div>
  );
  return (
    <div className="pv">
      <div className="pv-stats" aria-label="공급처 상태 요약">
        {stat("전체 공급처", sm.total, "레지스트리에 등록된 공급처 수")}
        {stat("인증정보 등록 완료", sm.registered, sm.rules.registered)}
        {stat("추가 설정 필요", sm.needs_setup, sm.rules.needs_setup, sm.needs_setup ? "warn" : "")}
        {stat("최근 연결 성공", sm.recent_ok, sm.rules.recent_ok, "ok")}
        {stat("최근 연결 실패", sm.recent_fail, sm.rules.recent_fail, sm.recent_fail ? "bad" : "")}
        {stat("미확인", sm.unknown, sm.rules.unknown)}
        <div className="pv-stat-note muted xs">
          인증키가 필요 없는 공급처 {sm.keyless}곳은 등록·미등록에 세지 않습니다. 기준: 서버에 저장된 마지막 확인 결과(조회 {D.now_kst?.slice(0, 16)} KST, 서버 시각).
          화면을 열 때 외부 공급처에 연결하지 않습니다. <button className="link" onClick={q.reload}>새로고침</button>
          <details className="pv-rules"><summary>집계 기준</summary><ul>{Object.entries(sm.rules).map(([k, v]) => <li key={k}>{v as string}</li>)}</ul></details>
        </div>
      </div>
      {!D.crypto.ready && <div className="note warn-text small" role="alert">◆ {D.crypto.reason}</div>}
      {!D.call_allowed && <div className="note muted small">외부 연결 확인: {D.call_blocked_reason}. 워커·저장 결과 기반 확인(토스·키움·야후)은 할 수 있습니다.</div>}
      <div className="tablewrap pv-table">
        <table className="tbl">
          <caption className="sr-only">데이터 공급처 상태 표</caption>
          <thead><tr><th>공급처</th><th>주요 제공 데이터</th><th>인증 방식</th><th>인증정보</th><th>인증 확인</th><th>데이터 수신</th><th>마지막 확인</th><th>주요 오류 사유</th><th>작업</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className={pid === r.id ? "sel" : ""} data-pid={r.id}>
                <td><button className="link pv-name" onClick={() => open(r.id)} aria-label={`${r.name} 상세보기`}><b>{r.name}</b></button>
                  <div className="xs muted">{r.management_label}{r.server_label ? ` · ${r.server_label}` : ""}</div></td>
                <td className="small pv-sum">{r.summary}</td>
                <td className="xs pv-auth">{r.auth_method}</td>
                <td><Pill s={r.cred_state} title={r.cred_detail} />{r.needs_setup && r.cred_state !== "미등록" && r.cred_state !== "일부 설정" && <div className="xs warn-text">◆ 확인 필요</div>}</td>
                <td><Pill s={r.auth} /></td>
                <td><Pill s={r.data} /></td>
                <td className="small nowrap">{r.checked_kst ? <>{r.checked_kst.slice(5, 16)}<div className="xs muted">{r.age_label}{r.stale ? " · 이전 설정" : ""}</div></> : <span className="muted">—</span>}</td>
                <td className="small pv-err">{r.error_type ? <span className="bad-text">{r.error_type}</span> : <span className="muted">{r.verdict === "ok" ? "—" : r.note}</span>}</td>
                <td className="pv-act">
                  <button className="ghost small-btn" onClick={() => open(r.id)}>상세</button>
                  <button className="ghost small-btn" onClick={() => open(r.id, "cred")}>설정</button>
                  <button className="small-btn" onClick={() => check(r.id)} disabled={!!busy} aria-busy={busy === r.id}
                    title={r.management === "web" ? "조회 API 1건을 호출합니다" : r.management === "worker" ? "워커 기록을 읽습니다(외부 호출 없음)" : "저장 결과를 읽습니다(외부 호출 없음)"}>
                    {busy === r.id ? <><span className="pk-spin" aria-hidden /> 확인 중</> : "연결 확인"}</button>
                  {rowMsg[r.id]?.r && <div className="xs" role="status"><Pill s={rowMsg[r.id].r!.outcome_label} /></div>}
                  {rowMsg[r.id]?.e && <div className="xs bad-text" role="alert">{rowMsg[r.id].e!.message}</div>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="note small muted">
        인증정보는 <b>운영·설정 &gt; 데이터 공급처 연결</b>과 같은 저장소(Hot DB 암호문 + 서버 환경변수)를 씁니다. 우선순위: ① 화면 등록값 → ② 서버 환경변수.
        토스·키움은 워커가 토큰을 관리하므로 웹 서버는 토큰을 발급하지 않습니다. 실제 주문·계좌 API 는 쓰지 않습니다.
      </div>
      {pid && <ProviderDrawer pid={pid} tab={tab} onTab={(t) => open(pid, t)} onClose={() => open(null)} onChanged={q.reload} />}
    </div>
  );
}

function ProviderDrawer({ pid, tab, onTab, onClose, onChanged }: { pid: string; tab: TabKey; onTab: (t: TabKey) => void; onClose: () => void; onChanged: () => void }) {
  const q = useApi<any>(`/api/data/providers/${pid}`);
  const [over, setOver] = useState<any>(null);
  const D = over && over.row?.id === pid ? over : q.data;
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { setOver(null); }, [pid, q.data]);
  useEffect(() => {
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pid]); // eslint-disable-line react-hooks/exhaustive-deps
  const update = (d: any) => { setOver(d); onChanged(); };
  return (
    <>
      <div className="pv-backdrop" onClick={onClose} aria-hidden />
      <div className="pv-drawer" role="dialog" aria-modal="true" aria-label={`${D?.row?.name || pid} 상세`} tabIndex={-1} ref={ref}>
        <div className="pv-drawer-h">
          <h2>{D?.row?.name || pid} <span className="muted small">공급처 상세</span></h2>
          <button className="ghost small-btn" onClick={onClose} aria-label="상세 닫기">닫기 ✕</button>
        </div>
        <Tabs value={tab} options={TABS as unknown as [TabKey, string][]} onChange={onTab} />
        <div className="pv-drawer-b">
          {!D && q.error && <ErrorBox error={q.error} what="공급처 상세" onRetry={q.reload} />}
          {!D && !q.error && <Loading />}
          {D && tab === "info" && <InfoTab d={D} />}
          {D && tab === "cred" && <CredTab d={D} onData={update} />}
          {D && tab === "data" && <DataTab d={D} />}
          {D && tab === "check" && <CheckTab d={D} onData={update} />}
          {D && tab === "history" && <HistoryTab rows={D.history} />}
          {D && tab === "terms" && <TermsTab d={D} onData={(t) => update({ ...D, terms: t })} />}
          {D && tab === "docs" && <DocsTab d={D} />}
        </div>
      </div>
    </>
  );
}

function KVs({ items }: { items: [ReactNode, ReactNode][] }) {
  return <dl className="pv-kv">{items.map(([k, v], i) => <div key={i}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>;
}

function InfoTab({ d }: { d: any }) {
  const r: Row = d.row;
  const def = d.definition;
  const w = d.worker;
  return (
    <>
      <KVs items={[
        ["공급처 ID", <code>{r.id}</code>],
        ["주요 제공 데이터", r.summary],
        ["인증 방식", r.auth_method],
        ["관리 주체", r.management_label + (def.worker ? ` · ${def.worker}` : "")],
        ["인증정보", <><Pill s={r.cred_state} /> <span className="small">{r.cred_detail}</span></>],
        ["인증 확인", <Pill s={r.auth} />],
        ["데이터 수신", <Pill s={r.data} />],
        ["종합 판정", <><Pill s={r.verdict_label} /> <span className="small muted">{r.note}</span></>],
        ["마지막 확인", r.checked_kst ? `${r.checked_kst} KST (${r.age_label})${r.stale ? " · 현재 설정 이전 결과" : ""}` : "없음"],
        ["주요 오류", r.error_type ? <><b className="bad-text">{r.error_type}</b> <span className="small muted">{r.error}</span></> : "—"],
        ["이용조건", <><Pill s={r.terms.overall} /> <span className="small muted">{Object.entries(r.terms.counts).map(([k, v]) => `${k} ${v}`).join(" · ")}</span></>],
      ]} />
      {w && (
        <Card title="워커 상태" sub="워커가 남긴 기록(웹 서버는 이 공급처 토큰을 발급하지 않음)">
          <KVs items={Object.entries(w).filter(([k]) => k !== "cred").map(([k, v]) => [WK[k] || k, Array.isArray(v) ? (v.length ? v.join(" / ") : "없음") : v == null ? "—" : String(v)])} />
        </Card>
      )}
      {def.terms_note && <div className="note small">{def.terms_note}</div>}
    </>
  );
}
const WK: Record<string, string> = { name: "워커", state: "상태", alive: "응답", heartbeat_age_s: "마지막 신호(초 전)", ws: "실시간 연결", last_event_kst: "마지막 수신",
  note: "비고", updated_kst: "기록 시각", age_s: "기록 경과(초)", token_issued: "토큰 발급 횟수(워커)", last_fill_kst: "마지막 채우기", last_fill_bars: "마지막 채우기 봉 수", recent_errors: "최근 오류" };

function CredTab({ d, onData }: { d: any; onData: (d: any) => void }) {
  const def = d.definition;
  const ks = d.credentials;
  const [vals, setVals] = useState<Record<string, string>>({});
  const [server, setServer] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<Error | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [confirmDel, setConfirmDel] = useState(false);
  useEffect(() => { setVals({}); setServer(""); setMsg(null); setErr(null); setConfirmDel(false); }, [def.id]);
  if (def.cred_mode === "none") {
    return <div className="note">이 공급처는 인증키가 필요 없습니다. <b>인증키가 필요 없다는 것은 연결 성공을 뜻하지 않습니다.</b> 수신 상태는 저장 결과로 확인합니다.</div>;
  }
  if (def.cred_mode === "worker_env") {
    const env = d.row && d.worker;
    return (
      <>
        <div className="note">토스 인증정보와 토큰은 <b>토스 워커</b>가 관리합니다. 웹 화면에서는 등록·변경·삭제하지 않고(토큰 발급 충돌 방지), 설정 여부만 보여 줍니다.</div>
        <KVs items={[["설정 상태", <><Pill s={d.row.cred_state} /> {d.row.cred_detail}</>],
          ...def.env_vars.map(([n, u]: [string, string]) => [<code>{n}</code>, u] as [ReactNode, ReactNode]),
          ["워커 기록", env?.state ? `${env.state} · ${env.updated_kst || "—"}` : "없음"]]} />
        <div className="muted small">변경 방법: 토스 워커 컨테이너의 환경변수(.env)를 고친 뒤 워커를 다시 시작합니다. 값은 화면·문서·Git 에 쓰지 않습니다.</div>
      </>
    );
  }
  const curServer = server || ks.screen_server || ks.server || ks.env_server || "mock";
  const dirty = Object.values(vals).some((v) => v.trim()) || (!!ks.server_env && !!server && server !== (ks.screen_server || ""));
  async function save() {
    setBusy("save"); setErr(null); setMsg(null);
    const values: Record<string, string> = {};
    for (const f of ks.fields) if ((vals[f.name] || "").trim()) values[f.name] = vals[f.name];
    if (ks.server_env) values.server = curServer;
    try {
      const r = (await api<any>(`/api/data/providers/${def.id}/credentials`, { method: "POST", body: { values } })).data;
      setVals({}); setServer("");
      setMsg(`저장했습니다(바뀐 항목: ${r.saved.changed.map((n: string) => ks.fields.find((f: any) => f.name === n)?.label || (n === "server" ? "실전·모의" : n)).join(", ")}). `
        + "이전 연결 확인 결과는 현재 설정의 결과로 보지 않습니다. 연결 확인을 다시 하세요." + (r.saved.notes?.length ? ` ${r.saved.notes.join(" ")}` : ""));
      onData(r);
    } catch (e: any) { setErr(e); } finally { setBusy(null); }
  }
  async function del() {
    setBusy("del"); setErr(null); setMsg(null);
    try {
      const r = (await api<any>(`/api/data/providers/${def.id}/credentials?confirm=${def.id}`, { method: "DELETE" })).data;
      setConfirmDel(false);
      setMsg("화면에서 등록한 설정을 삭제했습니다. " + r.credentials.delete_effect);
      onData(r);
    } catch (e: any) { setErr(e); } finally { setBusy(null); }
  }
  return (
    <>
      <KVs items={[
        ["적용 중", <><Pill s={d.row.cred_state} /> <span className="small">{ks.source_label}</span></>],
        ...ks.fields.map((f: any) => [f.label, <span className="small">화면 등록 {f.screen ? (f.screen_readable ? "있음" : <b className="bad-text">있음(풀 수 없음)</b>) : "없음"} · 환경변수 <code>{f.env}</code> {f.env_set ? "있음" : "없음"}</span>] as [ReactNode, ReactNode]),
        ...(ks.server_env ? [["실전·모의", <span className="small">적용 {ks.server_label || "—"} · 화면 {ks.screen_server === "real" ? "실전" : ks.screen_server === "mock" ? "모의" : "—"} · 환경변수 <code>{ks.server_env}</code> {ks.env_server === "real" ? "실전" : ks.env_server === "mock" ? "모의" : "—"}</span>] as [ReactNode, ReactNode]] : []),
        ["화면 설정 변경", tkst(ks.updated_at)],
      ]} />
      {ks.warnings.map((w: string) => <div key={w} className="warn-text small">◆ {w}</div>)}
      {!d.crypto_ready && <div className="note warn-text small" role="alert">◆ {d.crypto_reason} 기존 저장값은 덮어쓰지 않습니다.</div>}
      <form className="pk-form" onSubmit={(e) => { e.preventDefault(); if (dirty) save(); }} autoComplete="off" aria-label={`${def.name} 인증정보 등록`}>
        {ks.fields.map((f: any) => (
          <SecretInput key={f.name} id={`pv-${def.id}-${f.name}`} label={f.label} value={vals[f.name] || ""} onChange={(v) => setVals((x) => ({ ...x, [f.name]: v }))}
            placeholder={f.screen ? "저장됨 — 바꿀 때만 새 값 입력(비우면 유지)" : ks.has_screen ? "비우면 기존 값 유지" : "새 값 입력"} />
        ))}
        {ks.server_env && (
          <fieldset className="pk-server"><legend>서버</legend>
            {(["real", "mock"] as const).map((v) => <label key={v}><input type="radio" name={`pv-${def.id}-server`} checked={curServer === v} onChange={() => setServer(v)} /> {v === "real" ? "실전" : "모의"}</label>)}
          </fieldset>
        )}
        {ks.guide && <div className="muted small">{ks.guide}</div>}
        <div className="pk-actions">
          <button type="submit" disabled={!d.crypto_ready || !dirty || !!busy}>{busy === "save" ? "저장 중…" : "저장"}</button>
          {ks.has_screen && <button type="button" className="ghost pk-del" disabled={!!busy} onClick={() => setConfirmDel(true)}>화면 등록값 삭제</button>}
        </div>
        <div className="muted small">빈 칸은 기존 값을 유지합니다(삭제 아님). 처음 등록할 때는 모든 항목을 입력하세요. 저장된 값은 다시 보여 주지 않습니다.</div>
      </form>
      {confirmDel && (
        <div className="note pk-confirm" role="alertdialog" aria-label={`${def.name} 설정 삭제 확인`}>
          <b>{def.name}: 화면에서 등록한 설정을 삭제할까요?</b>
          <div className="small">{ks.delete_effect} 서버 환경변수는 바뀌지 않습니다. 되돌리려면 키를 다시 입력해야 합니다.</div>
          <div className="pk-actions"><button className="pk-del-ok" onClick={del} disabled={busy === "del"}>{busy === "del" ? "삭제 중…" : "삭제"}</button><button className="ghost" onClick={() => setConfirmDel(false)}>취소</button></div>
        </div>
      )}
      {msg && <div className="note ok-text small" role="status">{msg}</div>}
      <ErrorBox error={err} what={def.name} />
      <details className="pk-use small"><summary>이 키를 쓰는 곳</summary><ul>{ks.used_by.map((u: any) => <li key={u.process}>{u.label}</li>)}</ul></details>
    </>
  );
}

function DataTab({ d }: { d: any }) {
  const rows: any[] = d.datasets;
  return (
    <>
      <div className="note small">근거 단계를 섞지 않습니다: <b>실제 수신 확인</b>(현재 설정으로 한 연결 확인에서 받음) · <b>기존 구현 확인</b>(저장소 소스에 호출 코드) · <b>공식 문서 확인</b> · <b>제공 여부 확인 필요</b>. 확인하지 못한 코드는 적지 않습니다.</div>
      <div className="tablewrap">
        <table className="tbl pv-ds">
          <caption className="sr-only">제공 데이터 목록</caption>
          <thead><tr><th>분류</th><th>한글명</th><th>공급처 코드</th><th>표준 ID</th><th>주기·단위</th><th>지원 상태</th><th>연결 확인</th><th>추출 구현</th><th>과거 범위</th><th>이용조건</th></tr></thead>
          <tbody>
            {rows.map((x) => (
              <tr key={x.id}>
                <td className="small">{x.category}</td>
                <td>{x.name}{x.note && <div className="xs muted">{x.note}</div>}</td>
                <td className="small">{x.code ? <code>{x.code}</code> : <span className="muted">미확인</span>}</td>
                <td className="small">{x.std_id ? <code>{x.std_id}</code> : <span className="muted">미정</span>}</td>
                <td className="small">{[x.freq, x.unit].filter(Boolean).join(" · ") || <span className="muted">미확인</span>}</td>
                <td><Pill s={x.status} /></td>
                <td className="xs">{x.connection}</td>
                <td className="xs">{x.extract}</td>
                <td className="xs">{x.history}</td>
                <td><Pill s={x.terms} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function ResultBox({ r }: { r: Result }) {
  const cls = r.outcome === "ok" || r.outcome.endsWith("_ok") ? "ok" : ["no_data", "rate_limited", "network", "wait", "unsupported", "worker_unknown", "stored_none"].includes(r.outcome) ? "warn" : r.outcome === "blocked" ? "muted" : "bad";
  return (
    <div className={`note pk-result small pk-result-${cls}`} role="status" aria-live="polite">
      <b>방금 확인한 결과</b> <Pill s={r.outcome_label} />
      <KVs items={[
        ["요청 시각", tkst(r.requested_at)], ["응답 시각", tkst(r.responded_at)], ["소요 시간", `${r.duration_ms.toLocaleString("ko-KR")} ms`],
        ["인증", <><Pill s={r.auth_state} /> <span className="xs muted">{r.auth}</span></>], ["자료 수신", <><Pill s={r.data_state} /> <span className="xs muted">{r.data}</span></>],
        ...(r.detail?.probe ? [["조회 대상", r.detail.probe] as [ReactNode, ReactNode]] : []),
        ...(r.detail?.base_date ? [["데이터 기준일", r.detail.base_date] as [ReactNode, ReactNode]] : []),
        ...(r.error_type ? [["오류 유형", <b className="bad-text">{r.error_type}</b>] as [ReactNode, ReactNode]] : []),
        ["응답 내용", r.message || "—"],
        ...(r.hint ? [["해결 방법", r.hint] as [ReactNode, ReactNode]] : []),
      ]} />
    </div>
  );
}

function CheckTab({ d, onData }: { d: any; onData: (d: any) => void }) {
  const def = d.definition;
  const [busy, setBusy] = useState<string | null>(null);
  const [res, setRes] = useState<Result | null>(null);
  const [err, setErr] = useState<Error | null>(null);
  const [sec, setSec] = useState(0);
  useEffect(() => {
    if (!busy) return;
    setSec(0);
    const t0 = Date.now();
    const id = window.setInterval(() => setSec(Math.floor((Date.now() - t0) / 1000)), 500);
    return () => window.clearInterval(id);
  }, [busy]);
  useEffect(() => { setRes(null); setErr(null); }, [def.id]);
  async function run(service?: string) {
    if (busy) return;   // 중복 클릭 방지(서버도 공급처별 잠금·10초 간격)
    setBusy(service || "all"); setErr(null); setRes(null);
    try {
      const r = (await api<any>(`/api/data/providers/${def.id}/check`, { method: "POST", body: service ? { service } : {} })).data;
      setRes(r.result);
      onData(r.detail);
    } catch (e: any) { setErr(e); } finally { setBusy(null); }
  }
  const external = def.management === "web";
  return (
    <>
      <div className="note small">{def.check_desc}</div>
      {external && !d.call_allowed && <div className="note muted small">외부 연결 확인 불가: {d.call_blocked_reason}</div>}
      {!def.services.length && (
        <div className="pk-actions">
          <button onClick={() => run()} disabled={!!busy} aria-busy={!!busy}>{busy ? <><span className="pk-spin" aria-hidden /> 확인 중… {sec}초</> : "연결 확인"}</button>
          <span className="muted small">{external ? "조회 전용 API 를 최소 건수로 1회 호출(제한시간 10초)" : "외부 호출 없음(기록 조회)"}</span>
        </div>
      )}
      {def.services.length > 0 && (
        <table className="tbl pv-svc">
          <caption className="sr-only">서비스별 연결 상태</caption>
          <thead><tr><th>서비스</th><th>활용 신청</th><th>수신</th><th>마지막 확인</th><th></th></tr></thead>
          <tbody>
            {d.row.services.map((s: Svc) => (
              <tr key={s.id}>
                <td>{s.name}<div className="xs muted">{s.endpoint ? <code>{s.endpoint}</code> : s.note}</div></td>
                <td className="small">{s.application}</td>
                <td><Pill s={s.data} /></td>
                <td className="small">{s.checked_kst ? `${s.checked_kst.slice(5, 16)} (${s.age_label})` : "—"}{s.stale && <div className="xs muted">이전 설정</div>}</td>
                <td><button className="small-btn" onClick={() => run(s.id)} disabled={!!busy}>{busy === s.id ? `확인 중… ${sec}초` : "연결 확인"}</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {def.services.length > 0 && <div className="muted small">한 서비스의 연결 성공을 공공데이터포털 전체 성공으로 보지 않습니다.</div>}
      {busy && <div className="note pk-progress small" role="status" aria-live="polite"><span className="pk-spin" aria-hidden /> <b>{def.name} 확인 중…</b> ({sec}초)</div>}
      {res && <ResultBox r={res} />}
      <ErrorBox error={err} what="연결 확인" />
    </>
  );
}

function HistoryTab({ rows }: { rows: any[] }) {
  if (!rows.length) return <div className="empty">아직 연결 확인 기록이 없습니다.</div>;
  return (
    <div className="tablewrap">
      <table className="tbl">
        <caption className="sr-only">최근 연결 확인 이력</caption>
        <thead><tr><th>확인 시각(KST)</th><th>서비스</th><th>결과</th><th>인증</th><th>수신</th><th>소요</th><th>오류 유형·내용</th></tr></thead>
        <tbody>
          {rows.map((h) => (
            <tr key={h.id}>
              <td className="small nowrap">{h.checked_kst}{h.stale && <div className="xs muted">이전 인증정보</div>}</td>
              <td className="small">{h.service || "—"}</td>
              <td><Pill s={h.outcome_label} /></td>
              <td className="xs">{h.auth}</td>
              <td className="xs">{h.data}</td>
              <td className="xs">{h.duration_ms != null ? `${h.duration_ms} ms` : "—"}</td>
              <td className="xs">{h.error_type && <b className="bad-text">{h.error_type} </b>}{h.message}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const TSTAT: [string, string][] = [["unknown", "미확인"], ["allowed", "허용"], ["conditional", "조건부 허용"], ["forbidden", "금지"], ["policy_block", "운영 정책상 금지"]];

function TermsTab({ d, onData }: { d: any; onData: (t: any) => void }) {
  const t = d.terms;
  const pid = d.definition.id;
  const [edit, setEdit] = useState<Record<string, any>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => { setEdit({}); setMsg(null); setErr(null); }, [pid]);
  const val = (it: any, k: string) => (edit[it.item]?.[k] ?? it[k] ?? "");
  const set = (it: string, k: string, v: string) => setEdit((e) => ({ ...e, [it]: { ...(e[it] || {}), [k]: v } }));
  async function save(changes: any[]) {
    setBusy(true); setErr(null); setMsg(null);
    try {
      const r = (await api<any>(`/api/data/providers/${pid}/terms`, { method: "PUT", body: { changes } })).data;
      setEdit({}); setMsg("저장했습니다. 이전 값은 이력으로 남습니다."); onData(r.terms);
    } catch (e: any) { setErr(e); } finally { setBusy(false); }
  }
  const changed = Object.entries(edit).map(([item, v]) => {
    const cur = t.items.find((i: any) => i.item === item);
    return { item, status: v.status ?? cur.status, basis: v.basis ?? cur.basis, url: v.url ?? cur.url, checked_on: v.checked_on ?? cur.checked_on,
      note: v.note ?? cur.note, restriction: v.restriction ?? cur.restriction };
  });
  return (
    <>
      <div className="note small">{t.rule} 개인 용도라는 이유로 자동 수집·장기 보관을 허용으로 보지 않습니다. '조건부 허용'은 제한 사항을 적어야 하고,
        장기 데이터 저장·자동 수집에서만 수집 가능으로 셉니다.{t.note ? ` ${t.note}` : ""}</div>
      <div className="tablewrap">
        <table className="tbl pv-terms">
          <caption className="sr-only">이용조건 항목(공급처 기본 정책)</caption>
          <thead><tr><th>항목</th><th>상태</th><th>확인 근거</th><th>제한 사항</th><th>공식 URL</th><th>확인일</th><th>관리자 메모</th></tr></thead>
          <tbody>
            {t.items.map((it: any) => (
              <tr key={it.item}>
                <td>{it.label}{it.default && <div className="xs muted">기본값</div>}</td>
                <td><select aria-label={`${it.label} 상태`} value={val(it, "status")} onChange={(e) => set(it.item, "status", e.target.value)}>
                  {TSTAT.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></td>
                <td><input aria-label={`${it.label} 근거`} value={val(it, "basis")} onChange={(e) => set(it.item, "basis", e.target.value)} placeholder="근거(필수: 허용·조건부·금지)" /></td>
                <td><input aria-label={`${it.label} 제한 사항`} value={val(it, "restriction")} onChange={(e) => set(it.item, "restriction", e.target.value)} placeholder="조건부 허용이면 필수" /></td>
                <td><input aria-label={`${it.label} 약관 URL`} value={val(it, "url")} onChange={(e) => set(it.item, "url", e.target.value)} placeholder="https://" /></td>
                <td><input aria-label={`${it.label} 확인일`} value={val(it, "checked_on")} onChange={(e) => set(it.item, "checked_on", e.target.value)} placeholder="YYYY-MM-DD" size={10} /></td>
                <td><input aria-label={`${it.label} 메모`} value={val(it, "note")} onChange={(e) => set(it.item, "note", e.target.value)} placeholder="메모" /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="pk-actions"><button disabled={!changed.length || busy} onClick={() => save(changed)}>{busy ? "저장 중…" : `바뀐 ${changed.length}개 저장`}</button>
        {changed.length > 0 && <button className="ghost" onClick={() => setEdit({})}>취소</button>}</div>
      {msg && <div className="note ok-text small" role="status">{msg}</div>}
      <ErrorBox error={err} what="이용조건" />
      <h4>지표별 예외</h4>
      {t.exceptions.length ? (
        <ul className="small">{t.exceptions.map((e: any, i: number) => <li key={i}><code>{e.dataset}</code>{e.series_id ? ` (${e.series_id})` : ""} {e.label}: <Pill s={e.status_label} /> {e.basis}
          {e.restriction ? <span className="muted"> — 제한: {e.restriction}</span> : null}</li>)}</ul>
      ) : <div className="muted small">없음(공급처 기본 정책을 따름). 개별 검토 대상(예: FRED VIXCLS·BAMLH0A0HYM2)은 기본 정책을 물려받지 않습니다.</div>}
      <BulkTerms pid={pid} items={t.items} onApplied={(m) => { setMsg(m); api<any>(`/api/data/providers/${pid}`).then((r) => onData(r.data.terms)).catch(() => undefined); }} />
    </>
  );
}

// 여러 지표에 같은 예외를 한 번에(62개 지표를 하나씩 입력하지 않게), 그록봇 조사 후보 불러오기. 언제나 미리보기 → 확인 값으로 적용.
function BulkTerms({ pid, items, onApplied }: { pid: string; items: any[]; onApplied: (msg: string) => void }) {
  const links = useApi<any>("/api/data/backfill/overview");
  const cand = useApi<any>("/api/data/terms/candidates");
  const series = useMemo(() => ((links.data?.rows || []) as any[]).filter((r) => r.provider_id === pid), [links.data, pid]);
  const cp = (cand.data?.providers || []).find((p: any) => p.provider === pid);
  const [pick, setPick] = useState<Record<string, boolean>>({});
  const [ex, setEx] = useState({ item: "long_term", status: "unknown", basis: "", restriction: "", url: "", checked_on: "" });
  const [withReview, setWithReview] = useState(false);
  const [changes, setChanges] = useState<any[] | null>(null);
  const [pv, setPv] = useState<any>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<Error | null>(null);
  useEffect(() => { setPick({}); setChanges(null); setPv(null); }, [pid]);
  const ids = Object.keys(pick).filter((k) => pick[k]);
  const preview = async (ch: any[]) => {
    setBusy("pv"); setErr(null); setPv(null);
    try { setPv((await api<any>("/api/data/terms/preview", { method: "POST", body: { changes: ch } })).data); setChanges(ch); } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  const fromCandidates = async () => {
    setBusy("cand"); setErr(null);
    try { const r = (await api<any>("/api/data/terms/candidate-changes", { method: "POST", body: { provider: pid, include_review: withReview } })).data; await preview(r.changes); } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  const apply = async () => {
    if (!changes || !pv) return;
    setBusy("apply"); setErr(null);
    try { const r = (await api<any>("/api/data/terms/apply", { method: "POST", body: { changes, token: pv.token } })).data; setPv(null); setChanges(null); setPick({}); onApplied(`일괄 적용 ${r.applied}건. 이전 값은 이력으로 남습니다.`); } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  const tally = (t: any) => Object.entries(t || {}).map(([k, v]) => `${k} ${v}`).join(" · ");
  return (
    <div className="bulk-terms">
      <h4>여러 지표에 예외 한 번에 적용</h4>
      <div className="muted small">표준 지표를 고르면 그 지표의 공급처 데이터 항목으로 바꿔 기록합니다. 적용 전에 바뀌는 항목과 NAS 적재 준비 상태 변화를 미리 봅니다.</div>
      <div className="chips small" role="group" aria-label="예외 적용 지표">
        {series.map((r) => <label className="chk" key={r.series_id}><input type="checkbox" checked={!!pick[r.series_id]} onChange={(e) => setPick((p) => ({ ...p, [r.series_id]: e.target.checked }))} />{r.name}</label>)}
        {!series.length && <span className="muted">이 공급처와 연결된 표준 지표 없음</span>}
      </div>
      <div className="pv-ex">
        <select aria-label="일괄 예외 항목" value={ex.item} onChange={(e) => setEx({ ...ex, item: e.target.value })}>{items.map((i: any) => <option key={i.item} value={i.item}>{i.label}</option>)}</select>
        <select aria-label="일괄 예외 상태" value={ex.status} onChange={(e) => setEx({ ...ex, status: e.target.value })}>{TSTAT.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <input aria-label="일괄 예외 근거" placeholder="근거" value={ex.basis} onChange={(e) => setEx({ ...ex, basis: e.target.value })} />
        <input aria-label="일괄 예외 제한 사항" placeholder="제한 사항(조건부면 필수)" value={ex.restriction} onChange={(e) => setEx({ ...ex, restriction: e.target.value })} />
        <input aria-label="일괄 예외 URL" placeholder="공식 URL" value={ex.url} onChange={(e) => setEx({ ...ex, url: e.target.value })} />
        <input aria-label="일괄 예외 확인일" placeholder="YYYY-MM-DD" size={10} value={ex.checked_on} onChange={(e) => setEx({ ...ex, checked_on: e.target.value })} />
        <button className="ghost small-btn" disabled={!ids.length || !!busy} onClick={() => preview([{ provider: pid, series_ids: ids, ...ex }])}>선택 {ids.length}개 미리보기</button>
      </div>
      {cp && <details className="small"><summary>정책 후보(그록봇 조사 {cp.checked_on}, 검토용 — 자동 적용 안 함)</summary>
        <div>{cp.summary} {cp.url && <a href={cp.url} target="_blank" rel="noreferrer noopener">공식 문서</a>}</div>
        <ul>{cp.items.map((i: any) => <li key={i.item}>{i.label}: 후보 <Pill s={i.status_label} /> · 현재 {i.current_label || "미확인"}{i.restriction ? ` · 제한: ${i.restriction}` : ""} <span className="muted">— {i.basis}</span></li>)}</ul>
        {cp.exceptions.map((e: any) => <div key={e.dataset}><code>{e.dataset}</code> {e.review && <Pill s="확인 필요" title={e.review_reason || ""} />} {e.review_reason}</div>)}
        <label className="chk"><input type="checkbox" checked={withReview} onChange={(e) => setWithReview(e.target.checked)} />개별 검토 대상 예외도 넣기</label>
        <button className="ghost small-btn" disabled={!!busy} onClick={fromCandidates}>후보로 미리보기</button>
      </details>}
      <ErrorBox error={err} what="이용조건 일괄 적용" />
      {pv && <div className="plan" aria-label="이용조건 적용 미리보기">
        <div className="small">바뀌는 항목 {pv.changes.filter((c: any) => c.changed).length}개 / 전체 {pv.count}개 · NAS 적재 준비: {tally(pv.tally_before)} → <b>{tally(pv.tally_after)}</b></div>
        <Table caption="이용조건 변경 미리보기" rowKey={(c) => `${c.dataset}|${c.item}`}
          cols={[{ k: "d", h: "대상", r: (c) => c.dataset }, { k: "i", h: "항목", r: (c) => c.item_label }, { k: "b", h: "전", r: (c) => `${c.before}(${c.before_source})` },
            { k: "a", h: "후", r: (c) => <Pill s={c.after} /> }, { k: "r", h: "제한 사항", r: (c) => <span className="small">{c.restriction || ""}</span> },
            { k: "n", h: "영향 지표", num: true, r: (c) => c.affected_count }]} rows={pv.changes} />
        {pv.ready_changes.length > 0 && <div className="small">준비 상태가 바뀌는 지표: {pv.ready_changes.map((x: any) => `${x.name} ${x.before}→${x.after}`).join(", ")}</div>}
        <div className="muted small">{pv.note}</div>
        <div className="pk-actions"><button disabled={busy === "apply"} onClick={apply}>{busy === "apply" ? "적용 중…" : "미리보기 내용대로 적용"}</button>
          <button className="ghost" onClick={() => { setPv(null); setChanges(null); }}>취소</button></div>
      </div>}
    </div>
  );
}

function DocsTab({ d }: { d: any }) {
  const def = d.definition;
  return (
    <>
      <h4>공식 문서</h4>
      <ul className="small">{def.docs.map((x: any) => <li key={x.url}><a href={x.url} target="_blank" rel="noreferrer noopener">{x.title}</a> <span className="muted">— {x.checked}</span></li>)}</ul>
      <h4>환경변수(값은 화면·문서·Git 에 쓰지 않음)</h4>
      {def.env_vars.length ? <ul className="small">{def.env_vars.map(([n, u]: [string, string]) => <li key={n}><code>{n}</code> {u}</li>)}</ul> : <div className="muted small">없음</div>}
      <div className="small muted">적용 우선순위: ① 이 화면에서 등록한 값(모든 항목이 있을 때) → ② 서버 환경변수 → ③ 미설정. 화면 등록값을 삭제하면 환경변수가 있을 경우 그 값으로 돌아갑니다.</div>
      <h4>확인 필요</h4>
      <ul className="small">{def.unverified.map((x: string) => <li key={x}>{x}</li>)}</ul>
    </>
  );
}
