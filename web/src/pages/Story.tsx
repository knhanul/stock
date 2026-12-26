// 종목 장면 차트(공통): 요청 기준 = 종목·전략·버전·기준 시각·편집 초안. ORB에 고정하지 않는다.
// 장면(가격과 기준 → 거래량 변화 → 조건 발생 → 유지·무효화 → 현재 판단)은 서버의 공통 평가 엔진 결과를 그대로 쓴다.
// 장면 이동은 설명 순서일 뿐 시장 시계를 바꾸지 않는다. 시장 시계 이동은 따로 있다(기준 시각 변경 → 고정 조회).
import { josa } from "../words";
import { ConceptButton } from "../learn/Concept";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, fmt } from "../api";
import { StoryChart } from "../Chart";
import { useSel } from "../ctx";
import { clearDraft, loadDraft, saveDraft, setPaths, type Draft } from "../draft";
import { useApi, useMeta } from "../hooks";
import { stepT } from "../TopBar";
import { Card, Empty, ErrorBox, Loading, Pill, StaleBar, Table } from "../ui";
import { EvalView } from "./Symbol";

export const LAYER_KO: Record<string, string> = {
  price: "가격", volume: "거래량", indicator: "지표", vwap: "VWAP", range: "첫 범위", baseline: "기준선",
  theme: "테마", events: "사건", signals: "신호", risk: "위험 구간", explanation: "설명",
};
const DEF_LAYERS: Record<string, boolean> = { price: true, volume: true, indicator: true, vwap: false, range: true, baseline: true, theme: false, events: true, signals: true, risk: true, explanation: true };
const EX_SYMBOL = "900402";
const EX_SID = "builtin:orb_story";
const LS_LAYERS = "stockapp.story.layers";

/** 종목 장면 차트의 자료·초안·장면. 휴대폰 화면(m/MChart)과 같이 쓴다 */
export function useStoryChart() {
  const { sel, set, go, timeParams, isLive } = useSel();
  const meta = useMeta();
  const exSym = !sel.symbol;
  const exSid = !sel.sid;
  const fallbackSym = isLive
    ? (meta.data?.symbols ? (meta.data.symbols["005930"] ? "005930" : Object.keys(meta.data.symbols)[0] || "") : "")
    : EX_SYMBOL;
  const symbol = sel.symbol || fallbackSym;
  const exSymName = symbol ? (meta.data?.symbols?.[symbol]?.name || symbol) : "종목";
  const sid = sel.sid || EX_SID;
  const example = exSym && exSid;

  // 초안(연구소와 공유)
  const [draft, setDraftState] = useState<Draft | null>(() => loadDraft(sid));
  useEffect(() => {
    setDraftState(loadDraft(sid));
    const on = () => setDraftState(loadDraft(sid));
    window.addEventListener("stockapp-draft", on);
    window.addEventListener("storage", on);
    return () => { window.removeEventListener("stockapp-draft", on); window.removeEventListener("storage", on); };
  }, [sid]);
  const vq = sel.v ? `&version=${sel.v}` : "";
  const saved = useApi<any>(`/api/strategy?sid=${encodeURIComponent(sid)}${vq}`);
  const savedVer: number | undefined = saved.data?.version;
  // 개념 배우기에서 들어오면(?view=vwap, ?view=indicator) 저장한 버전 그대로 그 층을 켜서 보여 준다. 저장하지 않은 초안은 지우지 않고 잠시 쓰지 않는다
  const [asked] = useState(() => { const v = new URLSearchParams(window.location.search).get("view"); return v === "vwap" || v === "indicator" ? v : null; });
  const [plain, setPlain] = useState(!!asked);
  const heldDraft = plain && !!draft && savedVer !== undefined && draft.base_version === savedVer;
  const useDraft = !plain && !!draft && savedVer !== undefined && draft.base_version === savedVer;

  // 저장한 버전으로 그리기(GET) 또는 초안으로 그리기(POST)
  const tq = new URLSearchParams(Object.entries(timeParams).filter(([, v]) => v) as [string, string][]).toString();
  const g = useApi<any>(useDraft || !symbol ? null : `/api/story/${symbol}?sid=${encodeURIComponent(sid)}${vq}&${tq}${example ? "&example=true" : ""}`,
    { poll: sel.mode === "live" ? 5000 : undefined });
  const [dq, setDq] = useState<{ data: any; error: Error | null; loading: boolean }>({ data: null, error: null, loading: false });
  const dkey = useDraft ? JSON.stringify(draft!.spec) + tq + symbol : "";
  useEffect(() => {
    if (!useDraft || !symbol) return;
    let live = true;
    const ac = new AbortController();
    let timer: number | undefined;
    // 이전 요청이 끝난 뒤 다음 요청을 예약(겹쳐 쌓이지 않음), 떠나거나 초안이 바뀌면 진행 중 요청 취소
    const run = () => {
      if (!live) return;
      setDq((p) => ({ ...p, loading: true }));
      api<any>(`/api/story/${symbol}`, { method: "POST", body: { spec: draft!.spec, sid, base_version: draft!.base_version, ...timeParams }, signal: ac.signal })
        .then((r) => live && setDq({ data: r.data, error: null, loading: false }))
        .catch((e) => live && !ac.signal.aborted && setDq((p) => ({ ...p, error: e, loading: false })))
        .finally(() => { if (live && sel.mode === "live") timer = window.setTimeout(run, 5000); });
    };
    timer = window.setTimeout(run, 200);
    return () => { live = false; ac.abort(); if (timer !== undefined) window.clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dkey, useDraft]);
  const d = useDraft ? dq.data : g.data;
  const err = useDraft ? dq.error : g.error;

  // 장면과 층: 전체 보기는 사용자가 고른 층(수동)을 복원
  const [scene, setScene] = useState(0);
  const [manual, setManual] = useState<Record<string, boolean>>(() => {
    const on = asked ? { [asked]: true } : {};
    try { return { ...DEF_LAYERS, ...JSON.parse(sessionStorage.getItem(LS_LAYERS) || "{}"), ...on }; } catch { return { ...DEF_LAYERS, ...on }; }
  });
  useEffect(() => sessionStorage.setItem(LS_LAYERS, JSON.stringify(manual)), [manual]);
  const [sceneLayers, setSceneLayers] = useState<Record<string, boolean> | null>(null);
  const [table, setTable] = useState(false);
  const [auto, setAuto] = useState(false);
  const [speed, setSpeed] = useState(1);
  const scenes: any[] = d?.scenes ?? [];
  const sc = scene > 0 ? scenes[scene - 1] : null;
  const layers = sc && sceneLayers ? sceneLayers : manual;

  function goScene(n: number) {
    setScene(n);
    if (n === 0) { setSceneLayers(null); return; }
    const s = scenes[n - 1];
    if (!s) return;
    const on: Record<string, boolean> = Object.fromEntries(Object.keys(DEF_LAYERS).map((k) => [k, false]));
    for (const l of s.layers) on[l] = true;
    setSceneLayers(on);
  }
  // 대상이 바뀌면 전체 보기로
  useEffect(() => { setScene(0); setSceneLayers(null); setAuto(false); }, [symbol, sid, sel.v]);
  // 자동 설명
  const sref = useRef(scene);
  sref.current = scene;
  useEffect(() => {
    if (!auto) return;
    const id = window.setInterval(() => {
      const nx = sref.current + 1;
      if (nx > scenes.length) { setAuto(false); return; }
      goScene(nx);
    }, 3500 / speed);
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auto, speed, scenes.length]);

  function editKnob(k: any, value: number) {
    const base = useDraft ? draft!.spec : saved.data?.spec;
    if (!base || savedVer === undefined) return;
    const spec = setPaths(base, k.paths, value);
    const nd: Draft = { sid, base_version: savedVer, spec, updated: Date.now(), from: "story" };
    saveDraft(nd);
    setDraftState(nd);
  }
  function restoreSaved() {
    clearDraft(sid);
    setDraftState(null);
  }

  const stratName = useMemo(() => meta.data?.strategies?.find((x: any) => x.strategy_id === sid)?.name ?? saved.data?.name ?? sid, [meta.data, saved.data, sid]);
  return { sel, set, go, isLive, g, d, err, exSym, exSid, example, exSymName, symbol, sid, draft, heldDraft, setPlain, useDraft, saved, savedVer, scene, goScene, scenes, sc, layers, manual, setManual, table, setTable, auto, setAuto, speed, setSpeed, editKnob, restoreSaved, stratName, meta };
}
type X = ReturnType<typeof useStoryChart>;

/** 예시로 보여 주는 중, 저장하지 않은 초안 안내 */
export function StoryNotices({ x }: { x: X }) {
  const { go, d, exSym, exSid, example, exSymName, sid, draft, heldDraft, setPlain, useDraft, saved, restoreSaved } = x;
  const changed = useDraft && saved.data ? diffKnobs(saved.data.spec, draft!.spec, d.knobs) : [];
  return (
    <>
      {(exSym || exSid) && (
        <div className="notice notice-muted" role="note">
          {example ? <><b>예시</b> 선택한 종목·기법이 없어 예시({exSymName} · 5분 ORB 유지 확인)를 보여줍니다.</>
            : exSym ? <><b>예시 종목</b> 종목을 고르지 않아 {josa(String(exSymName), "으로", "로")} 보여줍니다.</> : <><b>예시 기법</b> 기법을 고르지 않아 '5분 ORB 유지 확인'으로 보여줍니다.</>}
          <button className="ghost" onClick={() => go("/symbol", {}, { from: "종목 장면 차트" })}>종목 고르기</button>
          <button className="ghost" onClick={() => go("/lab", {}, { from: "종목 장면 차트" })}>기법 고르기</button>
        </div>
      )}
      {heldDraft && (
        <div className="notice notice-muted" role="note">이 기법에 저장하지 않은 편집 초안이 있습니다. 지금은 저장한 버전으로 보여 주며 초안은 그대로 남아 있습니다. <button className="ghost" onClick={() => setPlain(false)}>초안으로 보기</button></div>
      )}
      {useDraft && (
        <div className="notice notice-warn" role="status">
          <b>편집 초안</b> 저장하지 않은 조건으로 보고 있습니다({draft!.from === "lab" ? "연구소에서 고침" : "여기서 고침"}{changed.length ? `: ${changed.join(", ")}` : ""}).
          <button onClick={() => go("/lab", { sid, v: String(draft!.base_version) }, { from: "종목 장면 차트" })}>연구소에서 이 조건으로 수정</button>
          <button className="ghost" onClick={restoreSaved}>저장한 버전으로 복원(v{draft!.base_version})</button>
        </div>
      )}
    </>
  );
}

export function StoryKnobs({ x }: { x: X }) {
  const { go, d, sid, savedVer, heldDraft, useDraft, editKnob, restoreSaved } = x;
  return (
    <Card title="조건 바꿔 보기" sub="바꾸면 같은 기준 시각에서 다시 계산합니다. 저장은 연구소에서">
      {heldDraft ? <Empty>저장하지 않은 초안을 덮어쓰지 않도록 여기서는 바꿀 수 없습니다. 위의 '초안으로 보기'를 누르면 이어서 고칠 수 있습니다.</Empty> : d.knobs?.length ? (
        <div className="filters">
          {d.knobs.map((k: any) => (
            <label key={k.id + k.kind}>{k.label}{k.unit && k.kind !== "window" ? ` (${k.unit})` : ""}
              {k.kind === "window" ? (
                <select value={k.value} onChange={(e) => editKnob(k, Number(e.target.value))}>
                  {[3, 5, 10, 15, 30].map((w) => <option key={w} value={w}>{w}분</option>)}
                </select>
              ) : (
                <input type="number" step="any" defaultValue={k.value} key={`${k.value}`}
                  onBlur={(e) => { const v = Number(e.target.value); if (Number.isFinite(v) && v !== k.value) editKnob(k, v); }}
                  onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />
              )}
            </label>
          ))}
        </div>
      ) : <Empty>바로 바꿀 수 있는 값이 없습니다. 연구소에서 조건을 고치세요.</Empty>}
      <div className="rowbtn btns">
        <button className="ghost" onClick={() => go("/lab", { sid, v: savedVer ? String(savedVer) : undefined }, { from: "종목 장면 차트" })}>
          {useDraft ? "연구소에서 이 조건으로 수정" : "연구소에서 열기"}</button>
        {useDraft && <button className="ghost" onClick={restoreSaved}>저장한 버전으로 복원</button>}
      </div>
    </Card>
  );
}

export function Story() {
  const x = useStoryChart();
  const { set, go, g, d, err, sid, useDraft, scene, goScene, scenes, sc, layers, manual, setManual, table, setTable, auto, setAuto, speed, setSpeed, stratName } = x;
  if (err && !d) return <ErrorBox error={err} what="종목 장면 차트" onRetry={useDraft ? undefined : g.reload} />;
  if (!d) return <Loading />;
  const cursor = d.cursor_kst.slice(11, 16);
  // 지난 거래일을 실시간으로 보면 cursor 는 지금 조회 시각이다. 자료 날짜와 섞어 쓰지 않고 '마감 기준'으로 적는다
  const sameDay = d.cursor_kst.slice(0, 10) === d.date && cursor <= "15:30";
  const cursorLabel = sameDay ? `기준 시각 ${cursor}` : "15:30 마감 기준";
  const clock = sameDay ? cursor : "15:30";
  return (
    <div className="col">
      <StaleBar on={!!g.stale && !useDraft} />
      <StoryNotices x={x} />
      <div className="grid g-main">
        <div className="col">
          <Card className="hero" title={<>{d.name} <span className="muted small">{d.symbol}</span> · {stratName} <span className="muted small">v{d.version ?? "?"}{useDraft ? " + 초안" : ""}</span> {d.supported ? <Pill s={d.state_now} /> : <Pill s="실행 차단" />}</>}
            sub={<>{`${d.date} · ${cursorLabel} · ${d.future_guard}`}{d.state_why && <><br /><span className="small">{d.state_now}: {d.state_why}</span></>}</>}>
            {!d.supported ? (
              <div className="notice notice-bad" role="alert">
                이 기법은 종목 장면 차트로 설명할 수 없습니다: {d.unsupported_reason}. 예시로 대체하지 않습니다.
                <button className="ghost" onClick={() => go("/lab", { sid }, { from: "종목 장면 차트" })}>연구소에서 조건 보기</button>
              </div>
            ) : null}
            <div className="story-ctrl" role="toolbar" aria-label="장면 조작">
              <button onClick={() => goScene(Math.max(0, scene - 1))} disabled={scene === 0}>◀ 이전 장면</button>
              <button onClick={() => goScene(Math.min(scenes.length, scene + 1))} disabled={scene >= scenes.length}>다음 장면 ▶</button>
              {!auto ? <button className="ghost" onClick={() => { if (scene >= scenes.length) goScene(0); setAuto(true); }}>▶ 자동 설명</button>
                : <button className="ghost" onClick={() => setAuto(false)}>■ 정지</button>}
              <label className="small">배속
                <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))} aria-label="설명 배속">
                  <option value={0.5}>0.5×</option><option value={1}>1×</option><option value={2}>2×</option>
                </select>
              </label>
              <button className={scene === 0 ? "on ghost" : "ghost"} onClick={() => goScene(0)} aria-pressed={scene === 0}>전체 보기</button>
              <button className="ghost" onClick={() => setTable(!table)} aria-pressed={table}>{table ? "차트로 보기" : "표로 보기"}</button>
              <span className="clockctl small" role="group" aria-label="시장 시계">
                시장 시계 {clock}
                <button className="ghost" onClick={() => set({ mode: "fixed", date: d.date, t: stepT(clock, -1) })}>−1분</button>
                <button className="ghost" onClick={() => set({ mode: "fixed", date: d.date, t: stepT(clock, 1) })}>+1분</button>
              </span>
            </div>
            <div className="layers" role="group" aria-label="차트 층">
              {Object.keys(LAYER_KO).map((k) => (
                <label key={k} className={layers[k] ? "on" : ""}>
                  <input type="checkbox" checked={!!layers[k]} disabled={!!sc}
                    onChange={(e) => setManual({ ...manual, [k]: e.target.checked })} /> {LAYER_KO[k]}
                </label>
              ))}
              <span className="cb-line small muted">VWAP <ConceptButton k="vwap" /> 첫 범위 <ConceptButton k="orb" /></span>
              {sc && <span className="small muted">장면 {sc.n}의 층 · 전체 보기에서 직접 고른 층으로 돌아갑니다</span>}
            </div>
            {d.bars.length === 0 ? (
              <Empty>기준 시각까지 완성된 봉이 없습니다(장 시작 전·자료 없음)</Empty>
            ) : table ? (
              <Table caption="분봉 표" cols={[{ k: "t", h: "시각" }, { k: "o", h: "시가", num: true }, { k: "h", h: "고가", num: true }, { k: "l", h: "저가", num: true }, { k: "c", h: "종가", num: true },
                { k: "v", h: "거래량", num: true, r: (r) => fmt.num(r.v) },
                { k: "e", h: "사건", r: (r) => (d.events || []).filter((e: any) => e.i === r.i).map((e: any) => e.label).join(", ") }]} rows={d.bars} />
            ) : (
              <StoryChart bars={d.bars} total={Math.max(60, d.bars.length + 10)} layers={layers} vwap={d.series.vwap} relvol={d.series.rel_volume_1m}
                ind={d.indicator} theme={d.series.theme_breadth} range={d.range} baseline={d.baseline} events={d.events} risk={d.risk} focus={sc?.focus || null} />
            )}
          </Card>
          {d.judgement && (
            <Card title="현재 판단" sub={`${sameDay ? `${cursor} 기준` : "15:30 마감 기준"} · ${d.judgement.same_as}`}>
              <EvalView ev={d.judgement} concepts={false} />
            </Card>
          )}
        </div>
        <div className="col side">
          <Card title="한 장면씩 보기" sub="장면 이동은 설명 순서이며 시장 시계를 바꾸지 않습니다">
            <div className="scenes" role="tablist" aria-label="장면">
              <button role="tab" aria-selected={scene === 0} className={scene === 0 ? "on" : ""} onClick={() => goScene(0)}>전체</button>
              {scenes.map((s: any) => (
                <button key={s.n} role="tab" aria-selected={scene === s.n} className={`${scene === s.n ? "on" : ""} ${s.ready ? "" : "notready"}`}
                  onClick={() => goScene(s.n)} title={s.ready ? s.title : s.reason}>{s.n}</button>
              ))}
            </div>
            {sc ? (
              <div className="scene" aria-live="polite">
                <h4>{sc.n}. {sc.title} {sc.t && <span className="muted small num">{sc.t}{sc.t_end && sc.t_end !== sc.t ? `~${sc.t_end}` : ""}</span>}</h4>
                {sc.ready ? (layers.explanation || !!sc ? <p className="story-text">{sc.text}</p> : null)
                  : <p className="story-text muted">아직 설명할 수 없습니다: {sc.reason}</p>}
                {sc.highlight?.length > 0 && <div className="small">관련 조건: {sc.highlight.map((h: string) => <code key={h}>{h}</code>)}</div>}
                <details className="small muted"><summary>근거</summary>
                  <pre className="evid">{JSON.stringify(sc.evidence, null, 1)}</pre>
                </details>
              </div>
            ) : (
              <ol className="sentences">
                {scenes.map((s: any) => <li key={s.n} className={s.ready ? "" : "muted"}><b>{s.title}</b> {s.ready ? s.text : `— ${s.reason}`}</li>)}
              </ol>
            )}
          </Card>
          <StoryKnobs x={x} />
          <Card title="사건">
            {d.events.length ? <Table caption="사건" cols={[{ k: "t", h: "시각" }, { k: "label", h: "사건" }]} rows={d.events} /> : <Empty>기준 시각까지 사건이 없습니다</Empty>}
          </Card>
        </div>
      </div>
    </div>
  );
}

function diffKnobs(a: any, b: any, knobs: any[]): string[] {
  const get = (spec: any, p: (string | number)[]) => p.reduce((c: any, k) => (c == null ? c : c[k]), spec?.root);
  const out: string[] = [];
  for (const k of knobs || []) {
    const va = get(a, k.paths[0]);
    const vb = get(b, k.paths[0]);
    if (va !== undefined && vb !== undefined && va !== vb) out.push(`${k.label} ${va}→${vb}`);
  }
  if (JSON.stringify(a?.root) !== JSON.stringify(b?.root) && !out.length) out.push("조건 구조 변경");
  return out;
}
