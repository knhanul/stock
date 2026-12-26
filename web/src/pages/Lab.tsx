// 기법 연구소: 기법 안내(목적·쉬운 설명·성립/무효 예시·필요 자료·차트로 배우기) → 편집(기본·고급·전문가, 하나의 초안) →
// 실시간 요약·문제 위치·같은 시점 차트 미리보기 → 변경표 확인 후 저장(기본 전략은 복사, 사용자 전략은 새 버전 또는 복사) → 실험·일괄 검증·관찰.
// 초안은 차트와 공유하며 화면 이동·새로고침·동시 편집 충돌에도 보존된다.
import { josa } from "../words";
import { ConceptButton } from "../learn/Concept";
import { TechIntro } from "../learn/TechIntro";
import { techGuide } from "../learn/techguide";
import type { ConceptKey } from "../learn/registry";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { StoryChart } from "../Chart";
import { useSel } from "../ctx";
import { clearDraft, loadDraft, saveDraft } from "../draft";
import { useApi, useGuest, useMeta, useViewState } from "../hooks";
import { AnalysisBox, Card, Empty, ErrorBox, GuestNote, Loading, Pill, Table } from "../ui";
import { BasicEditor, JsonEditor, NodeEditor, TEMPLATES, type Issue, type IssueMap } from "./LabEditors";

export const SHORT: Record<string, string> = { valid: "실행 가능", data_missing: "자료 없음", conflict: "논리 충돌", unsupported: "미지원", invalid: "형식 오류", unit_mismatch: "단위 불일치" };
type Level = "basic" | "advanced" | "expert";
const LEVELS: [Level, string][] = [["basic", "기본(문장)"], ["advanced", "고급(구조)"], ["expert", "직접 입력(JSON)"]];

function clone<T>(x: T): T {
  return JSON.parse(JSON.stringify(x));
}

/** 기법 연구소의 편집 상태·저장. 휴대폰 화면(m/MLab)과 같이 쓴다 */
export function useLab() {
  const guest = useGuest();
  const { sel, set, go, timeParams } = useSel();
  const list = useApi<any[]>("/api/strategies");
  const inds = useApi<any[]>("/api/indicators");
  const sid = sel.sid || "builtin:orb_story";
  const sq = useApi<any>(`/api/strategy?sid=${encodeURIComponent(sid)}${sel.v ? `&version=${sel.v}` : ""}`);
  const S = sq.data;
  const gq = useApi<any>(`/api/lab/guide?sid=${encodeURIComponent(sid)}${sel.v ? `&version=${sel.v}` : ""}`);
  const [view, setView] = useViewState<{ level: Level }>("lab", { level: "basic" });
  const [spec, setSpec] = useState<any>(null);
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [chk, setChk] = useState<any>(null);
  const [diff, setDiff] = useState<any[] | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string; conflict?: boolean } | null>(null);
  const [saved, setSaved] = useState<{ sid: string; v: number } | null>(null);
  const [cmp, setCmp] = useState<any>(null);
  const [draftNote, setDraftNote] = useState<string | null>(null);

  useEffect(() => {
    if (!S) return;
    const dr = loadDraft(S.strategy_id);
    if (dr && dr.base_version === S.version && JSON.stringify(dr.spec) !== JSON.stringify(S.spec)) {
      setSpec(clone(dr.spec));
      setDraftNote(dr.from === "story" ? "종목 장면 차트에서 바꾼 조건(저장 전 초안)을 불러왔습니다" : "저장하지 않은 편집 초안을 불러왔습니다");
    } else {
      setSpec(clone(S.spec));
      setDraftNote(null);
    }
    setName(S.name);
    setCmp(null);
    setSaved(null);
  }, [S?.strategy_id, S?.version]); // eslint-disable-line react-hooks/exhaustive-deps

  const dirty = useMemo(() => !!S && !!spec && JSON.stringify(spec) !== JSON.stringify(S.spec), [S, spec]);
  // 초안 보존(화면 이동·새로고침·저장 실패에도 유지)
  useEffect(() => {
    if (!S || !spec) return;
    if (!dirty) {
      if (loadDraft(S.strategy_id)?.base_version === S.version) clearDraft(S.strategy_id);
    } else {
      const cur = loadDraft(S.strategy_id);
      if (!cur || JSON.stringify(cur.spec) !== JSON.stringify(spec) || cur.base_version !== S.version)
        saveDraft({ sid: S.strategy_id, base_version: S.version, spec, updated: Date.now(), from: "lab" });
    }
  }, [spec]); // eslint-disable-line react-hooks/exhaustive-deps

  // 실시간 검사(요약·문제 위치·바로 바꿀 값)와 변경표
  useEffect(() => {
    if (!spec) return;
    const id = window.setTimeout(() => {
      api<any>("/api/lab/check", { method: "POST", body: { spec } }).then((r) => setChk(r.data)).catch((e) => setChk({ analysis: { label: "형식 오류" }, issues: [{ cond: null, kind: "형식 오류", reason: e.message, blocks: true }], summary: [] }));
      if (S && dirty) api<any>("/api/lab/diff", { method: "POST", body: { sid: S.strategy_id, base_version: S.version, spec } }).then((r) => setDiff(r.data.rows)).catch(() => setDiff(null));
      else setDiff(null);
    }, 200);
    return () => window.clearTimeout(id);
  }, [spec]); // eslint-disable-line react-hooks/exhaustive-deps

  const iss: IssueMap = useMemo(() => {
    const m: IssueMap = {};
    for (const x of (chk?.issues || []) as Issue[]) if (x.cond) (m[x.cond] ||= []).push(x);
    return m;
  }, [chk]);
  const blocking: Issue[] = (chk?.issues || []).filter((x: Issue) => x.blocks);
  const runnable = !!chk?.runnable;
  const builtin = !!S?.strategy_id?.startsWith("builtin:");
  const latest = S ? Math.max(...(S.versions || [{ version: S.version }]).map((v: any) => v.version)) : 0;

  async function saveVersion() {
    try {
      const r = await api<any>("/api/strategy/version", { method: "POST", body: { sid, spec, base_version: S.version, note } });
      clearDraft(sid);
      setMsg({ ok: true, text: r.data.unchanged ? "바뀐 내용이 없어 새 버전을 만들지 않았습니다" : `새 버전 v${josa(String(r.data.version), "을", "를")} 저장했습니다` });
      setSaved({ sid, v: r.data.version });
      set({ v: String(r.data.version) });
      list.reload();
      sq.reload();
    } catch (e: any) {
      // 동시 편집 충돌: 초안은 그대로 남긴다
      setMsg({ ok: false, conflict: e.status === 409, text: e.status === 409 ? `${e.message}. 편집한 초안은 이 브라우저에 그대로 보관했습니다.` : e.message });
    }
  }
  async function saveAs() {
    try {
      const nm = name.trim() && name !== S.name ? name.trim() : `${S.name} (내 수정)`;
      const r = await api<any>("/api/strategy", { method: "POST", body: { name: nm, spec, note } });
      clearDraft(sid);
      setMsg({ ok: true, text: `새 전략 '${nm}' v1을 저장했습니다` });
      setSaved({ sid: r.data.strategy_id, v: 1 });
      list.reload();
      set({ sid: r.data.strategy_id, v: "1" });
    } catch (e: any) {
      setMsg({ ok: false, text: e.message });
    }
  }
  async function restore(v: number) {
    const r = await api<any>("/api/strategy/restore", { method: "POST", body: { sid, version: v } });
    setMsg({ ok: true, text: `v${v}의 내용으로 새 버전 v${josa(String(r.data.version), "을", "를")} 만들었습니다` });
    set({ v: String(r.data.version) });
    list.reload();
  }
  async function compare(a: number, b: number) {
    const r = await api<any>(`/api/strategy/compare?sid=${encodeURIComponent(sid)}&a=${a}&b=${b}`);
    setCmp(r.data);
  }
  function revert() {
    setSpec(clone(S.spec));
    clearDraft(sid);
    setDraftNote(null);
  }
  function jump(cond: string | null) {
    if (!cond) return;
    const el = document.getElementById(`cond-${cond}`);
    if (!el) return;
    el.scrollIntoView({ block: "center" });
    (el.querySelector("input, select") as HTMLElement | null)?.focus();
  }

  const G = gq.data;
  return { guest, sel, set, go, timeParams, list, inds, sid, sq, S, gq, G, view, setView, spec, setSpec, name, setName, note, setNote, chk, diff, msg, saved, cmp, draftNote, dirty, iss, blocking, runnable, builtin, latest, saveVersion, saveAs, restore, compare, revert, jump };
}
type X = ReturnType<typeof useLab>;

export function LabGuide({ x: { S, G, gq, latest, builtin, dirty, go, sid } }: { x: X }) {
  return (
    <Card className="hero" title={<>{S.name} <span className="muted small">v{S.version}{S.version !== latest ? ` (최신 v${latest})` : ""}{builtin ? " · 기본 제공" : " · 내 전략"}</span></>}
      sub={G?.no_returns}>
      {G ? (
        <div className="guide">
          <p className="lede">{G.purpose}</p>
          <TechIntro key={S.strategy_id} sid={S.strategy_id} version={S.version} text={`${S.name} ${JSON.stringify(S.spec)}`} summary={G.summary || []} />
          {dirty && <p className="small muted">위 설명은 저장된 v{S.version} 기준입니다. 지금 고친 조건은 '이 초안은 이렇게 동작합니다'에서 확인하세요.</p>}
          <dl className="kv2">
            {G.ok_example && <><dt>성립 예시</dt><dd className="ok-text">{G.ok_example}</dd></>}
            {G.bad_example && <><dt>무효 예시</dt><dd className="bad-text">{G.bad_example}</dd></>}
            <dt>필요 자료</dt><dd>{G.needs.join(", ") || "—"}</dd>
          </dl>
          <button onClick={() => go("/story", { sid, v: String(S.version) }, { from: "기법 연구소" })}>차트로 배우기</button>
        </div>
      ) : gq.error ? <ErrorBox error={gq.error} what="기법 안내" /> : <Loading />}
    </Card>
  );
}

export function LabEdit({ x: { view, setView, spec, setSpec, inds, iss, draftNote, dirty, blocking, jump } }: { x: X }) {
  return (
    <Card title="조건 편집" sub="세 편집 방식은 같은 초안을 고칩니다. 표현할 수 없는 조건은 지우지 않고 그대로 둡니다"
      right={view.level === "advanced" && <label className="small">시험용 예시
        <select value="" onChange={(e) => e.target.value && setSpec({ ...spec, root: clone(TEMPLATES[e.target.value]) })}>
          <option value="">고르기…</option>
          {Object.keys(TEMPLATES).map((k) => <option key={k}>{k}</option>)}
        </select></label>}>
      <div className="tabs" role="tablist" aria-label="편집 수준">
        {LEVELS.map(([v, l]) => (
          <button key={v} role="tab" aria-selected={view.level === v} className={view.level === v ? "on" : ""} onClick={() => setView({ level: v })}>{l}</button>
        ))}
      </div>
      {draftNote && dirty && <div className="notice notice-warn" role="status">{draftNote}</div>}
      <div className="editor">
        {view.level === "basic" && <BasicEditor root={spec.root} inds={inds.data || []} iss={iss} onChange={(root) => setSpec({ ...spec, root })} />}
        {view.level === "advanced" && <NodeEditor n={spec.root} inds={inds.data || []} iss={iss} onChange={(root) => setSpec({ ...spec, root })} />}
        {view.level === "expert" && <JsonEditor spec={spec} onApply={(s) => setSpec(s)} />}
      </div>
      {view.level !== "expert" && (
        <div className="exitrow" id="lab-exit">
          가상 실험 청산 가정 <ConceptButton k="payoff" />: 손절 <input type="number" step={0.1} aria-label="손절(%)" value={spec.exit?.stop_pct ?? ""} onChange={(e) => setSpec({ ...spec, exit: { ...spec.exit, stop_pct: Number(e.target.value) } })} />%
          · 목표 <input type="number" step={0.1} aria-label="목표(%)" value={spec.exit?.target_pct ?? ""} onChange={(e) => setSpec({ ...spec, exit: { ...spec.exit, target_pct: Number(e.target.value) } })} />%
          · 시간 <input type="number" aria-label="시간 청산(분)" value={spec.exit?.time_exit_min ?? ""} onChange={(e) => setSpec({ ...spec, exit: { ...spec.exit, time_exit_min: Number(e.target.value) } })} />분
        </div>
      )}
      {blocking.length > 0 && (
        <div className="notice notice-bad issues" role="alert">
          <b>실행이 차단됩니다</b> — 실험·관찰·일괄 검증에 쓸 수 없습니다.
          <ul className="plain">
            {blocking.map((x, i) => (
              <li key={i}><b>{x.kind}</b>{x.cond ? ` (${x.cond})` : ""}: {x.reason} {x.cond && <button className="link" onClick={() => jump(x.cond)}>위치로 이동</button>}</li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}

export function LabSave({ x }: { x: X }) {
  const { guest, builtin, dirty, diff, S, note, setNote, name, setName, saveVersion, saveAs, revert, msg, set, sq, latest, runnable, blocking, saved, go, sid } = x;
  return (
    <Card title="저장" sub={builtin ? "기본 제공 전략은 바꾸지 않고 복사해서 저장합니다" : "새 버전으로 저장하거나 복사해서 새 전략을 만듭니다"}>
      {guest && <GuestNote>로그인 없이 보기에서는 고친 조건을 저장할 수 없어요(조건 검사·종목 장면 차트 미리보기는 됩니다).</GuestNote>}
      {dirty ? (
        diff && diff.length ? (
          <Table caption="변경표" cols={[{ k: "what", h: "항목" }, { k: "change", h: "변경" }, { k: "before", h: `저장본 v${S.version}` }, { k: "after", h: "초안" }]} rows={diff} />
        ) : <p className="small muted">변경표를 만드는 중…</p>
      ) : <p className="small muted">저장본과 같습니다.</p>}
      <div className="actions">
        <input placeholder="변경 메모" value={note} onChange={(e) => setNote(e.target.value)} aria-label="변경 메모" />
        {!builtin && <button onClick={saveVersion} disabled={!dirty || guest}>새 버전 저장(v{latest + 1})</button>}
        <label className="small">새 전략 이름 <input value={name} onChange={(e) => setName(e.target.value)} aria-label="새 전략 이름" /></label>
        <button className={builtin ? "" : "ghost"} onClick={saveAs} disabled={guest}>{builtin ? "복사해서 내 전략으로 저장" : "복사해서 새 전략"}</button>
        <button className="ghost" onClick={revert} disabled={!dirty}>저장한 버전으로 되돌리기</button>
      </div>
      {msg && (
        <div className={msg.ok ? "notice notice-ok" : "notice notice-bad"} role="status">{msg.text}
          {msg.conflict && <button className="ghost" onClick={() => { set({ v: String(latest) }); sq.reload(); }}>최신 버전 열기</button>}
        </div>
      )}
      <div className="actions">
        <span className="small muted">{dirty ? "저장한 뒤 실행할 수 있습니다" : runnable ? "이 버전으로:" : `실행할 수 없습니다: ${blocking[0]?.reason || "조건 검사를 마치지 못했습니다"}`}</span>
        <button className={saved ? "" : "ghost"} disabled={!runnable || dirty} onClick={() => go("/experiment", { sid, v: String(S.version) }, { from: "기법 연구소" })}>가상 실험</button>
        <button className="ghost" disabled={!runnable || dirty} onClick={() => go("/batch", { sid, v: String(S.version) }, { from: "기법 연구소" })}>일괄 검증</button>
        <button className="ghost" disabled={!runnable || dirty} onClick={() => go("/symbol", { sid, v: String(S.version) }, { from: "기법 연구소" })}>종목에 관찰 등록</button>
        <button className="ghost" onClick={() => go("/story", { sid, v: String(S.version) }, { from: "기법 연구소" })}>차트로 확인</button>
      </div>
    </Card>
  );
}

export function LabVersions({ x: { S, latest, guest, set, restore, compare, cmp } }: { x: X }) {
  return (
    <Card id="lab-versions" title="버전" sub="버전은 바뀌지 않습니다. 복원하면 옛 내용으로 새 버전을 만듭니다">
      <Table caption="버전 목록" rowKey={(r) => String(r.version)} selected={String(S.version)} cols={[
        { k: "version", h: "버전", r: (r) => `v${r.version}` },
        { k: "status", h: "검증", r: (r) => <Pill s={r.status === "valid" ? "실행 가능" : SHORT[r.status] || r.status} /> },
        { k: "note", h: "메모" },
        { k: "p", h: "이전", r: (r) => (r.parent_version ? `v${r.parent_version}` : "—") },
        { k: "a", h: "", r: (r) => (
          <span className="rowbtn">
            <button className="ghost" onClick={() => set({ v: String(r.version) })}>열기</button>
            {r.version !== latest && <button className="ghost" onClick={() => restore(r.version)} disabled={guest}>복원</button>}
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
  );
}

export function Lab() {
  const x = useLab();
  const { guest, sel, set, timeParams, list, inds, sid, sq, S, spec, chk } = x;
  // 목록은 따로 스크롤된다: 다른 화면에서 들어왔을 때 고른 기법이 가려져 있으면 목록 안에서만 움직여 보이게 한다
  const picker = useRef<HTMLUListElement>(null);
  useEffect(() => {
    const ul = picker.current, on = ul?.querySelector("button.on");
    if (!ul || !on) return;
    const a = ul.getBoundingClientRect(), b = on.getBoundingClientRect();
    if (b.top < a.top || b.bottom > a.bottom) ul.scrollTop += b.top - a.top - (a.height - b.height) / 2;
  }, [sid, !!list.data]);

  return (
    <div className="grid g-side-left lab-page">
      <div className="col side lab-side">
        <Card className="lab-list" title="전략 목록" sub={list.data ? `기본 제공 ${list.data.filter((s: any) => String(s.strategy_id).startsWith("builtin:")).length}개(실험용 설정) + 내 전략 ${list.data.filter((s: any) => !String(s.strategy_id).startsWith("builtin:")).length}개` : "기본 제공(실험용 설정) + 내 전략"}>
          {guest && <GuestNote>로그인 없이 보기에서는 조건을 고쳐 볼 수는 있지만 저장은 안 돼요.</GuestNote>}
          {list.error && <ErrorBox error={list.error} />}
          <ul className="picker" ref={picker}>
            {(list.data || []).map((s: any) => (
              <li key={s.strategy_id}>
                <button className={s.strategy_id === sid ? "on" : ""} onClick={() => { set({ sid: s.strategy_id, v: undefined }); if (window.matchMedia("(min-width: 1101px)").matches) window.scrollTo(0, 0); }}>
                  <span>{s.name} <span className="muted small">v{s.latest}</span>{techGuide(s.strategy_id, s.latest) && <span className="nick">{techGuide(s.strategy_id, s.latest)!.nick}</span>}</span> <Pill s={SHORT[s.status] || s.label} title={s.label} />
                </button>
              </li>
            ))}
          </ul>
        </Card>
      </div>
      <div className="col">
        {sq.error && <ErrorBox error={sq.error} what="전략" onRetry={sq.reload} />}
        {!S && !sq.error && <Loading />}
        {S && spec && (
          <>
            <LabGuide x={x} />
            <div className="grid g-main">
              <div className="col">
                <LabEdit x={x} />
                <LabSave x={x} />
              </div>
              <div className="col side">
                <LivePanel spec={spec} chk={chk} sid={sid} symbol={sel.symbol} timeParams={timeParams} />
              </div>
            </div>
            <IndGuide inds={inds.data || []} />
            <LabVersions x={x} />
          </>
        )}
      </div>
    </div>
  );
}

/** 이름만으로 알기 어려운 지표의 실제 계산 기준(engine/indicators.py 와 같아야 한다). 단위·기본 기간은 서버의 지표 정의를 그대로 쓴다. */
const IND_GUIDE: [string, ConceptKey, string][] = [
  ["rsi", "rsi", "첫 값은 종가 변화의 단순 평균, 그 뒤는 와일더 방식으로 이어 갑니다. 거래가 없던 분은 직전 종가로 보고, 평균 하락 폭이 0이면 100으로 표시합니다."],
  ["atr", "atr", "최근 기간의 TR을 단순 평균합니다(와일더 ATR과 다름). 첫 봉은 전일 종가와 비교하고, 거래가 없던 분은 직전 값을 유지합니다."],
  ["exec_strength", "exec", "키움 실시간 체결의 당일 누적 값을 그대로 씁니다. 실시간으로 구독한 종목만 있고, 첫 수신 전은 비워 두며 새 체결이 없는 분은 직전 값을 유지합니다. 분봉으로 만들어 내지 않습니다."],
  ["rel_strength", "relstrength", "종목의 전일 대비 등락률에서 같은 시각의 지수 등락률을 뺍니다. 비교 지수는 시장 화면의 지수(코스피)이며 코스닥 종목도 같습니다."],
  ["value_rank", "valuerank", "그날 상장된 보통주 전체를 같은 시각까지의 누적 거래대금(분봉 거래대금의 합)이 큰 순서로 세고, 같으면 종목코드가 앞선 종목을 먼저 둡니다. 그날 분봉이 없는 종목은 0으로 놓고 세므로 낮은 순위가 실제 무거래를 뜻하지는 않습니다."],
  ["theme_value_ratio", "valueratio", "장 시작 때의 구성 종목으로 오늘 누적 거래대금을 직전 거래일 같은 시각의 누적으로 나눕니다. 직전 거래일 분봉이 없는 종목이 하나라도 있거나 직전 합계가 0이면 비워 둡니다."],
  ["theme_breadth", "themebreadth", "등락률이 확인된 구성 종목 중 0%보다 오른 종목의 비율입니다. 보합은 분모에만 들어가고 확인하지 못한 종목은 뺍니다. 조건 값 0.6은 60%입니다."],
];
export function IndGuide({ inds }: { inds: any[] }) {
  const rows = IND_GUIDE.flatMap(([name, k, how]) => { const d = inds.find((i) => i.name === name); return d ? [{ ...d, k, how }] : []; });
  if (!rows.length) return null;
  return (
    <Card id="lab-inds" title="지표 설명" sub="조건에 쓸 수 있는 지표의 단위와 계산 기준입니다. 여기서는 편집 중인 조건이 바뀌지 않습니다">
      <dl className="ind-guide">{rows.map((r) => (
        <div key={r.name}>
          <dt><b>{r.label}</b> <ConceptButton k={r.k} /></dt>
          <dd><span className="small muted">단위 {r.unit === "지수" ? "0~100" : r.unit} · {r.params?.window ? `기본 ${r.params.window}개 · 1분봉${r.params.timeframe ? "(5분봉 선택 가능)" : ""}` : r.name === "exec_strength" ? "당일 누적" : "그 시각의 값"}{!r.supported && " · 자료 없음"}</span><br />{r.how}</dd>
        </div>))}</dl>
    </Card>
  );
}

/** 실시간 동기화: 자연어 요약 · 기준값 · 충돌·문제 · 같은 기준 시각의 차트 미리보기 */
export function LivePanel({ spec, chk, sid, symbol, timeParams, compact }: { spec: any; chk: any; sid: string; symbol?: string; timeParams: Record<string, string | undefined>; compact?: boolean }) {
  const { isLive } = useSel();
  const meta = useMeta();
  const fallbackSym = isLive
    ? (meta.data?.symbols ? (meta.data.symbols["005930"] ? "005930" : Object.keys(meta.data.symbols)[0] || "") : "")
    : "900402";
  const sym = symbol || fallbackSym;
  const fallbackName = sym ? (meta.data?.symbols?.[sym]?.name || sym) : "";
  const [pv, setPv] = useState<{ d: any; err: string | null }>({ d: null, err: null });
  const runnable = !!chk?.runnable;
  const key = JSON.stringify(spec) + JSON.stringify(timeParams) + sym;
  useEffect(() => {
    if (!runnable || !sym) { setPv({ d: null, err: null }); return; }
    let live = true;
    const id = window.setTimeout(() => {
      api<any>(`/api/story/${sym}`, { method: "POST", body: { spec, sid, ...timeParams } })
        .then((r) => live && setPv({ d: r.data, err: null }))
        .catch((e) => live && setPv({ d: null, err: e.message }));
    }, 350);
    return () => { live = false; window.clearTimeout(id); };
  }, [key, runnable]); // eslint-disable-line react-hooks/exhaustive-deps
  const conflicts = (chk?.issues || []).filter((x: Issue) => x.kind === "논리 모순");
  const missing = (chk?.issues || []).filter((x: Issue) => x.kind === "데이터 부족");
  const notes = (chk?.issues || []).filter((x: Issue) => !x.blocks);
  return (
    <Card title="이 초안은 이렇게 동작합니다" sub="입력과 동시에 갱신">
      <div aria-live="polite">
        {chk ? <Pill s={SHORT[chk.analysis?.status] || chk.analysis?.label} /> : <Loading />}
        <ol className="summary">{(chk?.summary || []).map((s: string, i: number) => <li key={i}>{s}</li>)}</ol>
      </div>
      {chk?.knobs?.length > 0 && (
        <>
          <h4>기준값</h4>
          <ul className="plain small">{chk.knobs.map((k: any) => <li key={k.id + k.kind}>{k.label}: <b>{k.value}</b>{k.kind === "window" || k.unit === "분" ? "분" : k.unit}</li>)}</ul>
        </>
      )}
      <h4>충돌</h4>
      {conflicts.length ? <ul className="plain small bad-text">{conflicts.map((x: Issue, i: number) => <li key={i}>논리 모순({x.cond}): {x.reason}</li>)}</ul> : <p className="small muted">논리 모순 없음</p>}
      {missing.length > 0 && <ul className="plain small warn-text">{missing.map((x: Issue, i: number) => <li key={i}>데이터 부족({x.cond}): {x.reason}</li>)}</ul>}
      {notes.length > 0 && <ul className="plain small muted">{notes.map((x: Issue, i: number) => <li key={i}>{x.reason}</li>)}</ul>}
      <AnalysisBox an={chk?.analysis} />
      <h4>같은 시점 차트 미리보기 {!symbol && <span className="small muted">{fallbackName ? `(예시 종목 ${fallbackName})` : "(종목을 선택하세요)"}</span>}</h4>
      {!runnable ? <Empty>{chk ? `미리보기를 만들 수 없습니다: ${(chk.issues || []).find((x: Issue) => x.blocks)?.reason || "계산할 수 없는 조건이 있습니다"}` : "조건을 검사하는 중입니다."}</Empty>
        : pv.err ? <div className="errorbox">{pv.err}</div>
          : !pv.d ? <Loading />
            : (
              <div className="preview">
                <p className="small"><b>{pv.d.cursor_kst.slice(0, 10) === pv.d.date && pv.d.cursor_kst.slice(11, 16) <= "15:30" ? pv.d.cursor_kst.slice(11, 16) : "15:30 마감"}</b> 기준 판단 <Pill s={pv.d.state_now} /> {pv.d.judgement?.progress}</p>
                {pv.d.bars.length ? (
                  <StoryChart compact={compact} bars={pv.d.bars} total={Math.max(60, pv.d.bars.length + 10)} layers={{ price: true, volume: false, indicator: false, range: true, baseline: true, events: true, signals: true, risk: false, vwap: false, theme: false }}
                    range={pv.d.range} baseline={pv.d.baseline} events={pv.d.events} risk={pv.d.risk} vwap={pv.d.series.vwap} />
                ) : <Empty>기준 시각까지 봉이 없습니다</Empty>}
                <p className="small muted">{pv.d.scenes?.[2]?.ready ? pv.d.scenes[2].text : pv.d.scenes?.[2]?.reason}</p>
              </div>
            )}
    </Card>
  );
}
