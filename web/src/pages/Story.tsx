import { useEffect, useState } from "react";
import { fmt } from "../api";
import { StoryChart } from "../Chart";
import { useSel } from "../ctx";
import { useTimed } from "../hooks";
import { Card, Empty, ErrorBox, Loading, Pill, Table } from "../ui";

const LAYER_KO: Record<string, string> = {
  price: "가격", volume: "거래량", indicator: "상대 거래량", vwap: "VWAP", range: "첫 범위", baseline: "기준선",
  theme: "테마", events: "사건", signals: "신호", risk: "위험 구간", explanation: "설명",
};

export function Story() {
  const { sel, set } = useSel();
  const symbol = sel.symbol || "900402";
  const [p, setP] = useState({ or_window: 5, hold_min: 10, relvol: 2.0 });
  const q = useTimed<any>(`/api/story/${symbol}`, p);
  const [scene, setScene] = useState(0); // 0 = 전체 보기
  const [layers, setLayers] = useState<Record<string, boolean>>({ price: true, volume: true, indicator: true, vwap: false, range: true, baseline: true, theme: false, events: true, signals: true, risk: true, explanation: true });
  const [table, setTable] = useState(false);
  const d = q.data;
  const sc = d && scene > 0 ? d.scenes[scene - 1] : null;

  useEffect(() => {
    if (!sc) return;
    const on: Record<string, boolean> = Object.fromEntries(Object.keys(layers).map((k) => [k, false]));
    for (const l of sc.layers) on[l] = true;
    if (sc.layers.includes("price")) on.price = true;
    setLayers(on);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scene, d?.symbol]);

  if (q.error) return <ErrorBox error={q.error} what="이야기 차트" />;
  if (!d) return <Loading />;
  return (
    <div className="grid g-main">
      <div className="col">
        <Card title={<>{d.name} <span className="muted small">{d.symbol} · {d.date}</span> <Pill s={d.state_now} /></>}
          sub={`${d.spec_name} · 커서 ${d.cursor_kst.slice(11, 16)} · ${d.future_guard}`}
          right={!sel.symbol && <span className="small muted">예시 종목(선택 없음)</span>}>
          <div className="layers" role="group" aria-label="차트 층">
            {Object.keys(LAYER_KO).map((k) => (
              <label key={k} className={layers[k] ? "on" : ""}>
                <input type="checkbox" checked={!!layers[k]} onChange={(e) => setLayers({ ...layers, [k]: e.target.checked })} /> {LAYER_KO[k]}
              </label>
            ))}
            <button className="ghost" onClick={() => setTable(!table)}>{table ? "차트로 보기" : "표로 보기"}</button>
          </div>
          {d.bars.length === 0 ? (
            <Empty>기준 시각까지 완성된 봉이 없습니다(장 시작 전·자료 없음)</Empty>
          ) : table ? (
            <Table cols={[{ k: "t", h: "시각" }, { k: "o", h: "시가", num: true }, { k: "h", h: "고가", num: true }, { k: "l", h: "저가", num: true }, { k: "c", h: "종가", num: true },
              { k: "v", h: "거래량", num: true, r: (r) => fmt.num(r.v) }]} rows={d.bars} />
          ) : (
            <StoryChart bars={d.bars} total={Math.max(60, d.bars.length + 10)} layers={layers} vwap={d.series.vwap} relvol={d.series.rel_volume_1m}
              theme={d.series.theme_breadth} range={d.range} baseline={d.baseline} events={d.events} risk={d.risk} focus={sc?.focus || null} />
          )}
        </Card>
      </div>
      <div className="col side">
        <Card title="한 장면씩 보기" sub="장면마다 필요한 층만 켭니다">
          <div className="scenes">
            <button className={scene === 0 ? "on" : ""} onClick={() => setScene(0)}>전체</button>
            {d.scenes.map((s: any) => (
              <button key={s.n} className={scene === s.n ? "on" : ""} disabled={!s.ready} onClick={() => setScene(s.n)} title={s.ready ? s.title : "아직 일어나지 않은 장면"}>{s.n}</button>
            ))}
          </div>
          {sc ? (
            <div className="scene">
              <h4>{sc.n}. {sc.title}</h4>
              {layers.explanation && <p className="story-text">{sc.text}</p>}
              <div className="small muted">근거: {Object.entries(sc.evidence || {}).map(([k, v]) => `${k}=${typeof v === "number" ? fmt.num(v as number, 3) : v}`).join(" · ")}</div>
            </div>
          ) : (
            <ol className="sentences">
              {d.scenes.map((s: any) => <li key={s.n} className={s.ready ? "" : "muted"}>{s.ready ? s.text : `${s.title}: 아직(커서 이후)`}</li>)}
            </ol>
          )}
        </Card>
        <Card title="기법 설정" sub="바꾸면 같은 커서에서 다시 계산">
          <div className="filters">
            <label>첫 범위(분)
              <select value={p.or_window} onChange={(e) => setP({ ...p, or_window: Number(e.target.value) })}>
                <option value={5}>5분</option><option value={15}>15분</option>
              </select>
            </label>
            <label>유지 시간(분) <input type="number" min={1} max={60} value={p.hold_min} onChange={(e) => setP({ ...p, hold_min: Number(e.target.value) })} /></label>
            <label>거래 배수 ≥ <input type="number" step={0.1} value={p.relvol} onChange={(e) => setP({ ...p, relvol: Number(e.target.value) })} /></label>
          </div>
          <button className="ghost" onClick={() => set({ sid: "builtin:orb_story", v: undefined })}>이 사례 전략을 선택</button>
        </Card>
        <Card title="사건">
          {d.events.length ? <Table cols={[{ k: "t", h: "시각" }, { k: "label", h: "사건" }]} rows={d.events} /> : <Empty>아직 사건 없음</Empty>}
        </Card>
      </div>
    </div>
  );
}
