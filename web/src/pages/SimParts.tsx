// 가상 실험·일괄 검증 공통 부품: 결과 보고(표본 → 신호·체결·미체결 → 비용 전후 → 최대 손실 → 한계와 근거),
// 거래 표(행 선택), 거래 상세(신호·부분 체결·청산 시점의 차트·재생으로 이동).
import { fmt, signClass } from "../api";
import { LineChart } from "../Chart";
import { ConceptButton } from "../learn/Concept";
import { Card, Empty, Stat, Table } from "../ui";

/** help: 용어 설명 버튼. 보고서를 나란히 둘 때는 하나에만 켠다 */
export function ReportView({ rp, title = "결과", help = true }: { rp: any; title?: string; help?: boolean }) {
  if (!rp) return null;
  const s = rp.sample;
  const p = rp.perf;
  const l = rp.loss;
  return (
    <div className="report">
      <section aria-label={`${title}: 표본`}>
        <h4>1. 표본 {help && <ConceptButton k="sample" />}</h4>
        <div className="stats">
          <Stat label={<>신호 {help && <ConceptButton k="dupsignal" />}</>} value={`${s.signals}건`} sub={`${s.days}거래일`} />
          <Stat label={<>체결 {help && <ConceptButton k="fill" />}</>} value={`${s.filled}건`} sub={s.partial ? `부분 체결 ${s.partial}건` : ""} />
          <Stat label="미체결" value={`${s.unfilled}건`} sub={Object.entries(s.unfilled_by_reason || {}).map(([k, v]) => `${k} ${v}`).join(", ")} />
        </div>
        <p className={s.small_sample ? "note warn-text" : "small muted"} role="note">{s.note}</p>
      </section>
      <section aria-label={`${title}: 성과`}>
        <h4>2. 비용 전후 성과</h4>
        {!p ? <Empty>체결된 거래가 없어 성과가 없습니다</Empty> : (
          <div className="stats">
            <Stat label="비용 전 손익" value={fmt.won(p.gross)} cls={signClass(p.gross)} sub={`평균 ${fmt.pct(p.avg_ret_gross_pct)}`} />
            <Stat label={<>비용 {help && <ConceptButton k="cost" />}</>} value={fmt.won(p.cost)} sub="수수료·세금(슬리피지는 체결가에 이미 반영)" />
            <Stat label="비용 후 손익" value={fmt.won(p.net)} cls={signClass(p.net)} sub={`평균 ${fmt.pct(p.avg_ret_net_pct)}`} />
            {p.win_rate !== null && p.win_rate !== undefined
              ? <div className={`stat ${s.small_sample ? "muted-stat" : ""}`}><div className="stat-l">승률 {help && <ConceptButton k="winrate" />}</div><div className="stat-v small">{fmt.ratio(p.win_rate)}</div>{p.win_rate_note && <div className="stat-s">{p.win_rate_note}</div>}</div>
              : <div className="stat muted-stat"><div className="stat-l">승률 {help && <ConceptButton k="winrate" />}</div><div className="stat-v small">—</div><div className="stat-s">{p.win_rate_note}</div></div>}
          </div>
        )}
      </section>
      <section aria-label={`${title}: 최대 손실`}>
        <h4>3. 최대 손실 {help && <ConceptButton k="drawdown" />}</h4>
        {!l ? <Empty>거래가 없어 손실을 셀 수 없습니다.</Empty> : (
          <>
            <div className="stats">
              <Stat label="가장 큰 손실 거래" value={fmt.won(l.worst_trade.net)} cls={signClass(l.worst_trade.net)} sub={`${l.worst_trade.date} ${l.worst_trade.symbol} (${fmt.pct(l.worst_trade.ret_net_pct)})`} />
              <Stat label="최대 연속 손실" value={`${l.max_consecutive_losses}회`} />
              {l.allocation.defined && <Stat label="최대 낙폭" value={fmt.won(l.max_drawdown)} sub={l.max_drawdown_pct !== null ? `투입 금액 대비 ${fmt.pct(l.max_drawdown_pct)}` : ""} />}
            </div>
            {l.allocation.defined && l.equity_curve?.length > 1 ? (
              <figure className="eq">
                <figcaption className="small muted">자산 곡선(투입 금액 기준, 거래 청산 순) · {l.allocation.reason}</figcaption>
                <LineChart height={140} xLabels={l.equity_curve.map((x: any) => x.label)} yFmt={(v) => fmt.won(v)}
                  ymin={Math.min(...l.equity_curve.map((x: any) => x.equity))} ymax={Math.max(...l.equity_curve.map((x: any) => x.equity))}
                  series={[{ name: "자산", color: "#1c64d1", pts: l.equity_curve.map((x: any) => x.equity) }]} />
              </figure>
            ) : <p className="small muted">자산 곡선·낙폭 생략: {l.allocation.defined ? "거래가 2건 미만" : l.allocation.reason} {help && <ConceptButton k="alloc" />}</p>}
          </>
        )}
      </section>
      <section aria-label={`${title}: 한계와 근거`}>
        <h4>4. 한계와 근거</h4>
        <ul className="small">{rp.limits.map((x: string) => <li key={x}>{x}</li>)}</ul>
      </section>
    </div>
  );
}

/** 'HH:MM:SS'가 있는 KST 문자열 → 그 시각(초 포함). 신호는 자료 도착 시각이라 초가 있다. */
const hms = (kst?: string | null) => (kst ? kst.slice(11, 19) : undefined);

export function tradeMoments(t: any): { label: string; t: string }[] {
  const out: { label: string; t: string }[] = [];
  out.push({ label: `신호 확정 ${hms(t.signal_kst)}`, t: hms(t.signal_kst)! });
  for (const f of t.fills || []) out.push({ label: `${(t.fills || []).length > 1 ? "부분 " : ""}체결 ${f.t} ${fmt.num(f.qty)}주`, t: hms(f.kst)! });
  if (t.times?.exit) out.push({ label: `청산 ${t.times.exit.slice(0, 5)} ${t.exit_reason || ""}`, t: t.times.exit });
  return out;
}

export function TradesTable({ rows, selected, onSelect, caption = "거래 내역" }: { rows: any[]; selected?: string | null; onSelect?: (r: any) => void; caption?: string }) {
  return (
    <Table caption={caption} rowKey={(r) => r.key || `${r.date}|${r.symbol}|${r.signal_i}`} selected={selected || undefined} onRow={onSelect}
      rowLabel={(r) => `${r.date} ${r.symbol} ${r.signal_t} 거래 상세`}
      cols={[
        { k: "date", h: "날짜", r: (r) => <span className="num">{r.date}</span> },
        { k: "symbol", h: "종목" },
        { k: "sig", h: "신호", r: (r) => r.signal_t },
        { k: "fill", h: "체결", r: (r) => r.fill_t || <span className="muted">{r.status}</span> },
        { k: "qty", h: "수량", num: true, r: (r) => (r.qty ? `${fmt.num(r.qty)}${r.qty !== r.qty_wanted ? `/${fmt.num(r.qty_wanted)}` : ""}` : "—") },
        { k: "exit", h: "청산", r: (r) => `${r.exit_t || "—"} ${r.exit_reason || ""}` },
        { k: "net", h: "비용 후", num: true, r: (r) => (r.net !== undefined ? <span className={signClass(r.net)}>{fmt.won(r.net)}</span> : "—") },
        { k: "ret", h: "수익률", num: true, r: (r) => (r.ret_net_pct !== undefined ? <span className={signClass(r.ret_net_pct)}>{fmt.pct(r.ret_net_pct)}</span> : "—") },
        { k: "flags", h: "표시", r: (r) => <span className="small">{[...(r.flags || []).slice(0, 1), r.alternative ? `낙관적 대안 ${fmt.won(r.alternative.net)}` : ""].filter(Boolean).join(" · ")}</span> },
      ]} rows={rows} />
  );
}

export function TradeDetail({ t, onChart, onReplay }: { t: any; onChart: (t: any, at: string) => void; onReplay: (t: any, at: string) => void }) {
  if (!t) return <Card title="거래 상세"><Empty>표에서 거래를 고르세요</Empty></Card>;
  const ms = tradeMoments(t);
  return (
    <Card title={`거래 상세 · ${t.date} ${t.symbol}`} sub={t.fill_rule}>
      <ol className="moments">
        {ms.map((m) => (
          <li key={m.label}>
            <b>{m.label}</b>
            <span className="rowbtn">
              <button className="ghost" onClick={() => onChart(t, m.t)} aria-label={`${m.label} 시점 차트`}>차트</button>
              <button className="ghost" onClick={() => onReplay(t, m.t)} aria-label={`${m.label} 시점 재생`}>재생</button>
            </span>
          </li>
        ))}
      </ol>
      {(t.flags || []).length > 0 && <ul className="small">{t.flags.map((f: string) => <li key={f}>{f}{f.includes("순서 불명") ? <> <ConceptButton k="intrabar" /></> : f.startsWith("부분 체결") ? <> <ConceptButton k="partial" /></> : null}</li>)}</ul>}
    </Card>
  );
}
