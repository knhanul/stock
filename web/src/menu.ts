// 공통 메뉴 정의. 상단 대분류·좌측 하위 메뉴·하위 탭·화면 제목·권한·구현 상태를 이 파일 한 곳에서 관리한다.
// 새 메뉴를 추가할 때는 MENU 에 한 줄을 넣고(필요하면 App.tsx 에 화면 경로) 끝낸다. 여러 컴포넌트에 조건문을 흩어 두지 않는다.
//
// 규칙
// - 시장 현황은 /market 이다. 예전 주소 / 는 App.tsx 의 RootGate 가 분석 조건이 있으면 /market, 없으면 /home 으로 보낸다.
// - 기존 경로(/theme, /symbol, /watch, /lab, /story, /trend-lab, /experiment, /replay, /batch, /ops)는 바꾸지 않는다.
// - 신규 영역만 새 접두사를 쓴다: 시장 이야기 /stories/*(기존 /story 는 종목 장면 차트로 유지), 데이터 관리 /data/*.
// - status "planned"(구현 예정)는 정의에만 두고 기본 사이드바에는 링크로 내보내지 않는다(각 영역 안내 화면에서 간결히 안내).
// - access 는 화면 표시용이다. 실제 권한은 서버가 판정한다(/api/data/* 관리자 검사).

export type AreaKey = "home" | "stories" | "invest" | "learn" | "data";
export type Access = "all" | "member" | "admin";
export type MenuStatus = "ready" | "existing" | "planned";
export type IconName =
  | "book" | "chart" | "db" | "globe" | "gauge" | "calendar" | "flow" | "tag" | "building" | "archive" | "bookmark"
  | "market" | "search" | "flame" | "eye" | "swap" | "flask" | "play" | "trophy" | "rewind"
  | "dashboard" | "table" | "dictionary" | "plug" | "download" | "clock" | "check" | "sync" | "box" | "ai" | "settings" | "info" | "home" | "bulb";

export interface Area {
  key: AreaKey;
  label: string;
  icon: IconName;
  /** 대분류 첫 화면 */
  home: string;
  access: Access;
  /** 하위 메뉴가 없는 영역: 좌측 메뉴와 메뉴 버튼을 두지 않는다 */
  solo?: boolean;
  /** 상단 대분류 줄에 두지 않고 오른쪽 도구 자리에서 연다(분석과 상관없는 관리 영역) */
  aside?: boolean;
  groups?: { key: string; label: string }[];
}

export interface MenuItem {
  id: string;
  area: AreaKey;
  group?: string;
  label: string;
  icon: IconName;
  /** 대표 경로(사이드바 링크 기본값) */
  path: string;
  /** 같은 메뉴에 속한 화면들(하위 탭). 없으면 [path] 하나 */
  tabs?: [string, string][];
  access: Access;
  order: number;
  status: MenuStatus;
  /** 기본 사이드바 표시 여부(구현 예정은 false) */
  show: boolean;
  /** 이 메뉴가 이어받은 기존 화면·경로(문서·안내용) */
  legacy?: string;
  /** 화면 제목 아래에 늘 보이는 한 줄: 이 화면에서 무엇을 하는가 */
  lead?: string;
  desc: string;
}

export const AREAS: Area[] = [
  { key: "home", label: "홈", icon: "home", home: "/home", access: "all", solo: true },
  { key: "stories", label: "시장 이야기", icon: "book", home: "/stories", access: "all" },
  { key: "invest", label: "투자 분석", icon: "chart", home: "/market", access: "all" },
  { key: "learn", label: "개념 배우기", icon: "bulb", home: "/learn", access: "all", solo: true },
  {
    key: "data", label: "데이터 관리", icon: "db", home: "/data", access: "admin", aside: true,
    groups: [
      { key: "status", label: "데이터 현황" },
      { key: "collect", label: "수집 관리" },
      { key: "quality", label: "품질 관리" },
      { key: "system", label: "시스템 관리" },
    ],
  },
];

const P = (x: Omit<MenuItem, "show" | "access"> & { access?: Access; show?: boolean }): MenuItem => ({
  access: "all", show: x.status !== "planned", ...x,
});

export const MENU: MenuItem[] = [
  P({ id: "home", area: "home", label: "홈", icon: "home", path: "/home", order: 0, status: "ready", desc: "시장 흐름, 달라진 것, 주도 테마, 포착 종목, 관찰 상태를 한눈에" }),

  // ---------------- 시장 이야기(/stories/*, STOCK-10~13). 자료 이용조건 때문에 내용은 로그인 회원에게만 보인다
  P({ id: "stories-today", area: "stories", label: "오늘의 시장 이야기", icon: "book", path: "/stories", order: 0, status: "ready", desc: "간밤 해외 시장부터 오늘 볼 것까지 여덟 장면으로 읽는 시장 이야기", lead: "숫자 대신 글로 읽는 곳입니다. 간밤 해외 시장부터 오늘 볼 것까지 여덟 장면으로 이어집니다." }),
  P({ id: "stories-calendar", area: "stories", label: "시장 일정", icon: "calendar", path: "/stories/calendar", order: 5, status: "ready", access: "member", desc: "선물·옵션 만기일, 휴장, 미국·한국 경제 발표와 지수 변경을 주간·월간으로 보고 지난 만기일의 장 끝 움직임을 비교" }),
  P({ id: "stories-similar", area: "stories", label: "과거 유사 시장", icon: "rewind", path: "/stories/similar", order: 10, status: "ready", access: "member", desc: "지금 시장의 움직임과 닮은 과거를 찾고 그 뒤 국내 시장의 실제 움직임을 비교" }),
  P({ id: "stories-events", area: "stories", label: "시장 사건 기록", icon: "archive", path: "/stories/events", order: 20, status: "ready", access: "member", desc: "출처를 확인한 과거 시장 사건 찾기와 그 앞뒤 시장 변화" }),
  P({ id: "stories-archive", area: "stories", label: "지난 이야기", icon: "bookmark", path: "/stories/archive", order: 30, status: "ready", access: "member", desc: "날짜별로 저장한 시장 이야기 다시 보기" }),

  // ---------------- 투자 분석(기존 경로 그대로)
  P({ id: "market", area: "invest", label: "시장 현황", icon: "market", path: "/market", order: 10, status: "existing", legacy: "오늘의 시장(예전 주소 /)", desc: "지수·거래대금·테마 순위를 숫자와 표로 보기", lead: "지금 시장을 숫자와 표로 보는 곳입니다. 어느 테마에 거래가 몰리는지 찾습니다." }),
  P({ id: "symbol", area: "invest", label: "종목 찾기", icon: "search", path: "/symbol", order: 20, status: "existing", legacy: "종목 발굴 > 종목(/symbol)", desc: "조건으로 종목을 찾고, 기법으로 평가하고, 관찰에 등록", lead: "종목 하나하나를 조건으로 찾는 곳입니다. 업종·테마 전체의 흐름은 '테마와 대장주'에서 봅니다." }),
  P({ id: "theme", area: "invest", label: "테마와 대장주", icon: "flame", path: "/theme", order: 30, status: "existing", legacy: "종목 발굴 > 테마 탐색(/theme)", desc: "테마 하나의 흐름과 그 안의 대장주·구성 종목", lead: "비슷한 종목 묶음(테마)의 흐름과 그 안의 대장주를 보는 곳입니다. 조건으로 종목을 고르려면 '종목 찾기'로 가세요." }),
  P({ id: "watch", area: "invest", label: "실시간 관찰", icon: "eye", path: "/watch", order: 40, status: "existing", legacy: "실시간 관찰 > 관찰 목록(/watch)", desc: "관찰 목록과 조건 충족 흐름", lead: "골라 둔 종목이 기법의 조건에 얼마나 다가갔는지 지켜보는 곳입니다." }),
  P({ id: "flows", area: "invest", label: "수급 분석", icon: "swap", path: "/flows", order: 50, status: "ready", desc: "실시간으로 받은 종목의 매수·매도 체결대금 순위" }),
  P({
    id: "lab", area: "invest", label: "기법 연구소", icon: "flask", path: "/lab", order: 60, status: "existing", legacy: "기법 연구소(/lab·/story·/trend-lab)",
    tabs: [["/lab", "기법 편집"], ["/story", "종목 장면 차트"], ["/trend-lab", "추세 백테스트"]], desc: "투자기법 편집·종목 장면 차트·추세 백테스트",
  }),
  P({
    id: "sim", area: "invest", label: "시뮬레이션", icon: "play", path: "/experiment", order: 70, status: "existing", legacy: "시뮬레이션 > 종목 실험·일괄 검증(/experiment·/batch)",
    tabs: [["/experiment", "종목 실험"], ["/batch", "일괄 검증"]], desc: "가상 실험과 여러 기법 일괄 비교(실제 주문 없음)",
  }),
  P({ id: "perf", area: "invest", label: "내 기록", icon: "trophy", path: "/performance", order: 80, status: "ready", access: "member", desc: "날짜별 관찰·가상 실험·읽은 개념·한 줄 메모와 기법별 실험 모음", lead: "내가 관찰하고 실험하고 읽은 것을 날짜별로 되돌아보는 곳입니다." }),
  P({ id: "replay", area: "invest", label: "시장 다시보기", icon: "rewind", path: "/replay", order: 90, status: "existing", legacy: "시뮬레이션 > 시장 재생(/replay)", desc: "과거 하루를 분 단위로 재생", lead: "지난 하루를 그때 알 수 있던 자료만으로 분 단위로 되짚는 곳입니다." }),

  // ---------------- 개념 배우기(/learn, /learn/:slug). 종목 장면 차트(/story)와는 다른 화면이다
  P({ id: "learn", area: "learn", label: "개념 배우기", icon: "bulb", path: "/learn", order: 0, status: "ready", desc: "낯선 투자 용어를 짧은 이야기와 체험으로 찾아 보기" }),

  // ---------------- 데이터 관리(/data/*, 관리자) — 기존 운영·설정 화면을 그대로 끼워 재사용
  P({ id: "data-home", area: "data", group: "status", label: "데이터 대시보드", icon: "dashboard", path: "/data", order: 10, status: "ready", access: "admin", desc: "공급처 등록·연결 상태, 저장 현황, 바로가기", lead: "자료를 모으고 점검하는 관리자용 화면입니다. 시장 분석 화면과는 따로 움직입니다." }),
  P({ id: "data-browse", area: "data", group: "status", label: "데이터 조회", icon: "table", path: "/data/browse", order: 20, status: "existing", access: "admin", legacy: "운영·설정 > DB 보기(/ops#ops-db)", desc: "저장된 DB 표 구조와 내용(읽기 전용)" }),
  P({ id: "data-dictionary", area: "data", group: "status", label: "데이터 사전", icon: "dictionary", path: "/data/catalog", order: 30, status: "ready", access: "admin", desc: "지표의 뜻과 활용법, 보유 기간·누락(연도·월·일), 저장·관리 정책 도움말. 화면은 미리 만든 집계만 읽음" }),
  P({ id: "data-providers", area: "data", group: "collect", label: "데이터 공급처", icon: "plug", path: "/data/providers", order: 40, status: "ready", access: "admin", legacy: "운영·설정 > 데이터 공급처 연결(/ops#ops-providers, 같은 인증정보 저장소)", desc: "공급처 7곳 상태·인증정보 등록·연결 확인·제공 데이터·이용안내" }),
  P({ id: "data-collect", area: "data", group: "collect", label: "데이터 수집", icon: "download", path: "/data/collect", order: 50, status: "existing", access: "admin", legacy: "운영·설정 > 매크로 데이터·야후 파이낸스(/ops#ops-macro·#ops-yahoo)", desc: "매크로 데이터 추출 시험, 야후 원자재 조회·저장" }),
  P({ id: "data-extract", area: "data", group: "collect", label: "데이터 추출 검증", icon: "check", path: "/data/extract", order: 55, status: "ready", access: "admin", desc: "공급처별 실제 수신·기간·단위·품질·과거 범위 확인과 공급처 비교(조회 전용, 실행 버튼에서만 외부 호출, STOCK-05)" }),
  P({ id: "data-backfill", area: "data", group: "collect", label: "과거 데이터 수집", icon: "archive", path: "/data/backfill", order: 56, status: "ready", access: "admin", desc: "지표별 과거 이력을 공급처에서 받아 NAS 장기 저장소에 적재(계획·요청·진행률·이어받기·누락 구간·야후 이관, 실제 수신은 수집 워커, STOCK-06)" }),
  P({ id: "data-schedules", area: "data", group: "collect", label: "자동 수집 관리", icon: "clock", path: "/data/schedule", order: 60, status: "ready", access: "admin", desc: "지표별 자동 수집 켜기·일정·상태·실패 원인, 오늘의 시장 이야기 준비 현황(수집 여부는 앱이 판단, 실제 수신은 수집 워커, STOCK-07)" }),
  P({ id: "data-gaps", area: "data", group: "collect", label: "누락 데이터 관리", icon: "check", path: "/data/gaps", order: 62, status: "ready", access: "admin", desc: "NAS 에 저장된 자료의 누락 구간(확정·의심·휴장 구분)과 탐색·재수집·무시(화면은 외부 호출 없음, STOCK-07)" }),
  P({ id: "data-quality", area: "data", group: "quality", label: "데이터 검증", icon: "check", path: "/data/quality", order: 70, status: "planned", access: "admin", desc: "누락·중복·이상치 검사(지금은 운영·설정 > 진단의 품질 대조)" }),
  P({ id: "data-sync", area: "data", group: "quality", label: "데이터 동기화", icon: "sync", path: "/data/sync", order: 80, status: "planned", access: "admin", desc: "NAS 장기 보관 동기화와 대조" }),
  P({ id: "data-retention", area: "data", group: "quality", label: "데이터 보관정책", icon: "box", path: "/data/retention", order: 90, status: "ready", access: "admin", desc: "데이터별 현재·권장 보관 기간, 재수집 가능 여부, 로컬 보관을 줄일 때 영향(저장공간 관리와 같은 화면, STOCK-04)" }),
  P({ id: "data-ai", area: "data", group: "system", label: "AI 관리", icon: "ai", path: "/data/ai", order: 100, status: "ready", access: "admin", desc: "조사 에이전트(stock-research) 연결 상태, 사건 조사 작업 대기열·한도·재시도, 보낼 내용 미리보기, 결과 재검토" }),
  P({ id: "data-system", area: "data", group: "system", label: "시스템 진단", icon: "gauge", path: "/data/system", order: 105, status: "ready", access: "admin", desc: "앱·서버 자원·DB·기존 데이터·수집기·PostgreSQL·NAS 준비 상태(조회 전용, 진단 결과 내려받기)" }),
  P({ id: "data-storage", area: "data", group: "system", label: "저장공간 관리", icon: "box", path: "/data/storage", order: 107, status: "ready", access: "admin", desc: "통합 저장 현황·보관정책·OVH 저장공간·NAS 연결 상태, NAS 대조·다시 보내기·로컬 정리 미리보기(정리 실행은 기본 꺼짐)" }),
  P({ id: "ops", area: "data", group: "system", label: "운영·설정", icon: "settings", path: "/ops", order: 110, status: "existing", access: "member", legacy: "운영·설정(/ops)", desc: "기존 운영·설정 전체(일반 설정·진단·공급처·매크로·야후·DB 보기·백업)" }),
];

export function menuTabs(m: MenuItem): [string, string][] {
  return m.tabs || [[m.path, m.label]];
}

export interface Viewer {
  member: boolean;
  admin: boolean;
  /** 서버 판정을 받았는지(받기 전에는 데이터 관리 주소를 데이터 관리 영역으로 둔다) */
  ready?: boolean;
}

export function canSee(access: Access, v: Viewer): boolean {
  return access === "all" || (access === "member" && v.member) || (access === "admin" && v.admin);
}

/** 이 경로를 담당하는 메뉴(구현 예정 포함). 없으면 null */
export function itemOf(path: string): MenuItem | null {
  return MENU.find((m) => menuTabs(m).some(([p]) => p === path)) || MENU.find((m) => m.path === path) || null;
}

/** 현재 경로의 대분류. /ops 는 관리자에게는 데이터 관리 > 시스템 관리, 그 밖에는 투자 분석 옆의 공통 설정으로 본다. */
export function areaOf(path: string, v?: Viewer): AreaKey {
  if (path === "/home") return "home";
  if (path === "/learn" || path.startsWith("/learn/")) return "learn";
  if (path === "/stories" || path.startsWith("/stories/")) return "stories";
  // 관리자가 아닌 사람이 /data/* 를 직접 열면 데이터 관리 메뉴를 보여 주지 않고 투자 분석 메뉴를 둔다(STOCK-02 알려진 문제 수정)
  if (path === "/data" || path.startsWith("/data/")) return v && v.ready !== false && !v.admin ? "invest" : "data";
  if (path === "/ops") return v?.admin ? "data" : "invest";
  return "invest";
}

export function areaItems(area: AreaKey): MenuItem[] {
  return MENU.filter((m) => m.area === area).sort((a, b) => a.order - b.order);
}

export function screenTitle(path: string): string {
  const m = itemOf(path);
  if (!m) return "";
  return menuTabs(m).find(([p]) => p === path)?.[1] || m.label;
}

// ---------------- 마지막 사용 메뉴(영역별)·메뉴 안 마지막 탭
const LAST_MENU = "stockapp.lastMenu";
const LAST_TAB = "stockapp.lastTab";

function readJson(store: Storage, k: string): Record<string, string> {
  try {
    const o: Record<string, string> = JSON.parse(store.getItem(k) || "{}") || {};
    for (const key of Object.keys(o)) if (o[key] === "/") o[key] = "/market";   // 예전에 기억한 '시장 현황' 주소
    return o;
  } catch {
    return {};
  }
}

export function rememberPath(path: string, v: Viewer) {
  const m = itemOf(path);
  if (!m || m.status === "planned" || !canSee(m.access, v)) return;   // 볼 수 없는 메뉴 주소는 기억하지 않음
  try {
    const a = readJson(localStorage, LAST_MENU);
    a[areaOf(path, v)] = path;
    localStorage.setItem(LAST_MENU, JSON.stringify(a));
    const t = readJson(sessionStorage, LAST_TAB);
    t[m.id] = path;
    sessionStorage.setItem(LAST_TAB, JSON.stringify(t));
  } catch {
    /* 저장 불가(사생활 모드 등): 무시 */
  }
}

/** 대분류 버튼이 갈 경로: 그 영역에서 마지막으로 쓴 화면(볼 수 있을 때), 없으면 영역 첫 화면 */
export function areaTarget(area: Area, v: Viewer): string {
  const last = readJson(localStorage, LAST_MENU)[area.key];
  const m = last ? itemOf(last) : null;
  if (last && m && m.status !== "planned" && canSee(m.access, v) && areaOf(last, v) === area.key) return last;
  return area.home;
}

/** 메뉴 링크가 갈 경로: 그 메뉴 안에서 마지막으로 본 탭 */
export function itemTarget(m: MenuItem): string {
  const t = readJson(sessionStorage, LAST_TAB)[m.id];
  return t && menuTabs(m).some(([p]) => p === t) ? t : m.path;
}
