import { ConceptButton } from "../learn/Concept";
import { useEffect, useRef, useState } from "react";
import { api, fmt, signClass } from "../api";
import { useSel } from "../ctx";
import { useApi, useGuest, useViewState } from "../hooks";
import { Card, Empty, ErrorBox, GuestNote, KV, Loading, Pill, Table } from "../ui";
import { DayOptions } from "../DayOptions";

export const GAPK: Record<string, string> = { subscription_gap: "수신 공백", halt: "거래정지" };
/** 장중이 아닌 시각(마감 뒤에 재생을 켠 경우 등)이면 09:30 에서 시작해 빈 화면이 나오지 않게 한다 */
const replayTime = (t?: string) => (t && t >= "09:00" && t < "15:45" ? t : "09:30");
type Reveal = "training" | "review";
const EXPOSED = "stockapp.replay.exposed";
function exposedAt(key: string): string | null {
  try { return JSON.parse(localStorage.getItem(EXPOSED) || "{}")[key] ?? null; } catch { return null; }
}
function markExposed(key: string) {
  const m = (() => { try { return JSON.parse(localStorage.getItem(EXPOSED) || "{}"); } catch { return {}; } })();
  if (!m[key]) { m[key] = new Date().toLocaleString("ko-KR"); localStorage.setItem(EXPOSED, JSON.stringify(m)); }
}

/** 오른·내린 종목 수를 어디에서 셌는지. 홈의 전 종목 집계와 수가 다른 까닭 */
export const breadthScope = (F: any) => `분봉을 받은 ${F.market.breadth.observed ?? F.market.breadth.up + F.market.breadth.down}종목 기준(홈의 전 종목 집계와 수가 다름)`;

/** 재생의 상태와 이동. 휴대폰 화면(m/MReplay)과 같이 쓴다 */
export function useReplay() {
  const guest = useGuest();
  const { sel, set } = useSel();
  const ctx = useApi<any>("/api/context");
  const days: string[] = ctx.data?.days || [];
  const date = sel.date || days[days.length - 1] || "2026-12-17";
  const t = replayTime(sel.t);
  const sid = sel.sid;
  const names = useApi<any[]>(sid ? "/api/strategies" : null).data;
  const sname = (sid && names?.find((s) => s.strategy_id === sid)?.name) || sid;
  const sq = `${sid ? `&sid=${encodeURIComponent(sid)}` : ""}${sid && sel.v ? `&version=${sel.v}` : ""}`;
  const fq = useApi<any>(`/api/replay/frame?date=${date}&t=${t}${sq}`);
  // 재생 방식: 모의훈련(기본) — 기준 시각까지 알 수 있었던 사건만. 전체 복기 — 이후 사건까지(명시적으로 고를 때만).
  // 두 방식은 요청(reveal)·캐시(주소)·기록(사전 노출 기록)을 따로 둔다.
  const [rv, setRv] = useViewState<{ reveal: Reveal }>("replay", { reveal: "training" });
  const reveal = rv.reveal;
  const exKey = `${date}|${sid || "-"}`;
  const [exposed, setExposed] = useState<string | null>(() => exposedAt(exKey));
  useEffect(() => setExposed(exposedAt(exKey)), [exKey]);
  useEffect(() => { if (reveal === "review") { markExposed(exKey); setExposed(exposedAt(exKey)); } }, [reveal, exKey]);
  const evq = useApi<any>(`/api/replay/events?date=${date}&t=${t}${sq}&reveal=${reveal}`);
  const recs = useApi<any[]>("/api/replay/records");
  const [playing, setPlaying] = useState(false);
  const [rec, setRec] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const timer = useRef<number | null>(null);

  useEffect(() => {
    // 주소 정규화(사용자 이동 아님) → replace: 뒤로 가기가 이 화면에 갇히지 않게
    if (sel.mode !== "replay" || !sel.date || sel.t !== t) set({ mode: "replay", date, t }, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (!playing) return;
    timer.current = window.setTimeout(() => {
      if (t >= "15:31") setPlaying(false);
      else step("next", "bar", true);
    }, 700);
    return () => { if (timer.current) window.clearTimeout(timer.current); };
  }, [playing, t, date, set]);

  const events: any[] = evq.data?.events || [];
  const [stepMsg, setStepMsg] = useState("");
  // 이전·다음 이동은 봉 이름이 아니라 실제 이용 가능 시각으로 서버가 계산한다(다음 봉 = 도착 예정 시각, 미래 자료를 읽지 않음)
  // auto=true(자동 재생 틱)는 history.replace: 20번 재생해도 뒤로 가기 한 번이면 직전 화면
  async function step(dir: "next" | "prev", unit: "bar" | "event", auto = false) {
    const r = await api<any>(`/api/replay/step?date=${date}&t=${t}&dir=${dir}&unit=${unit}&reveal=${reveal}${sq}`);
    if (r.data.ok) {
      setStepMsg(r.data.basis);
      set({ mode: "replay", date, t: r.data.t }, { replace: auto });
    } else {
      setStepMsg(r.data.reason);
      if (auto) setPlaying(false);
    }
  }
  async function recordVerify() {
    if (!sid) return;
    setBusy(true);
    try {
      const syms = (fq.data?.candidates || []).slice(0, 3).map((c: any) => c.symbol);
      const symbols = sel.symbol && !syms.includes(sel.symbol) ? [sel.symbol, ...syms] : syms.length ? syms : (sel.symbol ? [sel.symbol] : []);
      const r = await api<any>("/api/replay/record", { method: "POST", body: { date, sid, version: sel.v ? Number(sel.v) : undefined, symbols } });
      const v = await api<any>(`/api/replay/verify/${encodeURIComponent(r.data.rec_id)}`);
      setRec({ ...r.data, verify: v.data });
      recs.reload();
    } catch (e: any) {
      setRec({ error: e });
    } finally {
      setBusy(false);
    }
  }
  const F = fq.data;
  const minutes = (() => { const [h, m] = t.split(":").map(Number); return (h - 9) * 60 + m; })();
  return { guest, sel, set, days, ctx, date, t, sid, sname, fq, reveal, setRv, exposed, evq, recs, playing, setPlaying, rec, busy, events, stepMsg, step, recordVerify, F, minutes };
}
type X = ReturnType<typeof useReplay>;

export function ReplayRecord({ x: { sid, date, recordVerify, busy, guest, rec, recs } }: { x: X }) {
  return (
    <Card title="기록 대조" sub="실시간처럼 매 분 계산해 기록한 신호를 재생 결과와 자동 대조">
      {!sid ? <Empty>고른 기법이 없어 대조할 신호가 없습니다. 기법 연구소에서 기법을 고르고 돌아오면 이 날짜로 대조할 수 있습니다.</Empty> : (<>
        <button onClick={recordVerify} disabled={busy || guest} title={guest ? "로그인하면 실행할 수 있어요" : undefined}>{busy ? "기록·대조 중…" : `${date} 기록 후 대조`}</button>
        {guest && <GuestNote>기록 후 대조는 결과를 저장하므로 로그인한 사용자만 쓸 수 있어요. 재생·이전/다음 봉은 그대로 쓸 수 있어요.</GuestNote>}
      </>)}
      {rec?.error && <ErrorBox error={rec.error} />}
      {rec?.verify && (
        <div className="note">
          <Pill s={rec.verify.match ? "일치" : "무효"} /> 기록 {rec.verify.recorded}건 · 재생 {rec.verify.replayed}건 · 불일치 {rec.verify.mismatches?.length ?? 0}건
          <div className="small muted">{rec.rec_id} · 종목 {rec.symbols.join(", ")}</div>
        </div>
      )}
      {recs.data?.length ? (
        <Table cols={[{ k: "rec_id", h: "기록", r: (r) => <span className="small">{r.rec_id}</span> }, { k: "n", h: "행", num: true }]} rows={recs.data.slice(0, 8)} />
      ) : null}
    </Card>
  );
}

export function Replay() {
  const x = useReplay();
  const { sel, set, days, ctx, date, t, sid, sname, fq, reveal, setRv, exposed, playing, setPlaying, events, stepMsg, step, F, minutes } = x;
  return (
    <div className="grid g-main">
      <div className="col">
        <Card title={<>재생 <ConceptButton k="lookahead" /></>} sub="그 시각까지 이용 가능했던 자료만 사용합니다(이후 자료·이후 테마 구성 제외)">
          <div className="seg-r" role="radiogroup" aria-label="재생 방식">
            {([["training", "모의훈련"], ["review", "전체 복기"]] as const).map(([k, l]) => (
              <button key={k} role="radio" aria-checked={reveal === k} className={reveal === k ? "on" : ""} onClick={() => setRv({ reveal: k })}>{l}</button>
            ))}
          </div>
          {reveal === "review" ? (
            <div className="notice notice-warn" role="status"><b>전체 복기</b> 이 시각 이후 사건도 보입니다(흐리게 '이후'로 표시). 모의훈련 기록과 따로 남깁니다.</div>
          ) : exposed ? (
            <div className="notice notice-muted" role="status"><b>사전 노출</b> 이 날짜·기법의 전체 복기를 {exposed}에 봤습니다. 지금 모의훈련 판단은 이후를 알고 한 것일 수 있습니다.</div>
          ) : null}
          <div className="replaybar">
            <select aria-label="재생 날짜" value={date} onChange={(e) => set({ mode: "replay", date: e.target.value })}><DayOptions days={days} past={ctx.data?.past_days} /></select>
            <button onClick={() => setPlaying(!playing)}>{playing ? "❚❚ 멈춤" : "▶ 재생"}</button>
            <button className="ghost" onClick={() => step("prev", "event")}>◀ 이전 사건</button>
            <button className="ghost" onClick={() => step("prev", "bar")}>◀ 이전 봉</button>
            <button className="ghost" onClick={() => step("next", "bar")}>다음 봉 ▶</button>
            {reveal === "review" && <button className="ghost" onClick={() => step("next", "event")}>다음 사건 ▶</button>}
            <input aria-label="재생 시각" type="range" min={0} max={390} value={minutes} onChange={(e) => {
              const m = Number(e.target.value);
              set({ mode: "replay", date, t: `${String(9 + Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}` });
            }} />
            <b>{t}</b>
          </div>
          {stepMsg && <div className="small muted">{stepMsg}</div>}
          <div className="eventstrip" aria-label="사건 목록">
            {events.map((e: any, i: number) => (
              <button key={i} className={`ev ev-${e.kind} ${e.future ? "future" : "past"}`} onClick={() => set({ mode: "replay", date, t: e.avail_kst.slice(11) })} title={`${e.label} · 자료 이용 가능 ${e.avail_kst.slice(11)}`}>{e.future && <span className="small">이후 </span>}{e.avail_kst.slice(11, 19)} {e.label}</button>
            ))}
            {events.length === 0 && <span className="muted small">이 시각까지 기록된 사건이 없습니다. 시각을 뒤로 옮겨 보세요.</span>}
            {reveal === "training" && <span className="muted small">이후 사건은 모의훈련에서 미리 보여주지 않습니다</span>}
          </div>
        </Card>
        {fq.error && <ErrorBox error={fq.error} what="재생 화면" onRetry={fq.reload} />}
        {!F && !fq.error && <Loading />}
        {F && (
          <>
            <Card title={`${F.as_of_kst} 시점`} right={<Pill s={F.feed.state} />}>
              {F.market.status === "ok" ? (
                <KV items={[
                  ["지수", <span className={signClass(F.market.index.change_pct)}>{fmt.pct(F.market.index.change_pct)}</span>],
                  ["상승/하락", `${F.market.breadth.up}/${F.market.breadth.down} (${fmt.ratio(F.market.breadth.ratio)}) · ${breadthScope(F)}`],
                  ["상위 테마", F.market.themes.slice(0, 3).map((x: any) => `${x.name}(${x.state})`).join(" · ")],
                  ["상장 종목 수(당일)", F.listed],
                ]} />
              ) : <Empty>{F.market.status}</Empty>}
              {F.gaps.length > 0 && <div className="note warn-text">수신 공백: {F.gaps.map((g: any) => `${g.symbol || "전체"} ${g.from}~${g.to} ${GAPK[g.kind] || g.kind}`).join(", ")} — 비어 있는 그대로 둡니다</div>}
            </Card>
            <Card title={<>그 시점 후보 <ConceptButton k="candidate" /></>} sub="5분 간격 판정, 그 시점까지의 자료만">
              {F.candidates.length ? (
                <Table rowKey={(r) => r.symbol} selected={sel.symbol} onRow={(r) => set({ symbol: r.symbol })} cols={[
                  { k: "name", h: "종목" },
                  { k: "c", h: "등락", num: true, r: (r) => fmt.pct(r.inputs.change_pct) },
                  { k: "why", h: "이유", r: (r) => <span className="small">{r.reasons.join(" · ")}</span> },
                ]} rows={F.candidates} />
              ) : <Empty>이 시각에는 후보 조건을 모두 채운 종목이 없습니다. 시각을 옮기면 5분마다 다시 판정한 결과를 볼 수 있습니다.</Empty>}
            </Card>
            {sid && (
              <Card title={<>기법 신호({sname}) <ConceptButton k="fill" /></>}>
                {F.signals.length ? <Table cols={[{ k: "name", h: "종목" }, { k: "s", h: "상태", r: (r) => <Pill s={r.status} /> }, { k: "p", h: "진행", r: (r) => r.progress || r.reason }]} rows={F.signals} /> : <Empty>후보 종목이 없거나 이 기법의 신호가 아직 나오지 않았습니다.</Empty>}
              </Card>
            )}
          </>
        )}
      </div>
      <div className="col side">
        <ReplayRecord x={x} />
        <Card title="이력(편입·탈락·재진입)" sub="판정한 분봉의 시각입니다. 사건 줄과 요약 문장은 그 자료를 쓸 수 있게 된 시각이라 1~2분 늦을 수 있습니다">
          {F?.history?.length ? <Table cols={[{ k: "t", h: "시각" }, { k: "name", h: "종목" }, { k: "a", h: "", r: (r) => <Pill s={r.action} /> }]} rows={F.history} /> : <Empty>이 시각까지 후보에 들거나 빠진 종목이 없습니다. 5분마다 판정합니다.</Empty>}
        </Card>
      </div>
    </div>
  );
}
