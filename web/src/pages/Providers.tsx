// 운영·설정 > 데이터 공급처 연결. 키는 입력할 때만 브라우저에 있고, 저장된 원문은 서버가 돌려주지 않는다(상태만 표시).
import { useEffect, useState } from "react";
import { api } from "../api";
import { useApi } from "../hooks";
import { Card, ErrorBox, Loading, Pill } from "../ui";

type F = { name: string; label: string; env: string; screen: boolean; screen_readable: boolean; env_set: boolean };
type Check = { checked_at: number; outcome: string; outcome_label: string; auth: string; data: string; message: string; hint?: string; source: string; stale?: boolean };
type Use = { process: string; label: string; state?: string; note?: string };
type P = {
  id: string; name: string; guide: string; source: "screen" | "env" | "none"; source_label: string;
  server: string | null; server_label: string | null; server_env: string | null; screen_server: string | null; env_server: string | null;
  fields: F[]; has_screen: boolean; env_configured: boolean; revision: number; updated_at: number | null;
  warnings: string[]; delete_effect: string; last_check: Check | null; used_by: Use[];
};

const tkst = (t?: number | null) => (t ? new Date(t * 1000).toLocaleString("ko-KR", { hour12: false }) : "—");
const SRC_PILL: Record<string, string> = { screen: "화면에서 등록됨", env: "서버 환경변수 사용 중", none: "키 미설정" };
const OUT_CLS: Record<string, string> = { ok: "ok", no_data: "warn", auth_failed: "bad", permission: "bad", rate_limited: "warn", network: "warn", provider_error: "bad", no_key: "muted", blocked: "muted", wait: "muted" };

export function SecretInput({ id, label, value, onChange, placeholder }: { id: string; label: string; value: string; onChange: (v: string) => void; placeholder: string }) {
  const [show0, setShow] = useState(false);
  const show = show0 && !!value;  // 입력을 비우면(저장 후 포함) 다시 가림
  return (
    <div className="pk-field">
      <label htmlFor={id}>{label}</label>
      <div className="pk-input">
        <input id={id} type={show ? "text" : "password"} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder}
          autoComplete="new-password" spellCheck={false} autoCapitalize="off" autoCorrect="off" data-1p-ignore data-lpignore="true" />
        <button type="button" className="ghost xs" onClick={() => setShow((x) => !x)} aria-pressed={show} aria-label={`${label} ${show ? "가리기" : "입력 중인 값 보기"}`}
          disabled={!value}>{show ? "가리기" : "보기"}</button>
      </div>
    </div>
  );
}

function ProviderCard({ p, crypto, onData, callAllowed, blockedReason, kiwoomNote }: {
  p: P; crypto: { ready: boolean; reason: string; env: string }; onData: (d: any) => void; callAllowed: boolean; blockedReason: string; kiwoomNote: string;
}) {
  const [vals, setVals] = useState<Record<string, string>>({});
  const [server, setServer] = useState<string>("");
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<Error | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [confirmDel, setConfirmDel] = useState(false);
  const [confirmKw, setConfirmKw] = useState(false);
  const [result, setResult] = useState<Check | null>(null);
  const [confirmDirty, setConfirmDirty] = useState(false);
  const [checkErr, setCheckErr] = useState<Error | null>(null);
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {  // 연결 확인 중 경과 초
    if (busy !== "check") return;
    setElapsed(0);
    const t0 = Date.now();
    const id = window.setInterval(() => setElapsed(Math.floor((Date.now() - t0) / 1000)), 500);
    return () => window.clearInterval(id);
  }, [busy]);
  const curServer = server || p.screen_server || p.server || p.env_server || "mock";
  const dirty = Object.values(vals).some((v) => v.trim()) || (!!p.server_env && !!server && server !== (p.screen_server || ""));
  const first = !p.has_screen;
  const check = result || p.last_check;

  async function save(): Promise<boolean> {
    setBusy("save"); setErr(null); setMsg(null);
    const values: Record<string, string> = {};
    for (const f of p.fields) if ((vals[f.name] || "").trim()) values[f.name] = vals[f.name];
    if (p.server_env) values.server = curServer;
    try {
      const d = (await api<any>(`/api/ops/providers/${p.id}`, { method: "POST", body: { values } })).data;
      setVals({}); setServer("");
      setMsg(`저장했습니다(바뀐 항목: ${d.saved.changed.map((n: string) => p.fields.find((f) => f.name === n)?.label || (n === "server" ? "서버 선택" : n)).join(", ")}).`
        + (d.saved.notes?.length ? ` ${d.saved.notes.join(" ")}` : ""));
      onData(d);
      return true;
    } catch (e: any) { setErr(e); return false; } finally { setBusy(null); }
  }
  async function del() {
    setBusy("del"); setErr(null); setMsg(null);
    try {
      const d = (await api<any>(`/api/ops/providers/${p.id}?confirm=${p.id}`, { method: "DELETE" })).data;
      setConfirmDel(false); setResult(null);
      setMsg("화면에서 등록한 설정을 삭제했습니다.");
      onData(d);
    } catch (e: any) { setErr(e); } finally { setBusy(null); }
  }
  async function runCheck() {
    setBusy("check"); setErr(null); setMsg(null); setConfirmKw(false); setConfirmDirty(false); setCheckErr(null); setResult(null);
    try {
      const d = (await api<any>(`/api/ops/providers/${p.id}/check`, { method: "POST" })).data;
      setResult({ ...d.result, stale: false });
      onData(d.status);
    } catch (e: any) { setCheckErr(e); } finally { setBusy(null); }
  }
  // STOCK-03: 키움 연결 확인은 수집기 기록만 읽으므로(웹 토큰 발급 없음) 별도 확인 창이 필요 없다
  const needKwConfirm = () => false;
  // 연결 확인 버튼: 저장 안 된 새 값이 있으면 먼저 안내(저장 후 확인 / 저장된 설정으로 확인 / 취소)
  function startCheck() {
    setMsg(null); setCheckErr(null);
    if (dirty) { setConfirmKw(false); setConfirmDirty(true); return; }
    if (needKwConfirm()) setConfirmKw(true); else runCheck();
  }
  async function saveThenCheck() {
    setConfirmDirty(false);
    if (!(await save())) return;
    runCheck();
  }
  function checkSaved() {
    setConfirmDirty(false);
    if (needKwConfirm()) setConfirmKw(true); else runCheck();
  }

  return (
    <Card className="pk-card" title={<>{p.name} <Pill s={SRC_PILL[p.source]} /></>}
      sub={p.source === "none" ? "키가 없어도 다른 공급처와 나머지 화면은 그대로 동작합니다" : p.server_label ? `${p.server_label} 서버` : undefined}>
      <div className="pk-status small">
        {p.fields.map((f) => (
          <div key={f.name}>{f.label}: {f.screen ? (f.screen_readable ? "화면 등록값 있음" : <span className="bad-text">화면 등록값 풀 수 없음</span>) : "화면 등록값 없음"}
            {" · "}환경변수 <code className="xs">{f.env}</code> {f.env_set ? "있음" : "없음"}</div>
        ))}
        {p.server_env && <div>서버 선택: 화면 {p.screen_server ? (p.screen_server === "real" ? "실전" : "모의") : "—"} · 환경변수 <code className="xs">{p.server_env}</code> {p.env_server ? (p.env_server === "real" ? "실전" : "모의") : "—"}</div>}
        {p.updated_at && <div>화면 설정 변경: {tkst(p.updated_at)}</div>}
        {p.warnings.map((w) => <div key={w} className="warn-text">◆ {w}</div>)}
      </div>

      <form className="pk-form" onSubmit={(e) => { e.preventDefault(); if (dirty) save(); }} autoComplete="off">
        {p.fields.map((f) => (
          <SecretInput key={f.name} id={`pk-${p.id}-${f.name}`} label={f.label} value={vals[f.name] || ""} onChange={(v) => setVals((x) => ({ ...x, [f.name]: v }))}
            placeholder={f.screen ? "저장됨 — 바꿀 때만 새 값 입력(비우면 유지)" : first ? "새 값 입력" : "비우면 기존 값 유지"} />
        ))}
        {p.server_env && (
          <fieldset className="pk-server">
            <legend>서버</legend>
            {(["real", "mock"] as const).map((v) => (
              <label key={v}><input type="radio" name={`pk-${p.id}-server`} value={v} checked={curServer === v} onChange={() => setServer(v)} /> {v === "real" ? "실전" : "모의"}</label>
            ))}
          </fieldset>
        )}
        {p.guide && <div className="muted small pk-guide">{p.guide}</div>}
        <div className="pk-actions">
          <button type="submit" disabled={!crypto.ready || !dirty || !!busy}>{busy === "save" ? "저장 중…" : "저장"}</button>
          <button type="button" className="ghost" disabled={!!busy || !callAllowed}
            onClick={startCheck} aria-busy={busy === "check"}
            title={callAllowed ? "저장된 설정으로 조회 API 1건을 호출합니다" : blockedReason}>{busy === "check" ? <><span className="pk-spin" aria-hidden /> 확인 중…</> : "연결 확인"}</button>
          {p.has_screen && <button type="button" className="ghost pk-del" disabled={!!busy} onClick={() => setConfirmDel(true)}>설정 삭제</button>}
        </div>
        {!crypto.ready && <div className="muted small">화면 등록은 서버 측 암호화 키가 설정된 뒤에 쓸 수 있습니다.</div>}
        {first && crypto.ready && <div className="muted small">처음 등록할 때는 모든 항목을 입력하세요. 이후에는 바꿀 항목만 입력하면 나머지는 그대로 유지됩니다.</div>}
        {!callAllowed && <div className="muted small">연결 확인 불가: {blockedReason}</div>}
        {dirty && !confirmDirty && (
          <div className="pk-unsaved small" role="status">◆ <b>저장 안 된 새 값이 있습니다.</b> 연결 확인은 <b>저장된 설정</b>으로 합니다. 새 값을 확인하려면 먼저 <b>저장</b>하세요.</div>
        )}
      </form>

      {confirmDirty && (
        <div className="note pk-confirm pk-unsaved" role="alertdialog" aria-label="저장 안 된 새 값 안내">
          <b>◆ 입력한 새 값이 아직 저장되지 않았습니다</b>
          <div className="small">연결 확인은 서버에 <b>저장된 설정</b>으로만 합니다. 지금 확인하면 입력 중인 새 값이 아니라 기존 설정(또는 서버 환경변수)으로 확인됩니다.</div>
          <div className="pk-actions">
            <button onClick={saveThenCheck} disabled={!crypto.ready || !!busy}>저장하고 연결 확인</button>
            {p.source !== "none" && <button className="ghost" onClick={checkSaved} disabled={!!busy}>기존 저장 설정으로 확인</button>}
            <button className="ghost" onClick={() => setConfirmDirty(false)}>취소</button>
          </div>
          {!crypto.ready && <div className="muted small">서버 측 암호화 키가 없어 지금은 저장할 수 없습니다.</div>}
        </div>
      )}
      {busy === "check" && (
        <div className="note pk-progress small" role="status" aria-live="polite">
          <span className="pk-spin" aria-hidden /> <b>{p.name} 연결 확인 중…</b> 저장된 설정으로 조회 API 1건을 호출하고 있습니다({elapsed}초). 결과가 오면 바로 여기에 표시합니다.
        </div>
      )}
      {busy !== "check" && (result || checkErr) && (
        <div className={`note pk-result small pk-result-${checkErr ? "bad" : OUT_CLS[result!.outcome] || "info"}`} role="status" aria-live="polite">
          {checkErr ? (
            <><b>연결 확인 실패</b> — 확인 요청을 처리하지 못했습니다: {checkErr.message}</>
          ) : (
            <>
              <b>방금 확인한 결과</b> <span className={`pill pill-${OUT_CLS[result!.outcome] || "info"}`}>{result!.outcome_label}</span> {tkst(result!.checked_at)}
              <div>인증: {result!.auth} · 자료 수신: {result!.data}</div>
              {result!.message && <div className="muted">{result!.message}</div>}
              {result!.hint && <div className="muted">{result!.hint}</div>}
            </>
          )}
        </div>
      )}

      {confirmKw && (
        <div className="note pk-confirm" role="alertdialog" aria-label="키움 연결 확인 안내">
          <b>키움 연결 확인 전에</b>
          <div className="small">{kiwoomNote} 장중이고 수집기가 같은 키로 실행 중이면 장 마감 뒤에 확인하는 편이 안전합니다.</div>
          <div className="pk-actions"><button onClick={runCheck}>그래도 연결 확인</button><button className="ghost" onClick={() => setConfirmKw(false)}>취소</button></div>
        </div>
      )}
      {confirmDel && (
        <div className="note pk-confirm" role="alertdialog" aria-label={`${p.name} 설정 삭제 확인`}>
          <b>{p.name}: 화면에서 등록한 설정을 삭제할까요?</b>
          <div className="small">{p.delete_effect} 서버 환경변수 파일은 바뀌지 않습니다. 되돌리려면 키를 다시 입력해야 합니다.</div>
          <div className="pk-actions"><button className="pk-del-ok" onClick={del} disabled={busy === "del"}>{busy === "del" ? "삭제 중…" : "삭제"}</button><button className="ghost" onClick={() => setConfirmDel(false)}>취소</button></div>
        </div>
      )}
      {msg && <div className="note ok-text small" role="status">{msg}</div>}
      <ErrorBox error={err} what={p.name} />

      <div className="pk-check small" aria-live="polite">
        <b>마지막 연결 확인</b>{" "}
        {check ? (
          <>
            <span className={`pill pill-${OUT_CLS[check.outcome] || "info"}`}>{check.outcome_label}</span> {tkst(check.checked_at)}
            {check.stale && <span className="muted"> · 지금 설정 이전에 확인한 결과</span>}
            <div>인증: {check.auth} · 자료 수신: {check.data}</div>
            {check.message && <div className="muted">{check.message}</div>}
            {check.hint && <div className="muted">{check.hint}</div>}
          </>
        ) : <span className="muted">아직 없음</span>}
      </div>

      <details className="pk-use small">
        <summary>이 키를 쓰는 곳과 반영 상태</summary>
        <ul>{p.used_by.map((u) => <li key={u.process}><b>{u.state || ""}</b> {u.label}{u.note ? ` — ${u.note}` : ""}</li>)}</ul>
      </details>
    </Card>
  );
}

export function ProvidersPanel() {
  const st = useApi<any>("/api/ops/providers");
  const [data, setData] = useState<any>(null);
  const D = data || st.data;
  if (st.loading && !D) return <Loading />;
  if (st.error && !D) return <ErrorBox error={st.error} what="데이터 공급처 설정" onRetry={st.reload} />;
  if (!D) return null;
  if (D.locked) return <div className="note warn-text" role="status">◆ {D.reason}</div>;
  const onData = (d: any) => { setData(d); window.dispatchEvent(new Event("stockapp:providers")); };
  return (
    <div className="pk">
      {D.unified_note && <div className="note small">◆ {D.unified_note} <a href="/data/providers">데이터 관리 &gt; 데이터 공급처</a>(관리자)에서 상태·제공 데이터·이용조건까지 볼 수 있습니다.</div>}
      <div className="note small">
        우선순위: <b>① 이 화면에서 등록한 키</b> → <b>② 서버 환경변수</b>. 저장된 키 원문은 다시 보여 주지 않습니다(입력란의 ‘보기’는 지금 입력 중인 값만).
        서버 환경변수 파일은 이 화면에서 바꾸지 않습니다.
        {D.restart_needed?.length > 0
          ? <div className="warn-text"><b>◆ 재시작 필요:</b> {D.restart_needed.join(", ")} — 저장한 키를 쓰려면 직접 다시 시작하세요. {D.restart_note}</div>
          : <div>웹 서버는 저장 즉시(다음 호출부터) 새 설정을 씁니다. {D.restart_note}</div>}
        {!D.call_allowed && <div className="muted">연결 확인: {D.call_blocked_reason}</div>}
      </div>
      {!D.crypto.ready && <div className="note warn-text" role="alert">◆ {D.crypto.reason}</div>}
      <div className="pk-grid">
        {D.providers.map((p: P) => <ProviderCard key={p.id} p={p} crypto={D.crypto} onData={onData} callAllowed={D.call_allowed}
          blockedReason={D.call_blocked_reason} kiwoomNote={D.kiwoom_check_note} />)}
      </div>
    </div>
  );
}
