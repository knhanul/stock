import { useState } from "react";
import { NavLink } from "react-router-dom";
import { api, qs } from "./api";
import { useSel } from "./ctx";
import { useApi } from "./hooks";
import { Pill } from "./ui";

export const NAV: [string, string][] = [
  ["/", "시장"],
  ["/theme", "테마"],
  ["/symbol", "종목"],
  ["/watch", "관찰"],
  ["/story", "이야기 차트"],
  ["/lab", "연구소"],
  ["/experiment", "가상 실험"],
  ["/replay", "재생"],
  ["/batch", "일괄 검증"],
  ["/ops", "운영"],
];

export function TopBar() {
  const { sel, set, link, timeParams } = useSel();
  const ctxQ = useApi<any>(`/api/context${qs(timeParams)}`, { poll: sel.mode === "live" ? 3000 : undefined });
  const c = ctxQ.env?.context;
  const d = ctxQ.data;
  const [busy, setBusy] = useState(false);

  async function clock(body: any) {
    setBusy(true);
    try {
      await api("/api/clock", { method: "POST", body });
      ctxQ.reload();
    } finally {
      setBusy(false);
    }
  }
  async function feed(scenario: string) {
    await api("/api/feed", { method: "POST", body: { scenario } });
    ctxQ.reload();
    window.dispatchEvent(new Event("stockapp:refresh"));
  }

  const hhmm = c?.as_of_kst?.slice(11, 16) || "09:30";
  return (
    <header className="topbar">
      <div className="tb-row">
        <div className="brand">
          <span className="logo">이야기가 있는 스톡</span>
          <span className="badge-syn" title="모든 자료는 합성(가상)입니다. 실제 시장·실제 종목이 아닙니다.">합성 자료 · 실제 시장 아님</span>
        </div>
        <div className="tb-ctrl">
          <label>
            기준
            <select aria-label="기준 시각 모드" value={sel.mode}
              onChange={(e) => {
                const m = e.target.value as "live" | "fixed" | "replay";
                if (m === "live") set({ mode: "live", date: undefined, t: undefined });
                else set({ mode: m, date: sel.date || c?.date || d?.live_date, t: sel.t || hhmm });
              }}>
              <option value="live">실시간(합성 시계)</option>
              <option value="fixed">시각 고정</option>
              <option value="replay">재생(과거 시점)</option>
            </select>
          </label>
          {sel.mode !== "live" ? (
            <>
              <select aria-label="날짜" value={sel.date || ""} onChange={(e) => set({ date: e.target.value })}>
                {(d?.days || []).map((x: string) => <option key={x} value={x}>{x}</option>)}
              </select>
              <input aria-label="시각" type="time" step={60} min="09:00" max="15:40" value={sel.t || "09:30"} onChange={(e) => set({ t: e.target.value })} />
              <button className="ghost" onClick={() => set({ t: stepT(sel.t || "09:30", -1) })} title="1분 전">−1분</button>
              <button className="ghost" onClick={() => set({ t: stepT(sel.t || "09:30", 1) })} title="1분 후">+1분</button>
            </>
          ) : (
            <>
              <span className="clock" aria-label="합성 시계">{c?.as_of_kst?.slice(11) || "—"}</span>
              {d?.clock?.paused ? (
                <button disabled={busy} onClick={() => clock({ action: "resume" })}>▶ 계속</button>
              ) : (
                <button disabled={busy} onClick={() => clock({ action: "pause" })}>❚❚ 멈춤</button>
              )}
              <select aria-label="배속" value={String(d?.clock?.speed ?? 1)} onChange={(e) => clock({ action: "speed", speed: Number(e.target.value) })}>
                {[1, 5, 30, 60].map((s) => <option key={s} value={s}>{s}배속</option>)}
              </select>
              <input aria-label="합성 시계 이동" type="time" step={60} defaultValue="" onChange={(e) => e.target.value && clock({ action: "set", t: e.target.value })} title="합성 시계를 이 시각으로 이동" />
              <label>
                피드
                <select aria-label="피드 장면" value={c?.feed_scenario || "normal"} onChange={(e) => feed(e.target.value)}>
                  {Object.entries(d?.feed_scenarios || { normal: "정상" }).map(([k, v]) => <option key={k} value={k}>{String(v)}</option>)}
                </select>
              </label>
            </>
          )}
        </div>
      </div>
      <div className="tb-row tb-ctx" aria-label="맥락">
        <span>
          기준 시각 <b>{c?.as_of_kst || "—"}</b> <span className="muted">({c?.mode_label || "—"})</span>
        </span>
        <span>
          수신 <Pill s={c?.feed?.state} title={c?.feed?.reason} />
          {c?.feed?.last_data_kst && <span className="muted small"> 마지막 자료 {c.feed.last_data_kst.slice(11, 16)}{c.feed.age_s ? ` · ${c.feed.age_s}초 전` : ""}</span>}
        </span>
        <span className={c?.scope === "full" ? "" : "warn-text"}>관측 범위: {c?.scope_label || "—"}</span>
        <span className="muted small">{c?.verification}</span>
        {ctxQ.error && <span className="pill pill-bad">서버 연결 오류: {ctxQ.error.message}</span>}
        <span className="chips">
          {sel.theme && <Chip label={`테마 ${sel.theme}`} onX={() => set({ theme: undefined })} />}
          {sel.symbol && <Chip label={`종목 ${sel.symbol}`} onX={() => set({ symbol: undefined })} />}
          {sel.sid && <Chip label={`전략 ${sel.sid}${sel.v ? ` v${sel.v}` : ""}`} onX={() => set({ sid: undefined, v: undefined })} />}
        </span>
      </div>
      <nav className="nav">
        {NAV.map(([p, l]) => (
          <NavLink key={p} to={link(p)} end={p === "/"} className={({ isActive }) => (isActive ? "on" : "")}>
            {l}
          </NavLink>
        ))}
      </nav>
    </header>
  );
}

function Chip({ label, onX }: { label: string; onX: () => void }) {
  return (
    <span className="chip">
      {label}
      <button aria-label={`${label} 선택 해제`} onClick={onX}>×</button>
    </span>
  );
}

export function stepT(t: string, d: number): string {
  const [h, m] = t.split(":").map(Number);
  let x = h * 60 + m + d;
  x = Math.max(9 * 60, Math.min(15 * 60 + 40, x));
  return `${String(Math.floor(x / 60)).padStart(2, "0")}:${String(x % 60).padStart(2, "0")}`;
}
