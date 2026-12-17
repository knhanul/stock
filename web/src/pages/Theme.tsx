import { fmt, signClass } from "../api";
import { LineChart } from "../Chart";
import { themeSwitch, useSel } from "../ctx";
import { useMeta, useTimed } from "../hooks";
import { Card, Empty, ErrorBox, KV, Loading, Pill, StaleBar, Table } from "../ui";

export function Theme() {
  const { sel, set, go } = useSel();
  const meta = useMeta().data;
  const mk = useTimed<any>("/api/market");
  const tid = sel.theme || mk.data?.themes?.[0]?.theme_id;
  const openSym = (sym: string) => go("/symbol", { symbol: sym, theme: tid }, { from: "테마 탐색", row: sym });
  const q = useTimed<any>(tid ? `/api/themes/${tid}` : null);
  const d = q.data;
  return (
    <div className="grid g-side-left">
      <div className="col side">
        <Card title="테마 선택">
          {mk.error && <ErrorBox error={mk.error} />}
          <ul className="picker">
            {(mk.data?.themes || []).map((t: any) => (
              <li key={t.theme_id}>
                <button className={t.theme_id === tid ? "on" : ""} onClick={() => set(themeSwitch(sel, t.theme_id, meta?.theme_members))}>
                  <span>{t.name}</span> <Pill s={t.state} />
                </button>
              </li>
            ))}
          </ul>
          {mk.data && mk.data.status !== "ok" && <Empty>시장 자료 없음</Empty>}
        </Card>
      </div>
      <div className="col">
        {q.error && <ErrorBox error={q.error} what="테마" onRetry={q.reload} />}
        <StaleBar on={q.stale} />
        {d && d.status === "자료 없음" && <Card title="테마"><Empty>기준 시각에 이용할 수 있는 자료가 없습니다.</Empty></Card>}
        {!d && !q.error && tid && <Loading />}
        {d && d.theme && (
          <>
            <Card className="hero" title={<>{d.theme.name} <Pill s={d.theme.state} /></>} sub={d.membership_note}>
              <p className="lede">{d.theme.movement?.text}</p>
              <div className="stagepath" aria-label="테마 단계(실제 관측한 단계만 진하게)">
                {d.stages.map((x: any, i: number) => (
                  <span key={x.state} style={{ display: "contents" }}>
                    {i > 0 && <span className="arr" aria-hidden>→</span>}
                    <span className={`stg ${x.observed ? "seen" : ""} ${x.current ? "cur" : ""}`} title={x.first_at ? `처음 ${x.first_at}` : "관측되지 않음"}>
                      {x.state}{x.observed ? ` ${x.first_at}` : ""}{x.current ? " · 현재" : ""}
                    </span>
                  </span>
                ))}
                {d.reignite.length > 0 && <Pill s="재점화" title={d.reignite.map((r: any) => r.t).join(", ")} />}
              </div>
              {d.current_state && <div className="small">현재 단계 <b>{d.current_state.state}</b> · {d.current_state.since}부터 {d.current_state.minutes}분째 · 전환 이유: {d.current_state.reason}</div>}
              {d.leader_changes.length > 1 && <div className="small">주도주 교체: {d.leader_changes.map((l: any) => `${l.t} ${l.from ? `${l.from} → ` : ""}${l.name}`).join(" · ")}</div>}
              <div className="roles" style={{ marginTop: 10 }}>
                {([["first_mover", "먼저 움직인 종목"], ["top_value", "거래대금 1위"], ["top_gain", "상승률 1위"]] as const).map(([k, l]) => {
                  const r = d.roles[k];
                  return (
                    <div key={k} className="role">
                      <div className="rl">{l}</div>
                      {r ? <><button className="link rn" onClick={() => openSym(r.symbol)}>{r.name}</button>
                        <div className="xs muted">{k === "first_mover" ? `${r.at} · ` : k === "top_value" ? `${fmt.big(r.value_cum)} · ` : `${fmt.pct(r.change_pct)} · `}{r.why}</div></> : <div className="muted small">해당 없음(기준 미충족)</div>}
                    </div>
                  );
                })}
              </div>
            </Card>
            <Card title="숫자" sub={d.changes.note}>
              <div className="stats">
                <div className="stat"><div className="stat-l">평균 등락률(전일 대비)</div><div className={`stat-v ${signClass(d.changes.vs_prev_close_pct)}`}>{fmt.pct(d.changes.vs_prev_close_pct)}</div></div>
                <div className="stat"><div className="stat-l">최근 1·3·5분 평균 등락 변화</div><div className="stat-v" style={{ fontSize: 22 }}>{["1", "3", "5"].map((n) => d.changes.recent_pp?.[n] == null ? "—" : `${d.changes.recent_pp[n] > 0 ? "+" : ""}${d.changes.recent_pp[n].toFixed(2)}`).join(" · ")}<span className="small">%p</span></div></div>
                <div className="stat"><div className="stat-l">구성 종목 수</div><div className="stat-v">{d.counts.total}</div><div className="stat-s">관측 {d.counts.observed} · 유효 {d.counts.valid} — {d.counts.note}</div></div>
              </div>
              <KV items={[
                ["거래대금 점유율", `${fmt.ratio(d.theme.share)} (10분 ${d.theme.share_change_10m_pp > 0 ? "+" : ""}${d.theme.share_change_10m_pp}%p)`],
                ["상승 종목", `${d.theme.up}/${d.theme.members_observed} (2% 이상 ${d.theme.up2}개)`],
                ["평균 등락률", <span className={signClass(d.theme.avg_change_pct)}>{fmt.pct(d.theme.avg_change_pct)}</span>],
                ["시장 대비", d.theme.rel_strength_pp == null ? "—" : `${d.theme.rel_strength_pp > 0 ? "+" : ""}${d.theme.rel_strength_pp.toFixed(2)}%p`],
                ["전일 동시간 거래대금", fmt.x(d.theme.value_ratio_prev_day)],
                ["대장주", <>{d.theme.leader_name}{d.theme.leader_changed && <> (10분 전 {d.theme.leader_10m_ago}에서 교체)</>}</>],
                ["최근 10분 한 종목 비중", <span className={d.theme.single_stock_concentration ? "warn-text" : ""}>{fmt.ratio(d.theme.concentration_10m)}{d.theme.single_stock_concentration ? " (한 종목 쏠림)" : ""}</span>],
                ["상위 3위 진입", d.theme.top3_since || "—"],
                ["관측", d.theme.coverage_label],
              ]} />
            </Card>
            <Card title="흐름(5분 간격)" sub="상승 종목 비율과 전일 동시간 거래대금 배수는 단위가 달라 따로 그립니다">
              {d.series.length ? (
                <div className="grid g2">
                  <LineChart xLabels={d.series.map((s: any) => s.t)} ymin={0} ymax={1} yFmt={(v) => `${Math.round(v * 100)}%`}
                    series={[{ name: "상승 종목 비율", color: "#00b894", pts: d.series.map((s: any) => s.breadth) }]} />
                  <LineChart xLabels={d.series.map((s: any) => s.t)} ymin={0} yFmt={(v) => `${v.toFixed(1)}배`}
                    series={[{ name: "전일 동시간 대비 거래대금", color: "#257de0", pts: d.series.map((s: any) => s.value_ratio) }]} />
                </div>
              ) : <Empty>아직 5분 구간이 없습니다</Empty>}
            </Card>
            <Card title="상태 전환 기록" sub={`판정 기준 ${d.params.version} · ${d.params.note}`}>
              <Table cols={[
                { k: "t", h: "시각" },
                { k: "state", h: "상태", r: (r) => <Pill s={r.state} /> },
                { k: "from", h: "이전", r: (r) => r.from || "—" },
                { k: "reason", h: "이유" },
                { k: "b", h: "상승 비율", num: true, r: (r) => fmt.ratio(r.breadth) },
                { k: "v", h: "거래대금 배수", num: true, r: (r) => fmt.x(r.value_ratio) },
              ]} rows={d.theme.state_history} />
            </Card>
            <Card title="구성 종목" sub="행을 누르면 같은 기준 시각의 종목 화면으로 이동합니다(테마 선택 유지)">
              <Table caption="구성 종목" rowKey={(r) => r.symbol} selected={sel.symbol} onRow={(r) => openSym(r.symbol)} rowLabel={(r) => `${r.name} 종목 열기`} cols={[
                { k: "name", h: "종목", r: (r) => <><b>{r.name}</b> <span className="muted small">{r.symbol}</span></> },
                { k: "c", h: "등락률", num: true, r: (r) => <span className={signClass(r.change_pct)}>{fmt.pct(r.change_pct)}</span> },
                { k: "c5", h: "5분", num: true, r: (r) => <span className={signClass(r.change_5m)}>{fmt.pct(r.change_5m)}</span> },
                { k: "v", h: "누적 거래대금", num: true, r: (r) => fmt.big(r.value_cum) },
                { k: "rv", h: "상대 거래량", num: true, r: (r) => fmt.x(r.rel_volume_cum) },
                { k: "rank", h: "거래대금 순위", num: true, r: (r) => r.value_rank ?? "—" },
                { k: "o", h: "다른 테마", r: (r) => (r.other_themes || []).join(", ") || "—" },
              ]} rows={d.members} />
            </Card>
          </>
        )}
      </div>
    </div>
  );
}
