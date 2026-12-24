// 기법 연구소 편집기 세 가지. 모두 하나의 초안(spec)을 고친다.
// - 기본: 문장 속 입력(값·비교·기간·유지 시간만). 구조는 바꾸지 않으므로 의미가 보존된다. 표현할 수 없는 연산은 읽기 전용으로 남긴다(삭제하지 않음).
// - 고급: 조건 추가·삭제, AND/OR, 단계 순서, 무효 조건, 재시작 규칙.
// - 전문가: spec 전체 JSON. 해석에 실패하면 적용하지 않고 오류 위치를 알려준다.
import { josaOf } from "../words";
import { useEffect, useState, type ReactNode } from "react";

const CMPS: [string, string][] = [[">=", "이상"], [">", "초과"], ["<=", "이하"], ["<", "미만"], ["==", "같음"]];
export type Issue = { cond: string | null; field?: string; kind: string; reason: string; blocks: boolean };
export type IssueMap = Record<string, Issue[]>;

function clone<T>(x: T): T {
  return JSON.parse(JSON.stringify(x));
}

export function FieldErr({ id, iss }: { id?: string; iss: IssueMap }) {
  const list = id ? iss[id] : undefined;
  if (!list?.length) return null;
  return (
    <div className="fielderr" role="alert">
      {list.map((x, i) => <div key={i}><b className={x.kind === "데이터 부족" ? "warn-text" : "bad-text"}>{x.kind}</b> {x.reason}</div>)}
    </div>
  );
}

function indOf(inds: any[], name: string) {
  return inds.find((i) => i.name === name);
}
const winLabel = (ind: string) => (ind === "or_high" || ind === "or_low" || ind === "dist_or_high_pct" ? "첫 범위" : "기간");

// ------------------------------------------------------------------ 기본
export function BasicEditor({ root, inds, iss, onChange }: { root: any; inds: any[]; iss: IssueMap; onChange: (r: any) => void }) {
  return <div className="basic">{renderBasic(root, inds, iss, onChange, 0)}</div>;
}

function NumIn({ value, onCommit, label, step = "any", width = 70 }: { value: any; onCommit: (v: number) => void; label: string; step?: string; width?: number }) {
  const [t, setT] = useState(String(value ?? ""));
  useEffect(() => setT(String(value ?? "")), [value]);
  return (
    <input className="inl" type="number" step={step} value={t} aria-label={label} style={{ width }}
      onChange={(e) => { setT(e.target.value); const v = Number(e.target.value); if (e.target.value !== "" && Number.isFinite(v)) onCommit(v); }} />
  );
}

function renderBasic(n: any, inds: any[], iss: IssueMap, set: (n: any) => void, depth: number): ReactNode {
  if (!n) return null;
  if (n.op === "CMP") {
    const d = indOf(inds, n.ind);
    const w = (n.params || {}).window ?? d?.params?.window;
    return (
      <span className="sent" id={`cond-${n.id}`}>
        <b>{d?.label ?? n.ind}</b>
        {w !== undefined && n.params?.window !== undefined && <> ({winLabel(n.ind)} <NumIn value={w} step="1" width={56} label={`${n.id} 기간(분)`} onCommit={(v) => set({ ...n, params: { ...(n.params || {}), window: v } })} />분)</>}
        {" "}<NumIn value={n.value} label={`${n.id} 기준값`} onCommit={(v) => set({ ...n, value: v })} /> {n.unit ?? d?.unit}{" "}
        <select className="inl" value={n.cmp} aria-label={`${n.id} 비교`} onChange={(e) => set({ ...n, cmp: e.target.value })}>
          {CMPS.map(([c, l]) => <option key={c} value={c}>{l}</option>)}
        </select>
        <FieldErr id={n.id} iss={iss} />
      </span>
    );
  }
  if (n.op === "CROSS") {
    const d = indOf(inds, n.ind);
    const r = indOf(inds, n.ref?.ind);
    const rw = (n.ref?.params || {}).window ?? r?.params?.window;
    return (
      <span className="sent" id={`cond-${n.id}`}>
        <b>{d?.label ?? n.ind}</b>{josaOf(String(d?.label ?? n.ind), "이", "가")} <b>{r?.label ?? n.ref?.ind ?? n.ref?.value}</b>
        {rw !== undefined && (n.ref?.ind === "or_high" || n.ref?.ind === "or_low") && <> ({winLabel(n.ref.ind)} <NumIn value={rw} step="1" width={56} label={`${n.id} 기간(분)`} onCommit={(v) => set({ ...n, ref: { ...n.ref, params: { ...(n.ref.params || {}), window: v } } })} />분)</>}
        {rw !== undefined && (n.ref?.ind === "or_high" || n.ref?.ind === "or_low") ? "을" : josaOf(String(r?.label ?? n.ref?.ind ?? n.ref?.value), "을", "를")}{" "}
        <select className="inl" value={n.dir || "up"} aria-label={`${n.id} 방향`} onChange={(e) => set({ ...n, dir: e.target.value })}>
          <option value="up">아래에서 위로 넘음</option><option value="down">위에서 아래로 내려감</option>
        </select>
        <FieldErr id={n.id} iss={iss} />
      </span>
    );
  }
  if (n.op === "AND" || n.op === "OR") {
    return (
      <div className="bgroup">
        <div className="small muted">{n.op === "AND" ? "다음이 모두 맞을 때" : "다음 중 하나 이상 맞을 때"}</div>
        <ul>
          {n.args.map((a: any, i: number) => (
            <li key={(a.id || "") + i}>{renderBasic(a, inds, iss, (x) => set({ ...n, args: n.args.map((y: any, j: number) => (j === i ? x : y)) }), depth + 1)}</li>
          ))}
        </ul>
      </div>
    );
  }
  if (n.op === "THEN") {
    return (
      <div className="bgroup">
        <ol className="bsteps">
          {n.steps.map((s: any, i: number) => {
            const upd = (patch: any) => set({ ...n, steps: n.steps.map((y: any, j: number) => (j === i ? { ...y, ...patch } : y)) });
            return (
              <li key={i}>
                <div className="small"><b>{i + 1}단계</b>
                  {i > 0 && <> · 앞 단계 뒤 <NumIn value={s.within_min} step="1" width={56} label={`${i + 1}단계 제한(분)`} onCommit={(v) => upd({ within_min: v })} />분 안에</>}
                  {s.hold_min !== undefined && <> · <NumIn value={s.hold_min} step="1" width={56} label={`${i + 1}단계 유지(분)`} onCommit={(v) => upd({ hold_min: v })} />분 동안 유지</>}
                </div>
                {renderBasic(s.cond, inds, iss, (x) => upd({ cond: x }), depth + 1)}
              </li>
            );
          })}
        </ol>
        {n.invalidate && (
          <div className="binv"><span className="bad-text small">진행 중 이렇게 되면 무효</span> {renderBasic(n.invalidate, inds, iss, (x) => set({ ...n, invalidate: x }), depth + 1)}
            <span className="small muted"> → {n.reset === "stop" ? "그날은 중단" : "처음부터 다시 관찰"}</span></div>
        )}
        <FieldErr id={n.id} iss={iss} />
      </div>
    );
  }
  // NOT·HOLD·COUNT 등: 기본 문장으로 표현하지 않지만 지우지 않는다
  return (
    <div className="readonly" id={n.id ? `cond-${n.id}` : undefined}>
      <span className="small">고급 편집에서만 바꿀 수 있는 조건({n.op}) · 그대로 유지됩니다</span>
      <code className="small">{JSON.stringify(n)}</code>
      <FieldErr id={n.id} iss={iss} />
    </div>
  );
}

// ------------------------------------------------------------------ 고급
export function NodeEditor({ n, inds, iss, onChange, onRemove, depth = 0 }: { n: any; inds: any[]; iss: IssueMap; onChange: (n: any) => void; onRemove?: () => void; depth?: number }) {
  const indSel = (value: string, set: (v: string) => void, label: string) => (
    <select value={value} onChange={(e) => set(e.target.value)} aria-label={label}>
      {inds.map((i) => <option key={i.name} value={i.name}>{i.label}{i.supported ? "" : " (자료 없음)"} [{i.unit}]</option>)}
    </select>
  );
  const params = (obj: any, set: (p: any) => void, id: string) => {
    const ind = indOf(inds, obj.ind);
    const keys = Object.keys(ind?.params || {});
    return keys.map((k) => (
      <label key={k} className="small">{k === "window" ? "기간" : k === "timeframe" ? "봉" : k}
        {k === "timeframe" ? (
          <select value={(obj.params || {})[k] ?? ind.params[k]} onChange={(e) => set({ ...(obj.params || {}), [k]: e.target.value })} aria-label={`${id} 봉`}>
            <option value="1m">1분</option><option value="5m">5분</option>
          </select>
        ) : (
          <input type="number" value={(obj.params || {})[k] ?? ind.params[k]} aria-label={`${id} 기간`} onChange={(e) => set({ ...(obj.params || {}), [k]: Number(e.target.value) })} />
        )}
      </label>
    ));
  };
  if (n.op === "CMP") {
    return (
      <div className="leaf" id={`cond-${n.id}`}>
        <code>{n.id}</code>
        {indSel(n.ind, (v) => onChange({ ...n, ind: v, params: undefined }), `${n.id} 지표`)}
        {params(n, (p) => onChange({ ...n, params: p }), n.id)}
        <select value={n.cmp} onChange={(e) => onChange({ ...n, cmp: e.target.value })} aria-label="비교">{CMPS.map(([c, l]) => <option key={c} value={c}>{c} {l}</option>)}</select>
        <input type="number" step="any" value={n.value} onChange={(e) => onChange({ ...n, value: Number(e.target.value) })} aria-label="값" />
        {n.theme !== undefined && <input value={n.theme} onChange={(e) => onChange({ ...n, theme: e.target.value })} aria-label="테마" size={4} />}
        {onRemove && <button className="ghost x" onClick={onRemove} title="조건 삭제">삭제</button>}
        <FieldErr id={n.id} iss={iss} />
      </div>
    );
  }
  if (n.op === "CROSS") {
    return (
      <div className="leaf" id={`cond-${n.id}`}>
        <code>{n.id}</code>
        {indSel(n.ind, (v) => onChange({ ...n, ind: v }), `${n.id} 지표`)}
        <select value={n.dir} onChange={(e) => onChange({ ...n, dir: e.target.value })} aria-label={`${n.id} 방향`}><option value="up">상향 돌파</option><option value="down">하향 이탈</option></select>
        {indSel(n.ref.ind, (v) => onChange({ ...n, ref: { ind: v } }), `${n.id} 기준 지표`)}
        {params(n.ref, (p) => onChange({ ...n, ref: { ...n.ref, params: p } }), n.id)}
        {onRemove && <button className="ghost x" onClick={onRemove}>삭제</button>}
        <FieldErr id={n.id} iss={iss} />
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
          <button className="ghost" onClick={() => onChange({ ...n, args: [...n.args, { op: "CMP", id: newId(), ind: "rel_volume_1m", cmp: ">=", value: 2 }] })}>+ 조건</button>
          {onRemove && <button className="ghost x" onClick={onRemove}>묶음 삭제</button>}
        </div>
        {n.args.map((a: any, i: number) => (
          <NodeEditor key={(a.id || "") + i} n={a} inds={inds} iss={iss} depth={depth + 1}
            onChange={(x) => onChange({ ...n, args: n.args.map((y: any, j: number) => (j === i ? x : y)) })}
            onRemove={n.args.length > 1 ? () => onChange({ ...n, args: n.args.filter((_: any, j: number) => j !== i) }) : undefined} />
        ))}
      </div>
    );
  }
  if (n.op === "THEN") {
    const steps = n.steps;
    const mv = (i: number, d: number) => {
      const s = clone(steps);
      const [x] = s.splice(i, 1);
      s.splice(i + d, 0, x);
      if (s[0]) delete s[0].within_min; // 첫 단계에는 '앞 단계 뒤' 제한이 없다
      onChange({ ...n, steps: s });
    };
    return (
      <div className={`group d${depth}`}>
        <div className="group-h"><b>순서대로(THEN)</b>
          <label className="small">무효 후
            <select value={n.reset || "restart"} onChange={(e) => onChange({ ...n, reset: e.target.value })} aria-label="무효 후 재시작 규칙">
              <option value="restart">처음부터 다시(restart)</option><option value="stop">그날 중단(stop)</option>
            </select>
          </label>
          <button className="ghost" onClick={() => onChange({ ...n, steps: [...steps, { cond: { op: "CMP", id: newId(), ind: "change_3m", cmp: ">=", value: 0.5 }, within_min: 30 }] })}>+ 단계</button>
          {!n.invalidate && <button className="ghost" onClick={() => onChange({ ...n, invalidate: { op: "CMP", id: newId(), ind: "drawdown_pct", cmp: "<=", value: -3 } })}>+ 무효 조건</button>}
        </div>
        {steps.map((s: any, i: number) => (
          <div key={i} className="step">
            <div className="small">
              {i + 1}단계
              {i > 0 && <label> 이전 단계 후 <input type="number" aria-label={`${i + 1}단계 제한(분)`} value={s.within_min ?? ""} onChange={(e) => onChange({ ...n, steps: steps.map((y: any, j: number) => (j === i ? { ...y, within_min: e.target.value === "" ? undefined : Number(e.target.value) } : y)) })} />분 안에</label>}
              <label> 유지 <input type="number" aria-label={`${i + 1}단계 유지(분)`} value={s.hold_min ?? ""} onChange={(e) => onChange({ ...n, steps: steps.map((y: any, j: number) => (j === i ? { ...y, hold_min: e.target.value === "" ? undefined : Number(e.target.value) } : y)) })} />분</label>
              <span className="rowbtn">
                <button className="ghost" disabled={i === 0} onClick={() => mv(i, -1)} aria-label={`${i + 1}단계 위로`}>↑</button>
                <button className="ghost" disabled={i === steps.length - 1} onClick={() => mv(i, 1)} aria-label={`${i + 1}단계 아래로`}>↓</button>
                {steps.length > 2 && <button className="ghost x" onClick={() => onChange({ ...n, steps: steps.filter((_: any, j: number) => j !== i) })}>단계 삭제</button>}
              </span>
            </div>
            <NodeEditor n={s.cond} inds={inds} iss={iss} depth={depth + 1} onChange={(x) => onChange({ ...n, steps: steps.map((y: any, j: number) => (j === i ? { ...y, cond: x } : y)) })} />
          </div>
        ))}
        {n.invalidate && (
          <div className="step"><div className="small bad-text">무효 조건 <button className="ghost x" onClick={() => { const c = { ...n }; delete c.invalidate; onChange(c); }}>무효 조건 삭제</button></div>
            <NodeEditor n={n.invalidate} inds={inds} iss={iss} depth={depth + 1} onChange={(x) => onChange({ ...n, invalidate: x })} />
          </div>
        )}
        <FieldErr id={n.id} iss={iss} />
      </div>
    );
  }
  return (
    <div className="readonly" id={n.id ? `cond-${n.id}` : undefined}>
      <span className="small">이 연산({n.op})은 직접 입력(JSON) 편집에서 바꿉니다 · 그대로 유지됩니다</span>
      <code className="small">{JSON.stringify(n)}</code>
      <FieldErr id={n.id} iss={iss} />
    </div>
  );
}

let seq = 0;
function newId() {
  seq += 1;
  return `c${Date.now() % 100000}${seq}`;
}

// ------------------------------------------------------------------ 전문가
export function JsonEditor({ spec, onApply }: { spec: any; onApply: (s: any) => void }) {
  const [text, setText] = useState(() => JSON.stringify(spec, null, 2));
  const [err, setErr] = useState<string | null>(null);
  const [focused, setFocused] = useState(false);
  useEffect(() => { if (!focused) { setText(JSON.stringify(spec, null, 2)); setErr(null); } }, [spec, focused]);
  function apply() {
    try {
      const v = JSON.parse(text);
      if (!v || typeof v !== "object" || !v.root) throw new Error("spec에 root가 필요합니다");
      setErr(null);
      onApply(v);
    } catch (e: any) {
      const m = /position (\d+)/.exec(e.message || "");
      let where = "";
      if (m) {
        const pos = Number(m[1]);
        const before = text.slice(0, pos);
        where = ` (${before.split("\n").length}번째 줄)`;
      }
      setErr(`JSON 오류${where}: ${e.message}. 적용하지 않았습니다(초안은 그대로).`);
    }
  }
  return (
    <div>
      <textarea rows={18} value={text} aria-label="전략 JSON" spellCheck={false} className="json"
        onFocus={() => setFocused(true)} onBlur={() => { setFocused(false); apply(); }} onChange={(e) => setText(e.target.value)} />
      <div className="rowbtn btns"><button className="ghost" onClick={apply}>JSON 적용</button></div>
      {err && <div className="fielderr" role="alert">{err}</div>}
    </div>
  );
}

export const TEMPLATES: Record<string, any> = {
  "중복 병합: 거래 ≥2배 ∧ ≥3배": { op: "AND", id: "g", args: [{ op: "CMP", id: "a", ind: "rel_volume_1m", cmp: ">=", value: 2 }, { op: "CMP", id: "b", ind: "rel_volume_1m", cmp: ">=", value: 3 }] },
  "범위 병합: 3~10% ∧ 5~15%": { op: "AND", id: "g", args: [{ op: "CMP", id: "a", ind: "change_pct", cmp: ">=", value: 3 }, { op: "CMP", id: "b", ind: "change_pct", cmp: "<=", value: 10 }, { op: "CMP", id: "c", ind: "change_pct", cmp: ">=", value: 5 }, { op: "CMP", id: "d", ind: "change_pct", cmp: "<=", value: 15 }] },
  "충돌: 등락 >3% ∧ ≤3%": { op: "AND", id: "g", args: [{ op: "CMP", id: "a", ind: "change_pct", cmp: ">", value: 3 }, { op: "CMP", id: "b", ind: "change_pct", cmp: "<=", value: 3 }] },
  "충돌: RSI ≥70 ∧ ≤30": { op: "AND", id: "g", args: [{ op: "CMP", id: "a", ind: "rsi", cmp: ">=", value: 70 }, { op: "CMP", id: "b", ind: "rsi", cmp: "<=", value: 30 }] },
  "허용: 1분 RSI와 5분 RSI는 별개": { op: "AND", id: "g", args: [{ op: "CMP", id: "a", ind: "rsi", cmp: ">=", value: 70, params: { timeframe: "1m" } }, { op: "CMP", id: "b", ind: "rsi", cmp: "<=", value: 30, params: { timeframe: "5m" } }] },
  "허용: OR는 유지": { op: "OR", id: "g", args: [{ op: "CMP", id: "a", ind: "change_pct", cmp: ">", value: 3 }, { op: "CMP", id: "b", ind: "change_pct", cmp: "<=", value: -3 }] },
  "체결강도(실시세만) ∧ 거래 2배": { op: "AND", id: "g", args: [{ op: "CMP", id: "a", ind: "exec_strength", cmp: ">=", value: 120 }, { op: "CMP", id: "b", ind: "rel_volume_1m", cmp: ">=", value: 2 }] },
};
