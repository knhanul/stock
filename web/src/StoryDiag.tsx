// 시장 이야기 준비 진단(관리자, STOCK-FIX-02). 서버에 남은 기록만 읽는다 — NAS·공급처에 연결하지 않는다.
import { Link } from "react-router-dom";
import type { Json } from "./api";
import { useApi } from "./hooks";
import { Card, ErrorBox, KV, Loading, Pill, Table } from "./ui";

const SCENE: Record<string, string> = { summary: "한마디", overnight: "간밤 미국", world: "세계시장", korea: "우리 시장", similar: "비슷했던 과거", then: "그때의 사건", after: "그 뒤 시장", watch: "주목할 것" };
const SCENE_ST: Record<string, string> = { ok: "가능", limited: "일부만 표시", no_data: "자료 없음", error: "실패" };

export function StoryDiag() {
  const r = useApi<Json>("/api/data/story-readiness");
  const d = r.data;
  if (!d) return <Card title="시장 이야기 준비 진단">{r.error ? <ErrorBox error={r.error} what="준비 진단" onRetry={r.reload} /> : <Loading />}</Card>;
  const s = d.last_story;
  return (
    <Card title="시장 이야기 준비 진단" sub={`어디까지 이어져 있고 어디서 막혔는지 단계별로 봅니다. ${d.note}`}>
      <Table caption="준비 단계" rowKey={(x) => x.key} rows={d.steps} cols={[{ k: "label", h: "단계" }, { k: "state", h: "상태", r: (x) => <Pill s={x.state} /> }, { k: "text", h: "근거" }]} />
      <KV items={[["마지막 분석", d.last_analysis_kst || "이 판으로 분석한 기록 없음"], ["마지막 정상 수집(수집 워커)", d.last_collect_kst || "기록 없음"], ["오늘 국내 거래일 판단", `${d.today.label} — ${d.today.basis}`],
        ["마지막 이야기", s ? `${s.story_id} · ${s.level_text || "수준 기록 없음"} · ${s.created_kst} 작성` : "없음"]]} />
      {s && Object.keys(s.scenes).length > 0 && <p className="small">{Object.entries(SCENE).map(([k, l]) => s.scenes[k] && <span key={k} title={s.scenes[k].reason || ""}>{l} <Pill s={SCENE_ST[s.scenes[k].state] || s.scenes[k].state} /> </span>)}</p>}
      <details className="more"><summary>핵심 지표별 상태 {d.rows.length}개</summary>
        <Table caption="핵심 지표별 상태" rowKey={(x) => x.series_id} rows={d.rows} cols={[
          { k: "name", h: "지표" }, { k: "state_ko", h: "상태", r: (x) => <><Pill s={x.state_ko} />{x.reason && <div className="muted small">{x.reason}</div>}</> },
          { k: "c", h: "연결된 공급처", r: (x) => <span className="small">{x.connected.join(", ") || "—"}</span> }, { k: "v", h: "실제 수신", r: (x) => <span className="small">{x.received.join(", ") || "—"}</span> },
          { k: "w", h: "원본 보유", r: (x) => <span className="small">{x.raw.join(", ") || "—"}</span> },
          { k: "s", h: "표준 분석 표", r: (x) => <span className="small">{x.standard.map((t: Json) => `${t.provider} ${Number(t.rows).toLocaleString()}행(~${t.last || "—"})`).join(", ") || "—"}</span> },
          { k: "f", h: "특징값", r: (x) => <span className="small">{x.features.map((t: Json) => `${t.provider} ${t.first}~${t.last}(${t.how})`).join(", ") || "—"}</span> },
          { k: "u", h: "마지막 이야기에 쓴 값", r: (x) => <span className="small">{x.used ? `${x.used.obs_date} · ${x.used.provider} ${x.used.method_ko || ""} · ${x.used.status_ko || ""}` : "—"}</span> }]} /></details>
      {d.legacy.length > 0 && <details className="more"><summary>보유 원본을 읽을 때 집계한 결과</summary>
        <ul className="small">{d.legacy.map((x: Json) => <li key={`${x.series_id}|${x.provider_id}`}>{x.name} · {x.provider}: {x.ok ? `${x.first}~${x.last}, ${x.days}일${x.partial ? ` · 장 마감까지 채워지지 않아 뺀 날 ${x.partial}일(${x.partial_last.join(", ")})` : ""}${x.gaps ? ` · 종가만 쓴 날 ${x.gaps}일` : ""}` : x.reason}</li>)}</ul></details>}
      <p className="small">관리 화면: {d.links.map((l: Json, i: number) => <span key={l.to}>{i > 0 && " · "}<Link to={l.to}>{l.label}</Link></span>)}</p>
    </Card>
  );
}
