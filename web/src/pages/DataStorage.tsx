// 데이터 관리 > 시스템 관리 > 저장공간 관리(/data/storage, 관리자 전용, STOCK-04).
// 화면을 열 때는 NAS·외부 공급처에 연결하지 않는다(OVH 파일 크기·운영 DB 에 저장된 마지막 NAS 확인 결과만).
// NAS 확인은 "지금 확인" 버튼을 눌렀을 때만, 서버 설정의 NAS 한 곳에 읽기 전용으로(제한시간·연속 실패 시 쉬는 시간).
// 로컬 정리는 "보관·검증·정리" 탭(STOCK-08)에서 미리보기와 실행을 나눠서만 한다. 자동 삭제·VACUUM·WAL 삭제 버튼은 없다.
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type ApiError } from "../api";
import { useApi } from "../hooks";
import { Card, ErrorBox, KV, Loading, Pill, Table, Tabs } from "../ui";
import { StorageManage } from "./StorageManage";

export const bytes = (n: number | null | undefined) => {
  if (n == null) return "—";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return i === 0 ? `${v} B` : `${v.toFixed(1)} ${u[i]}`;
};
export const num = (n: number | null | undefined) => (n == null ? "—" : n.toLocaleString());
export const kst = (t: number | null | undefined) => {
  if (!t) return "—";
  const d = new Date((t + 9 * 3600) * 1000);
  return d.toISOString().slice(0, 16).replace("T", " ") + " KST";
};
const RECOLLECT: Record<string, string> = { yes: "재수집 가능", partial: "일부 재수집 가능", no: "재수집 어려움", unknown: "확인 필요" };
const LEVEL_CLS = ["notice-muted", "notice-warn", "notice-warn", "notice-warn", "notice-bad"];

type TabKey = "manage" | "stores" | "holdings" | "retention" | "ovh" | "nas";
const TABS: [TabKey, string][] = [
  ["stores", "통합 저장 현황"], ["holdings", "금융데이터 보유 현황"], ["retention", "데이터별 보관정책"], ["ovh", "OVH 저장공간"], ["nas", "NAS 연결 상태"], ["manage", "보관·검증·정리"],
];

export type { TabKey as StorageTab };

export function DataStorage({ initial = "stores" }: { initial?: TabKey }) {
  const q = useApi<any>("/api/data/storage");
  const d = q.data;
  const [sp, setSp] = useSearchParams();
  const tab = (TABS.find(([k]) => k === sp.get("tab"))?.[0] || initial) as TabKey;
  const onTab = (t: TabKey) => setSp(t === initial ? {} : { tab: t }, { replace: true });
  const [nas, setNas] = useState<{ busy: boolean; err: ApiError | Error | null; msg: string }>({ busy: false, err: null, msg: "" });
  const checkNas = async () => {
    setNas({ busy: true, err: null, msg: "" });
    try {
      const r = await api<any>("/api/data/storage/nas-check", { method: "POST", body: {} });
      const res = r?.data?.result || {};
      setNas({ busy: false, err: null, msg: res.ok ? `연결 성공(MySQL ${res.version}, ${res.ms}ms)` : `연결 실패: ${res.error_kind_ko || res.error_kind}` });
      q.reload();
    } catch (e) {
      setNas({ busy: false, err: e as Error, msg: "" });
    }
  };
  return (
    <div className="data-home sysdiag storage">
      <div className="dstats" aria-label="저장공간 관리 요약">
        <span className="dstat muted small">화면을 열 때 NAS·외부 공급처에 연결하지 않음 · 자동 삭제 없음 · 정리는 보관·검증·정리 탭에서 미리보기 뒤에만</span>
        {d && <span className="dstat muted small">계산 {d.generated_kst} KST(서버 시각)</span>}
        <button className="ghost small-btn" onClick={q.reload} disabled={q.loading}>다시 계산</button>
      </div>
      <ErrorBox error={q.error} what="저장공간 현황" onRetry={q.reload} />
      {!d && !q.error && <Loading />}
      {d && (
        <>
          <Summary d={d} />
          <Tabs value={tab} options={TABS} onChange={onTab} />
          {tab === "stores" && <Stores d={d} />}
          {tab === "holdings" && <Holdings d={d} />}
          {tab === "retention" && <Retention d={d} />}
          {tab === "ovh" && <Ovh d={d} />}
          {tab === "manage" && <StorageManage />}
          {tab === "nas" && <Nas d={d} nas={nas} onNas={checkNas} />}
        </>
      )}
    </div>
  );
}

function nasConn(d: any): string {
  return d.stores?.[2]?.conn || "확인 안 함";
}

function Summary({ d }: { d: any }) {
  const L = d.local, lv = L.level, ok = d.nas.last_ok;
  return (
    <div className="grid g3 storage-sum">
      <Card title="OVH 디스크" sub={L.disk.scope}>
        <div className="big-num">{L.disk.used_pct != null ? `${L.disk.used_pct}%` : "—"} <Pill s={lv.label} /></div>
        <p className="small">스톡 파일 {bytes(L.stock_total_bytes)}{L.stock_share_pct != null ? ` (디스크 사용량의 ${L.stock_share_pct}%)` : ""} · 남음 {bytes(L.disk.free_bytes)}</p>
      </Card>
      <Card title="NAS MySQL(nuni_stock)" sub="마지막 성공 확인 기준 — 지금 상태와 다를 수 있음">
        <div className="big-num"><Pill s={nasConn(d)} /></div>
        <p className="small">
          {ok ? <>MySQL {ok.version} · 금융데이터 스키마 {ok.schema_version ?? "미적용"}/{ok.schema_latest} · 확인 {kst(ok.checked_at)}</> : "아직 성공한 확인 기록이 없음"}
        </p>
      </Card>
      <Card title="금융데이터 사전" sub="기준정보 등록 ≠ 수집 완료">
        <div className="big-num">{d.series_count}개 <span className="muted small">핵심 {d.core15.length}개</span></div>
        <p className="small">NAS 등록 {ok?.series_registered ?? "—"}개 · 자료 보유 {d.holdings.filter((h: any) => h.state === "보유").length}개</p>
      </Card>
    </div>
  );
}

function Stores({ d }: { d: any }) {
  return (
    <>
      <Card title="저장소별 현황" sub="OVH 는 실시간·임시·캐시, NAS MySQL 은 금융데이터 장기 원본(D-054). 행 수는 측정 방식이 달라 합산 비교하지 않음">
        <Table caption="저장소별 현황" rows={d.stores} rowKey={(x: any) => x.name} cols={[
          { k: "name", h: "저장소", r: (x: any) => <b>{x.name}</b> },
          { k: "role", h: "용도", r: (x: any) => <span className="small">{x.role}</span> },
          { k: "db_type", h: "종류" },
          { k: "conn", h: "연결", r: (x: any) => <Pill s={x.conn} /> },
          { k: "bytes", h: "용량", num: true, r: (x: any) => bytes(x.bytes) },
          { k: "rows", h: "행 수", num: true, r: (x: any) => <span title={x.rows_note}>{num(x.rows)}</span> },
          { k: "last", h: "최근 자료", r: (x: any) => x.last || "—" },
          { k: "checked_kst", h: "확인 시각", r: (x: any) => <span className="small nowrap">{x.checked_kst || "—"}</span> },
          { k: "caution", h: "주의", r: (x: any) => <span className="small muted">{x.caution}</span> },
        ]} />
      </Card>
      <Card title="데이터별 저장 위치" sub="원본·임시·캐시 구분, 재수집 가능 여부, 사용하는 화면">
        <Table caption="데이터별 저장 위치" rows={d.catalog} rowKey={(x: any) => x.dataset_key + x.location} cols={[
          { k: "category", h: "데이터", r: (x: any) => <><b className="small">{x.category}</b><div className="muted xs">{x.description}</div></> },
          { k: "store", h: "저장소" },
          { k: "location", h: "위치", r: (x: any) => <code className="xs">{x.location}</code> },
          { k: "kind", h: "구분", r: (x: any) => <Pill s={x.origin ? "원본" : x.cache ? "캐시" : x.temp ? "임시" : "—"} /> },
          { k: "bytes", h: "용량", num: true, r: (x: any) => <span title={x.count_method}>{bytes(x.bytes)}</span> },
          { k: "rows", h: "행 수(추정)", num: true, r: (x: any) => num(x.rows) },
          { k: "recollectable", h: "재수집", r: (x: any) => <Pill s={x.recollectable} /> },
          { k: "used_by", h: "사용 화면", r: (x: any) => <span className="xs">{x.used_by}</span> },
        ]} />
      </Card>
    </>
  );
}

function Holdings({ d }: { d: any }) {
  const nasChecked = d.holdings[0]?.nas_checked;
  return (
    <Card title="금융데이터 보유 현황" sub="데이터 사전의 지표별 로컬·NAS 보유 기간. 기준정보만 등록된 지표는 '기준정보만'으로 표시(수집 완료 아님)">
      {!nasChecked && <div className="notice notice-muted small">NAS 확인 기록이 없어 NAS 보유 여부는 '확인 필요'로 표시합니다. NAS 연결 상태 탭에서 지금 확인을 누르세요.</div>}
      <Table caption="금융데이터 보유 현황" rows={d.holdings} rowKey={(x: any) => x.series_id} cols={[
        { k: "name", h: "지표", r: (x: any) => <><b className="small">{x.name}</b>{x.priority === 1 && <span className="pill pill-info xs">핵심</span>}<div className="muted xs"><code>{x.series_id}</code></div></> },
        { k: "category", h: "분류" },
        { k: "unit", h: "단위", r: (x: any) => <span className="small">{x.unit}</span> },
        { k: "local", h: "로컬 보유", r: (x: any) => x.local ? <span className="small">{x.local.first}~{x.local.last} · {num(x.local.rows)}건<div className="muted xs">{x.local.where}</div></span> : "—" },
        { k: "nas", h: "NAS 보유", r: (x: any) => x.nas ? <span className="small">{x.nas.first}~{x.nas.last} · {num(x.nas.rows)}건<div className="muted xs">{x.nas.provider}</div></span> : "—" },
        { k: "origin", h: "원본 위치", r: (x: any) => <span className="small">{x.origin}</span> },
        { k: "state", h: "상태", r: (x: any) => <Pill s={x.state} /> },
      ]} />
    </Card>
  );
}

function Retention({ d }: { d: any }) {
  return (
    <>
      <Card title="데이터별 보관정책" sub="현재 정책과 권장 정책을 구분. 권장 정책은 자동으로 적용하지 않음(기존 이관·정리 작업은 그대로)">
        <Table caption="데이터별 보관정책" rows={d.retention} rowKey={(x: any) => x.dataset_key} cols={[
          { k: "category", h: "데이터", r: (x: any) => <b className="small">{x.category}</b> },
          { k: "current_local", h: "현재 로컬", r: (x: any) => <span className="small">{x.current_local}{x.current_setting && <div className="muted xs"><code>{x.current_setting}</code></div>}</span> },
          { k: "current_nas", h: "현재 NAS", r: (x: any) => <span className="small">{x.current_nas}</span> },
          { k: "recommended_local", h: "권장 로컬", r: (x: any) => <span className="small">{x.recommended_local}</span> },
          { k: "recommended_nas", h: "권장 NAS", r: (x: any) => <span className="small">{x.recommended_nas}</span> },
          { k: "recollectable", h: "재수집", r: (x: any) => <Pill s={RECOLLECT[x.recollectable] || x.recollectable} /> },
          { k: "current_state", h: "적용", r: (x: any) => <Pill s={x.current_state} /> },
          { k: "basis", h: "근거", r: (x: any) => <span className="xs muted">{x.basis}</span> },
        ]} />
      </Card>
      <Card title="로컬 보관 기간을 줄일 때 영향" sub="실제 소스 확인. 5거래일까지 줄였을 때 각 기능이 어떻게 되는지">
        <Table caption="로컬 보관 의존 기능" rows={d.dependencies} rowKey={(x: any) => x.feature} cols={[
          { k: "feature", h: "기능", r: (x: any) => <b className="small">{x.feature}</b> },
          { k: "need", h: "필요한 기간", r: (x: any) => <span className="small">{x.need}</span> },
          { k: "data", h: "자료", r: (x: any) => <code className="xs">{x.data}</code> },
          { k: "if5", h: "5거래일이면", r: (x: any) => <span className="small">{x.if5}</span> },
          { k: "source", h: "근거(소스)", r: (x: any) => <span className="xs muted">{x.source}</span> },
        ]} />
      </Card>
    </>
  );
}

function Ovh({ d }: { d: any }) {
  const L = d.local, lv = L.level, rc = L.reclaim, c = L.candidates;
  return (
    <>
      <div className={`notice ${LEVEL_CLS[lv.level] || "notice-muted"} small`}>
        디스크 사용 {lv.used_pct ?? "—"}% → <b>{lv.label}</b>: {lv.action}. {L.existing_policy}
      </div>
      <div className="grid g2">
        <Card title="단계 기준" sub={`설정 STOCKAPP_STORAGE_LEVELS=${d.settings.storage_levels}`}>
          <Table caption="디스크 단계" rows={lv.thresholds} rowKey={(x: any) => x.label} cols={[
            { k: "range", h: "사용률", r: (x: any) => `${x.from_pct}% ~ ${x.to_pct}%` },
            { k: "label", h: "단계", r: (x: any) => <Pill s={x.label} /> },
          ]} />
          <p className="muted xs">{L.disk.scope}. 다른 웹서비스 파일은 건드리지 않음.</p>
        </Card>
        <Card title="정리해도 바로 줄지 않는 공간" sub="SQLite 는 행을 지워도 파일 크기가 그대로입니다">
          <KV items={[
            ["논리적 삭제 가능(권장 정책 기준)", <span>{bytes(rc.logical_deletable_bytes)} <span className="muted xs">{rc.logical_note}</span></span>],
            ["SQLite 내부 재사용 공간", <span>{bytes(rc.sqlite_reusable_bytes)} <span className="muted xs">{rc.sqlite_reusable_note}</span></span>],
            ["실제 파일시스템 회수 가능", <span>{bytes(rc.filesystem_reclaimable_bytes)} <span className="muted xs">{rc.filesystem_note}</span></span>],
            ["WAL", <span>{bytes(rc.wal_bytes)} <span className="muted xs">{rc.wal_note}</span></span>],
            ["임시 저장 상한", <span>{bytes(L.temp.used_bytes)} / {bytes(L.temp.cap_bytes)} <span className="muted xs">{L.temp.what} — {L.temp.note}</span></span>],
          ]} />
        </Card>
      </div>
      <Card title="SQLite 파일" sub="본 파일·WAL·SHM 크기와 내부 빈 페이지(freelist). 설정에 정해진 파일만 확인">
        <Table caption="SQLite 파일" rows={L.files} rowKey={(x: any) => x.name} cols={[
          { k: "name", h: "파일", r: (x: any) => <><b>{x.name}</b><div className="muted xs">{x.label}</div></> },
          { k: "exists", h: "상태", r: (x: any) => <Pill s={x.exists ? "정상" : "없음"} /> },
          { k: "main_bytes", h: "본 파일", num: true, r: (x: any) => bytes(x.main_bytes) },
          { k: "wal_bytes", h: "WAL", num: true, r: (x: any) => bytes(x.wal_bytes) },
          { k: "shm_bytes", h: "SHM", num: true, r: (x: any) => bytes(x.shm_bytes) },
          { k: "reusable_bytes", h: "재사용 공간", num: true, r: (x: any) => bytes(x.reusable_bytes) },
          { k: "journal_mode", h: "저널", r: (x: any) => x.journal_mode || "—" },
        ]} />
      </Card>
      <Card title="정리 후보(삭제하지 않음)" sub={`자동 삭제 ${L.auto_delete ? "켜짐" : "꺼짐"} — ${L.auto_delete_note}`}>
        <Table caption="정리 후보" rows={[c.toss_bars_1m, c.bars_1m]} rowKey={(x: any) => x.table} cols={[
          { k: "table", h: "표", r: (x: any) => <code>{x.file}:{x.table}</code> },
          { k: "held_days", h: "보유 거래일", num: true, r: (x: any) => `${x.held_days}${x.dates_complete ? "" : "+"}` },
          { k: "range", h: "기간", r: (x: any) => x.first ? `${x.first} ~ ${x.last}` : "—" },
          { k: "keep", h: "현재 / 권장 보관", r: (x: any) => <span className="small">{x.keep_current}일 / {x.keep_recommended}일 <code className="xs">{x.setting}</code></span> },
          { k: "cand", h: "권장 기준 후보(NAS 대조 완료)", r: (x: any) => <span className="small">{x.recommended_verified_days}일 · {bytes(x.recommended_verified_est_bytes)}</span> },
          { k: "per", h: "날짜당 용량(추정)", num: true, r: (x: any) => <span title={x.basis}>{bytes(x.est_bytes_per_day)}</span> },
        ]} />
        <p className="muted xs">보관기간별 예상 절감과 정리 실행은 보관·검증·정리 탭에서 합니다.</p>
      </Card>
    </>
  );
}

function Nas({ d, nas, onNas }: { d: any; nas: { busy: boolean; err: ApiError | Error | null; msg: string }; onNas: () => void }) {
  const last = d.nas.last, ok = d.nas.last_ok, g = d.nas.gate, s = d.settings;
  const can = s.md_nas_enabled && s.nas_configured && !g.cooling;
  return (
    <>
      {!s.nas_configured && (
        <div className="notice notice-muted small">NAS 접속 정보(NAS_STOCK_DB_*)가 설정되지 않았습니다. 웹 화면과 실시간 기능은 NAS 없이 그대로 동작합니다.</div>
      )}
      {!s.md_nas_enabled && <div className="notice notice-muted small">STOCKAPP_MD_NAS_ENABLED=0 — 신규 NAS 금융데이터 기능이 꺼져 있습니다.</div>}
      <div className="grid g2">
        <Card title="연결 상태" sub="화면을 열 때 연결하지 않음. 지금 확인을 눌러야 NAS 에 읽기 전용으로 접속"
          right={<button className="small-btn" onClick={onNas} disabled={nas.busy || !can}>{nas.busy ? "확인 중…" : "지금 확인"}</button>}>
          <KV items={[
            ["접속 설정", <Pill s={s.nas_configured ? "설정됨" : "미설정"} />],
            ["현재 판정", <Pill s={nasConn(d)} />],
            ["마지막 확인", last ? <span>{kst(last.checked_at)} · <Pill s={last.ok ? "성공" : "실패"} /> {last.ok ? `${last.ms}ms` : (last.error_kind_ko || last.error_kind)}</span> : "확인 기록 없음"],
            ["마지막 성공", ok ? kst(ok.checked_at) : "없음"],
            ["연속 실패 · 쉬는 시간", g.cooling ? <span><Pill s="주의" /> {g.fails}회 실패 · {g.retry_after_s}초 뒤 다시 확인 가능</span> : `${g.fails}회 · 없음`],
            ["제한 시간", `조회 ${s.md_nas_query_timeout_s}초 · 실패 후 쉬는 시간 ${s.md_nas_cooldown_s}초`],
          ]} />
          {last && !last.ok && last.error && <div className="notice notice-warn small">{last.error}</div>}
          {nas.msg && <div className="notice notice-muted small" role="status">{nas.msg}</div>}
          <ErrorBox error={nas.err} what="NAS 연결 확인" />
        </Card>
        <Card title="NAS 서버·스키마" sub="마지막 성공 확인 결과(지금 상태와 다를 수 있음)">
          {ok ? (
            <KV items={[
              ["MySQL 버전", ok.version],
              ["서버 문자셋", <span>{ok.charset_server} · DB {ok.charset_database} · utf8mb4 {ok.utf8mb4_supported ? "지원" : "미지원"}</span>],
              ["sql_mode", <code className="xs">{ok.sql_mode || "(비어 있음)"}</code>],
              ["버퍼 풀", bytes(ok.buffer_pool_bytes)],
              ["금융데이터 스키마", <span><Pill s={ok.schema_version >= ok.schema_latest ? "적용됨" : "적용 전"} /> {ok.schema_version ?? 0}/{ok.schema_latest} {(ok.md_applied || []).join(", ")}</span>],
              ["기준정보 등록", `지표 ${ok.series_registered ?? 0}개 · 공급처 연결 ${ok.sources_registered ?? 0}개`],
              ["기존 이관 마지막 날", ok.archive_last_date || "—"],
            ]} />
          ) : <p className="muted small">성공한 확인 기록이 없습니다.</p>}
        </Card>
      </div>
      {ok && (
        <Card title="NAS 표 현황" sub={`${ok.rows_basis}. 기존 표는 읽기만 하고 바꾸지 않음`}>
          <Table caption="NAS 표 현황" rows={[...(ok.tables_existing || []).map((t: any) => ({ ...t, grp: "기존" })), ...(ok.tables_md || []).map((t: any) => ({ ...t, grp: "신규 md_" }))]}
            rowKey={(x: any) => x.table} cols={[
              { k: "table", h: "표", r: (x: any) => <code>{x.table}</code> },
              { k: "grp", h: "구분" },
              { k: "exists", h: "존재", r: (x: any) => <Pill s={x.exists ? "정상" : "없음"} /> },
              { k: "rows", h: "행 수(추정)", num: true, r: (x: any) => num(x.rows) },
              { k: "size", h: "용량", num: true, r: (x: any) => x.exists ? bytes((x.data_bytes || 0) + (x.index_bytes || 0)) : "—" },
              { k: "partitioned", h: "파티션", r: (x: any) => (x.partitioned ? "예" : "") },
            ]} />
        </Card>
      )}
    </>
  );
}
