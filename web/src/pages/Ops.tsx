import { useState } from "react";
import { api } from "../api";
import { useSel } from "../ctx";
import { useApi, useMe } from "../hooks";
import { Card, Empty, ErrorBox, KV, Loading, Pill, Table } from "../ui";
import { MacroPanel } from "./Macro";
import { DbPanel } from "./DbView";
import { ProvidersPanel } from "./Providers";
import { YahooPanel } from "./Yahoo";

const AI_MODES: [string, string][] = [
  ["echo", "정상(근거 숫자 그대로)"], ["change_number", "숫자 바꿈"], ["add_cause", "원인 단정 추가"], ["slow", "시간 초과"],
  ["error", "오류 응답"], ["down", "연결 불가"], ["empty", "빈 응답"], ["late", "유효 시간 지남"],
];

export function Ops() {
  const { me, ready } = useMe();
  if (!ready) return <Loading />;
  if (me?.guest) return <OpsGuest loginUrl={me.login_url} />;
  return <OpsAdmin />;
}

/** 로그인 없이 보기: 운영 화면은 내용·버튼을 아예 그리지 않는다(서버도 운영 API를 403으로 막는다). */
function OpsGuest({ loginUrl }: { loginUrl?: string }) {
  return (
    <Card title="운영·설정은 로그인 뒤에 볼 수 있어요" sub="지금은 로그인 없이 보기(읽기 전용)입니다">
      <p>서버 상태, 백업, 설정 같은 운영 정보는 로그인한 관리자에게만 보여 줍니다.</p>
      <a className="btn-ghost btn-settings" href={loginUrl || "/auth/nuni/login"}>카카오로 로그인</a>
    </Card>
  );
}

function OpsAdmin() {
  const { timeParams, isLive } = useSel();
  const st = useApi<any>("/api/ops/status");
  const cfg = useApi<any>("/api/settings");
  const scen = useApi<any>("/api/context");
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
  async function clock(body: any) {
    await api("/api/clock", { method: "POST", body });
    st.reload();
    window.dispatchEvent(new Event("stockapp:refresh"));
  }
  async function feed(scenario: string) {
    await api("/api/feed", { method: "POST", body: { scenario } });
    st.reload();
    window.dispatchEvent(new Event("stockapp:refresh"));
  }
  return (
    <div className="ops">
      {/* 구역 바로가기는 상단 탭 줄(SectionTabs)에 붙어 스크롤해도 보인다 */}

      <section id="ops-general" aria-labelledby="ops-general-h">
        <h2 id="ops-general-h" className="ops-h">일반 설정 <span className="muted small">실제 기능 차단 상태와 임시 한도</span></h2>
        <div className="grid g2">
          <Card title="차단된 실제 기능" sub="권한과 설정이 확인되지 않은 실제 기능은 차단하고 이유를 표시합니다">
            {cfg.error && <ErrorBox error={cfg.error} onRetry={cfg.reload} />}
            {cfg.data && <Table caption="차단 기능 표" cols={[{ k: "feature", h: "기능" }, { k: "state", h: "상태", r: (r) => <Pill s={r.state === "차단" ? "차단" : r.state} /> }, { k: "reason", h: "이유" }]} rows={cfg.data.blocked} />}
          </Card>
          <Card title="실측 후 조정할 설정" sub={cfg.data?.measured ? "실측 확정" : "모두 임시값입니다. 실측 결과로 확정하기 전에는 운영 한도로 쓰지 않습니다"}>
            {cfg.data && <Table caption="임시 설정 표" cols={[{ k: "name", h: "설정" }, { k: "value", h: "값", num: true }, { k: "env", h: "환경변수", r: (r) => <code className="small">{r.env}</code> }, { k: "state", h: "상태" }]} rows={cfg.data.provisional} />}
          </Card>
        </div>
      </section>

      <section id="ops-diag" aria-labelledby="ops-diag-h">
        <h2 id="ops-diag-h" className="ops-h">진단 <span className="muted small">서버 상태, 자료 품질, 운영 기록</span></h2>
        <div className="grid g2">
          <Card title="서버 상태" right={<button className="ghost" onClick={st.reload}>새로고침</button>}>
            {st.error && <ErrorBox error={st.error} onRetry={st.reload} />}
            {!S ? <Loading /> : (
              <KV items={[
                ["버전·PID", `${S.version} · ${S.pid}`],
                ["시작·가동", `${S.started_kst} · ${Math.round(S.uptime_s / 60)}분`],
                ["메모리", `${S.rss_mb ?? "—"} MB`],
                ["저장소", `${S.db_backend} · ${S.db_path || ""}`],
                ["DB 무결성", <Pill s={S.integrity.ok ? "정상" : S.integrity.ok === null ? "미측정" : "무효"} title={S.integrity.reason || S.integrity.result} />],
                [isLive ? "기준 시각" : "합성 시계", isLive ? S.clock.now_kst : `${S.clock.now_kst} · ${S.clock.speed}배속${S.clock.paused ? " · 멈춤" : ""}`],
                ["피드 장면", S.feed.scenario],
                ["분봉 수", S.tables.bars_1m?.toLocaleString("ko-KR")],
              ]} />
            )}
            {S && <div className="note"><b>미검증으로 남김</b><ul className="small">{S.unverified.map((u: string) => <li key={u}>{u}</li>)}</ul></div>}
          </Card>
          <div className="col">
            <Card title="데이터 품질 대조" right={<button onClick={runQuality}>대조 실행</button>}>
              {quality ? (
                <Table caption="품질 대조 결과" cols={[{ k: "check", h: "항목" }, { k: "ok", h: "결과", r: (r) => <Pill s={r.ok ? "정상" : "무효"} /> }, { k: "violations", h: "위반", num: true }]} rows={quality.checks} />
              ) : <Empty>대조 실행을 누르세요</Empty>}
            </Card>
            <Card title="운영 기록">
              {S?.log?.length ? <Table caption="운영 기록 표" cols={[{ k: "t", h: "시각", r: (r) => new Date(r.created_at * 1000).toLocaleTimeString("ko-KR") }, { k: "kind", h: "종류" }, { k: "detail", h: "내용" }]} rows={S.log} /> : <Empty>없음</Empty>}
            </Card>
          </div>
        </div>
      </section>

      <section id="ops-providers" aria-labelledby="ops-providers-h">
        <h2 id="ops-providers-h" className="ops-h">데이터 공급처 연결 <span className="muted small">한국투자증권·키움증권·한국은행 ECOS·공공데이터포털·FRED API 키 등록과 연결 확인(데이터 관리 &gt; 데이터 공급처와 같은 저장소)</span></h2>
        <ProvidersPanel />
      </section>

      <section id="ops-macro" aria-labelledby="ops-macro-h">
        <h2 id="ops-macro-h" className="ops-h">매크로 데이터 연결·추출 <span className="muted small">해외 증시·원자재·환율·금리·국내 지수 공급처 연결 확인과 최근 일별 자료(저장 안 함)</span></h2>
        <MacroPanel />
      </section>

      <section id="ops-yahoo" aria-labelledby="ops-yahoo-h">
        <h2 id="ops-yahoo-h" className="ops-h">야후 파이낸스 원자재 <span className="muted small">WTI·브렌트유·천연가스·금·은·구리·옥수수·대두·밀 일별 시세 조회와 DB 저장</span></h2>
        <YahooPanel />
      </section>

      <section id="ops-db" aria-labelledby="ops-db-h">
        <h2 id="ops-db-h" className="ops-h">DB 보기 <span className="muted small">이 앱의 SQLite 파일(앱 DB·시세·토스 분봉·백필) 테이블 구조와 저장 내용, 읽기 전용</span></h2>
        <DbPanel />
      </section>

      <section id="ops-backup" aria-labelledby="ops-backup-h">
        <h2 id="ops-backup-h" className="ops-h">백업·복원</h2>
        <Card title="백업" sub={isLive ? "실시세 DB를 백업하고 체크섬 목록을 남깁니다" : "합성 DB를 백업하고 체크섬 목록을 남깁니다"}>
          <button onClick={runBackup}>지금 백업</button>
          <ErrorBox error={err} />
          {backup && <div className="note small">{backup.backup}<br />sha256 {backup.sha256.slice(0, 16)}… · {Math.round(backup.bytes / 1024)} KB</div>}
          <div className="note small">
            <b>복원</b>은 실행 중인 자료를 덮어쓰지 않도록 화면에서 하지 않습니다. 서버를 멈춘 뒤 명령줄에서 새 빈 폴더로 복원하세요.
            <br /><code>stockapp stop</code> → <code>stockapp restore &lt;백업 폴더&gt; &lt;새 빈 폴더&gt;</code> → <code>STOCKAPP_DATA_DIR=&lt;새 빈 폴더&gt; stockapp serve</code>
          </div>
        </Card>
      </section>

      {!isLive && <section id="ops-fault" aria-labelledby="ops-fault-h" className="ops-fault">
        <h2 id="ops-fault-h" className="ops-h">시험용 장애 설정 <span className="muted small">합성 환경에서 지연·끊김·AI 실패를 일부러 만들어 화면 반응을 확인합니다. 일반 사용에는 필요 없습니다</span></h2>
        <div className="grid g2">
          <Card title="피드와 시계" sub="상단 ⚙ 옆 개발자 도구와 같은 기능입니다">
            <div className="filters">
              <label>피드 장면
                <select aria-label="시험용 피드 장면" value={S?.feed?.scenario || "normal"} onChange={(e) => feed(e.target.value)}>
                  {Object.entries(scen.data?.feed_scenarios || { normal: "정상" }).map(([k, v]) => <option key={k} value={k}>{String(v)}</option>)}
                </select>
              </label>
              {S?.clock?.paused
                ? <button onClick={() => clock({ action: "resume" })}>▶ 시계 계속</button>
                : <button onClick={() => clock({ action: "pause" })}>❚❚ 시계 멈춤</button>}
            </div>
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
      </section>}
    </div>
  );
}
