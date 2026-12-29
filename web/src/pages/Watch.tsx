// 실시간 관찰: 요약(전체·근접·충족·무효·지연·관찰 중) → 왼쪽 목록(현재가·상태·남은 조건과 거리)과 알림 이력, 오른쪽 넓은 칸에 상세(차트·조건표·상태 이력·이 관찰의 알림).
// 관찰 해제는 되돌리기를 제공한다. 새 알림은 새로고침 없이 같은 응답(같은 날짜·기준 시각)에서 갱신된다.
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, qs } from "../api";
import { LineChart } from "../Chart";
import { useSel } from "../ctx";
import { BarSource, barOf, PriceCell, PriceLine, SymbolExtra, useQuotes, type Quote } from "../live";
import { ConceptButton } from "../learn/Concept";
import { useApi, useGuest, useNarrow, useScrollMemory, useTimed, useViewState } from "../hooks";
import { Card, Empty, ErrorBox, Loading, Pill, StaleBar, Table } from "../ui";
import { EvalView } from "./Symbol";

const BUCKETS = ["전체", "근접", "충족", "무효", "지연", "관찰 중"] as const;
type Bucket = (typeof BUCKETS)[number];
const BUCKET_HELP: Record<Bucket, string> = {
  전체: "모든 관찰",
  근접: "남은 조건이 하나(정의된 기법만)",
  충족: "조건 충족·결과 추적",
  무효: "무효 조건 발생",
  지연: "자료 지연·끊김으로 판단 보류",
  "관찰 중": "그 밖의 관찰",
};

interface View { bucket: Bucket; sel: number | null }

export function Watch() {
  const { set, go, timeParams, backRow } = useSel();
  const guest = useGuest();
  const q = useTimed<any>("/api/monitor");
  const d = q.data;
  const [view, setView] = useViewState<View>("watch", { bucket: "전체", sel: null });
  const [undo, setUndo] = useState<{ id: number; name: string } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  useScrollMemory("watch", !!d);
  const narrow = useNarrow();
  const stack = useNarrow(1100);   // 한 줄 배치에서는 상세가 알림 이력보다 먼저
  // 좁은 화면: 목록은 상태·다음 조건 먼저, 상세는 별도 패널(시트). 닫으면 원래 행으로 포커스 복귀
  const [sheet, setSheet] = useState(false);
  const lastBtn = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (!sheet) return;
    (document.querySelector(".sheet .sheet-close") as HTMLElement | null)?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") closeSheet(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sheet]);
  function closeSheet() {
    setSheet(false);
    window.setTimeout(() => (lastBtn.current || document.querySelector<HTMLElement>('.wlist button[aria-current="true"]'))?.focus(), 0);
  }

  // 돌아왔을 때 원래 관찰 행을 다시 선택
  useEffect(() => {
    if (backRow) setView({ ...view, sel: Number(backRow) });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [backRow]);

  // 특정 관찰로 바로 열기(/watch?watch_id=…, 홈의 관찰 행). 한 번 쓰고 주소에서 지운다: 이후 선택은 화면 보기 상태로 이어진다
  const [sp] = useSearchParams();
  const wanted = sp.get("watch_id");
  useEffect(() => {
    if (!wanted || !d || q.stale) return;
    if ((d.items ?? []).some((w: any) => String(w.watch_id) === wanted)) {
      setView({ bucket: "전체", sel: Number(wanted) });
      if (narrow) setSheet(true);
      window.scrollTo(0, 0);
    } else setMsg("그 관찰은 이 날짜의 목록에 없습니다. 해제했거나 다른 날짜의 관찰일 수 있습니다.");
    set({}, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted, !!d, q.stale]);

  // 새 알림 표시: 화면을 연 뒤 처음 보는 알림 키
  const seen = useRef<Set<string> | null>(null);
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  useEffect(() => {
    if (!d?.alerts) return;
    const keys: string[] = d.alerts.map((a: any) => a.alert_key);
    if (seen.current === null) { seen.current = new Set(keys); return; }
    const nw = keys.filter((k) => !seen.current!.has(k));
    if (nw.length) {
      nw.forEach((k) => seen.current!.add(k));
      setFresh((p) => new Set([...p, ...nw]));
    }
  }, [d?.alerts]);

  const items: any[] = d?.items ?? [];
  const quotes = useQuotes(items.map((w) => w.symbol));
  const shown = useMemo(() => (view.bucket === "전체" ? items : items.filter((w) => w.bucket === view.bucket)), [items, view.bucket]);
  const cur = items.find((w) => w.watch_id === view.sel) ?? (shown.length ? shown[0] : null);

  async function remove(w: any) {
    await api(`/api/watch/${w.watch_id}`, { method: "DELETE" });
    setUndo({ id: w.watch_id, name: `${w.name} · ${w.strategy_name} v${w.version}` });
    setMsg(null);
    if (view.sel === w.watch_id) setView({ ...view, sel: null });
    q.reload();
  }
  async function restore() {
    if (!undo) return;
    const r = (await api<any>(`/api/watch/${undo.id}/restore`, { method: "POST" })).data;
    setMsg(r.restored ? `${undo.name} 관찰을 되살렸습니다.` : `되살리지 않았습니다: ${r.reason ?? "이미 관찰 중"}`);
    setView({ ...view, sel: r.watch_id });
    setUndo(null);
    q.reload();
  }
  function openAlert(a: any) {
    // 알림 시각으로 이동(고정 시각 조회)
    set({ mode: "fixed", date: a.date, t: a.kst.slice(11, 16) });
  }

  if (q.error && !d) return <ErrorBox error={q.error} what="관찰 목록" onRetry={q.reload} />;
  if (!d) return <Loading />;

  const sum = d.summary ?? {};
  const alertCard = (
      <Card title={<>알림 이력 <ConceptButton k="alertlog" /></>} sub={d.alert_policy?.channel}>
        <p className="small muted">{d.alert_policy?.rule} · 같은 알림은 {d.alert_policy?.cooldown_min}분 동안 다시 기록하지 않습니다</p>
        {d.pin_room != null && d.alerts_generated && <p className="small muted">{d.auto_alerts?.on ? `이 화면을 닫아도 서버가 장중에 스스로 판정해 기록합니다${d.auto_alerts.last_run_kst ? ` · 마지막 판정 ${d.auto_alerts.last_run_kst.slice(11, 16)}` : ""}` : "자동 판정이 꺼져 있어 이 화면을 여는 동안에만 새 알림을 기록합니다."}</p>}
        <div aria-live="polite" className="small">{fresh.size > 0 && <b>새 알림 {fresh.size}건</b>}</div>
        {d.alerts?.length ? (
          <Table caption="알림 이력" rowKey={(a) => a.alert_key} onRow={openAlert}
            rowLabel={(a) => `${a.date} ${a.kst.slice(11, 16)} 알림 시각으로 이동`}
            cols={[
              { k: "t", h: "날짜·시각", r: (a) => <span className="num">{fresh.has(a.alert_key) && <span className="badge-new">새</span>} {a.date.slice(5)} {a.kst.slice(11, 16)}</span> },
              { k: "s", h: "상태", r: (a) => <Pill s={a.state} /> },
              { k: "m", h: "내용", r: (a) => <span className="small">{a.message}{a.suppressed_repeats ? ` (반복 ${a.suppressed_repeats}회 억제)` : ""}</span> },
            ]} rows={[...d.alerts].reverse()} />
        ) : <Empty>이 시각까지 알림이 없습니다.</Empty>}
      </Card>
  );
  return (
    <div className="col">
      <StaleBar on={!!q.stale} />
      {q.error && <ErrorBox error={q.error} what="관찰 목록 갱신" onRetry={q.reload} />}
      <Card title="관찰 요약" sub={`${d.date} · ${d.as_of_kst?.slice(11, 16)} 기준 · ${d.alerts_note}`}>
        <div className="chips" role="group" aria-label="관찰 상태 필터">
          {BUCKETS.map((b) => (
            <button key={b} className={`chip ${view.bucket === b ? "on" : ""}`} aria-pressed={view.bucket === b}
              title={BUCKET_HELP[b]} onClick={() => setView({ ...view, bucket: b })}>
              {b} <b className="num">{sum[b] ?? 0}</b>
            </button>
          ))}
        </div>
        {d.carry && items.length > 0 && <p className="small muted">관찰은 해제할 때까지 다음 거래일에도 이어집니다.{d.pin_room != null && <> 지금 {d.symbols}종목이 실시간 구독 자리를 씁니다.{d.symbols > d.pin_room && <span className="warn-text"> {d.pin_room}종목을 넘으면 추세 종목을 실시간으로 받을 자리가 줄어드니, 오래된 관찰은 해제하는 편이 좋습니다.</span>}</>}</p>}
        <details className="more small">
          <summary>집계 기준</summary>
          <p>{d.bucket_rule}</p>
          <p>{d.near_rule}</p>
        </details>
      </Card>

      {undo && (
        <div className="notice notice-muted" role="status">
          {undo.name} 관찰을 해제했습니다. <button className="link" onClick={restore}>되돌리기</button>
          <button className="link" onClick={() => setUndo(null)} aria-label="안내 닫기">닫기</button>
        </div>
      )}
      {msg && <div className="notice notice-muted" role="status">{msg}</div>}

      <div className="grid g-watch">
        <div className="col">
          <Card title={`관찰 목록 · ${view.bucket} ${shown.length}개`}>
            {items.length === 0 ? (guest ? <GuestTaste /> :
              <Empty action={<button onClick={() => go("/symbol", {}, { from: "실시간 관찰" })}>종목 찾기로 가기</button>}>
                관찰 중인 종목이 없습니다. 종목 화면에서 "관찰 등록"을 누르세요.
              </Empty>
            ) : shown.length === 0 ? (
              <Empty action={<button className="ghost" onClick={() => setView({ ...view, bucket: "전체" })}>전체 보기</button>}>
                '{view.bucket}' 상태인 관찰이 없습니다.
              </Empty>
            ) : narrow ? (
              <ul className="wlist" aria-label="관찰 목록">
                {shown.map((w) => (
                  <li key={w.watch_id}>
                    <button aria-current={cur?.watch_id === w.watch_id} aria-haspopup="dialog"
                      onClick={(e) => { lastBtn.current = e.currentTarget; setView({ ...view, sel: w.watch_id }); setSheet(true); }}>
                      <span className="w-name">{w.name} <span className="muted small">{w.strategy_name} v{w.version}</span></span>
                      <PriceCell q={quotes[w.symbol]} price={w.last_price} pct={w.change_pct} />
                      <span><Pill s={w.state} />{w.bucket !== w.state && <span className="small muted"> {w.bucket}</span>}</span>
                      <span className="w-next">다음: {remainText(w)} · {(w.last_change_kst ?? w.updated_kst)?.slice(11, 16)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <Table caption="관찰 목록" rowKey={(w) => String(w.watch_id)} selected={cur ? String(cur.watch_id) : undefined}
                onRow={(w) => setView({ ...view, sel: w.watch_id })}
                rowLabel={(w) => `${w.name} ${w.strategy_name} 상세 보기`}
                cols={[
                  { k: "name", h: "종목·기법", r: (w) => <><b>{w.name}</b><div className="xs muted w-sub">{w.strategy_name} v{w.version}{w.registered_date !== w.date && ` · ${w.registered_date.slice(5)} 등록`}</div></> },
                  { k: "px", h: "현재가", num: true, r: (w) => <PriceCell q={quotes[w.symbol]} price={w.last_price} pct={w.change_pct} /> },
                  { k: "state", h: "상태", r: (w) => <><Pill s={w.state} />{w.bucket !== w.state && w.bucket !== "관찰 중" && <div className="xs muted">{w.bucket}</div>}<div className="xs muted">{(w.last_change_kst ?? w.updated_kst)?.slice(11, 16)}</div></> },
                  { k: "rem", h: "남은 조건", r: (w) => <span className="small">{w.hold_reason ? <span className="muted">{w.hold_reason}</span> : remainText(w)}{gapOf(w) && <b className="w-gap">{gapOf(w)}</b>}</span> },
                ]} rows={shown} />
            )}
          </Card>
          {!stack && alertCard}
        </div>
        <div className="col side">
          {narrow && sheet && cur && (
            <>
              <div className="drawer-scrim" aria-hidden onClick={closeSheet} />
              <div className="sheet" role="dialog" aria-modal="true" aria-label={`${cur.name} 관찰 상세`}>
                <div className="sheet-h"><b>{cur.name} 상세</b><button className="ghost sheet-close" onClick={closeSheet}>닫기</button></div>
                <Detail w={cur} quote={quotes[cur.symbol]} alerts={(d.alerts ?? []).filter((a: any) => a.watch_id === cur.watch_id)} fresh={fresh}
                  timeParams={timeParams} onRemove={() => { closeSheet(); remove(cur); }} onAlert={openAlert}
                  onStory={() => go("/story", { symbol: cur.symbol, sid: cur.strategy_id, v: String(cur.version) }, { from: "실시간 관찰", row: String(cur.watch_id) })}
                  onLab={() => go("/lab", { sid: cur.strategy_id, v: String(cur.version) }, { from: "실시간 관찰", row: String(cur.watch_id) })} />
              </div>
            </>
          )}
          {!narrow && cur ? <Detail w={cur} quote={quotes[cur.symbol]} alerts={(d.alerts ?? []).filter((a: any) => a.watch_id === cur.watch_id)} fresh={fresh}
            timeParams={timeParams} onRemove={() => remove(cur)} onAlert={openAlert}
            onStory={() => go("/story", { symbol: cur.symbol, sid: cur.strategy_id, v: String(cur.version) }, { from: "실시간 관찰", row: String(cur.watch_id) })}
            onLab={() => go("/lab", { sid: cur.strategy_id, v: String(cur.version) }, { from: "실시간 관찰", row: String(cur.watch_id) })} />
            : !narrow && items.length > 0 && <Card title="상세"><Empty>목록에서 관찰을 고르세요.</Empty></Card>}
          {stack && alertCard}
        </div>
      </div>
    </div>
  );
}

export function remainText(w: any): string {
  if (w.state === "무효") return "무효(다시 관찰 조건 대기)";
  if (w.state === "충족" || w.state === "결과 추적") return "없음(충족)";
  const r: string[] = w.remaining ?? [];
  if (!r.length) return "-";
  return r.length === 1 ? r[0] : `${r[0]} 외 ${r.length - 1}개`;
}

/** 첫 번째 남은 조건까지의 거리(마지막 완성 봉 기준). 자료가 늦으면 말하지 않는다. */
function gapOf(w: any): string | null {
  if (w.hold_reason || !w.remaining?.length || w.state === "충족" || w.state === "결과 추적" || w.state === "무효") return null;
  return w.evaluation?.conditions?.find((c: any) => c.role !== "invalidate" && w.remaining[0].endsWith(c.text))?.gap_text ?? null;
}

function Detail({ w, quote, alerts, fresh, timeParams, onRemove, onAlert, onStory, onLab }: {
  w: any; quote?: Quote; alerts: any[]; fresh: Set<string>; timeParams: Record<string, string | undefined>;
  onRemove: () => void; onAlert: (a: any) => void; onStory: () => void; onLab: () => void;
}) {
  const guest = useGuest();
  const qs = new URLSearchParams(Object.entries({ ...timeParams, date: w.date }).filter(([, v]) => v) as [string, string][]).toString();
  const b = useApi<any>(`/api/bars/${w.symbol}?${qs}`);
  const bars: any[] = b.data?.bars ?? [];
  const [confirm, setConfirm] = useState(false);
  useEffect(() => setConfirm(false), [w.watch_id]);
  return (
    <Card title={<>{w.name} <span className="muted small">{w.symbol}</span> <Pill s={w.state} /></>}
      sub={`${w.strategy_name} v${w.version}${w.registered_date !== w.date ? ` · ${w.registered_date} 등록` : ""} · 자료 ${w.data_state.state}${w.hold_reason ? ` · 보류: ${w.hold_reason}` : ""}`}>
      <PriceLine q={quote} bar={barOf(b.data, { price: w.last_price, pct: w.change_pct, t: w.last_price_t })} />
      <div className="rowbtn btns">
        <button onClick={onStory}>종목 장면 차트</button>
        <button className="ghost" onClick={onLab}>기법 수정</button>
        {!confirm ? <button className="ghost" onClick={() => setConfirm(true)} disabled={guest} title={guest ? "로그인하면 해제할 수 있어요" : undefined}>관찰 해제</button>
          : <span className="small">해제할까요? <button className="ghost" onClick={onRemove}>해제</button> <button className="link" onClick={() => setConfirm(false)}>취소</button></span>}
      </div>
      {w.data_state.state !== "정상" && (
        <div className="notice notice-warn small" role="status">
          <b>자료 {w.data_state.state}</b> <ConceptButton k="quotelag" />{w.data_state.reason ? ` — ${w.data_state.reason}` : ""}.
          {" "}아래 가격·조건 값은 {w.data_state.cutoff ? `${lastBarLabel(w.data_state.cutoff)} 마지막 분봉` : "이용 가능한 분봉"} 기준이라 지금 시세와 다를 수 있습니다.
          {w.data_state.state === "분봉 늦음" ? " 분봉이 채워지면 자동으로 다시 판단합니다." : w.data_state.state === "무체결" ? " 체결이 생기면 자동으로 이어서 판단합니다." : ""}
        </div>
      )}
      {w.bucket !== "충족" && w.bucket !== "무효" && <p className="small">{w.near?.applicable ? (w.near.near ? "근접: 남은 조건이 하나입니다." : `남은 조건 ${w.near.left ?? "-"}개`) : "이 기법은 근접 판단을 하지 않습니다."} <ConceptButton k="near" /></p>}
      <h4>가격(기준 시각까지)</h4>
      {b.error ? <ErrorBox error={b.error} what="분봉" onRetry={b.reload} /> : bars.length > 1 ? (
        <LineChart height={140} xLabels={bars.map((r) => r.t)} yFmt={(v) => v.toLocaleString("ko-KR")}
          ymin={Math.min(...bars.map((r) => r.c))} ymax={Math.max(...bars.map((r) => r.c))}
          series={[{ name: "종가", color: "#1c64d1", pts: bars.map((r) => r.c) }]} />
      ) : <Empty>{b.data ? "기준 시각까지 이용 가능한 봉이 없습니다." : "불러오는 중…"}</Empty>}
      <BarSource d={b.data} />
      <EvalView ev={w.evaluation} name={w.strategy_name} />
      <SymbolExtra symbol={w.symbol} />
      <h4>상태 이력</h4>
      {w.transitions.length ? (
        <ol className="timeline">
          {w.transitions.map((t: any, i: number) => (
            <li key={i}><b className="num">{t.t}</b> {t.from && <span className="muted small">{t.from} → </span>}<Pill s={t.state} /> <span className="small">{t.reason}</span>
              {t.bar_end_kst && <span className="small muted"> · 봉 {t.bar_end_kst.slice(11, 16)} 마감 자료</span>}
              {t.after_signal_pct !== undefined && t.after_signal_pct !== null && <span className="small"> · 신호 후 {t.after_signal_pct}%</span>}
            </li>
          ))}
        </ol>
      ) : <Empty>아직 상태 변화가 없습니다.</Empty>}
      <h4>이 관찰의 알림</h4>
      {alerts.length ? (
        <ul className="plain">
          {alerts.map((a) => (
            <li key={a.alert_key}>
              <button className="link" onClick={() => onAlert(a)} aria-label={`${a.date} ${a.kst.slice(11, 16)} 시각으로 이동`}>
                {fresh.has(a.alert_key) && <span className="badge-new">새</span>} {a.date} {a.kst.slice(11, 16)}
              </button> <Pill s={a.state} /> <span className="small">{a.message}</span>
            </li>
          ))}
        </ul>
      ) : <Empty>이 관찰의 알림이 없습니다.</Empty>}
    </Card>
  );
}

/** 분 인덱스 cutoff(마지막 봉 +1) → 마지막 분봉 시각 HH:MM(09:00 시작). */
function lastBarLabel(cutoff: number): string {
  const m = 9 * 60 + cutoff - 1;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

/** 로그인 전 맛보기: 지금 조건에 포착된 종목 3개를 관찰하면 어떻게 보이는지(실제 조회만, 저장·알림 없음) */
function GuestTaste() {
  const { go, timeParams } = useSel();
  const dq = useApi<any>(`/api/discovery${qs(timeParams)}`);
  const list: any[] = (dq.data?.candidates || []).slice(0, 3);
  return (
    <div className="watch-taste">
      <p className="small">로그인하면 고른 종목을 기법 조건으로 지켜보고, 조건이 차거나 깨질 때 이 화면에 알림을 남깁니다. 아래는 지금 조건에 포착된 종목으로 본 맛보기입니다.</p>
      {!dq.data ? (dq.error ? <p className="small muted">맛보기 종목을 불러오지 못했습니다.</p> : <Loading />) : list.length === 0 ? <p className="small muted">지금은 조건에 포착된 종목이 없어 맛보기를 보여 드릴 수 없습니다.</p> : (
        <ul className="home-rows" aria-label="관찰 맛보기">{list.map((r) => (
          <li key={r.symbol}><button type="button" className="home-row" onClick={() => go("/symbol", { symbol: r.symbol }, { from: "관찰 맛보기", why: (r.reasons || []).slice(0, 3).join(" · ") })}>
            <b>{r.name}</b><span className="muted small">예시 · 관찰 중</span>
            <span className="sub">{(r.reasons || []).slice(0, 3).join(" · ") || "채운 조건은 종목 화면에서 볼 수 있습니다"}</span>
          </button></li>))}</ul>)}
      <p className="xs muted">추천이 아닙니다. 맛보기 종목은 저장하지 않고 알림도 만들지 않습니다.</p>
    </div>
  );
}
