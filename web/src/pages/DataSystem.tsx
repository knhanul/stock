// 데이터 관리 > 시스템 관리 > 시스템 진단(/data/system, 관리자 전용, STOCK-03A).
// 조회 전용: 화면을 열어도 외부 공급처에 연결하지 않는다. NAS 연결 확인은 버튼을 눌렀을 때만(서버 설정의 NAS 한 곳).
// 키·회원 ID·DB 접속 문자열·서버 내부 경로는 서버가 보내지 않는다. 내려받기는 서버의 허용 목록 필드만 담는다.
import { useState } from "react";
import { api, type ApiError } from "../api";
import { useApi } from "../hooks";
import { Card, ErrorBox, KV, Loading, Pill, Table } from "../ui";

const bytes = (n: number | null | undefined) => {
  if (n == null) return "—";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return i === 0 ? `${v} B` : `${v.toFixed(1)} ${u[i]}`;
};
const yn = (b: boolean | null | undefined, y = "예", n = "아니오") => (b == null ? "—" : b ? y : n);
const age = (s: number | null | undefined) => (s == null ? "" : s < 120 ? ` (${s}초 전)` : s < 7200 ? ` (${Math.round(s / 60)}분 전)` : ` (${Math.round(s / 3600)}시간 전)`);
const KIND: Record<string, string> = { exact: "실제 조회", estimate: "추정", skipped: "계산 생략" };

export function DataSystem() {
  const q = useApi<any>("/api/data/system");
  const d = q.data;
  const [nas, setNas] = useState<{ busy: boolean; err: ApiError | Error | null }>({ busy: false, err: null });
  const checkNas = async () => {
    setNas({ busy: true, err: null });
    try {
      await api("/api/data/system/nas-check", { method: "POST", body: {} });
      setNas({ busy: false, err: null });
      q.reload();
    } catch (e) {
      setNas({ busy: false, err: e as Error });
    }
  };
  return (
    <div className="data-home sysdiag">
      <div className="dstats" aria-label="시스템 진단 요약">
        <span className="dstat muted small">조회 전용 · 화면을 열 때 외부 공급처에 연결하지 않음 · 키·회원 ID·접속 문자열·서버 경로는 표시하지 않음</span>
        {d && <span className="dstat muted small">진단 {d.generated_kst} KST(서버 시각) · {d.elapsed_ms}ms</span>}
        <button className="ghost small-btn" onClick={q.reload} disabled={q.loading}>다시 진단</button>
        <a className="btn-ghost small-btn" href="/api/data/system/export?format=md" download>Markdown 내려받기</a>
        <a className="btn-ghost small-btn" href="/api/data/system/export?format=json" download>JSON 내려받기</a>
      </div>
      <ErrorBox error={q.error} what="시스템 진단" onRetry={q.reload} />
      {!d && !q.error && <Loading />}
      {d && <Body d={d} nas={nas} onNas={checkNas} />}
    </div>
  );
}

function Body({ d, nas, onNas }: { d: any; nas: { busy: boolean; err: ApiError | Error | null }; onNas: () => void }) {
  const a = d.app, r = d.resources, db = d.database, m = db.migrations, y = d.yahoo, c = d.collectors, pg = d.postgres, n = d.nas, s = d.strict;
  return (
    <>
      {d.todo?.length > 0 && (
        <Card title={`확인 필요 항목 ${d.todo.length}개`} sub="진단 결과에서 계산. 운영에서 확인하지 못한 것은 미확인으로 남깁니다">
          <Table caption="확인 필요 항목" rows={d.todo} cols={[
            { k: "item", h: "항목", r: (x: any) => <b>{x.item}</b> }, { k: "why", h: "이유" }, { k: "how", h: "확인 방법" },
          ]} />
        </Card>
      )}
      <div className="grid g2">
        <Card title="애플리케이션" sub="웹 서버(stockapp serve) 기준">
          <KV items={[
            ["앱 버전 · 화면 빌드", `${a.app_version} · ${a.web_build || "화면 빌드 없음"}`],
            ["배포 커밋", a.commit ? <code>{a.commit}</code> : <span className="muted small">{a.commit_note}</span>],
            ["Python", a.python],
            ["운영 모드", a.mode_label],
            ["서버 시각", `${a.server_now_kst} KST`],
            ["가동 시간", `${Math.floor(a.uptime_s / 3600)}시간 ${Math.floor((a.uptime_s % 3600) / 60)}분 (시작 ${a.started_kst})`],
            ["로그인 기능", <Pill s={a.auth_enabled ? "사용" : "꺼짐"} />],
            ["관리자 설정", <Pill s={a.admin_configured ? "설정됨" : "미설정"} />],
            ["관리자 권한 확인", <Pill s={a.admin_check === "ok" ? "확인됨" : a.admin_check_label} />],
            ["관리자 엄격 모드", <Pill s={a.admin_strict ? "켜짐" : "꺼짐"} />],
            ["화면 키 암호화", <Pill s={a.secrets_key_ready ? "정상" : "미설정"} />],
          ]} />
        </Card>
        <Card title="서버 자원" sub={r.scope_label}>
          <KV items={[
            ["CPU", `보이는 CPU ${r.cpu.visible_cpus ?? "—"}개 · ${r.cpu.limit_cpus ? "제한 " + r.cpu.limit_label : r.cpu.limit_label} · 사용 ${r.cpu.usage_pct_of_one_cpu ?? "—"}%(1코어=100%)`],
            ["메모리 제한", r.memory.limit_bytes ? bytes(r.memory.limit_bytes) : <span className="small">{r.memory.limit_label}</span>],
            ["메모리 사용", `컨테이너 ${bytes(r.memory.cgroup_used_bytes)} · 웹 프로세스 ${bytes(r.memory.process_rss_bytes)}`],
            ["데이터 디스크", r.disk.total_bytes ? `전체 ${bytes(r.disk.total_bytes)} · 사용 ${bytes(r.disk.used_bytes)} (${r.disk.used_pct}%) · 남음 ${bytes(r.disk.free_bytes)}` : <Pill s="미확인" />],
          ]} />
          <p className="muted xs">{r.disk.scope_label}. {r.host_note}</p>
        </Card>
      </div>

      <Card title="운영 DB" sub={`${db.backend_label} ${db.version || ""} · 연결 ${yn(db.connected, "정상", "실패")} · 용량 ${bytes(db.bytes)} · 행 수: 실제 조회 / 추정 / 계산 생략 구분`}>
        <div className="grid g2">
          <KV items={[
            ["적용 마이그레이션", <span className="small">{(m.applied || []).join(", ") || "—"}</span>],
            ["005_provider_hub.sql", <Pill s={m.mig_005_applied ? "적용됨" : "적용 전"} />],
            ["적용 전 마이그레이션", m.pending?.length ? <Pill s={m.pending.join(", ")} /> : "없음"],
            ["마지막 기록", db.last_write_kst || "—"],
          ]} />
          <div>
            <Table caption="공급처 표 존재 여부" rows={db.hub_tables} cols={[
              { k: "table", h: "공급처 표", r: (x: any) => <code>{x.table}</code> }, { k: "exists", h: "존재", r: (x: any) => <Pill s={x.exists ? "정상" : "없음"} /> },
            ]} />
            <p className="muted xs">{db.credentials_note} {m.note}</p>
          </div>
        </div>
        <Table caption="주요 데이터 기간" rows={db.date_ranges || []} cols={[
          { k: "what", h: "자료" }, { k: "table", h: "표" }, { k: "first", h: "처음" }, { k: "last", h: "마지막" }, { k: "state", h: "상태", r: (x: any) => <Pill s={x.state} /> },
        ]} />
        <details>
          <summary className="small">표별 행 수·용량 ({db.tables?.length || 0}개)</summary>
          <Table caption="표별 행 수" rows={db.tables || []} cols={[
            { k: "table", h: "표" }, { k: "rows", h: "행 수", num: true, r: (x: any) => x.rows == null ? "—" : x.rows.toLocaleString() },
            { k: "rows_kind", h: "구분", r: (x: any) => <Pill s={KIND[x.rows_kind] || x.rows_kind} title={x.rows_note} /> },
            { k: "bytes", h: "용량", num: true, r: (x: any) => (x.bytes != null ? bytes(x.bytes) : "—") },
          ]} />
        </details>
      </Card>

      <Card title="기존 SQLite 데이터" sub="설정에 정해진 파일만 읽기 전용으로 확인(파일 탐색 없음, 없는 파일은 만들지 않음)">
        <Table caption="기존 SQLite 파일" rows={d.sqlite_files} cols={[
          { k: "name", h: "DB", r: (x: any) => <b>{x.name}</b> },
          { k: "label", h: "설명", r: (x: any) => <span className="small">{x.label}</span> },
          { k: "exists", h: "파일", r: (x: any) => <Pill s={x.exists ? (x.state === "정상" ? "정상" : x.state) : "없음"} title={x.note} /> },
          { k: "bytes", h: "용량", num: true, r: (x: any) => bytes(x.bytes) },
          { k: "tables", h: "표", num: true, r: (x: any) => x.table_count ?? "—" },
          { k: "range", h: "자료 기간", r: (x: any) => <span className="small">{(x.date_ranges || []).filter((g: any) => g.state !== "해당 없음").map((g: any) => (g.first || g.last) ? `${g.what} ${g.first || "확인 불가"}~${g.last || "확인 불가"}` : `${g.what} ${g.state}${g.note ? `(${g.note})` : ""}`).join(" · ") || "—"}</span> },
          { k: "upd", h: "마지막 갱신", r: (x: any) => <span className="small nowrap">{x.last_write_kst || x.modified_kst || "—"}</span> },
        ]} />
      </Card>

      <Card title="야후 원자재 저장 현황(yahoo.db)" sub="읽기 전용 기준값(STOCK-06 이전 전). 야후에 새로 요청하지 않음 · 외부 공개·외부 AI 전송 금지">
        {!y.file_exists && <div className="notice notice-muted small">{y.note}</div>}
        <Table caption="야후 원자재" rows={y.items || []} cols={[
          { k: "symbol", h: "코드", r: (x: any) => <code>{x.symbol}</code> }, { k: "name", h: "이름" },
          { k: "rows", h: "건수", num: true, r: (x: any) => x.rows?.toLocaleString() ?? "—" },
          { k: "first_date", h: "처음" }, { k: "last_date", h: "마지막" }, { k: "unit", h: "단위" }, { k: "currency", h: "통화" },
          { k: "null_total", h: "NULL", num: true }, { k: "duplicates", h: "중복", num: true },
          { k: "last_saved_kst", h: "마지막 저장", r: (x: any) => <span className="small nowrap">{x.last_saved_kst || "—"}</span> },
          { k: "state", h: "상태", r: (x: any) => <Pill s={x.state} /> },
        ]} />
      </Card>

      <Card title="수집기·워커" sub="기존 기록(하트비트·job_runs)만 읽음. 기록이 없으면 정상으로 보지 않고 미확인">
        <Table caption="수집기 상태" rows={c.workers} cols={[
          { k: "name", h: "이름", r: (x: any) => <b className="small">{x.name}</b> },
          { k: "state", h: "판정", r: (x: any) => <Pill s={x.state} title={x.note} /> },
          { k: "run_state", h: "실행 상태", r: (x: any) => x.run_state || "—" },
          { k: "hb", h: "최근 하트비트", r: (x: any) => <span className="small">{x.heartbeat_kst ? x.heartbeat_kst + age(x.heartbeat_age_s) : "—"}</span> },
          { k: "data", h: "마지막 수신", r: (x: any) => <span className="small">{x.last_data_kst || "—"}{x.delayed ? " · 지연" : ""}</span> },
          { k: "err", h: "최근 오류", r: (x: any) => <span className="small">{x.recent_error || "—"}</span> },
        ]} />
        <p className="small">n8n 내부 작업 API: <Pill s={c.n8n.state} /> {c.n8n.internal_api} — <span className="muted">{c.n8n.note}</span></p>
        <Table caption="내부 작업 최근 실행" rows={c.n8n.jobs} cols={[
          { k: "job", h: "작업", r: (x: any) => <code>{x.job}</code> }, { k: "state", h: "판정", r: (x: any) => <Pill s={x.state} /> },
          { k: "last_status", h: "마지막 결과", r: (x: any) => x.last_status || "기록 없음" }, { k: "last_started_kst", h: "시작" }, { k: "triggered_by", h: "호출" },
        ]} />
        <p className="muted xs">{c.scheduler.note}</p>
      </Card>

      <Card title="공급처 상태" sub={d.providers.basis}>
        <Table caption="공급처 상태" rows={d.providers.rows} cols={[
          { k: "name", h: "공급처" }, { k: "cred_state", h: "인증정보", r: (x: any) => <Pill s={x.cred_state} /> },
          { k: "auth", h: "인증", r: (x: any) => <Pill s={x.auth} /> }, { k: "data", h: "수신", r: (x: any) => <Pill s={x.data} /> },
          { k: "verdict", h: "판정", r: (x: any) => <Pill s={x.verdict} /> }, { k: "checked_kst", h: "마지막 확인", r: (x: any) => x.checked_kst || "—" },
        ]} />
      </Card>

      <div className="grid g2">
        <Card title="PostgreSQL 도입 준비" sub="신규 금융데이터 PostgreSQL 은 보류(D-054, NAS MySQL 이 원본). 기존 선택 기능 상태만 표시">
          <KV items={[
            ["현재 운영 DB", pg.current_backend],
            ["PostgreSQL 사용 중", yn(pg.uses_postgres_now)],
            ["드라이버(psycopg)", <><Pill s={pg.driver_installed ? "설치됨" : "미설치"} /> {pg.psycopg_version || ""}</>],
            ["PostgreSQL 설정", <><Pill s={pg.pg_settings_present ? "설정됨" : "미설정"} /> <span className="muted xs">{pg.pg_settings_note}</span></>],
            ["마이그레이션 지원", `PostgreSQL ${pg.migrations_postgres.length}개 · SQLite 와 ${pg.migrations_parity ? "일치" : "불일치"}`],
            ["신규 금융데이터 DB", <><Pill s={pg.new_financial_db.state} /> <span className="muted xs">{pg.new_financial_db.note}</span></>],
          ]} />
          <p className="small"><a href="/data/storage">저장공간 관리</a>에서 NAS 금융데이터 상태를 봅니다.</p>
          <ul className="plain small">{pg.to_check.map((t: string) => <li key={t}>· {t}</li>)}</ul>
        </Card>
        <Card title="NAS 연동 준비" sub="연결 확인은 버튼을 누를 때만, 서버 설정의 NAS 한 곳에만"
          right={<button className="small-btn" onClick={onNas} disabled={nas.busy || !n.configured}>{nas.busy ? "확인 중…" : "NAS 연결 확인"}</button>}>
          <KV items={[
            ["접속 설정", <Pill s={n.configured ? "설정됨" : "미설정"} />],
            ["상태", <Pill s={n.state} />],
            ["드라이버(PyMySQL)", <Pill s={n.driver_installed ? "설치됨" : "미설치"} />],
            ["마지막 연결 확인", n.last_check ? `${n.last_check.checked_kst} · ${n.last_check.ok ? `성공(MySQL ${n.last_check.version}, ${n.last_check.ms}ms)` : `실패(${n.last_check.error_type})`}` : "이 서버 시작 후 확인 안 함"],
            ["최근 이관 작업", n.last_archive_job ? `${n.last_archive_job.status} · ${n.last_archive_job.started_kst}` : "기록 없음"],
            ["NAS 디스크 여유", <span className="small">{n.disk_free.note}</span>],
          ]} />
          {n.last_check && !n.last_check.ok && n.last_check.error && <div className="notice notice-warn small">{n.last_check.error}</div>}
          <ErrorBox error={nas.err} what="NAS 연결 확인" />
        </Card>
      </div>

      <Card title="관리자 엄격 모드 영향" sub={`현재 ${s.strict_on ? "켜짐" : "꺼짐"} · ${s.env}`}>
        <div className={`notice ${s.safe_to_enable ? "notice-muted" : "notice-warn"} small`}>{s.safe_note}</div>
        <Table caption="엄격 모드 대상 기능" rows={s.groups} cols={[
          { k: "feature", h: "기능" }, { k: "prefix", h: "API", r: (x: any) => <code>{x.prefix}</code> }, { k: "routes", h: "API 수", num: true },
          { k: "default", h: "지금(기본)" }, { k: "when_strict", h: "엄격 모드" },
        ]} />
        <Table caption="엄격 모드 영향 없는 기능" rows={s.unaffected} cols={[{ k: "feature", h: "영향 없는 기능" }, { k: "effect", h: "설명" }]} />
      </Card>
    </>
  );
}
