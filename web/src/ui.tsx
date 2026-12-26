import { useEffect, useState, type ReactNode } from "react";
import { ApiError, SlowError } from "./api";
import { loginNext } from "./loginContext";

export function Card({ id, title, sub, right, children, className }: { id?: string; title?: ReactNode; sub?: ReactNode; right?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section id={id} className={`card ${className || ""}`}>
      {(title || right) && (
        <header className="card-h">
          <div>
            {title && <h3>{title}</h3>}
            {sub && <div className="muted small">{sub}</div>}
          </div>
          {right && <div className="card-r">{right}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

const PILL: Record<string, string> = {
  정상: "ok", 최신: "ok", 미보유: "muted", "장 마감(확정)": "ok", 충족: "ok", "실행 가능": "ok", 완료: "ok", 일치: "ok", 확산: "ok", 주도: "strong",
  지연: "warn", "형성 중": "warn", "움직임 감지": "warn", 재점화: "warn", "장 시작 전": "muted", 약화: "warn", "결과 추적": "info", 관찰: "info",
  끊김: "bad", 무효: "bad", "논리 충돌(실행 차단)": "bad", "미지원 연산(실행 차단)": "bad", "형식 오류": "bad", "단위 불일치": "bad", 차단: "bad", 허용: "ok", 주의: "warn",
  "데이터 없음": "muted", "데이터 부족": "muted", "필요 데이터 없음": "muted", "판단 불가": "muted", 잠잠: "muted", 소멸: "muted", 종료: "muted", 대기: "muted",
  무체결: "muted", "자료 없음": "muted", "논리 충돌": "bad", 미지원: "bad", "실행 차단": "bad", "평가 불가": "muted", "알 수 없음": "muted", 미충족: "muted", 편입: "ok", 탈락: "muted", 재진입: "warn", 쏠림: "warn", "후보 발견": "info", "수신 공백": "warn", "분봉 늦음": "warn", 미측정: "muted",
  등록됨: "info", 미등록: "muted", 미설정: "muted", 미확인: "muted", "연결 실패": "bad", "구현 예정": "muted", "키 필요 없음": "info", "이용 가능": "ok", "기존 화면 재사용": "info",
  "확인 전": "muted", "안 됨": "bad", "분석에 쓰는 중": "ok", "원본 자료 보유·분석용 변환 필요": "warn", "원본 자료 보유·이용 정책으로 막힘": "bad", "일부만 표시": "warn",
  미구현: "muted", 미설치: "muted", 설치됨: "ok", 켜짐: "info", 꺼짐: "muted", 사용: "ok", 적용됨: "ok", "적용 전": "warn", 없음: "muted", "기록 있음": "info", "실제 조회": "ok", 추정: "warn", "계산 생략": "muted",
  성공: "ok", 실패: "bad", "인증 실패": "bad", "구현 확인 필요": "warn", "키 미설정": "muted", 설정됨: "ok",
  // STOCK-03 공급처 상태(설정·인증·수신·이용조건·제공 근거를 따로 표시)
  "환경변수 사용": "info", "일부 설정": "warn", "인증키 불필요": "info", "워커 관리": "info", "인증 성공": "ok", 만료: "warn", "해당 없음": "muted",
  "수신 성공": "ok", "수신 실패": "bad", "수신 데이터 없음": "warn", "최근 연결 성공": "ok", "최근 연결 실패": "bad",
  "허용 확인": "ok", "제한 조건 있음": "warn", "금지 확인": "bad", "조건부 허용": "warn", 금지: "bad", "운영 정책상 금지": "bad", "일부 확인": "warn", 확인됨: "ok",
  // STOCK-04 저장공간·NAS 금융데이터
  보유: "ok", "일부 보유": "warn", "기준정보만": "muted", "확인 필요": "warn", "수집 중": "info", "확인 안 함": "muted", 원본: "info", 캐시: "muted", 임시: "muted",
  "재수집 가능": "ok", "일부 재수집 가능": "warn", "재수집 어려움": "bad", "현재 적용 중(기존 로직)": "info", "정책 없음": "muted", 보류: "muted",
  "신규 대량 수집 제한 검토": "warn", "신규 백필 중지 검토": "warn", "비필수 수집 중지": "bad",
  "실제 수신 확인": "ok", "기존 구현 확인": "info", "공식 문서 확인": "info", "제공 여부 확인 필요": "muted", "이용조건 확인 필요": "warn",
  // STOCK-FIX-01 공급처 이용안내
  "저장·수집 가능": "ok", "저장·수집 제한": "bad", 가능: "ok", "조건부 가능": "ok", 제한: "bad", "제한·확인 필요": "warn",
  // STOCK-05A 검증 상태·NAS 적재 준비
  "실제 수신 성공": "ok", "기존 자료 보유": "ok", "인증정보 미등록": "muted", "활용 신청 필요": "warn", "워커 연동 필요": "info", "공급처 미확보": "muted",
  // STOCK-08 저장공간 관리
  "이관·대조 완료": "ok", "대조 불일치": "bad", "이관 기록 없음": "muted", "불일치": "bad", "검증 중 변경": "warn", "정리 완료": "ok", "영향 없음": "ok", "보완됨": "info", "NAS 필요": "warn", "중단됨": "warn", "이어서 정리": "warn", "OVH 에 없음": "muted", "대조 불일치로 제외": "warn",
  // STOCK-12 사건 조사 상태·근거 수준
  "조사 전": "muted", "조사 대기": "info", "조사 중": "info", "조사 완료": "ok", "연결 대기": "warn", 취소됨: "muted",
  "공식 자료 확인": "ok", "복수 출처 확인": "ok", "단일 출처 확인": "info", "추가 확인 필요": "warn", "출처 미확인": "muted",
  "일시적 호출 실패": "bad", "검증 전": "muted", READY: "ok", STORAGE_REVIEW: "warn", NEED_VERIFICATION: "warn", NEED_PERMISSION: "warn",
  NEED_CREDENTIAL: "muted", NEED_IMPLEMENTATION: "muted", UNAVAILABLE: "muted",
};

export function Pill({ s, title }: { s: string | null | undefined; title?: string }) {
  const k = s ?? "—";
  return (
    <span className={`pill pill-${PILL[k] || "info"}`} title={title}>
      {k}
    </span>
  );
}

export function ErrorBox({ error, what, onRetry }: { error: Error | null; what?: string; onRetry?: () => void }) {
  if (!error) return null;
  const e = error as ApiError;
  const slow = error instanceof SlowError;
  const hint = slow ? "서버가 이 시각의 값을 처음 계산하는 중일 수 있습니다. 잠시 뒤 다시 시도하면 대개 바로 열립니다."
    : !e.status ? "서버에 연결하지 못했습니다. 서버가 켜져 있는지 확인한 뒤 다시 시도하세요."
    : e.status === 404 ? "요청한 대상(종목·날짜·기록)이 없습니다. 선택을 확인하세요."
    : e.status === 409 ? "조건 조합이 실행 차단 상태입니다. 아래 사유를 고치면 실행할 수 있습니다."
    : e.status === 400 ? "입력값 형식을 확인하세요." : "";
  return (
    <div className="errorbox" role="alert">
      <b>{what ? `${what}: ` : ""}{e.status ? `서버 응답 ${e.status}` : slow ? "응답이 늦음" : "연결 오류"}</b> — {e.message}
      {onRetry && <button className="ghost" onClick={onRetry}>다시 시도</button>}
      {hint && <div className="small">{hint}</div>}
      {e.status && e.status >= 500 && <div className="small">서버 오류를 그대로 표시합니다(임의 값으로 바꾸지 않음).</div>}
      {e.status === 409 && e.body?.analysis && <AnalysisBox an={e.body.analysis} />}
    </div>
  );
}

/** 빈 화면 안내. 무엇이 없는지와 그 까닭(children), 대신 볼 것(action)을 함께 적는다 */
export function Empty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return <div className="empty">{children}{action && <div className="act">{action}</div>}</div>;
}

/** 새 기준 시각의 응답을 기다리는 동안(이전 값 유지) 보여주는 얇은 표시. 화면은 깜빡이지 않는다. */
export function StaleBar({ on }: { on: boolean }) {
  return on ? <div className="stalebar" role="progressbar" aria-label="새 기준 시각으로 갱신 중" /> : null;
}

export function Loading() {
  const [long, setLong] = useState(false);
  useEffect(() => { const id = window.setTimeout(() => setLong(true), 6000); return () => window.clearTimeout(id); }, []);
  return <div className="muted small" role="status">불러오는 중…{long && " 평소보다 오래 걸리고 있습니다."}</div>;
}

export function KV({ items }: { items: [ReactNode, ReactNode][] }) {
  return (
    <dl className="kv">
      {items.map(([k, v], i) => (
        <div key={i}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Stat({ label, value, cls, sub }: { label: ReactNode; value: ReactNode; cls?: string; sub?: ReactNode }) {
  return (
    <div className="stat">
      <div className="stat-l">{label}</div>
      <div className={`stat-v ${cls || ""}`}>{value}</div>
      {sub && <div className="stat-s">{sub}</div>}
    </div>
  );
}

export function AnalysisBox({ an }: { an: any }) {
  if (!an) return null;
  const items: [string, any[]][] = [
    ["논리 충돌", an.conflicts],
    ["형식 오류", an.errors],
    ["단위 불일치", an.unit_mismatch],
    ["필요 데이터 없음", an.data_missing],
    ["합쳐진 조건", an.merged],
    ["주의", an.warnings],
  ];
  return (
    <div className="analysis">
      <div>
        조합 검증: <Pill s={an.label} /> <span className="muted small">계산 노드 {an.nodes ?? "—"}개</span>
      </div>
      <ul>
        {items.flatMap(([k, arr]) =>
          (arr || []).map((x: any, i: number) => (
            <li key={k + i}>
              <b>{k}</b> {typeof x === "string" ? x : x.reason || x.text || x.message || JSON.stringify(x)}
            </li>
          )),
        )}
      </ul>
    </div>
  );
}

export function Table({ cols, rows, onRow, rowKey, selected, caption, rowLabel, empty }: {
  cols: { k: string; h: ReactNode; r?: (row: any) => ReactNode; num?: boolean }[];
  rows: any[];
  onRow?: (row: any) => void;
  rowKey?: (row: any, i: number) => string;
  selected?: string;
  caption?: string;
  /** 클릭 행의 접근 가능한 이름(키보드·화면 낭독기용) */
  rowLabel?: (row: any) => string;
  /** 행이 없을 때 표 안에 보여 줄 문구(왜 비었는지·다음 행동). 기본: 표시할 항목 없음 */
  empty?: ReactNode;
}) {
  return (
    <div className="tablewrap">
      <table className="tbl">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead>
          <tr>{cols.map((c) => <th key={c.k} className={c.num ? "num" : ""}>{c.h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.length === 0 && <tr className="empty-row"><td colSpan={cols.length} className="muted small">{empty ?? "표시할 항목이 없습니다."}</td></tr>}
          {rows.map((row, i) => {
            const key = rowKey ? rowKey(row, i) : String(i);
            return (
              <tr key={key} onClick={onRow ? () => onRow(row) : undefined} className={`${onRow ? "click" : ""} ${selected === key ? "sel" : ""}`}
                aria-selected={onRow ? selected === key : undefined}>
                {cols.map((c, ci) => (
                  <td key={c.k} className={c.num ? "num" : ""} data-h={typeof c.h === "string" && c.h ? c.h : undefined}>
                    {onRow && ci === 0 ? (
                      <button className="rowlink" aria-label={rowLabel ? rowLabel(row) : undefined} aria-pressed={selected === key}
                        onClick={(e) => { e.stopPropagation(); onRow(row); }}>{c.r ? c.r(row) : row[c.k]}</button>
                    ) : c.r ? c.r(row) : row[c.k]}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function Tabs<T extends string>({ value, options, onChange }: { value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div className="tabs" role="tablist">
      {options.map(([v, l]) => (
        <button key={v} role="tab" aria-selected={v === value} className={v === value ? "on" : ""} onClick={() => onChange(v)}>
          {l}
        </button>
      ))}
    </div>
  );
}

/** 긴 표 접기 상태(화면 맨 위에서 부른다: 조건부 return 앞). */
export function useFoldState() {
  const [all, setAll] = useState(false);
  const [q, setQ] = useState("");
  return { all, setAll, q, setQ };
}

/** 긴 표 접기: 처음 n행만 보이고 '전체 보기'로 펼친다. 검색어가 있으면 전체에서 찾는다. keep 행(선택된 행)은 접어도 보인다. */
export function fold<T>(st: ReturnType<typeof useFoldState>, rows: T[], n: number, match?: (r: T, q: string) => boolean, keep?: (r: T) => boolean): { shown: T[]; ctl: ReactNode } {
  const { all, setAll, q, setQ } = st;
  const qq = q.trim().toLowerCase();
  const hit = qq && match ? rows.filter((r) => match(r, qq)) : rows;
  let shown = all || qq ? hit : hit.slice(0, n);
  if (!all && !qq && keep) {
    const extra = hit.slice(n).filter(keep);
    if (extra.length) shown = [...shown, ...extra];
  }
  const ctl = (
    <div className="fold-ctl small">
      {match && <input type="search" placeholder="이름 검색" aria-label="표 검색" value={q} onChange={(e) => setQ(e.target.value)} />}
      <span className="muted">{qq ? `${hit.length}개 찾음` : `${shown.length} / ${rows.length}개 표시`}</span>
      {!qq && rows.length > n && <button className="ghost small-btn" onClick={() => setAll(!all)}>{all ? `상위 ${n}개만` : `전체 ${rows.length}개 보기`}</button>}
    </div>
  );
  return { shown, ctl };
}

/** 로그인 없이 보기에서 막힌 기능 옆에 붙이는 안내(버튼은 비활성으로 둔다). */
export function GuestNote({ children }: { children: ReactNode }) {
  const next = typeof window !== "undefined" ? loginNext(window.location.pathname + window.location.search) : "/";
  return (
    <div className="notice notice-muted small guest-note" role="note">
      🔒 {children} <a href={`/auth/nuni/login?next=${encodeURIComponent(next)}`}>카카오로 로그인</a>하면 쓸 수 있어요.
    </div>
  );
}
