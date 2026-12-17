import { useState } from "react";
import { api, fmt, signClass } from "../api";
import { useSel } from "../ctx";
import { useApi, useTimed } from "../hooks";
import { Card, Empty, ErrorBox, KV, Loading, Pill, Table, Tabs } from "../ui";

export function EvalView({ ev }: { ev: any }) {
  if (!ev) return null;
  return (
    <div>
      <div className="evalhead">
        <Pill s={ev.status} /> <b>{ev.progress || ""}</b> <span className="muted small">{ev.progress_note}</span>
        {ev.reason && <div className="note">{ev.reason}</div>}
        {ev.invalid_reason && <div className="note bad-text">무효 이유: {ev.invalid_reason}</div>}
      </div>
      <Table cols={[
        { k: "role", h: "구분", r: (r) => (r.role === "invalidate" ? <span className="bad-text small">무효 조건</span> : r.role === "step" ? <span className="small">{r.step}단계</span> : "") },
        { k: "text", h: "조건" },
        { k: "cur", h: "현재값", num: true, r: (r) => (r.missing ? <span className="muted">판단 불가</span> : r.current_text ?? "—") },
        { k: "ref", h: "기준", num: true, r: (r) => r.reference_text ?? "—" },
        { k: "ok", h: "지금", r: (r) => (r.missing ? <Pill s="판단 불가" /> : r.role === "invalidate" ? (r.satisfied_now ? <span className="bad-text">⚠ 무효 발생</span> : <span className="muted">해당 없음</span>) : r.satisfied_now ? <span className="ok-text">✓ 충족</span> : <span className="muted">✗ 미충족</span>) },
        { k: "first", h: "처음 충족", r: (r) => r.first_satisfied_kst?.slice(11, 16) || "—" },
      ]} rows={ev.conditions || []} />
      {ev.remaining?.length > 0 && <div className="small">남은 조건: {ev.remaining.join(" · ")}</div>}
      {ev.timeline?.length > 0 && (
        <ol className="timeline">
          {ev.timeline.map((x: any, i: number) => (
            <li key={i}><b>{x.t}</b> <Pill s={x.state} /> {(x.events || []).map((e: any) => `${e.type}${e.step ? ` ${e.step}` : ""}`).join(", ")}</li>
          ))}
        </ol>
      )}
    </div>
  );
}

export function Symbol() {
  const { sel, set, go, timeParams } = useSel();
  const [tab, setTab] = useState<"cand" | "not" | "ex" | "hist">("cand");
  const [f, setF] = useState({ min_value_rank: 15, min_rel_volume: 2.0, min_rel_strength: 1.0, kinds: "stock" });
  const disc = useTimed<any>("/api/discovery", f);
  const sid = sel.sid || "builtin:orb_story";
  const sq = useTimed<any>(sel.symbol ? `/api/symbols/${sel.symbol}` : null, { sid, version: sel.v });
  const strategies = useApi<any[]>("/api/strategies");
  const [msg, setMsg] = useState<string>("");
  const D = disc.data;

  async function watch() {
    try {
      const r = await api<any>("/api/watch", { method: "POST", body: { sid, version: sel.v, symbol: sel.symbol, date: sq.env?.context.date } });
      setMsg(r.data.existing ? "이미 관찰 중입니다" : "관찰 목록에 추가했습니다");
    } catch (e: any) {
      setMsg(`추가 실패: ${e.message}`);
    }
  }
  async function snapshot() {
    const qs2 = new URLSearchParams({ ...(timeParams as any), ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, String(v)])) });
    const r = await api<any>(`/api/discovery/snapshot?${qs2}`, { method: "POST" });
    setMsg(`후보 스냅숏 #${r.data.snap_id} 저장 (${r.data.new ? "새로 저장" : "같은 입력 재현 확인"}, 해시 ${r.data.payload_hash})`);
  }

  const S = sq.data;
  return (
    <div className="grid g-side-left wide-side">
      <div className="col side">
        <Card title="종목 발굴" sub={D ? `${D.as_of_kst?.slice(11, 16)} 기준 · 자료 ${D.data_until ?? "—"}분봉까지 · 필터 ${D.filter_hash}` : ""}
          right={<button className="ghost" onClick={snapshot}>후보 저장</button>}>
          <div className="filters">
            <label>거래대금 순위 이내 <input type="number" min={1} max={40} value={f.min_value_rank} onChange={(e) => setF({ ...f, min_value_rank: Number(e.target.value) })} /></label>
            <label>최근 15분 상대 거래량 ≥ <input type="number" step={0.1} value={f.min_rel_volume} onChange={(e) => setF({ ...f, min_rel_volume: Number(e.target.value) })} /></label>
            <label>시장 대비(%p) ≥ <input type="number" step={0.5} value={f.min_rel_strength} onChange={(e) => setF({ ...f, min_rel_strength: Number(e.target.value) })} /></label>
            <label>유형
              <select value={f.kinds} onChange={(e) => setF({ ...f, kinds: e.target.value })}>
                <option value="stock">보통주만</option>
                <option value="stock,etf,preferred,spac">보통주+ETF·우선주·스팩</option>
                <option value="stock,unclassified">보통주+미분류</option>
              </select>
            </label>
          </div>
          {disc.error && <ErrorBox error={disc.error} what="발굴" />}
          {D && (
            <>
              <div className="highlights small">
                {D.highlights.top_gain && <div>상승률 1위: <a onClick={() => set({ symbol: D.highlights.top_gain.symbol })}>{D.highlights.top_gain.name}</a> {fmt.pct(D.highlights.top_gain.change_pct)} <span className="muted">— {D.highlights.top_gain.why}</span></div>}
                {D.highlights.top_value && <div>거래대금 1위: <a onClick={() => set({ symbol: D.highlights.top_value.symbol })}>{D.highlights.top_value.name}</a> {fmt.big(D.highlights.top_value.value_cum)} <span className="muted">— {D.highlights.top_value.why}</span></div>}
                {D.highlights.first_movers?.length > 0 && <div>먼저 움직인 종목: {D.highlights.first_movers.map((x: any) => x.name).join(", ")}</div>}
              </div>
              <Tabs value={tab} onChange={setTab} options={[["cand", `후보 ${D.candidates.length}`], ["not", `미선정 ${D.not_selected.length}`], ["ex", `제외 ${D.excluded.length}`], ["hist", `이력 ${D.history.length}`]]} />
              {tab === "cand" && (D.candidates.length ? <CandTable rows={D.candidates} sel={sel.symbol} onPick={(s) => set({ symbol: s })} /> : <Empty>조건을 만족하는 후보가 없습니다</Empty>)}
              {tab === "not" && <CandTable rows={D.not_selected} sel={sel.symbol} onPick={(s) => set({ symbol: s })} />}
              {tab === "ex" && <Table cols={[{ k: "name", h: "종목" }, { k: "kind", h: "유형" }, { k: "reason", h: "제외 이유" }]} rows={D.excluded} />}
              {tab === "hist" && <Table cols={[{ k: "t", h: "시각" }, { k: "name", h: "종목" }, { k: "action", h: "변화", r: (r) => <Pill s={r.action} /> }, { k: "r", h: "이유", r: (r) => (r.reasons || []).join(" · ") }]} rows={D.history} />}
            </>
          )}
        </Card>
      </div>
      <div className="col">
        {!sel.symbol && <Card title="종목"><Empty>왼쪽 후보나 테마 화면에서 종목을 고르세요</Empty></Card>}
        {sq.error && <ErrorBox error={sq.error} what="종목" />}
        {sel.symbol && !S && !sq.error && <Loading />}
        {S && (
          <>
            <Card title={<>{S.symbol.name} <span className="muted small">{S.symbol.symbol} · {S.symbol.market} · {S.symbol.kind}</span></>}
              right={<Pill s={S.data_state.state} title={S.data_state.reason} />}>
              <KV items={[
                ["테마", S.themes.length ? S.themes.map((t: any) => <a key={t.theme_id} onClick={() => go("/theme", { theme: t.theme_id })}>{t.name} </a>) : "테마 없음"],
                ["상장", `${S.symbol.listed_date}${S.symbol.delisted_date ? ` · 폐지 ${S.symbol.delisted_date}` : ""}${S.listed ? "" : " (기준일에 존재하지 않음)"}`],
                ["자료 상태", `${S.data_state.state}${S.data_state.reason ? ` — ${S.data_state.reason}` : ""}`],
              ]} />
              <div className="actions">
                <button onClick={watch} disabled={!S.listed}>관찰 추가</button>
                <button className="ghost" onClick={() => go("/story")}>이야기 차트</button>
                <button className="ghost" onClick={() => go("/lab", { sid })}>연구소에서 수정</button>
                <button className="ghost" onClick={() => go("/experiment", { sid })}>가상 실험</button>
                {msg && <span className="small">{msg}</span>}
              </div>
            </Card>
            <Card title="기법으로 보기" sub="완성 봉 기준. 진행 정도는 수익 확률이 아닙니다"
              right={
                <select aria-label="전략 선택" value={sid} onChange={(e) => set({ sid: e.target.value, v: undefined })}>
                  {(strategies.data || []).map((s: any) => <option key={s.strategy_id} value={s.strategy_id}>{s.name} (v{s.latest}, {s.label})</option>)}
                </select>
              }>
              <div className="small muted">전략 {S.strategy.name} v{S.strategy.version} · <Pill s={S.strategy.label} /></div>
              <EvalView ev={S.evaluation} />
            </Card>
          </>
        )}
      </div>
    </div>
  );
}

function CandTable({ rows, sel, onPick }: { rows: any[]; sel?: string; onPick: (s: string) => void }) {
  return (
    <Table rowKey={(r) => r.symbol} selected={sel} onRow={(r) => onPick(r.symbol)} cols={[
      { k: "name", h: "종목", r: (r) => <><b>{r.name}</b>{r.history_status && <> <Pill s={r.history_status} /></>}</> },
      { k: "c", h: "등락", num: true, r: (r) => <span className={signClass(r.inputs.change_pct)}>{fmt.pct(r.inputs.change_pct)}</span> },
      { k: "rank", h: "대금순위", num: true, r: (r) => r.inputs.value_rank ?? "—" },
      { k: "rv", h: "15분 거래", num: true, r: (r) => fmt.x(r.inputs.rel_volume_15m) },
      { k: "why", h: "이유", r: (r) => <span className="small">{(r.reasons || []).join(" · ")}</span> },
    ]} rows={rows} />
  );
}
