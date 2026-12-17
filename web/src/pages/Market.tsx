import { useState } from "react";
import { fmt, signClass } from "../api";
import { useSel } from "../ctx";
import { useTimed } from "../hooks";
import { Card, Empty, ErrorBox, Loading, Pill, Stat, Table } from "../ui";

const KIND: Record<string, string> = { etf: "ETF", preferred: "우선주", spac: "스팩", unclassified: "미분류", stock: "보통주" };

export function Market() {
  const { go } = useSel();
  const q = useTimed<any>("/api/market");
  const aiq = useTimed<any>("/api/ai/market");
  const [ev, setEv] = useState<string | null>(null);
  const m = q.data;
  if (q.error) return <ErrorBox error={q.error} what="시장 요약" />;
  if (!m) return <Loading />;
  if (m.status !== "ok") {
    return (
      <Card title="시장 요약">
        <Empty>
          {m.status} — {m.reason || "기준 시각에 이용 가능한 자료가 없습니다."} <br />
          <span className="small">자료가 없을 때는 값을 0으로 채우지 않고 비워 둡니다.</span>
        </Empty>
      </Card>
    );
  }
  const evd = ev ? m.evidence[ev] : null;
  return (
    <div className="grid g-main">
      <div className="col">
        <Card title="지금 시장" sub={`${m.scope.label} · 근거 숫자는 문장 옆 표시를 누르면 볼 수 있습니다`}>
          <div className="stats">
            <Stat label="지수 등락률(전일 대비)" value={fmt.pct(m.index.change_pct)} cls={signClass(m.index.change_pct)}
              sub={`최근 1·3·5분 ${fmt.pct(m.index.change_recent["1"])} · ${fmt.pct(m.index.change_recent["3"])} · ${fmt.pct(m.index.change_recent["5"])}`} />
            <Stat label="오른 종목 / 내린 종목" value={<><span className="up">{m.breadth.up}</span> / <span className="down">{m.breadth.down}</span></>}
              sub={`상승 비율 ${fmt.ratio(m.breadth.ratio)} · 5분 변화 ${m.breadth.ratio_change_pp["5"] ?? "—"}%p`} />
            <Stat label="누적 거래대금" value={fmt.big(m.trade_value.cum)}
              sub={m.trade_value.status === "비교 가능" ? `전일 같은 시각의 ${fmt.x(m.trade_value.ratio)}` : `전일 비교: ${m.trade_value.status}`} />
            <Stat label="1분 변동성" value={m.volatility_1m_pct === null ? "—" : `${m.volatility_1m_pct.toFixed(3)}%`} sub="지수 1분 변화의 표준편차" />
          </div>
          {m.divergence.flag && <div className="note warn-text">⚠ {m.divergence.text}</div>}
        </Card>

        <Card title="시장 해설" sub="모든 숫자는 아래 근거와 같은 값입니다. 원인을 단정하지 않습니다."
          right={<span className="muted small">{aiq.data?.ai_status || "기본 해설"}</span>}>
          <ol className="sentences">
            {m.commentary.map((s: any) => (
              <li key={s.id}>
                {s.text}{" "}
                {s.evidence.map((e: string) => (
                  <button key={e} className={`evchip ${ev === e ? "on" : ""}`} onClick={() => setEv(ev === e ? null : e)} title="근거 보기">{e}</button>
                ))}
              </li>
            ))}
          </ol>
          {evd && (
            <div className="evidence" role="note">
              <b>{evd.label}</b>: {typeof evd.value === "number" ? fmt.num(evd.value, 3) : String(evd.value)}{evd.unit && ` (${evd.unit})`} · 기준 {evd.basis} · 시각 {evd.as_of_kst}
              {evd.data_until && ` · 자료 ${evd.data_until}분봉까지`}
            </div>
          )}
          {aiq.data && <div className="muted small">AI 해설: {aiq.data.source} {aiq.data.ai_status ? `· ${aiq.data.ai_status}` : ""}</div>}
        </Card>

        <Card title="테마 흐름" sub="행을 누르면 테마 화면으로 이동하고 선택이 유지됩니다">
          <Table rowKey={(r) => r.theme_id} onRow={(r) => go("/theme", { theme: r.theme_id })}
            cols={[
              { k: "rank", h: "순위", r: (r) => <>{r.rank}{r.rank_change ? <span className={r.rank_change > 0 ? "up small" : "down small"}> {r.rank_change > 0 ? "▲" : "▼"}{Math.abs(r.rank_change)}</span> : null}</> },
              { k: "name", h: "테마", r: (r) => <b>{r.name}</b> },
              { k: "state", h: "상태", r: (r) => <Pill s={r.state} /> },
              { k: "share", h: "거래대금 점유", num: true, r: (r) => <>{fmt.ratio(r.share)} <span className="muted small">{r.share_change_10m_pp > 0 ? "+" : ""}{r.share_change_10m_pp}%p</span></> },
              { k: "breadth", h: "상승 종목", num: true, r: (r) => `${r.up}/${r.members_observed}` },
              { k: "avg", h: "평균 등락", num: true, r: (r) => <span className={signClass(r.avg_change_pct)}>{fmt.pct(r.avg_change_pct)}</span> },
              { k: "rs", h: "시장 대비", num: true, r: (r) => <span className={signClass(r.rel_strength_pp)}>{r.rel_strength_pp > 0 ? "+" : ""}{r.rel_strength_pp?.toFixed(2)}%p</span> },
              { k: "vr", h: "전일 동시간", num: true, r: (r) => fmt.x(r.value_ratio_prev_day) },
              { k: "leader", h: "대장주", r: (r) => <>{r.leader_name}{r.leader_changed && <span className="pill pill-warn">교체</span>}</> },
              { k: "conc", h: "쏠림", r: (r) => (r.single_stock_concentration ? <span className="warn-text small">한 종목 {fmt.ratio(r.concentration_10m)}</span> : <span className="muted small">{fmt.ratio(r.concentration_10m)}</span>) },
              { k: "cov", h: "관측", r: (r) => <span className="muted small">{r.coverage_label}</span> },
            ]}
            rows={m.themes} />
        </Card>
      </div>
      <div className="col side">
        <Card title="별도 표시 종목" sub="ETF·우선주·스팩·미분류는 시장 집계와 섞지 않습니다">
          <Table cols={[
            { k: "name", h: "이름" },
            { k: "kind", h: "유형", r: (r) => KIND[r.kind] || r.kind },
            { k: "c", h: "등락", num: true, r: (r) => <span className={signClass(r.change_pct)}>{fmt.pct(r.change_pct)}</span> },
          ]} rows={m.others} />
        </Card>
        <Card title="테마 상태 기준" sub="실험용 기준(설명용 수치)">
          <ul className="small plain">
            <li><b>움직임 감지</b>: 거래대금이 전일 동시간 1.5배 이상이거나 점유율이 늘어남</li>
            <li><b>확산</b>: 구성 종목 60% 이상 상승, 2% 이상 오른 종목 3개 이상, 한 종목 쏠림 60% 이하</li>
            <li><b>주도</b>: 확산이 3번 연속 유지</li>
            <li><b>약화·소멸</b>: 상승 비율·거래대금이 기준 아래로</li>
            <li>한 종목만 급등하면 <b>확산</b>이 아닙니다</li>
          </ul>
        </Card>
      </div>
    </div>
  );
}
