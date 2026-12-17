import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { useSel } from "../ctx";
import { clearDraft, loadDraft, saveDraft } from "../draft";
import { useApi } from "../hooks";
import { AnalysisBox, Card, ErrorBox, Loading, Pill, Table } from "../ui";

const SHORT: Record<string, string> = { valid: "실행 가능", data_missing: "자료 없음", conflict: "논리 충돌", unsupported: "미지원", invalid: "형식 오류", unit_mismatch: "단위 불일치" };
const CMPS = [">=", ">", "<=", "<", "=="];

function clone<T>(x: T): T {
  return JSON.parse(JSON.stringify(x));
}

/** 조건 트리 편집기: CMP·CROSS 잎은 지표·비교·값·매개변수, AND/OR/NOT/THEN 묶음은 구조를 보여주고 잎을 추가·삭제한다. */
function NodeEditor({ n, inds, onChange, onRemove, depth = 0 }: { n: any; inds: any[]; onChange: (n: any) => void; onRemove?: () => void; depth?: number }) {
  const indSel = (value: string, set: (v: string) => void) => (
    <select value={value} onChange={(e) => set(e.target.value)} aria-label="지표">
      {inds.map((i) => <option key={i.name} value={i.name}>{i.label}{i.supported ? "" : " (자료 없음)"} [{i.unit}]</option>)}
    </select>
  );
  const params = (obj: any, set: (p: any) => void) => {
    const ind = inds.find((i) => i.name === obj.ind);
    const keys = Object.keys(ind?.params || {});
    return keys.map((k) => (
      <label key={k} className="small">{k === "window" ? "기간" : k === "timeframe" ? "봉" : k}
        {k === "timeframe" ? (
          <select value={(obj.params || {})[k] ?? ind.params[k]} onChange={(e) => set({ ...(obj.params || {}), [k]: e.target.value })}>
            <option value="1m">1분</option><option value="5m">5분</option>
          </select>
        ) : (
          <input type="number" value={(obj.params || {})[k] ?? ind.params[k]} onChange={(e) => set({ ...(obj.params || {}), [k]: Number(e.target.value) })} />
        )}
      </label>
    ));
  };
  if (n.op === "CMP") {
    return (
      <div className="leaf">
        <code>{n.id}</code>
        {indSel(n.ind, (v) => onChange({ ...n, ind: v, params: undefined }))}
        {params(n, (p) => onChange({ ...n, params: p }))}
        <select value={n.cmp} onChange={(e) => onChange({ ...n, cmp: e.target.value })} aria-label="비교">{CMPS.map((c) => <option key={c}>{c}</option>)}</select>
        <input type="number" step="any" value={n.value} onChange={(e) => onChange({ ...n, value: Number(e.target.value) })} aria-label="값" />
        {n.theme !== undefined && <input value={n.theme} onChange={(e) => onChange({ ...n, theme: e.target.value })} aria-label="테마" size={4} />}
        {onRemove && <button className="ghost x" onClick={onRemove} title="조건 삭제">삭제</button>}
      </div>
    );
  }
  if (n.op === "CROSS") {
    return (
      <div className="leaf">
        <code>{n.id}</code>
        {indSel(n.ind, (v) => onChange({ ...n, ind: v }))}
        <select value={n.dir} onChange={(e) => onChange({ ...n, dir: e.target.value })}><option value="up">상향 돌파</option><option value="down">하향 이탈</option></select>
        {indSel(n.ref.ind, (v) => onChange({ ...n, ref: { ind: v } }))}
        {params(n.ref, (p) => onChange({ ...n, ref: { ...n.ref, params: p } }))}
        {onRemove && <button className="ghost x" onClick={onRemove}>삭제</button>}
      </div>
    );
  }
  if (n.op === "AND" || n.op === "OR") {
    return (
      <div className={`group d${depth}`}>
        <div className="group-h">
          <select value={n.op} onChange={(e) => onChange({ ...n, op: e.target.value })} aria-label="묶음 종류">
            <option value="AND">모두 만족(AND)</option><option value="OR">하나 이상(OR)</option>
          </select>
          <button className="ghost" onClick={() => onChange({ ...n, args: [...n.args, { op: "CMP", id: `c${Date.now() % 100000}`, ind: "rel_volume_1m", cmp: ">=", value: 2 }] })}>+ 조건</button>
          {onRemove && <button className="ghost x" onClick={onRemove}>묶음 삭제</button>}
        </div>
        {n.args.map((a: any, i: number) => (
          <NodeEditor key={a.id + i} n={a} inds={inds} depth={depth + 1}
            onChange={(x) => onChange({ ...n, args: n.args.map((y: any, j: number) => (j === i ? x : y)) })}
            onRemove={n.args.length > 1 ? () => onChange({ ...n, args: n.args.filter((_: any, j: number) => j !== i) }) : undefined} />
        ))}
      </div>
    );
  }
  if (n.op === "THEN") {
    return (
      <div className={`group d${depth}`}>
        <div className="group-h"><b>순서대로(THEN)</b> <span className="small muted">재시작: {n.reset || "restart"}</span></div>
        {n.steps.map((s: any, i: number) => (
          <div key={i} className="step">
            <div className="small">
              {i + 1}단계
              {i > 0 && <label> 이전 단계 후 <input type="number" value={s.within_min ?? ""} onChange={(e) => onChange({ ...n, steps: n.steps.map((y: any, j: number) => (j === i ? { ...y, within_min: e.target.value === "" ? undefined : Number(e.target.value) } : y)) })} />분 안에</label>}
              <label> 유지 <input type="number" value={s.hold_min ?? ""} onChange={(e) => onChange({ ...n, steps: n.steps.map((y: any, j: number) => (j === i ? { ...y, hold_min: e.target.value === "" ? undefined : Number(e.target.value) } : y)) })} />분</label>
            </div>
            <NodeEditor n={s.cond} inds={inds} depth={depth + 1} onChange={(x) => onChange({ ...n, steps: n.steps.map((y: any, j: number) => (j === i ? { ...y, cond: x } : y)) })} />
          </div>
        ))}
        {n.invalidate && (
          <div className="step"><div className="small bad-text">무효 조건</div>
            <NodeEditor n={n.invalidate} inds={inds} depth={depth + 1} onChange={(x) => onChange({ ...n, invalidate: x })} />
          </div>
        )}
      </div>
    );
  }
  return <pre className="small">{JSON.stringify(n, null, 1)}</pre>;
}

// CLAUDE.md 회귀 예시를 그대로 시험해 볼 수 있는 틀
const TEMPLATES: Record<string, any> = {
  "중복 병합: 거래 ≥2배 ∧ ≥3배": { op: "AND", id: "g", args: [{ op: "CMP", id: "a", ind: "rel_volume_1m", cmp: ">=", value: 2 }, { op: "CMP", id: "b", ind: "rel_volume_1m", cmp: ">=", value: 3 }] },
  "범위 병합: 3~10% ∧ 5~15%": { op: "AND", id: "g", args: [{ op: "CMP", id: "a", ind: "change_pct", cmp: ">=", value: 3 }, { op: "CMP", id: "b", ind: "change_pct", cmp: "<=", value: 10 }, { op: "CMP", id: "c", ind: "change_pct", cmp: ">=", value: 5 }, { op: "CMP", id: "d", ind: "change_pct", cmp: "<=", value: 15 }] },
  "충돌: 등락 >3% ∧ ≤3%": { op: "AND", id: "g", args: [{ op: "CMP", id: "a", ind: "change_pct", cmp: ">", value: 3 }, { op: "CMP", id: "b", ind: "change_pct", cmp: "<=", value: 3 }] },
  "충돌: RSI ≥70 ∧ ≤30": { op: "AND", id: "g", args: [{ op: "CMP", id: "a", ind: "rsi", cmp: ">=", value: 70 }, { op: "CMP", id: "b", ind: "rsi", cmp: "<=", value: 30 }] },
  "허용: 1분 RSI와 5분 RSI는 별개": { op: "AND", id: "g", args: [{ op: "CMP", id: "a", ind: "rsi", cmp: ">=", value: 70, params: { timeframe: "1m" } }, { op: "CMP", id: "b", ind: "rsi", cmp: "<=", value: 30, params: { timeframe: "5m" } }] },
  "허용: OR는 유지": { op: "OR", id: "g", args: [{ op: "CMP", id: "a", ind: "change_pct", cmp: ">", value: 3 }, { op: "CMP", id: "b", ind: "change_pct", cmp: "<=", value: -3 }] },
  "자료 없음: 체결강도": { op: "AND", id: "g", args: [{ op: "CMP", id: "a", ind: "exec_strength", cmp: ">=", value: 120 }, { op: "CMP", id: "b", ind: "rel_volume_1m", cmp: ">=", value: 2 }] },
};

export function Lab() {
  const { sel, set, go } = useSel();
  const list = useApi<any[]>("/api/strategies");
  const inds = useApi<any[]>("/api/indicators");
  const sid = sel.sid || "builtin:orb_story";
  const sq = useApi<any>(`/api/strategy?sid=${encodeURIComponent(sid)}${sel.v ? `&version=${sel.v}` : ""}`);
  const S = sq.data;
  const [spec, setSpec] = useState<any>(null);
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [an, setAn] = useState<any>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [raw, setRaw] = useState(false);
  const [cmp, setCmp] = useState<any>(null);

  const [draftNote, setDraftNote] = useState<string | null>(null);
  useEffect(() => {
    if (S) {
      // 이야기 차트·이전 편집에서 남긴 초안(같은 기준 버전)이 있으면 이어서 편집
      const dr = loadDraft(S.strategy_id);
      if (dr && dr.base_version === S.version && JSON.stringify(dr.spec) !== JSON.stringify(S.spec)) {
        setSpec(clone(dr.spec));
        setDraftNote(dr.from === "story" ? "이야기 차트에서 바꾼 조건(저장 전 초안)을 불러왔습니다" : "저장하지 않은 편집 초안을 불러왔습니다");
      } else {
        setSpec(clone(S.spec));
        setDraftNote(null);
      }
      setName(S.name);
      setAn(S.analysis);
      setCmp(null);
    }
  }, [S?.strategy_id, S?.version]); // eslint-disable-line react-hooks/exhaustive-deps
  // 편집 내용은 초안으로 보존(화면 이동·새로고침에도 유지). 저장본과 같아지면 초안 삭제
  useEffect(() => {
    if (!S || !spec) return;
    if (JSON.stringify(spec) === JSON.stringify(S.spec)) {
      if (loadDraft(S.strategy_id)?.base_version === S.version) clearDraft(S.strategy_id);
    } else {
      const cur = loadDraft(S.strategy_id);
      if (!cur || JSON.stringify(cur.spec) !== JSON.stringify(spec) || cur.base_version !== S.version)
        saveDraft({ sid: S.strategy_id, base_version: S.version, spec, updated: Date.now(), from: "lab" });
    }
  }, [spec]); // eslint-disable-line react-hooks/exhaustive-deps

  const dirty = useMemo(() => S && spec && JSON.stringify(spec) !== JSON.stringify(S.spec), [S, spec]);

  useEffect(() => {
    if (!spec) return;
    const id = window.setTimeout(() => {
      api<any>("/api/analyze", { method: "POST", body: { spec } }).then((r) => setAn(r.data)).catch((e) => setAn({ label: "형식 오류", errors: [e.message] }));
    }, 250);
    return () => window.clearTimeout(id);
  }, [spec]);

  async function saveVersion() {
    try {
      const r = await api<any>("/api/strategy/version", { method: "POST", body: { sid, spec, base_version: latest(), note } });
      setMsg({ ok: true, text: r.data.unchanged ? "바뀐 내용이 없어 새 버전을 만들지 않았습니다" : `새 버전 v${r.data.version} 저장` });
      clearDraft(sid);
      set({ v: String(r.data.version) });
      list.reload();
      sq.reload();
    } catch (e: any) {
      setMsg({ ok: false, text: e.message });
    }
  }
  async function saveAs() {
    try {
      const r = await api<any>("/api/strategy", { method: "POST", body: { name: name.startsWith("builtin") ? name : `${name} (내 수정)`, spec, note } });
      setMsg({ ok: true, text: `새 전략 ${r.data.strategy_id} v1 저장` });
      clearDraft(sid);
      list.reload();
      set({ sid: r.data.strategy_id, v: "1" });
    } catch (e: any) {
      setMsg({ ok: false, text: e.message });
    }
  }
  async function restore(v: number) {
    const r = await api<any>("/api/strategy/restore", { method: "POST", body: { sid, version: v } });
    setMsg({ ok: true, text: `v${v}를 복원해 새 버전 v${r.data.version} 생성` });
    set({ v: String(r.data.version) });
    list.reload();
  }
  async function compare(a: number, b: number) {
    const r = await api<any>(`/api/strategy/compare?sid=${encodeURIComponent(sid)}&a=${a}&b=${b}`);
    setCmp(r.data);
  }
  function latest(): number {
    return Math.max(...(S?.versions || [{ version: S?.version || 1 }]).map((v: any) => v.version));
  }

  const runnable = an?.status === "valid";
  return (
    <div className="grid g-side-left">
      <div className="col side">
        <Card title="전략 목록" sub="기본 제공 13개(실험용 설정) + 내 전략">
          {list.error && <ErrorBox error={list.error} />}
          <ul className="picker">
            {(list.data || []).map((s: any) => (
              <li key={s.strategy_id}>
                <button className={s.strategy_id === sid ? "on" : ""} onClick={() => set({ sid: s.strategy_id, v: undefined })}>
                  <span>{s.name} <span className="muted small">v{s.latest}</span></span> <Pill s={SHORT[s.status] || s.label} title={s.label} />
                </button>
              </li>
            ))}
          </ul>
        </Card>
      </div>
      <div className="col">
        {sq.error && <ErrorBox error={sq.error} what="전략" />}
        {!S && !sq.error && <Loading />}
        {S && spec && (
          <>
            <Card title={<>{S.name} <span className="muted small">{S.strategy_id} · v{S.version}{S.version !== latest() ? ` (최신 v${latest()})` : ""}</span></>}
              sub={spec.description}
              right={<label className="small">시험용 예시
                <select value="" onChange={(e) => e.target.value && setSpec({ ...spec, root: clone(TEMPLATES[e.target.value]) })}>
                  <option value="">고르기…</option>
                  {Object.keys(TEMPLATES).map((k) => <option key={k}>{k}</option>)}
                </select></label>}>
              <div className="editor">
                {raw ? (
                  <textarea rows={16} defaultValue={JSON.stringify(spec.root, null, 2)} aria-label="조건 JSON"
                    onBlur={(e) => { try { setSpec({ ...spec, root: JSON.parse(e.target.value) }); } catch { setAn({ label: "형식 오류", errors: ["JSON 해석 실패"] }); } }} />
                ) : (
                  <NodeEditor n={spec.root} inds={inds.data || []} onChange={(root) => setSpec({ ...spec, root })} />
                )}
                <button className="ghost small" onClick={() => setRaw(!raw)}>{raw ? "구조 편집" : "JSON 직접 편집"}</button>
              </div>
              <div className="exitrow">
                청산(실험 가정): 손절 <input type="number" step={0.1} value={spec.exit?.stop_pct ?? ""} onChange={(e) => setSpec({ ...spec, exit: { ...spec.exit, stop_pct: Number(e.target.value) } })} />%
                · 목표 <input type="number" step={0.1} value={spec.exit?.target_pct ?? ""} onChange={(e) => setSpec({ ...spec, exit: { ...spec.exit, target_pct: Number(e.target.value) } })} />%
                · 시간 <input type="number" value={spec.exit?.time_exit_min ?? ""} onChange={(e) => setSpec({ ...spec, exit: { ...spec.exit, time_exit_min: Number(e.target.value) } })} />분
              </div>
              {draftNote && dirty && <div className="notice notice-warn" role="status">{draftNote}</div>}
              <AnalysisBox an={an} />
              <div className="actions">
                <input placeholder="변경 메모" value={note} onChange={(e) => setNote(e.target.value)} />
                <button onClick={saveVersion} disabled={!dirty || S.strategy_id.startsWith("builtin:")} title={S.strategy_id.startsWith("builtin:") ? "기본 제공 전략은 '새 전략으로 저장'을 쓰세요" : ""}>새 버전 저장</button>
                <button className="ghost" onClick={saveAs}>새 전략으로 저장</button>
                <button className="ghost" onClick={() => { setSpec(clone(S.spec)); clearDraft(sid); setDraftNote(null); }} disabled={!dirty}>저장한 버전으로 되돌리기</button>
                <button className="ghost" onClick={() => go("/story", { sid, v: String(S.version) }, { from: "기법 연구소" })}>차트로 확인</button>
                <button className="ghost" disabled={!runnable || dirty} onClick={() => go("/experiment", { sid, v: String(S.version) })}
                  title={dirty ? "먼저 저장" : runnable ? "" : "실행 차단 상태"}>가상 실험으로</button>
                <button className="ghost" disabled={!runnable || dirty} onClick={() => go("/batch", { sid, v: String(S.version) })}>일괄 검증으로</button>
              </div>
              {msg && <div className={msg.ok ? "note ok-text" : "errorbox"}>{msg.text}</div>}
              {!runnable && <div className="note bad-text">이 조합은 실행이 차단됩니다: {an?.label}. 실험·관찰·일괄 검증에 쓸 수 없습니다.</div>}
            </Card>
            <Card title="버전" sub="버전은 바뀌지 않습니다. 복원하면 옛 내용으로 새 버전을 만듭니다">
              <Table rowKey={(r) => String(r.version)} selected={String(S.version)} cols={[
                { k: "version", h: "버전", r: (r) => `v${r.version}` },
                { k: "status", h: "검증", r: (r) => <Pill s={r.status === "valid" ? "실행 가능" : r.status} /> },
                { k: "note", h: "메모" },
                { k: "p", h: "이전", r: (r) => (r.parent_version ? `v${r.parent_version}` : "—") },
                { k: "h", h: "해시", r: (r) => <code className="small">{r.spec_hash.slice(0, 8)}</code> },
                { k: "a", h: "", r: (r) => (
                  <span className="rowbtn">
                    <button className="ghost" onClick={() => set({ v: String(r.version) })}>열기</button>
                    {r.version !== latest() && <button className="ghost" onClick={() => restore(r.version)}>복원</button>}
                    {r.version !== S.version && <button className="ghost" onClick={() => compare(Math.min(r.version, S.version), Math.max(r.version, S.version))}>비교</button>}
                  </span>
                ) },
              ]} rows={S.versions} />
              {cmp && (
                <div className="compare">
                  <b>v{cmp.a.version} ↔ v{cmp.b.version}</b> {cmp.same && "(내용 같음)"}
                  <ul>
                    {cmp.conditions.map((c: any) => <li key={c.id}><b>{c.change}</b> {c.id}: {c.a || "—"} → {c.b || "—"}</li>)}
                    {Object.entries(cmp.exit).map(([k, v]: any) => <li key={k}>청산 {k}: {String(v[0])} → {String(v[1])}</li>)}
                  </ul>
                </div>
              )}
            </Card>
          </>
        )}
      </div>
    </div>
  );
}
