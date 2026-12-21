# STOCK-05 공급처별 금융데이터 추출 검증

- 상태: **개발 완료(합성 검증)** 2026-12-21. 실제 공급처 호출·운영 배포·운영 NAS 쓰기 없음(가짜 응답·시험용 DB 로만 검증).
- 기준: STOCK-04 `7e03312`(브랜치 `claude/project-thread-72kfv8`) 위에서 `claude/project-thread-t9084h` 로 개발. main 병합·배포 없음.
- 근거 표기: 실제 소스 확인 / 공식 문서 확인(출처·확인일) / 설계 제안 / 확인 필요.

## 1. 결과 요약

| 항목 | 내용 | 상태 |
|---|---|---|
| 화면 | 데이터 관리 > 수집 관리 > **데이터 추출 검증** `/data/extract`(관리자만, 기존 데이터 공급처·데이터 수집과 별도) | 합성 검증 |
| 공통 추출 계층 | `src/stockapp/extract/`: `ProviderAdapter`(7개 공급처) · 허용 목록 `allowlist` · 품질 검사 `quality` · 공급처 비교 `compare` · 지표×공급처 목록 `sources` · 실행 `service` · 보고서 `report` | 합성 검증 |
| 조회 전용 허용 목록 | 공급처·방식·호스트·경로·TR/api-id·코드 형식·1회 행 수·페이지·간격·실행당 상한. 목록 밖 주소·주문·계좌·자금 경로는 보내기 전에 차단(`GuardedTransport`). 화면에서 주소 입력 불가. 웹의 기존 매크로·공급처 연결 확인도 같은 허용 목록을 거침 | 합성 검증 |
| 실행 제한 | 화면 열기·조건 변경·계획 보기 = 외부 호출 0. 실행 1개씩, 공급처별 동시 1·간격·실행당 상한(전체 150), 시간 제한, 진행률, 중지, 완료분 보존, 실패만 다시, 인증정보 없음 건너뜀, 한도 초과 시 멈춤, 미지원 항목이 다른 항목을 막지 않음 | 합성 검증 |
| 품질 검사 | 필수값·날짜 형식·중복·결측(0 으로 바꾸지 않음)·거래일 달력 기준 누락(달력 없으면 '확인 불가', 주말만으로 추정 안 함)·OHLC·음수(WTI 허용)·거래량·단위·단위 혼동 후보(%·bp·센트·환율 방향)·기준일·제공 지연(오류 아님)·응답 순서·반복 값·요청 범위 | 합성 검증 |
| 과거 범위 탐색 | 최근·1·3·5·10·15·20년 전·2000년 무렵을 앞뒤 구간(일 10일·월 70일 등)으로 표본 조회. 공식 시작(FRED `observation_start`)·표본 가장 오래된 날·DB 최초 저장일·요청 제한·전체 이력 여부를 따로 표시. 빈 구간 2번이면 멈춤 | 합성 검증 |
| 공급처 비교 | 같은 표준 ID 를 두 공급처 이상이 받았을 때만. 기준(상품·가격 기준·단위·수정 방식·통계 정의)이 다르거나 미확인이면 값 차이를 오류로 판정하지 않음 | 합성 검증 |
| 결과 저장 | 운영 DB 새 표 `extract_check`(006 마이그레이션, 메타데이터만·시세 값 없음). NAS 는 새 표 없이 `md_collection`(job_kind `extract_check`)·`md_series_source.verify_status`(`검증:` 접두, seed 가 덮어쓰지 않음)에 CLI 로만(`stockapp extract push-nas --yes`) | 합성 검증(+시험 SQLite NAS) |
| 공급처 상태 6차원 | 인증정보·연결 확인·실제 수신·저장 보유·최신성·수집 상태를 따로. 공급처 화면·추출 검증·시스템 진단이 같은 계산(`ExtractService.dims_all`) | 합성 검증 |
| 진단 보완(16절) | 토스 '—~—' 원인 수정, NAS '확인 전'·저장된 확인 기록 사용, CLI·웹 가동 시간 구분, 배포 커밋 빌드 인자 | 합성 검증 |
| NAS 1MiB | `mdnas.executemany` 가 행 수 + 바이트(1MiB − 64KiB − SQL 길이)로 나눔, 한 행이 넘치면 `PacketTooLarge`(DB 설정 변경 없음) | 합성 검증 |
| 보고서 | `stock-extraction-check-YYYYMMDD-HHMMSS.md/json`(값·키·회원 ID·DSN·서버 경로 없음) | 합성 검증 |

## 2. 공급처별 구현 상태(자세히: [operations/PROVIDER-COVERAGE](../operations/PROVIDER-COVERAGE.md))

| 공급처 | 방식 | 이번 단계 | 남은 것 |
|---|---|---|---|
| 한투(KIS) | 웹 조회 전용(기존 `MacroService` 토큰 재사용) | 해외지수·환율 17개 일별, 종료일 이동 페이지(최대 5), rt_cd·토큰 만료 분류 | 원자재 시장코드·미 2년물·국채 가격/수익률 구분(U6) |
| 키움 | 수집기 저장 자료 | 코스피(`index_1m` 날짜별 마지막 값) | 코스닥 등 '워커 연동 필요'(웹 토큰 발급 금지) |
| 토스 | 워커 기록·저장 자료 | quotes.db 마지막 지수 + (선택) NAS `toss_index_1m` 일별 마지막 값 | 신규 토스 API 호출 없음(백필 경쟁 금지), U5 |
| ECOS | 웹 조회 전용 | 매매기준율 731Y001/0000001, 3구간 페이지, INFO-200/100·ERROR-602 분류, **통계표·항목 검색**으로 코드 확인 후 후보 실행 | 국고채 3년 코드 운영 확인(U7, 하드코딩 안 함) |
| 공공데이터포털 | 웹 조회 전용 | 지수시세 V3(확인). 주식·증권상품 V3 오퍼레이션 이름은 **추정**(허용 목록 `confirmed=False`) — 응답이 없으면 '확인 필요' | 운영 첫 호출로 오퍼레이션 이름 확인 |
| FRED | 웹 조회 전용(`fred.py` 확장) | DGS2·DGS10·DFF·VIXCLS·DTWEXBGS + 후보 14개, series 정보(단위·주기·시작일), ALFRED 발표판(`realtime_start=end=as_of`), 발표판 날짜 목록 | 운영 키 등록(U12) |
| 야후 | 저장 자료(yahoo.db) | 9개 원자재, 외부 공개·AI 전송 금지 표시, 파일이 없으면 만들지 않음 | 자동 수집 없음(U15), ICE DXY 미확정(U16) |

## 3. API(관리자만, `_require_admin`)

| 경로 | 외부 호출 |
|---|---|
| `GET /api/data/extract/catalog` | 없음 |
| `POST /api/data/extract/plan` | 없음(예상 호출 수만) |
| `POST /api/data/extract/run` · `GET /jobs/{id}` · `POST /jobs/{id}/stop` · `POST /jobs/{id}/retry` | 실행에서만, 허용 목록·상한 안 |
| `GET /jobs/{id}/item?key=` · `GET /jobs/{id}/download?key=&format=csv|json` | 없음(메모리 결과). 이용조건이 '개인 조회 금지 확인'이면 내려받기 403 |
| `GET /api/data/extract/history` · `GET /api/data/extract/report?format=md|json&job=` | 없음 |
| `POST /api/data/extract/ecos/items` · `/ecos/tables` · `/fred/vintages` | 버튼마다 1회 |

## 4. DB 변경

- OVH 운영 DB: `migrations/sqlite/006_extract_check.sql`·`postgres/006_extract_check.sql`(추가만, 웹 시작 시 자동 적용). 표 `extract_check` + 색인 2개. 시세 값·회원 ID(by_sub 는 'admin' 표시만)·키 없음.
- NAS: **새 표 없음**. 쓰기는 CLI `stockapp extract push-nas --yes` 에서만(`md_collection` UPSERT, `md_series_source.verify_status` 묶음 UPDATE).

## 5. 설정

- `STOCKAPP_EXTRACT_ENABLED`(기본 1). 0 이면 실행만 막고 목록은 보임. 새 필수 환경변수 없음.
- 배포 커밋 표시: 이미지 빌드 인자 `STOCKAPP_BUILD_COMMIT`·`STOCKAPP_BUILD_TIME`(`deploy/Dockerfile.example`). 운영 환경변수·컨테이너는 바꾸지 않았다.

## 6. 시험(2026-12-21, Python 3.13 `/tmp/v`, Node 22, Chromium)

- 신규 `tests/test_stock05_extract.py` 29개(+시험용 MySQL 5.6.51 지정 시 1개 더): 34개 지표·핵심 15·공급처 7, 권한(비로그인 401·회원 403·관리자 미설정·영역 꺼짐 404), 계획 외부 호출 0, 인증정보 없음 건너뜀, FRED 정상·결측 None·메타데이터만 저장, ALFRED 발표판·발표판 목록, 인증 실패·429·다른 항목 계속, 한투 HTTP 200 내부 오류·중복·잘못된 날짜·페이지, 한투 인증 실패, 공공데이터 제공 지연·오퍼레이션 미확인, ECOS 빈 자료·602·항목 검색, 비교(국채 기준 미확인), 범위 탐색(공식 시작 구분·호출 상한), 중지·실패만 다시·상한, 동시 실행 1개, 허용 목록(임의 주소·주문·계좌·TR 위조·코드 주입), 품질(달력·주말 추정 안 함·WTI 음수·bp), 비교 규칙, 야후 파일 미생성·저장 자료, NAS 장애 구분·암호 미노출, 보고서 비밀 없음, 6차원 일관성, 1MiB 묶음·초과 행, NAS 보내기·재전송 중복 없음·seed 보존, CLI, 진단 MIN/MAX 분리·NAS 확인 전·가동 시간.
- 전체 pytest·e2e 결과는 [HANDOFF](../HANDOFF.md) 5절.
- e2e 신규 `web/e2e/stock05.mjs`(+`stock05_server.py`) 32/32, 사진 [screens/STOCK-05](../screens/STOCK-05/).

## 7. 변경 파일

- 신규: `src/stockapp/extract/{__init__,allowlist,model,quality,compare,sources,adapters,service,report}.py`, `migrations/{sqlite,postgres}/006_extract_check.sql`, `web/src/pages/DataExtract.tsx`, `tests/test_stock05_extract.py`, `web/e2e/stock05.mjs`, `web/e2e/stock05_server.py`, 문서(이 파일, operations 3종).
- 수정: `api.py`(추출 API, 웹 공급처 호출에 허용 목록), `provider_hub.py`(`rows(with_dims)`·`dims_all` 훅), `sysdiag.py`(16절), `mdnas.py`(1MiB 묶음·seed 보존·`read`·`push_extract_checks`), `cli.py`(`diag`·`extract`), `settings.py`(`extract_enabled`), `web/src/{menu.ts,App.tsx,styles.css,pages/DataSystem.tsx}`, `deploy/Dockerfile.example`, `tests/test_stock03a_sysdiag.py`(NAS 기록 없음 = '확인 전'), 빌드 결과 `src/stockapp/web/static`.

## 8. 하지 않은 것(지시 21절)

운영 서버·컨테이너·환경변수 변경, 운영 NAS 스키마 변경·쓰기, 토스 백필 중지, 수집기 재시작, 실제 인증정보 사용, 주문, 전체 과거 수집, 야후 이관, 새 자동 일정, 운영 자료 삭제, 보관 기간 단축, PostgreSQL 신규, main 병합, 배포.

## 9. 미확인·다음 단계

- 운영에서 관리자가 핵심 15개를 실제로 한 번 실행해 실제 수신 여부를 확정해야 한다([operations/EXTRACTION-VERIFY](../operations/EXTRACTION-VERIFY.md)). 공공데이터 V3 오퍼레이션 이름·ECOS 국고채 3년 코드·한투 원자재·FRED 키는 그 결과로 확정(U6·U7·U12·U24).
- STOCK-06 은 이 결과(`verify_status`)로 실제 수신이 확인된 공급처만 대량 적재 대상으로 삼는다.
