import { api } from "../api";
import { useSel } from "../ctx";
import { useTimed } from "../hooks";
import { Card, Empty, ErrorBox, Loading, Pill, Table } from "../ui";
import { EvalView } from "./Symbol";

export function Watch() {
  const { go } = useSel();
  const q = useTimed<any>("/api/monitor");
  // 알림은 관찰 목록과 같은 응답(같은 날짜·기준 시각)에서 함께 갱신한다
  const d = q.data;
  async function remove(id: number) {
    await api(`/api/watch/${id}`, { method: "DELETE" });
    q.reload();
  }
  return (
    <div className="grid g-main">
      <div className="col">
        {q.error && <ErrorBox error={q.error} what="관찰 목록" />}
        {!d && !q.error && <Loading />}
        {d && d.items.length === 0 && (
          <Card title="관찰 목록"><Empty>관찰 중인 종목이 없습니다. 종목 화면에서 "관찰 추가"를 누르세요.</Empty></Card>
        )}
        {d?.items.map((w: any) => (
          <Card key={w.watch_id}
            title={<>{w.name} <span className="muted small">{w.symbol}</span> <Pill s={w.state} /></>}
            sub={`${w.strategy_name} v${w.version} · 자료 ${w.data_state.state}${w.hold_reason ? ` · 보류: ${w.hold_reason}` : ""}`}
            right={
              <>
                <button className="ghost" onClick={() => go("/story", { symbol: w.symbol, sid: w.strategy_id, v: String(w.version) })}>이야기 차트</button>
                <button className="ghost" onClick={() => remove(w.watch_id)}>관찰 해제</button>
              </>
            }>
            <div>
              <EvalView ev={w.evaluation} />
              <div>
                <h4>상태 전환</h4>
                <ol className="timeline">
                  {w.transitions.map((t: any, i: number) => (
                    <li key={i}><b>{t.t}</b> {t.from && <span className="muted small">{t.from} → </span>}<Pill s={t.state} /> <span className="small">{t.reason}</span>
                      {t.after_signal_pct !== undefined && t.after_signal_pct !== null && <span className="small"> · 신호 후 {t.after_signal_pct}%</span>}
                    </li>
                  ))}
                </ol>
              </div>
            </div>
          </Card>
        ))}
      </div>
      <div className="col side">
        <Card title="알림 이력" sub={d?.alert_policy?.channel}>
          <p className="small muted">{d?.alert_policy?.rule} · 쿨다운 {d?.alert_policy?.cooldown_min}분</p>
          <p className="small muted">{d?.date} · {d?.as_of_kst?.slice(11)} 기준 · {d?.alerts_note}</p>
          {d?.alerts?.length ? (
            <Table cols={[
              { k: "t", h: "시각", r: (r) => r.kst?.slice(11, 16) },
              { k: "s", h: "상태", r: (r) => <Pill s={r.state} /> },
              { k: "m", h: "내용", r: (r) => <span className="small">{r.message}{r.suppressed_repeats ? ` (반복 ${r.suppressed_repeats}회 억제)` : ""}</span> },
            ]} rows={d.alerts} />
          ) : <Empty>알림 없음</Empty>}
        </Card>
      </div>
    </div>
  );
}
