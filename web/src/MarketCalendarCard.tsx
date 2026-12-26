// 자동 수집 관리의 '시장 일정' 구역(관리자, EVENT-04). 여기서 누르면 요청만 남기고 실제 확인은 수집 워커가 한다.
import { useState } from "react";
import { api, type ApiError, type Json } from "./api";
import { useApi } from "./hooks";
import { Card, ErrorBox, KV, Loading, Pill, Table } from "./ui";

const URL = "/api/data/market-calendar";

export function MarketCalendarCard() {
  const r = useApi<Json>(URL, { poll: 30000 });
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<Error | null>(null);
  const [msg, setMsg] = useState("");
  const [text, setText] = useState("");
  const [seen, setSeen] = useState<Json>(null);
  if (r.error && (r.error as ApiError).status === 404) return null;
  const d = r.data;
  const post = async (path: string, body: Json, done: (x: Json) => void) => {
    setBusy(path + (body.kind || "")); setErr(null); setMsg("");
    try { done((await api<any>(`${URL}/${path}`, { method: "POST", body })).data); r.reload(); } catch (e) { setErr(e as Error); }
    setBusy("");
  };
  const ask = (kind: string, l: string) => <button type="button" className="ghost small-btn" disabled={!!busy || !!d?.request} onClick={() => post("request", { kind }, () => setMsg(`${l} 요청을 남겼습니다. 수집 워커가 1분 안에 시작합니다.`))}>{l}</button>;
  return (
    <Card title="시장 일정" sub="만기일과 휴장은 규칙으로 계산하고, 경제 발표와 지수 변경은 공식 일정에서 확인합니다">
      <ErrorBox error={err || r.error} what="시장 일정 상태" onRetry={r.reload} />
      {msg && <div className="notice notice-ok" role="status">{msg}</div>}
      {!d ? !r.error && <Loading /> : <>
        <KV items={[["마지막 확인", d.last_ok_kst || (d.last_try_kst ? `성공 없음(시도 ${d.last_try_kst})` : "아직 없음")], ["다음 갱신", d.next], ["누락 기간", d.unknown_from ? `${d.unknown_from}부터 두 달 안에 ${d.unknown_days}일은 휴장일 미확인` : "두 달 안에는 없음"],
          ["서로 다른 자료", `일정 ${d.conflicts.length}건 · 휴장일 ${d.calendar_conflicts.length}건`], ["만기일 비교 자료", d.stats.error ? `오류: ${d.stats.error}` : d.stats.ok_kst ? `${d.stats.ok_kst}에 계산${d.stats.complete ? "" : "(이어서 채우는 중)"}` : "아직 없음"], ["NAS 보관", d.nas.error ? `대기: ${d.nas.error}` : d.nas.at ? `${d.nas.at}에 맞춤` : "아직 없음"]]} />
        <div className="actions">{ask("collect", "지금 다시 확인")}{ask("preview", "바뀔 것 미리보기")}{ask("stats", "비교 자료 다시 계산")}{d.request && <span className="small muted">요청 처리 중</span>}</div>
        <Table caption="공식 일정 출처별 상태" rows={d.sources} rowKey={(x) => x.key} empty="아직 확인한 기록이 없습니다" cols={[{ k: "name", h: "출처" }, { k: "s", h: "상태", r: (x) => <Pill s={x.blocked ? "보류" : x.error ? "실패" : x.last_ok_kst ? "완료" : "대기"} /> }, { k: "last_ok_kst", h: "마지막 성공", r: (x) => x.last_ok_kst || "—" },
          { k: "n", h: "일정", num: true, r: (x) => x.n ?? "—" }, { k: "until", h: "확인된 끝", r: (x) => x.until || "—" }, { k: "error", h: "사유", r: (x) => <span className="small">{x.blocked || x.error || (x.missing.length ? `빠진 것 ${x.missing.join(", ")}` : "")}</span> }]} />
        {d.file_only.length > 0 && <p className="small muted">자동 접속을 허용하지 않거나 형식이 자주 바뀌어 확인한 자료로만 넣는 곳: {d.file_only.join(", ")}</p>}
        {[...d.conflicts, ...d.calendar_conflicts].length > 0 && <details className="more"><summary>서로 다른 자료 보기</summary><ul className="small">{[...d.conflicts, ...d.calendar_conflicts].map((x: Json, i: number) => <li key={i}>{typeof x === "string" ? x : Object.values(x).filter((v) => v != null && typeof v !== "object").join(" · ")}</li>)}</ul></details>}
        {d.preview && <details className="more"><summary>마지막 미리보기(저장하지 않음)</summary><pre className="small dc-wrap">{JSON.stringify(d.preview, null, 1)}</pre></details>}
        <details className="more"><summary>확인한 일정 파일 넣기</summary>
          <p className="small">첫 줄은 <code>종류,이름표,날짜,시각</code>입니다. 미리보기로 확인한 뒤에만 저장할 수 있습니다.</p>
          <textarea rows={5} aria-label="일정 파일 내용" value={text} onChange={(e) => { setText(e.target.value); setSeen(null); }} style={{ width: "100%" }} />
          <div className="actions"><button type="button" className="ghost small-btn" disabled={!text.trim() || !!busy} onClick={() => post("import", { text, apply: false }, setSeen)}>미리보기</button>
            <button type="button" className="small-btn" disabled={!seen || !!busy} onClick={() => post("import", { text, apply: true }, (x) => { setSeen(null); setText(""); setMsg(`저장했습니다. 새 일정 ${x.new}건, 바뀐 일정 ${x.changed ?? 0}건.`); })}>저장</button>
            {seen && <span className="small" role="status">새 일정 {seen.new}건 · 바뀌는 일정 {seen.changed ?? 0}건 · 그대로 {seen.same ?? 0}건</span>}</div></details>
      </>}
    </Card>
  );
}
