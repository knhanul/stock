import { ConceptButton } from "../learn/Concept";
import { fmt, signClass } from "../api";
import { LineChart } from "../Chart";
import { Card, Empty, Pill, Table } from "../ui";

// 전 종목 장중 추세(분봉 최대 10분 지연 + 현재가 1분). 흐름 참고용 — 실시간 매매 판단은 키움 실시간.

export const trendOk = (t: any) => !!t && (t.status === "ok" || t.status === "stale");

const pp = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%p`);
const rankChg = (v: number | null | undefined) =>
  v == null ? <span className="muted xs">—</span> : v === 0 ? <span className="muted xs">유지</span>
    : <span className={v > 0 ? "up xs" : "down xs"}>{v > 0 ? "▲" : "▼"}{Math.abs(v)}</span>;

export function TrendMarketCard({ t, onTheme }: { t: any; onTheme: (tid: string) => void }) {
  const r = t.regime;
  return (
    <Card title="장중 흐름(전 종목)" sub={t.label}>
      {r ? (
        <>
          <div className="trend-regime">
            <Pill s={r.state} title={r.raw !== r.state ? `이번 바퀴 판정 ${r.raw}(두 바퀴 연속이면 바뀜)` : undefined} />
            <span className="small">{r.text}</span>
            {r.raw !== r.state && <span className="muted xs">· 이번 판정 {r.raw}(한 번 더 같으면 전환)</span>}
          </div>
          <div className="stats">
            <div className="stat"><div className="stat-l">30분 상승 비율</div><div className="stat-v">{fmt.ratio(r.up30)}</div><div className="stat-s">유동성 통과 {r.n_liquid}종목 기준</div></div>
            <div className="stat"><div className="stat-l">VWAP 위 비율 <ConceptButton k="vwap" /></div><div className="stat-v">{fmt.ratio(r.above_vwap)}</div><div className="stat-s">당일 고점 1% 이내 {fmt.ratio(r.near_high)}</div></div>
            <div className="stat"><div className="stat-l">시장 30분(거래대금 가중)</div><div className={`stat-v ${signClass(r.mkt_ret30)}`}>{fmt.pct(r.mkt_ret30)}</div><div className="stat-s">계산 {r.n_symbols?.toLocaleString()}종목(보통주·우선주, 분봉 있는 종목)</div></div>
          </div>
          {t.series?.length > 1 && (
            <LineChart xLabels={t.series.map((s: any) => s.t)} ymin={0} ymax={1} yFmt={(v) => `${Math.round(v * 100)}%`}
              series={[{ name: "30분 상승 비율", color: "#00b894", pts: t.series.map((s: any) => s.up30) },
                { name: "VWAP 위 비율", color: "#257de0", pts: t.series.map((s: any) => s.above_vwap) }]} />
          )}
        </>
      ) : <Empty>국면 자료가 아직 없습니다</Empty>}
      {t.rotation?.length > 0 && (
        <>
          <h4>테마 순환(30분 평균, 두 바퀴 평균 순위)</h4>
          <Table caption="테마 순환" rowKey={(x: any) => x.theme_id} onRow={(x: any) => onTheme(x.theme_id)} rowLabel={(x: any) => `${x.name} 테마 열기`} cols={[
            { k: "name", h: "테마", r: (x: any) => <>{x.rank}. {x.name}</> },
            { k: "r30", h: "30분 평균", num: true, r: (x: any) => <span className={signClass(x.ret30)}>{fmt.pct(x.ret30)}</span> },
            { k: "up", h: "30분 상승", num: true, r: (x: any) => fmt.ratio(x.up30) },
            { k: "chg", h: "30분 전 대비", num: true, r: (x: any) => rankChg(x.rank_change) },
          ]} rows={t.rotation} />
          {t.risers?.length > 0 && <div className="small muted">순위가 많이 오른 테마: {t.risers.map((x: any) => `${x.name}(▲${x.rank_change})`).join(", ")}</div>}
        </>
      )}
      <div className="small muted">{t.note} 분봉이 {t.params?.lag_max_min}분 넘게 늦은 종목 {t.counts?.excluded_lag ?? 0}개는 뺐습니다.</div>
    </Card>
  );
}

export function TrendCands({ t, title, onPick, sel }: { t: any; title: string; onPick: (s: string) => void; sel?: string }) {
  return (
    <Card title={title} sub={t.label}>
      {t.regime && <div className="small">시장 국면 <Pill s={t.regime.state} /> <span className="muted">{t.regime.text}</span></div>}
      {t.candidates?.length ? (
        <Table caption={title} rowKey={(r: any) => r.symbol} selected={sel} onRow={(r: any) => onPick(r.symbol)} rowLabel={(r: any) => `${r.name} 종목 열기`} cols={[
          { k: "name", h: "종목", r: (r: any) => <><b>{r.name}</b><div className="xs muted">{r.reasons.slice(0, 3).join(" · ")}</div></> },
          { k: "r30", h: "30분", num: true, r: (r: any) => <span className={signClass(r.ret30)}>{fmt.pct(r.ret30)}</span> },
          { k: "day", h: "당일", num: true, r: (r: any) => <span className={signClass(r.day_pct)}>{fmt.pct(r.day_pct)}</span> },
          { k: "rv", h: "평소 대비", num: true, r: (r: any) => (r.rv != null ? fmt.x(r.rv) : <span className="muted" title="과거 5일 미만 — 직전 30분 대비">{fmt.x(r.acc)}</span>) },
        ]} rows={t.candidates} />
      ) : <Empty>조건에 맞는 종목이 아직 없습니다</Empty>}
      {t.formula && <div className="xs muted">{t.formula}</div>}
    </Card>
  );
}

export function TrendThemeCard({ t, onPick, sel }: { t: any; onPick: (s: string) => void; sel?: string }) {
  const th = t.theme;
  return (
    <Card title={<>전 종목 추세(30분) <ConceptButton k="vwap" /></>} sub={t.label}>
      <div className="small">
        {th ? <>테마 30분 평균 <b className={signClass(th.ret30)}>{fmt.pct(th.ret30)}</b> · 30분 상승 {fmt.ratio(th.up30)} · VWAP 위 {fmt.ratio(th.above_vwap)} ·
          순위 {th.rank}위 {th.rank_30m_ago ? <>(30분 전 {th.rank_30m_ago}위 {rankChg(th.rank_change)})</> : null}</>
          : <span className="muted">계산 가능한 구성 종목이 {t.params?.theme_min}개 미만이라 테마 순위에서 뺐습니다.</span>}
        {t.regime && <> · 시장 국면 <Pill s={t.regime.state} /></>}
      </div>
      {t.members?.length ? (
        <Table caption="구성 종목 추세" rowKey={(r: any) => r.symbol} selected={sel} onRow={(r: any) => onPick(r.symbol)} rowLabel={(r: any) => `${r.name} 종목 열기`} cols={[
          { k: "name", h: "종목", r: (r: any) => <><b>{r.name}</b> <span className="muted small">{r.symbol}</span></> },
          { k: "r30", h: "30분", num: true, r: (r: any) => <span className={signClass(r.ret30)}>{fmt.pct(r.ret30)}</span> },
          { k: "vw", h: "VWAP", num: true, r: (r: any) => <span className={signClass(r.vwap_gap)}>{fmt.pct(r.vwap_gap, 1)}</span> },
          { k: "hod", h: "고점까지", num: true, r: (r: any) => (r.new_high ? <span className="up small">신고가</span> : fmt.pct(r.hod_gap, 1)) },
          { k: "rv", h: "평소 대비", num: true, r: (r: any) => fmt.x(r.rv) },
          { k: "rs", h: "테마 대비", num: true, r: (r: any) => <span className={signClass(r.rs_theme)}>{pp(r.rs_theme)}</span> },
        ]} rows={t.members} />
      ) : <Empty>계산된 구성 종목이 없습니다</Empty>}
      {t.missing > 0 && <div className="xs muted">구성 {t.members_total}개 중 {t.missing}개는 분봉 지연·오늘 체결 없음으로 뺐습니다.</div>}
    </Card>
  );
}
