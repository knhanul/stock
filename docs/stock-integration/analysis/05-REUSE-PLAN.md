# 05. 기존 기능과 DataCheck 재사용 방안

- 작성: STOCK-01 (2026-12-20)
- 원칙: 같은 기능을 다시 만들지 않는다. 신규 기능은 독립 모듈(`src/stockapp/data/` 가칭)로 두고 기존 모듈은 호출만 한다.

## 1. 그대로 재사용

| 기존 자산 | 위치 | 신규 용도 |
|---|---|---|
| 비밀값 가림·Secret | `stockp0/secrets.py` (`REDACTOR`, `Secret`) | 모든 신규 어댑터 로그·오류 |
| HTTP 전송·재시도·호출 제한 | `stockp0/http.py`, `stockp0/ratelimit.py` | 신규 공급처 어댑터 공통 |
| 공급처 오류 분류 | `stockp0/providers/base.py`, `macro._classify` | 연결 테스트·수집 실패 사유 |
| 공급처 키 암호화 보관 | `provider_keys.py` (`ProviderKeyStore`, `KeyBox`, 우선순위·개정 번호) | 공급처 인증정보 관리. 공급처 목록만 일반화 |
| 연결 확인 흐름·쿨다운 | `macro.MacroService.check` | 데이터 공급처 화면 "연결 테스트" |
| 한투 해외지수 일별 클라이언트 | `macro.py` (FHKST03030100 파서) | 해외지수·환율·미 10/30년 수집 어댑터 |
| ECOS·data.go.kr 호출·오류 해석 | `macro.py` | 경제통계·국내 지수 수집 어댑터 |
| 토스 클라이언트·속도 문 | `live/toss.py` (`TossClient`, `TossRateGate`) | 국내 지수 일봉·시장 달력·투자자 매매(신규 경로 추가) |
| 야후 chart 파서·간격 조절 | `yahoo.py` (`parse_chart`, `YahooClient`) | 원자재·해외지수 보조 어댑터 |
| DB 어댑터·마이그레이션 | `db.py` (`Database`, `migrate`) | 신규 시계열 DB(같은 방식) |
| NAS 멱등 UPSERT·대조·검증 후 삭제 | `archive.py`(`archive_table_log`, 대조값) | 신규 시계열 NAS 동기화 |
| 배치 API·실행 이력 | `jobs.py`, `/api/internal/jobs`, `job_runs` | 신규 수집 작업을 n8n 에서 부를 때 |
| DB 보기 | `dbview.py` | 데이터 조회의 "원본 표 보기" |
| 시점 원칙 | `repo.Ctx`, `avail`, `replay.TruncatedRepo` | 매크로 자료의 이용 가능 시각 |
| 공통 UI | `web/src/ui.tsx`(Card, Table, Stat, Pill, ErrorBox, Empty, Loading, Tabs, StaleBar), `Chart.tsx`(LineChart), `styles.css` | 데이터 관리·시장 이야기 화면 |
| 상단 바·하위 탭 구조 | `TopBar.tsx` `GROUPS`, `SectionTabs` | 3대 영역 메뉴(STOCK-02 에서 `web/src/menu.ts` 로 옮김, `SectionTabs` 재사용) |
| 인증 | `auth.py`, `_keys_actor`/`_db_actor` | 관리자 권한 확인(공통 함수로 정리) |

## 2. 수정이 필요한 기존 기능 (STOCK-02 이후, 영향 분석 포함)

| 기능 | 수정 내용 | 영향 범위 | 시점 |
|---|---|---|---|
| `TopBar.tsx` `GROUPS`·`NAV` | 3대 영역(시장 이야기·투자 분석·데이터 관리) 상위 탭 추가, 기존 그룹을 투자 분석 아래로 | 모든 화면 상단, e2e 스크립트(`web/e2e/*.mjs`)의 메뉴 선택자 | STOCK-02 |
| `/ops` 화면 | 구역을 데이터 관리 하위 화면으로 나누되 `/ops#ops-*` 주소는 새 화면으로 연결 | 즐겨찾기, Ops.tsx | STOCK-02 |
| 권한 확인 | `_keys_actor`·`_db_actor` 중복을 `require_admin()` 하나로, 매크로·야후·백업 API 에도 적용 | 운영 API 전체(현재 로그인 회원이면 허용 → 관리자만) | STOCK-02 또는 03 |
| `provider_keys.PROVIDERS` | 토스·FRED 추가(토스는 현재 환경변수만) | 공급처 화면, 수집기 재시작 판단 로직 | STOCK-03 |
| `macro.py` | 조회 전용 → 공통 어댑터 호출로 바꾸고 "수신 테스트"로 유지 | 매크로 화면 | STOCK-05 |
| `yahoo.py` | 저장 대상을 공통 시계열로 이전(기존 `yahoo.db` 는 읽기 전용 보존) | 야후 화면 | STOCK-06 |
| 시장 달력 | `trading_days` 국내 → 국가별 달력 표 추가(기존 표 유지) | sync-master 와 병행 | STOCK-04 |

## 3. 신규 개발이 필요한 기능

공급처 공통 어댑터 인터페이스, 표준 지표 마스터·공급처 코드 매핑, 공통 일별 시계열 저장, 수집 작업 정의·실행·이어받기, 품질 검사(누락·중복·이상치·OHLC·지연), 시장 달력(국가별), 데이터 대시보드·사전, NAS 동기화 확장, 파생지표, 유사 시장 검색, 경제사건 저장, AI 이야기 저장·검증, 시장 이야기 화면.

## 4. DataCheck 통합 방안

### 4.1 확인 결과

- **이번 작업환경에서 DataCheck 소스에 접근할 수 없었다.** GitHub 접근 범위가 `knhanul/stock` 으로 제한되어 있고, 프로젝트 파일 폴더도 비어 있다.
- 저장소 안 흔적: `yahoo.py` 주석에 "testcheck 와 같은 방식"(야후 User-Agent 처리)이 있다. DataCheck(또는 testcheck)의 야후 수집 방식을 참고해 이미 이식한 것으로 보인다. **[추정]**
- 사용자 설명 기준 DataCheck 기능(공급처 등록, API Key 저장, 연결·인증 테스트, 데이터 추출, 기간 선택, 저장, 결과 표시, 누락·중복 검사, CSV/JSON 다운로드, 야후 원자재 수집) 대비 스톡 프로젝트 보유 현황:

| DataCheck 기능 | 스톡 프로젝트 | 통합 방침 |
|---|---|---|
| 공급처 등록 | 4곳 고정 목록(`provider_keys.PROVIDERS`) | 공급처 레지스트리로 일반화(신규) |
| API Key 등록·저장 | 있음(Fernet 암호문, 마스킹, 우선순위) | **스톡 것 유지** |
| 연결·인증 테스트 | 있음(인증·자료 수신 분리 표시) | 스톡 것 유지, 공급처 추가 |
| 데이터 추출·기간 선택 | 매크로(7/30/90일), 야후(1개월~전체) | 공통 수집 화면으로 통합 |
| 데이터 저장 | 야후만(`yahoo.db`) | 공통 시계열 저장으로 |
| 수집 결과 표시 | 화면별 | 수집 실행 이력 화면 |
| 누락·중복 검사 | 분봉 품질 대조(`ops.quality`, `quality.py`)만 | 일별 시계열 품질 검사(신규, 기존 검사 로직 참고) |
| CSV·JSON 다운로드 | 매크로 CSV(서버)·JSON(화면) | 데이터 조회에서 공통 |
| 야후 원자재 수집 | 있음 | 유지·이전 |

- DataCheck 의 별도 로그인·서버·웹사이트 구조는 가져오지 않는다.

### 4.2 추가로 필요한 자료

1. DataCheck 저장소 주소(GitHub 이면 이 프로젝트에 저장소 추가) 또는 소스 압축 파일 업로드
2. DataCheck 의 누락·중복 검사 규칙(휴장일 처리 방식), 공급처별 응답 예시(인증정보 제외)
3. DataCheck 로 확인한 공급처별 "실제 수신 성공" 기록(날짜·지표) — 공급처 매핑표 상태 갱신용

자료가 오면 STOCK-05(공급처별 수신 검증) 전에 이 문서를 갱신한다.

## 5. 기존 Yahoo Finance 데이터(`yahoo.db`) 이전 방안

이번 단계에서는 파일을 보지 못했다(운영 서버 `<data_dir>/yahoo.db`). **파일을 삭제·수정하지 않는다. 재수집하지 않는다.**

1. **사전 확인(읽기 전용)**: 운영·설정 > DB 보기(`yahoo` 소스) 또는 `sqlite3 -readonly` 로 심볼별 건수·최초/최종일·NULL 건수·`currency`·`unit` 분포 기록. 사용자가 본 57,699건과 대조.
2. **원본 보존**: 파일 사본(`yahoo.db.YYYYMMDD.bak`) + SHA-256 기록. 원본은 계속 읽기 전용으로 남긴다.
3. **표준 코드 매핑**: `CL=F → CMD.WTI.FUT.CONT`(가칭) 등 표준 지표 ID 에 공급처 코드 매핑([design/02](../design/02-DATA-CATALOG.md)).
4. **거래일·시간대**: `trade_date` 는 거래소 현지 날짜(NYMEX·COMEX·CBOT = America/New_York 또는 America/Chicago). 표준 시계열의 `obs_date`(현지 거래일)로 그대로 쓰고, 한국 기준 이용 가능 시각은 별도 계산.
5. **단위**: 농산물 `USd/부셸`(센트)을 그대로 저장하고 지표 마스터에 단위를 명시. 달러 환산 값은 파생으로만.
6. **값 검증**: OHLC 정합성(low ≤ open/close ≤ high), 음수(WTI 2020-04-20) 허용 표시, 중복 키 0건, 휴장일 외 누락일 목록.
7. **이전**: 표준 시계열 표에 `INSERT … ON CONFLICT DO NOTHING`, 원본 행마다 `source_row_hash`.
8. **전후 비교**: 심볼별 건수·최초/최종일·종가 합·키 집합 해시가 같아야 완료. 차이는 목록으로 남기고 사람 확인.
9. **병행 운영**: 기존 야후 화면은 이전 완료 후에도 `yahoo.db` 를 읽는 상태로 일정 기간 유지, 신규 조회 화면과 값 비교.
10. **실패 복구**: 신규 표에서 `source='yahoo_migration'` 배치만 삭제하면 원상복구(원본 파일 무변경).

세부 데이터 구조는 [design/04-DATABASE-DESIGN.md](../design/04-DATABASE-DESIGN.md) 6절.
