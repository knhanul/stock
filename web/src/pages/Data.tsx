// 데이터 관리(/data/*, 관리자 전용). 기존 운영·설정 화면의 구역(공급처·매크로·야후·DB 보기)을 그대로 끼워 재사용한다(코드 복사 없음).
// 권한 판정은 서버가 한다(/api/data/* 관리자 검사, D-021). 여기의 화면 차단은 내용을 그리지 않기 위한 편의다.
// 데이터 관리는 실제 현재 시각 기준이라 시장 기준 시각(mode/date/t)을 API 에 붙이지 않는다.
import type { ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { useSel } from "../ctx";
import { useApi } from "../hooks";
import { Icon } from "../icons";
import { AREAS, areaItems, itemOf } from "../menu";
import { useViewer } from "../SideNav";
import { Card, ErrorBox, KV, Loading, Pill, Table } from "../ui";
import { DbPanel } from "./DbView";
import { MacroPanel } from "./Macro";
import { YahooPanel } from "./Yahoo";

/** 관리자만 내용을 그린다. 그 밖의 경우는 이유와 다음 행동만 보여 준다(관리자 ID 원문은 표시하지 않음). */
export function DataGate({ children }: { children: ReactNode }) {
  const v = useViewer();
  const { link } = useSel();
  if (!v.ready) return <Loading />;
  const me = v.me;
  if (v.admin) return <>{children}</>;
  if (!v.dataArea) {
    return <Card title="데이터 관리 영역이 꺼져 있습니다" sub="서버 설정 STOCKAPP_DATA_AREA=0"><p>기존 운영·설정은 그대로 쓸 수 있습니다.</p><Link to={link("/ops")}>운영·설정으로 이동</Link></Card>;
  }
  if (me?.guest) {
    return (
      <Card title="데이터 관리는 로그인한 관리자만 볼 수 있어요" sub="지금은 로그인 없이 보기(읽기 전용)입니다">
        <a className="btn-ghost btn-settings" href={`${me.login_url || "/auth/nuni/login"}?next=${encodeURIComponent(window.location.pathname)}`}>카카오로 로그인</a>
      </Card>
    );
  }
  if (me?.admin_reason === "admin_not_configured") {
    return (
      <Card title="데이터 관리 관리자 설정이 필요합니다" sub="관리자 설정이 없으면 데이터 관리 기능은 모두 막혀 있습니다(안전 기본값)">
        <ol className="plain steps">
          <li>서버 운영자가 웹 서버 환경변수 <code>STOCKAPP_OPS_ADMIN_SUBS</code> 에 관리자 본인의 누니 회원 ID 를 넣습니다(서버 <code>.env</code>, 화면·문서·Git 에 쓰지 않음).</li>
          <li>웹 컨테이너를 다시 시작한 뒤 다시 로그인합니다.</li>
          <li>관리자로 확인되면 상단에 <b>데이터 관리</b> 메뉴가 나타납니다.</li>
        </ol>
        <p className="muted small">본인 회원 ID 는 로그인한 상태에서 상단 이름 위에 마우스를 올리면 보입니다. 기존 운영·설정은 지금처럼 쓸 수 있습니다.</p>
        <Link to={link("/ops")}>운영·설정으로 이동</Link>
      </Card>
    );
  }
  if (me?.admin_reason === "auth_required") {
    return <Card title="데이터 관리를 열 수 없습니다" sub="로그인 없는 실시세 서버"><p>로그인(STOCKAPP_AUTH_MODE=nuni_id)이 켜진 서버에서 관리자로 로그인해야 합니다.</p></Card>;
  }
  return (
    <Card title="데이터 관리는 관리자만 쓸 수 있습니다" sub="이 계정은 데이터 관리 관리자로 등록되어 있지 않습니다">
      <p>필요하면 서버 운영자에게 문의하세요. 투자 분석과 시장 이야기는 그대로 쓸 수 있습니다.</p>
      <Link to={link("/market")}>오늘의 시장으로 이동</Link>
    </Card>
  );
}

const STATUS_LABEL: Record<string, string> = { ready: "이용 가능", existing: "기존 화면 재사용", planned: "구현 예정" };

const ACCESS_REASON: Record<string, string> = {
  ok: "관리자 로그인(STOCKAPP_OPS_ADMIN_SUBS 에 등록된 계정)",
  no_auth_synthetic: "로그인 없는 시험 서버(합성 모드)라 열림. 실시세 서버에서는 관리자 로그인 필요",
};

export function DataHome() {
  const v = useViewer();
  const loc = useLocation();
  const { link } = useSel();
  const q = useApi<any>("/api/data/overview");
  const d = q.data;
  const here = itemOf(loc.pathname);
  const pending = here && here.status === "planned" ? here : null;
  const unknown = !here && loc.pathname !== "/data";
  const groups = AREAS.find((a) => a.key === "data")!.groups!;
  const items = areaItems("data");
  const plink = (id: string) => { const b = link("/data/providers"); return `${b}${b.includes("?") ? "&" : "?"}p=${id}&tab=info`; };
  return (
    <div className="data-home">
      {pending && <div className="notice notice-muted area-note" role="status"><b>{pending.label}</b> 화면은 아직 준비 중입니다. 지금 쓸 수 있는 기능은 아래 메뉴 표에서 확인하세요.</div>}
      {unknown && <div className="notice notice-warn area-note" role="status">없는 데이터 관리 주소입니다. 대시보드를 보여 드립니다.</div>}
      <ErrorBox error={q.error} what="데이터 관리 상태" onRetry={q.reload} />
      {!d && !q.error && <Loading />}
      {d && (
        <>
          <div className="dstats" aria-label="공급처 연결 상태 요약">
            <span className="dstat"><span className="muted">공급처</span> <b>{d.provider_summary.total}</b></span>
            <span className="dstat" title={d.provider_summary.rules.registered}><span className="muted">인증정보 등록</span> <b>{d.provider_summary.registered}</b></span>
            <span className="dstat" title={d.provider_summary.rules.needs_setup}><span className="muted">추가 설정 필요</span> <b>{d.provider_summary.needs_setup}</b></span>
            <span className="dstat" title={d.provider_summary.rules.recent_ok}><Pill s="최근 연결 성공" /> <b>{d.provider_summary.recent_ok}</b></span>
            <span className="dstat" title={d.provider_summary.rules.recent_fail}><Pill s="최근 연결 실패" /> <b>{d.provider_summary.recent_fail}</b></span>
            <span className="dstat" title={d.provider_summary.rules.unknown}><Pill s="미확인" /> <b>{d.provider_summary.unknown}</b></span>
            <span className="dstat muted small">기준: 저장된 마지막 확인 결과 · 화면을 열 때 외부 공급처에 연결하지 않음 · 조회 {d.op_time.now_kst.slice(0, 16)} KST(서버 시각)</span>
            <button className="ghost small-btn" onClick={q.reload}>새로고침</button>
          </div>
          <Card title="데이터 공급처 상태" sub="공급처 화면과 같은 상태 계산. 등록돼 있어도 확인 전에는 '미확인', 오래된 성공은 현재 정상으로 보지 않음"
            right={<Link className="small" to={link("/data/providers")}>공급처 관리·연결 확인 →</Link>}>
            <Table caption="데이터 공급처 상태 표" rows={d.providers} cols={[
              { k: "name", h: "공급처", r: (r: any) => <Link to={plink(r.id)} aria-label={`${r.name} 상세`}>{r.name}</Link> },
              { k: "cred_state", h: "인증정보", r: (r: any) => <Pill s={r.cred_state} title={r.cred_detail} /> },
              { k: "auth", h: "인증", r: (r: any) => <Pill s={r.auth} /> },
              { k: "data", h: "수신", r: (r: any) => <Pill s={r.data} /> },
              { k: "verdict", h: "현재 판정", r: (r: any) => <Pill s={r.verdict_label} /> },
              { k: "checked_kst", h: "마지막 확인(KST)", r: (r: any) => r.checked_kst ? <span className="nowrap">{r.checked_kst.slice(5, 16)} <span className="muted xs">({r.age_label})</span></span> : "—" },
              { k: "note", h: "설명", r: (r: any) => <span className="small">{r.error_type ? <b className="bad-text">{r.error_type} </b> : null}{r.note}</span> },
            ]} />
          </Card>
          <div className="grid g2">
            <Card title="저장·서버" sub="기존 API 로 안전하게 읽을 수 있는 정보만">
              <KV items={[
                ["운영 모드", d.server.mode_label],
                ["기존 DB", `${d.storage.backend_label}${d.storage.db_file ? ` · ${d.storage.db_file}` : ""}${d.storage.db_bytes != null ? ` · ${(d.storage.db_bytes / 1048576).toFixed(1)} MB` : ""}`],
                ["신규 금융데이터 DB", <><Pill s={d.storage.new_financial_db.state} /> <span className="muted xs">{d.storage.new_financial_db.note}</span></>],
                ["NAS 장기 보관", <><Pill s={d.storage.nas.state} /> <span className="muted xs">{d.storage.nas.note}</span></>],
                ["화면 키 암호화", <><Pill s={d.crypto.state} /> <span className="muted xs">{d.crypto.note}</span></>],
                ["실시세 수집기", d.collector.label + (d.collector.heartbeat_age_s != null ? ` · 신호 ${d.collector.heartbeat_age_s}초 전` : "")],
                ["서버", `${d.server.version} · 시작 ${d.server.started_kst.slice(0, 16)}`],
              ]} />
            </Card>
            <Card title="권한" sub="데이터 관리 관리자 판정(서버)">
              <KV items={[
                ["관리자 설정", <Pill s={d.access.admin_configured ? "설정됨" : "미설정"} />],
                ["지금 접속 판정", <span className="small">{ACCESS_REASON[v.me?.admin_reason || ""] || "관리자"}</span>],
                ["기존 운영·설정 API", <span className="small">{d.access.ops_policy}</span>],
              ]} />
            </Card>
          </div>
        </>
      )}
      <Card title="데이터 관리 메뉴" sub="지금 쓸 수 있는 기능과 앞으로 추가될 기능">
        <div className="tablewrap">
          <table className="tbl">
            <caption className="sr-only">데이터 관리 메뉴 표</caption>
            <thead><tr><th>분류</th><th>메뉴</th><th>상태</th><th>내용</th><th>기존 위치</th></tr></thead>
            <tbody>
              {groups.flatMap((g) => items.filter((m) => m.group === g.key).map((m, i) => (
                <tr key={m.id}>
                  <td className="muted">{i === 0 ? g.label : ""}</td>
                  <td>{m.status === "planned" ? <span className="nowrap"><Icon name={m.icon} size={15} /> {m.label}</span>
                    : <Link className="nowrap" to={link(m.path)}><Icon name={m.icon} size={15} /> {m.label}</Link>}</td>
                  <td><Pill s={STATUS_LABEL[m.status]} /></td>
                  <td className="small">{m.desc}</td>
                  <td className="small muted">{m.legacy || "—"}</td>
                </tr>
              )))}
            </tbody>
          </table>
        </div>
        <div className="note small">
          기존 운영·설정 바로가기: <Link to={link("/ops") + "#ops-general"}>일반 설정</Link> · <Link to={link("/ops") + "#ops-diag"}>진단(서버 상태·품질 대조·운영 기록)</Link> ·{" "}
          <Link to={link("/ops") + "#ops-backup"}>백업·복원</Link>. 같은 기능을 새로 만들지 않고 기존 화면을 그대로 씁니다.
        </div>
      </Card>
    </div>
  );
}

function Section({ id, title, sub, children }: { id: string; title: string; sub: string; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`} className="ops-h">{title} <span className="muted small">{sub}</span></h2>
      {children}
    </section>
  );
}

export function DataCollect() {
  return (
    <div className="ops">
      <Section id="data-macro" title="매크로 데이터 연결·추출" sub="해외 증시·원자재·환율·금리·국내 지수 최근 일별 자료 시험 조회(저장 안 함)">
        <MacroPanel />
      </Section>
      <Section id="data-yahoo" title="야후 파이낸스 원자재" sub="일별 시세 조회와 DB 저장(yahoo.db). 개인 내부 조회·분석용, 외부 공개·외부 AI 전송 안 함">
        <YahooPanel />
      </Section>
    </div>
  );
}

export function DataBrowse() {
  return (
    <div className="ops">
      <Section id="data-db" title="DB 보기" sub="이 앱의 SQLite 파일과 NAS 표 구조·저장 내용, 읽기 전용">
        <DbPanel />
      </Section>
    </div>
  );
}
