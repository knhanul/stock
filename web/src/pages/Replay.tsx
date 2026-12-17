import { useEffect, useRef, useState } from "react";
import { api, fmt, signClass } from "../api";
import { useSel } from "../ctx";
import { useApi } from "../hooks";
import { stepT } from "../TopBar";
import { Card, Empty, ErrorBox, KV, Loading, Pill, Table } from "../ui";

const GAPK: Record<string, string> = { subscription_gap: "수신 공백", halt: "거래정지" };

export function Replay() {
  const { sel, set } = useSel();
  const ctx = useApi<any>("/api/context");
  const days: string[] = ctx.data?.days || [];
  const date = sel.date || days[days.length - 1] || "2026-12-17";
  const t = sel.t || "09:30";
  const sid = sel.sid;
  const fq = useApi<any>(`/api/replay/frame?date=${date}&t=${t}${sid ? `&sid=${encodeURIComponent(sid)}` : ""}${sel.v ? `&version=${sel.v}` : ""}`);
  const evq = useApi<any[]>(`/api/replay/events?date=${date}${sid ? `&sid=${encodeURIComponent(sid)}` : ""}`);
  const recs = useApi<any[]>("/api/replay/records");
  const [playing, setPlaying] = useState(false);
  const [rec, setRec] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const timer = useRef<number | null>(null);

  useEffect(() => {
    if (sel.mode !== "replay") set({ mode: "replay", date, t });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (!playing) return;
    timer.current = window.setTimeout(() => {
      if (t >= "15:30") setPlaying(false);
      else set({ mode: "replay", date, t: stepT(t, 1) });
    }, 700);
    return () => { if (timer.current) window.clearTimeout(timer.current); };
  }, [playing, t, date, set]);

  const events = evq.data || [];
  function nextEvent() {
    const nx = events.find((e: any) => e.t > t);
    if (nx) set({ mode: "replay", date, t: nx.t });
  }
  function prevEvent() {
    const pv = [...events].reverse().find((e: any) => e.t < t);
    if (pv) set({ mode: "replay", date, t: pv.t });
  }
  async function recordVerify() {
    if (!sid) return;
    setBusy(true);
    try {
      const syms = (fq.data?.candidates || []).slice(0, 3).map((c: any) => c.symbol);
      const symbols = sel.symbol && !syms.includes(sel.symbol) ? [sel.symbol, ...syms] : syms.length ? syms : [sel.symbol || "900402"];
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
  return (
    <div className="grid g-main">
      <div className="col">
        <Card title="재생" sub="그 시각까지 이용 가능했던 자료만 사용합니다(이후 자료·이후 테마 구성 제외)">
          <div className="replaybar">
            <select aria-label="재생 날짜" value={date} onChange={(e) => set({ mode: "replay", date: e.target.value })}>{days.map((d) => <option key={d}>{d}</option>)}</select>
            <button onClick={() => setPlaying(!playing)}>{playing ? "❚❚ 멈춤" : "▶ 재생"}</button>
            <button className="ghost" onClick={prevEvent}>◀ 이전 사건</button>
            <button className="ghost" onClick={nextEvent}>다음 사건 ▶</button>
            <input aria-label="재생 시각" type="range" min={0} max={390} value={minutes} onChange={(e) => {
              const m = Number(e.target.value);
              set({ mode: "replay", date, t: `${String(9 + Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}` });
            }} />
            <b>{t}</b>
          </div>
          <div className="eventstrip" aria-label="사건 목록">
            {events.map((e: any, i: number) => (
              <button key={i} className={`ev ev-${e.kind} ${e.t <= t ? "past" : ""}`} onClick={() => set({ mode: "replay", date, t: e.t })} title={e.label}>{e.t} {e.label}</button>
            ))}
            {events.length === 0 && <span className="muted small">사건 없음</span>}
          </div>
        </Card>
        {fq.error && <ErrorBox error={fq.error} what="재생 화면" />}
        {!F && !fq.error && <Loading />}
        {F && (
          <>
            <Card title={`${F.as_of_kst} 시점`} right={<Pill s={F.feed.state} />}>
              {F.market.status === "ok" ? (
                <KV items={[
                  ["지수", <span className={signClass(F.market.index.change_pct)}>{fmt.pct(F.market.index.change_pct)}</span>],
                  ["상승/하락", `${F.market.breadth.up}/${F.market.breadth.down} (${fmt.ratio(F.market.breadth.ratio)})`],
                  ["상위 테마", F.market.themes.slice(0, 3).map((x: any) => `${x.name}(${x.state})`).join(" · ")],
                  ["상장 종목 수(당일)", F.listed],
                ]} />
              ) : <Empty>{F.market.status}</Empty>}
              {F.gaps.length > 0 && <div className="note warn-text">수신 공백: {F.gaps.map((g: any) => `${g.symbol || "전체"} ${g.from}~${g.to} ${GAPK[g.kind] || g.kind}`).join(", ")} — 비어 있는 그대로 둡니다</div>}
            </Card>
            <Card title="그 시점 후보" sub="5분 간격 판정, 그 시점까지의 자료만">
              {F.candidates.length ? (
                <Table rowKey={(r) => r.symbol} selected={sel.symbol} onRow={(r) => set({ symbol: r.symbol })} cols={[
                  { k: "name", h: "종목" },
                  { k: "c", h: "등락", num: true, r: (r) => fmt.pct(r.inputs.change_pct) },
                  { k: "why", h: "이유", r: (r) => <span className="small">{r.reasons.join(" · ")}</span> },
                ]} rows={F.candidates} />
              ) : <Empty>후보 없음</Empty>}
            </Card>
            {sid && (
              <Card title={`전략 신호(${sid})`}>
                {F.signals.length ? <Table cols={[{ k: "name", h: "종목" }, { k: "s", h: "상태", r: (r) => <Pill s={r.status} /> }, { k: "p", h: "진행", r: (r) => r.progress || r.reason }]} rows={F.signals} /> : <Empty>후보 종목에 대한 신호 없음</Empty>}
              </Card>
            )}
          </>
        )}
      </div>
      <div className="col side">
        <Card title="기록 대조" sub="실시간처럼 매 분 계산해 기록한 신호를 재생 결과와 자동 대조">
          {!sid ? <Empty>전략을 먼저 고르세요(연구소)</Empty> : (
            <button onClick={recordVerify} disabled={busy}>{busy ? "기록·대조 중…" : `${date} 기록 후 대조`}</button>
          )}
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
        <Card title="이력(편입·탈락·재진입)">
          {F?.history?.length ? <Table cols={[{ k: "t", h: "시각" }, { k: "name", h: "종목" }, { k: "a", h: "", r: (r) => <Pill s={r.action} /> }]} rows={F.history} /> : <Empty>없음</Empty>}
        </Card>
      </div>
    </div>
  );
}
