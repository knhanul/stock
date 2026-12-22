// AI 관리(/data/ai, 관리자, STOCK-12). 이 화면은 AI 를 직접 부르지 않는다. 작업을 대기열에 넣고, 누니맥 연동 프로그램이 가져가 처리한 결과를 본다.
import { useState } from "react";
import { api, type Json } from "../api";
import { useApi } from "../hooks";
import { Card, ErrorBox, KV, Loading, Pill, Stat, Table } from "../ui";

const at = (ts: number | null | undefined) => (ts ? new Date(ts * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "없음");
const today = () => new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" });
const WHY: Record<string, string> = {
  same_task: "같은 조건의 작업이 이미 대기 중입니다.", reused: "이미 조사한 결과가 있어 그대로 씁니다. 새로 조사하려면 '저장된 결과가 있어도 다시 조사'를 켜세요.",
};

export function DataAi() {
  const ov = useApi<Json>("/api/data/ai/overview");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const [msg, setMsg] = useState("");
  const [f, setF] = useState({ kind: "HISTORICAL_EVENT", date: "", force: false });
  const [pre, setPre] = useState<Json>(null);
  const [res, setRes] = useState<Json>(null);
  const [cfg, setCfg] = useState<Record<string, string | boolean>>({});
  const d = ov.data;

  const go = async (path: string, body: Json | undefined, done?: (x: Json) => void) => {
    setBusy(true); setErr(null); setMsg("");
    try {
      const r = await api<Json>(path, { method: body === undefined ? "GET" : "POST", body });
      done?.(r.data);
      if (body !== undefined) ov.reload();
    } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };
  if (!d) return ov.error ? <ErrorBox error={ov.error} what="AI 관리" onRetry={ov.reload} /> : <Loading />;
  const kinds = d.kinds.filter((k: Json) => k.mode === "research" && k.id !== "EVENT_BACKGROUND");
  const body = { kind: f.kind, date: f.date || today(), force: f.force };
  const openResult = (rid: string) => go(`/api/data/ai/results/${rid}`, undefined, setRes);
  const saveCfg = () => {
    const out: Json = {};
    for (const s of d.cfg_spec) if (cfg[s.key] !== undefined && cfg[s.key] !== "") out[s.key] = s.bool ? cfg[s.key] : Number(cfg[s.key]);
    go("/api/data/ai/settings", out, () => { setCfg({}); setMsg("설정을 저장했습니다."); });
  };

  return (
    <div className="data-home ai-admin">
      <ErrorBox error={err} what="AI 관리" />
      {msg && <div className="notice notice-ok" role="status">{msg}</div>}
      <Card title="조사 에이전트 연결 상태" sub="누니맥이 이 서버로 작업을 가지러 옵니다. 서버가 맥북에 접속하지 않습니다"
        right={<button className="ghost small-btn" onClick={ov.reload} disabled={ov.loading}>다시 읽기</button>}>
        {!d.token_ready && <div className="notice notice-warn">연동 토큰이 없습니다. 서버 환경변수 <code>{d.token_env}</code>에 24자 이상 값을 넣고 웹을 다시 시작해야 누니맥이 접속할 수 있습니다.</div>}
        {d.agent_error && <div className="notice notice-bad">{d.agent_error}. 고칠 때까지 작업을 보내지 않습니다.</div>}
        {!d.agent_error && d.client.agent_mismatch && <div className="notice notice-bad">누니맥이 허용한 에이전트(<code>{d.client.agent}</code>)와 서버 설정(<code>{d.agent}</code>)이 달라 작업을 보내지 않습니다.</div>}
        <div className="stats">
          <Stat label="연결" value={d.online ? "연결됨" : "연결 대기"} sub={d.client.client ? `${d.client.client}, 에이전트 ${d.agent}` : "아직 접속한 적 없음"} />
          <Stat label="최근 작업 확인" value={at(d.client.last_poll)} />
          <Stat label="마지막 정상 응답" value={at(d.client.last_ok)} />
          <Stat label="오늘 AI 요청" value={`${d.used_today} / ${d.cfg.daily_max}`} sub="재시도 포함" />
          <Stat label="대기 · 처리 중" value={`${d.counts.queued} · ${d.counts.running}`} />
          <Stat label="완료 · 실패" value={`${d.counts.done} · ${d.counts.failed}`} />
          <Stat label="저장된 사건" value={d.events} sub={d.unsynced ? `NAS 로 옮길 행 ${d.unsynced}개` : "모두 NAS 에 보관됨"} />
        </div>
        {!d.online && <p className="muted small">연결이 없어도 화면은 저장된 사건과 프로그램이 만든 문장으로 동작합니다. 작업은 대기열에 남아 있다가 연결되면 처리됩니다.</p>}
      </Card>

      <Card title="조사 요청" sub="날짜와 시장·분야 분류만 외부로 나갑니다. 시세와 계산 결과는 보내지 않습니다">
        <div className="filters">
          <label>종류 <select value={f.kind} onChange={(e) => { setF({ ...f, kind: e.target.value }); setPre(null); }}>{kinds.map((k: Json) => <option key={k.id} value={k.id}>{k.name}</option>)}</select></label>
          <label>날짜 <input type="date" value={f.date} max={today()} onChange={(e) => { setF({ ...f, date: e.target.value }); setPre(null); }} /></label>
          <label><input type="checkbox" checked={f.force} onChange={(e) => setF({ ...f, force: e.target.checked })} /> 저장된 결과가 있어도 다시 조사</label>
          <button className="ghost" disabled={busy} onClick={() => go("/api/data/ai/preview", body, setPre)}>보낼 내용 미리보기</button>
          <button className="primary" disabled={busy} onClick={() => go("/api/data/ai/tasks", body, (x) => setMsg(x.created ? "조사 작업을 대기열에 넣었습니다." : WHY[x.why] || "작업을 만들지 않았습니다."))}>대기열에 넣기</button>
        </div>
        <p className="muted small">다시 조사해도 이전 결과는 지워지지 않습니다.</p>
        {pre && <details className="more" open><summary>{pre.name}: 에이전트에 보낼 글 전체</summary><pre className="ai-msg">{pre.message}</pre></details>}
      </Card>

      <Card title="작업 목록" sub="최근 50개">
        <Table rows={d.tasks} rowKey={(t) => String(t.task_id)} empty="아직 만든 작업이 없습니다." cols={[
          { k: "name", h: "종류" }, { k: "date", h: "대상 날짜", r: (t) => t.date || "—" }, { k: "label", h: "상태", r: (t) => <Pill s={t.label} /> },
          { k: "try", h: "시도", num: true, r: (t) => `${t.attempts}/${t.max_attempts}` }, { k: "at", h: "만든 때", r: (t) => at(t.created_at) }, { k: "fin", h: "끝난 때", r: (t) => (t.finished_at ? at(t.finished_at) : "—") },
          { k: "why", h: "사유", r: (t) => <span className="small">{t.reason || ""}</span> },
          { k: "act", h: "", r: (t) => <span className="actions">
            {t.result_id && <button className="ghost small-btn" disabled={busy} onClick={() => openResult(t.result_id)}>결과 보기</button>}
            {!t.finished_at && <button className="ghost small-btn" disabled={busy} onClick={() => go(`/api/data/ai/tasks/${t.task_id}/cancel`, {})}>취소</button>}
            {t.finished_at && !t.result_id && <button className="ghost small-btn" disabled={busy} onClick={() => go(`/api/data/ai/tasks/${t.task_id}/retry`, {})}>다시 시도</button>}</span> }]} />
      </Card>

      {res && <Card title={`결과 ${res.result_id}`} sub={<>{at(res.created_at)} · <Pill s={res.label} /></>} right={<button className="ghost small-btn" onClick={() => setRes(null)}>닫기</button>}>
        {res.payload.no_clear_cause && <p>시장 움직임을 설명할 뚜렷한 사건을 찾지 못했다는 결과입니다.</p>}
        {(res.payload.dropped || []).length > 0 && <p className="muted small">검사에서 뺀 사건 {res.payload.dropped.length}개: {res.payload.dropped.join(", ")}</p>}
        {res.payload.lines && <><h4>{res.payload.title}</h4>{res.payload.lines.map((x: string) => <p key={x}>{x}</p>)}</>}
        {res.events.map((e: Json) => (
          <div key={e.event_id} className="ai-ev">
            <h4>{e.occurred_date} {e.title} <Pill s={e.evidence_label} /></h4>
            <KV items={[["사실", e.facts], ["배경", e.background || "—"], ["해석", e.interpretation || "—"], ["불확실한 점", e.uncertain || "—"]]} />
            <Table rows={e.sources} rowKey={(s) => s.url_hash} empty="출처 없음" cols={[
              { k: "t", h: "출처", r: (s) => <a href={s.url} target="_blank" rel="noopener noreferrer nofollow">{s.title || s.host}</a> }, { k: "p", h: "기관", r: (s) => s.publisher || s.host },
              { k: "c", h: "주소 확인", r: (s) => s.check_label },
              { k: "a", h: "", r: (s) => ["opened", "admin"].includes(s.check_state) ? null : <button className="ghost small-btn" disabled={busy}
                onClick={() => go(`/api/data/ai/events/${e.event_id}/review`, { source: s.url_hash, ok: true }, () => openResult(res.result_id))}>직접 확인함</button> }]} />
            <div className="actions">
              {([["confirmed", "맞는 사건으로 확정"], ["hidden", "화면에서 숨기기"], ["none", "검토 전으로"]] as [string, string][]).filter(([k]) => k !== e.review_state).map(([k, l]) => (
                <button key={k} className="ghost small-btn" disabled={busy} onClick={() => go(`/api/data/ai/events/${e.event_id}/review`, { state: k }, () => openResult(res.result_id))}>{l}</button>))}
            </div>
          </div>
        ))}
      </Card>}

      <Card title="자동 조사와 한도" sub="비워 둔 항목은 바뀌지 않습니다">
        <div className="ai-cfg">
          {d.cfg_spec.map((s: Json) => (
            <label key={s.key}>{s.bool
              ? <input type="checkbox" checked={(cfg[s.key] as boolean | undefined) ?? d.cfg[s.key]} onChange={(e) => setCfg({ ...cfg, [s.key]: e.target.checked })} />
              : <input type="number" min={s.min} max={s.max} placeholder={String(d.cfg[s.key])} value={(cfg[s.key] as string | undefined) ?? ""} onChange={(e) => setCfg({ ...cfg, [s.key]: e.target.value })} />}
              <span>{s.name}</span></label>
          ))}
        </div>
        <button disabled={busy || Object.keys(cfg).length === 0} onClick={saveCfg}>설정 저장</button>
      </Card>
    </div>
  );
}
