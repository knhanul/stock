import { useState } from "react";
import { api } from "../api";
import { useSel } from "../ctx";
import { useApi } from "../hooks";
import { Card, Empty, ErrorBox, KV, Loading, Pill, Table } from "../ui";

const AI_MODES: [string, string][] = [
  ["echo", "정상(근거 숫자 그대로)"], ["change_number", "숫자 바꿈"], ["add_cause", "원인 단정 추가"], ["slow", "시간 초과"],
  ["error", "오류 응답"], ["down", "연결 불가"], ["empty", "빈 응답"], ["late", "유효 시간 지남"],
];

export function Ops() {
  const { timeParams } = useSel();
  const st = useApi<any>("/api/ops/status");
  const cfg = useApi<any>("/api/settings");
  const [quality, setQuality] = useState<any>(null);
  const [backup, setBackup] = useState<any>(null);
  const [ai, setAi] = useState<Record<string, any>>({});
  const [err, setErr] = useState<Error | null>(null);
  const S = st.data;

  async function runQuality() {
    setQuality((await api<any>("/api/ops/quality")).data);
  }
  async function runBackup() {
    try {
      setBackup((await api<any>("/api/ops/backup", { method: "POST" })).data);
      st.reload();
    } catch (e: any) {
      setErr(e);
    }
  }
  async function aiTest(mode: string) {
    const q = new URLSearchParams(timeParams as any).toString();
    const r = await api<any>(`/api/ai/mock?${q}`, { method: "POST", body: { mode } });
    setAi((x) => ({ ...x, [mode]: r.data }));
  }
  return (
    <div className="grid g2">
      <div className="col">
        <Card title="서버 상태" right={<button className="ghost" onClick={st.reload}>새로고침</button>}>
          {st.error && <ErrorBox error={st.error} />}
          {!S ? <Loading /> : (
            <KV items={[
              ["버전·PID", `${S.version} · ${S.pid}`],
              ["시작·가동", `${S.started_kst} · ${Math.round(S.uptime_s / 60)}분`],
              ["메모리", `${S.rss_mb ?? "—"} MB`],
              ["저장소", `${S.db_backend} · ${S.db_path || ""}`],
              ["DB 무결성", <Pill s={S.integrity.ok ? "정상" : S.integrity.ok === null ? "미측정" : "무효"} title={S.integrity.reason || S.integrity.result} />],
              ["합성 시계", `${S.clock.now_kst} · ${S.clock.speed}배속${S.clock.paused ? " · 멈춤" : ""}`],
              ["피드 장면", S.feed.scenario],
              ["분봉 수", S.tables.bars_1m?.toLocaleString("ko-KR")],
            ]} />
          )}
          {S && <div className="note"><b>미검증으로 남김</b><ul className="small">{S.unverified.map((u: string) => <li key={u}>{u}</li>)}</ul></div>}
        </Card>
        <Card title="데이터 품질 대조" right={<button onClick={runQuality}>대조 실행</button>}>
          {quality ? (
            <Table cols={[{ k: "check", h: "항목" }, { k: "ok", h: "결과", r: (r) => <Pill s={r.ok ? "정상" : "무효"} /> }, { k: "violations", h: "위반", num: true }]} rows={quality.checks} />
          ) : <Empty>대조 실행을 누르세요</Empty>}
        </Card>
        <Card title="백업" sub="합성 DB를 백업하고 체크섬 목록을 남깁니다. 복원은 명령줄에서 새 빈 폴더로만(덮어쓰기 금지)">
          <button onClick={runBackup}>지금 백업</button>
          <ErrorBox error={err} />
          {backup && <div className="note small">{backup.backup}<br />sha256 {backup.sha256.slice(0, 16)}… · {Math.round(backup.bytes / 1024)} KB</div>}
        </Card>
        <Card title="운영 기록">
          {S?.log?.length ? <Table cols={[{ k: "t", h: "시각", r: (r) => new Date(r.created_at * 1000).toLocaleTimeString("ko-KR") }, { k: "kind", h: "종류" }, { k: "detail", h: "내용" }]} rows={S.log} /> : <Empty>없음</Empty>}
        </Card>
      </div>
      <div className="col">
        <Card title="차단된 실제 기능" sub="권한과 설정이 확인되지 않은 실제 기능은 차단하고 이유를 표시합니다">
          {cfg.data && <Table cols={[{ k: "feature", h: "기능" }, { k: "state", h: "상태", r: (r) => <Pill s={r.state === "차단" ? "차단" : r.state} /> }, { k: "reason", h: "이유" }]} rows={cfg.data.blocked} />}
        </Card>
        <Card title="실측 후 조정할 설정" sub={cfg.data?.measured ? "실측 확정" : "모두 임시값입니다. 실측 결과로 확정하기 전에는 운영 한도로 쓰지 않습니다"}>
          {cfg.data && <Table cols={[{ k: "name", h: "설정" }, { k: "value", h: "값", num: true }, { k: "env", h: "환경변수", r: (r) => <code className="small">{r.env}</code> }, { k: "state", h: "상태" }]} rows={cfg.data.provisional} />}
        </Card>
        <Card title="AI 해설 어댑터(OpenClaw)" sub="기본 꺼짐. 아래는 외부 통신 없는 모의 응답기로 검증·대체 동작만 확인합니다">
          <div className="aimodes">
            {AI_MODES.map(([m, l]) => (
              <div key={m} className="aimode">
                <button className="ghost" onClick={() => aiTest(m)}>{l}</button>
                {ai[m] && <span className="small"><Pill s={ai[m].ai_used ? "정상" : "차단"} /> {ai[m].ai_status} → {ai[m].source}</span>}
              </div>
            ))}
          </div>
        </Card>
      </div>
    </div>
  );
}
