# STOCK-06 금융데이터 과거 이력 일괄 수집 및 NAS 통합 적재

- 기간: 2026-12-21. 기준: 운영 배포된 STOCK-05A `ded3152`(브랜치 `claude/project-thread-b709a5`) 위에서 개발. 작업 브랜치 `claude/project-thread-ozqchx`.
- 입력: 사용자 STOCK-06 지시서 + 운영 보고서 묶음 STOCK-05A-ALL-REPORTS(11종). **보고서 원본은 저장소에 커밋하지 않았다**(필요한 사실만 1절에 요약).
- 구현 상태: **합성 검증**(가짜 응답·가짜 키·sqlite 모의 NAS + 시험용 MySQL 5.6.51, `max_allowed_packet` 1MiB). 운영 서버 접속·운영 인증정보·운영 NAS 쓰기·실제 과거 데이터 대량 수집·자동 일정 등록·토스 백필 변경·main 병합 없음.
- 표기: [구현] 소스·시험 있음 / [제안] 개발자 제안 / [확인 필요] 운영·공식 문서로 확정 필요.

## 1. 운영 결과에서 가져온 사실(STOCK-05A 운영 보고서 요약, 2026-12-21)

| 항목 | 사실 |
|---|---|
| NAS 사전 | `md_series` 62, `md_series_source` 77. 실제 수신 54 + 기존 자료 12 |
| 적재 준비 | READY 0 · STORAGE_REVIEW 55 · NEED_IMPLEMENTATION 10 · NEED_VERIFICATION 6 · NEED_PERMISSION 2 · UNAVAILABLE 1 · NEED_CREDENTIAL 0 (합 74) |
| 공급처 | FRED 20 수신, ECOS 10 수신, 한투 코스피 2000년 표본 수신, 한투 투자자 4종 수신, 야후 9종 57,699건(yahoo.db) |
| 저장 | NAS 토스 분봉 약 2.45억 행, OVH 여유 약 33GB, NAS 여유 약 898GB, NAS `max_allowed_packet` 1MiB |
| 이용조건 | 그록봇 조사(PROVIDER-TERMS): 공공데이터·ECOS 공공누리 1유형(출처표시), FRED 개인 비상업·상품화 금지, VIXCLS(CBOE)·BAMLH0A0HYM2(ICE) 제3자 저작권, 한투·키움 개인 조회, 야후 개인 비상업·자동 수집 금지 |

### 62 · 77 · 74 차이 [구현 확인]
- **62** = 표준 지표 수(`mdcatalog.SERIES`, NAS `md_series`). ICE 달러인덱스(FX.DXY)는 공급처 미확보라 연결이 없다.
- **77** = 공급처 연결 수(표준 지표 × 공급처, NAS `md_series_source`). 같은 지표가 여러 공급처에 걸리면 여러 줄(예: 코스피 = 한투·키움·공공데이터·토스 4줄).
- **74** = 적재 준비 목록 = 62 지표(지표마다 가장 좋은 연결 상태 1줄) + 수급·시장폭 조사 항목 12개(`extract/supply.py` 의 연구 항목, 표준 지표 아님).
- 과거 데이터 수집 화면은 **연결 77줄** 단위다(같은 지표도 공급처마다 따로 저장·수집, 덮어쓰지 않음). 요약 '전체 지표'는 62.

## 2. 구현 내용 [구현]

### 2.1 이용조건 관리 보완(지시 4절) — 기존 `/data/providers` > 이용조건
- 항목 8종 + 기존 2종: 개인 조회 · 개인 분석 · 장기 데이터 저장 · 자동 수집 · **내부 웹서비스 표시(신규)** · 외부 AI 전달 · 외부 공개 · 제3자 재배포 (+ 원본 저장·파생지표 생성 유지).
- 상태 표시: 허용 · 조건부 허용 · 금지 · 미확인(+ 운영 정책상 금지). 저장 값(allowed/conditional/forbidden/unknown/policy_block)은 그대로.
- 필드: 공식 URL · 확인일 · 확인 근거 · **제한 사항(신규)** · 관리자 메모. 제한 사항·출처 참조는 운영 DB 새 표 `provider_terms_detail`(007, 기존 `provider_terms` 는 바꾸지 않음, 추가만).
- 판정 규칙(`ProviderHub.terms_effective`): 지표별 예외 > 공급처 기본 > 미확인. **수집 가능으로 세는 것은 '허용', 또는 제한 사항을 적은 '조건부 허용'(장기 데이터 저장·자동 수집만)**. 조건부 허용인데 제한 사항이 없으면 저장 거부.
- 개별 검토 대상: FRED `VIXCLS`(CBOE)·`BAMLH0A0HYM2`(ICE)는 공급처 기본 정책을 물려받지 않는다(지표별 예외로만 허용 가능).
- 야후: 자동 수집 허용·조건부 허용 금지, 외부 AI 전달·외부 공개는 금지/운영 정책상 금지만 저장 가능(D-029 유지). 장기 저장(기존 자료 이관)과 자동 수집을 구분.
- 지표별 예외 일괄 적용: 표준 지표 여러 개를 골라 같은 예외를 한 번에(서버가 공급처 데이터 항목 ID 로 바꿈). 62개를 하나씩 입력하지 않음.
- 정책 후보: 그록봇 조사 결과를 `backfill/policy.POLICY_CANDIDATES` 로 옮김(검토용). **자동 적용·자동 승인 없음, 미확인은 미확인 그대로.** 화면 '후보로 미리보기' → 변경 전후·영향 지표·적재 준비 개수(READY 등) 전후 → 확인 값(token)으로 '미리보기 내용대로 적용'. 미리보기와 다른 내용은 적용 거부.
- API: `GET /api/data/terms/candidates`, `POST /api/data/terms/candidate-changes`, `POST /api/data/terms/preview`, `POST /api/data/terms/apply`(관리자, ops_log 기록). 기존 `PUT /api/data/providers/{pid}/terms` 유지(제한 사항 필드 추가).

### 2.2 과거 데이터 수집 화면(지시 5·13절) `/data/backfill`
- 메뉴: 데이터 관리 > 수집 관리 > 과거 데이터 수집(관리자 전용, 데이터 추출 검증 다음).
- 상단 요약 10칸: 전체 지표 · 수집 가능 · 대기 · 진행 중 · 완료 · 부분 완료 · 오류 · 이용조건 확인 필요 · NAS 저장 건수 · NAS 저장 용량(기준 시각, 산정 기준 툴팁).
- 필터: 공급처 · 국가 · 분류 · 주기 · 수집 상태 · 적재 가능 여부 · 핵심만 · 미수집만 · 누락 존재만 · 검색.
- 표: 선택 · 지표명(핵심·우선순위 P1~3) · 공급처 · 공급처 코드 · 주기 · 단위 · 공식 제공 시작일 · 최초 확인일 · NAS 보유 시작/종료 · 저장 건수 · 누락 건수 · 진행률 · 최근 수집일 · 상태(수집 불가 사유) · 상세보기. 표는 표 안에서 스크롤(머리글 고정).
- 기간: 최근 1개월 · 1년 · 3년 · 5년 · 10년 · 20년 · 2000년부터 · 전체 제공 기간 · 사용자 지정.
- 동작: 계획 미리보기 · 선택 수집 · 수집 가능 전체 수집 · 없는 데이터만 · 누락 구간만 · 특정 기간 다시 수집 · 실패 다시 수집 · 작업별 일시정지 · 이어받기 · 중지 · 실패 재시도. **모든 요청은 계획 미리보기(예상 호출·구간·행·NAS 용량·소요) → '이 계획으로 수집 요청' 두 단계.**
- 화면 열기·조건 변경·계획 미리보기: 외부 호출 0, NAS 연결 0(e2e 가 가짜 호출 수 0 확인). NAS 보유 건수는 워커가 운영 DB `meta`(`bf.nas.snapshot`)에 남긴 요약을 읽고, 'NAS 요약 새로고침'(관리자 버튼, 읽기 전용)으로만 갱신.
- 상세보기: 설명·가격 기준·출처·이용조건·NAS 보유 요약·마지막 정상 수집·제공 범위 끝·수집 이력·오류 이력(운영 DB). 'NAS 자료 보기(읽기 전용)': 연도별 건수(GROUP BY)·품질 표시·수정 이력 수·누락 구간·NAS 수집 기록·차트(서버에서 최대 400~600점으로 줄임)·값 목록(날짜 기준 페이지, 한 번 30행, 최대 100). 전체 자료를 브라우저로 보내지 않는다.
- API(관리자): `GET overview` · `POST plan` · `POST jobs` · `GET jobs/{id}` · `POST jobs/{id}/{pause|resume|stop|retry}` · `GET detail` · `POST detail/nas` · `POST nas-refresh` · `POST yahoo/preview` · `POST yahoo/verify` (모두 `/api/data/backfill/` 아래).

### 2.3 수집 엔진(지시 6·7·8·12절) — `src/stockapp/backfill/`
| 모듈 | 역할 |
|---|---|
| `policy.py` | 이용조건 후보·미리보기·적용·수집 허용 판정(`collect_permission`: 장기 저장 + 외부 수집이면 자동 수집) |
| `plan.py` | 기간 해석, 공급처별 구간 크기·호출 간격·하루 상한(`PROFILES`), 최근→과거 구간 나누기, 예상치 |
| `store.py` | OVH 작업 상태(`bf_job`·`bf_task`·`bf_event`·`bf_lock`), 중복 작업 방지, 일시정지·이어받기·중지·재시도, 워커 잠금(1개) |
| `standardize.py` | 어댑터 표준 행 → md 행, 구간 품질(중복·기간 밖·날짜·OHLC·거래량·큰 변동·결측·음수) |
| `engine.py` | 수집 워커(`Worker`): 구간마다 수신 → 품질 → 표준화 → NAS 트랜잭션 → 저장 검증 → 기록 → 다음 |
| `nasview.py` | 상세보기 NAS 읽기(연도별·페이지·차트 집계) |
| `yahoo_migrate.py` | yahoo.db → NAS 이관 미리보기·실행·검증(읽기 전용 열기) |
| `service.py`·`routes.py`·`cli.py` | 화면·API·CLI 공통 계층, `stockapp md-backfill` |

- 웹과 분리: 웹은 대기열(`bf_*`)에만 쓰고 NAS 에 쓰지 않는다. 수신·적재는 `stockapp md-backfill worker` 프로세스. 브라우저를 닫아도 계속, 워커·웹 재시작 뒤 '진행 중'으로 남은 task 는 대기로 돌리고(`recover_running`) 마지막 성공 구간 다음부터 이어받는다.
- 동시 실행 1(운영 DB 잠금 `bf_lock`, 신호 끊김 180초 뒤 넘겨받음), 공급처별 호출 간격(한투 0.6·공공 1.0·ECOS 1.0·FRED 0.6초, 강도 '낮음'은 2배)·하루 상한(한투 3,000·공공 2,000·ECOS 2,000·FRED 3,000, 수집 워커만), 쉬는 시간(한국 시각 평일 `HH:MM-HH:MM`). Redis·큰 MQ 없음.
- 기존 재사용: `extract/adapters.py` 어댑터(한투 페이지·토큰 만료 1회 재시도, ECOS 3구간, 공공 3페이지, FRED limit 100000), `extract/allowlist.py` 허용 목록(`GuardedTransport`·`Budget`), `mdnas.upsert_*`(1MiB 묶음·수정 이력·발표판), `mdnas.start_or_resume/checkpoint/finish`(NAS `md_collection`, job_kind `backfill`·`yahoo_migrate`), `mdnas.find_gaps/record_gaps`(`md_gap`).
- 구간 처리: 최근 → 과거. 한 구간 = 한 NAS 트랜잭션. 저장 뒤 방금 쓴 키를 다시 읽어 `row_hash` 비교(다르면 멈춤). 완료 위치는 OVH `bf_task.cursor_from` 과 NAS `md_collection.cursor_pos` 둘 다. 받은 값은 메모리 한 구간만(OVH 에 쌓지 않음).
- NAS 장애: 연결 계열 오류면 task 를 'NAS 연결 대기'로 두고(받은 값은 버림, 마지막 성공 구간 유지) 점점 긴 간격으로 재연결 시도, 재연결되면 이어받기. SQL 오류는 그 task 만 오류.
- 공급처 이상: 요청 기간 밖 응답만 오면 저장하지 않고 오류(`out_of_range`), 바로 앞 구간과 똑같은 응답이면 오류(`repeat`), 호출 제한은 30·60·90초 기다려 재시도, 통신 오류 2회 재시도, 하루 상한이면 '대기'로 두고 다음 날 이어받기. 한 지표 실패가 다른 지표를 막지 않는다.
- 제공 범위 끝: 공식 시작일을 알면 그날부터, 모르면 공급처 하한(한투 1980·공공 1990·ECOS 1950·FRED 1940)부터 거꾸로 가며 빈 구간이 연속(일별 3·저빈도 2)이면 '공급처 제공 범위 끝'으로 판정해 멈춘다.
- '없는 데이터만': 구간마다 NAS 보유 날 수(KRX 는 달력 개장일, 그 밖은 평일 90%)를 보고 다 있으면 외부 호출 없이 건너뜀. '누락 구간만': NAS `md_gap` 의 열린 누락만 다시 받고, 받으면 채워짐, 다시 없으면 '공급처에 자료 없음'.
- 수집 직전 이용조건을 다시 확인(대기 중 금지로 바뀌면 오류 `terms`, 저장 없음).

### 2.4 NAS 적재 규칙(지시 7·8절)
- 기존 md 표만 사용: `md_daily`(지수·환율·원자재 일별), `md_observation`(금리·수급 등 단일 값), `md_economic`(경제통계 발표판), `md_value_revision`, `md_collection`, `md_gap`, `md_market_calendar`(읽기), `md_series`·`md_series_source`(seed 기준). **NAS 스키마 변경·새 NAS 표 없음.** 토스 표 손대지 않음.
- 멱등: 기본키(지표·공급처·날짜[·조정]·[발표판]). 같은 값은 쓰지 않고(같음으로 셈), 다른 값은 이전 값을 `md_value_revision` 에 남긴 뒤 갱신. 반복 수집 시 새 행 0·수정 0(시험 확인).
- 경제통계: FRED 경제통계(월·분기·주)는 ALFRED 발표판 전체(realtime 1776-07-04~9999-12-31)를 받아 발표판마다 한 행(`source_vintage='alfred'`, `release_date`=발표판 날짜, `release_time_basis='date_only'`). ECOS 등 발표일을 모르는 자료는 수신일을 `realtime_start` 로(`'unknown'`, 과거 시점 분석 제외, `snapshot_guard`), 같은 값이면 새 행을 만들지 않음.
- 일별 `avail_at` 은 거래일 다음 날 0시(지표 현지 시간대) — 보수적 추정. 수집일은 `fetched_at`.
- 공급처 분리(지시 11절): 한투 Y0202/Y0201 과 FRED DGS10/DGS30, 한투 VIX 와 FRED VIXCLS, DXY 와 FRED 광의 달러지수는 공급처 열(provider_id)로 따로 저장 — 서로 덮어쓰지 않음. 투자자별 순매수는 단위 변환 없음(등록 단위 그대로). 코스닥·코스피200·코스닥150 한투 코드 미확인은 '수집 불가(구현 확인 필요)'. 공공데이터 KRX 상장종목(`~DATAGO:listed`)은 등록 지표가 아니어서 수집 대상 아님.

### 2.5 야후 이관(지시 10절)
- `yahoo.db` 를 `file:...?mode=ro` 로만 연다(없으면 만들지 않음). 야후 호출 없음, 원본 삭제 없음.
- 미리보기: 종목별 원본 건수·기간·중복·NULL 종가·날짜 오류, NAS 기존 건수, 새로 저장·같은 값·다른 값·예상 용량.
- 실행: 화면 '수집 대상'에서 공급처 '야후(기존 자료)' 연결을 골라 계획 → 요청. 이용조건 **장기 데이터 저장**이 허용·조건부 허용일 때만(자동 수집 조건 불필요). 워커가 연 단위 구간으로 `md_daily`(provider `yahoo`, `source_basis='yahoo.db 이관'`)에 적재·검증.
- 검증: 종목별 건수·시작일·종료일·중복·NULL·날짜별 값(row_hash) 비교, 예시 날짜 표시(`stockapp md-backfill yahoo-verify`, 화면 버튼).
- 이관 뒤에도 야후 원본 외부 공개·외부 AI 전송 금지(provider_id 로 구분).

### 2.6 CLI `stockapp md-backfill`
`worker [--once] [--intensity low] [--quiet 08:30-16:00]` · `status` · `targets` · `plan --scope … --period … [--links S@P,…]` · `enqueue … --yes`(없으면 계획만) · `control --job … --op pause|resume|stop|retry` · `snapshot` · `yahoo-preview [--no-nas]` · `yahoo-verify`.

### 2.7 설정(새 환경변수, 모두 선택)
`STOCKAPP_MD_BACKFILL_ENABLED`(기본 1) · `STOCKAPP_MD_BACKFILL_INTENSITY`(normal|low) · `STOCKAPP_MD_BACKFILL_QUIET`(빈 값) · `STOCKAPP_MD_BACKFILL_POLL_S`(15). NAS 접속은 기존 `NAS_STOCK_DB_*`.

## 3. 새 표(운영 DB, OVH) — 마이그레이션 007, 추가만
| 표 | 용도 | 크기 |
|---|---|---|
| `provider_terms_detail` | 이용조건 기록의 제한 사항·지표 ID·출처 참조(기존 `provider_terms` 1:1 보조) | 변경 건수만큼 |
| `bf_job` · `bf_task` | 수집 요청·연결별 진행(위치·건수·오류) | 요청당 수십 행 |
| `bf_event` | 구간·오류·이어받기 기록(상세 내용 2,000자 이내) | 구간당 1행 |
| `bf_lock` | 워커 1개 잠금·신호 | 1행 |
시세 값은 OVH 에 두지 않는다(메타데이터만). NAS 에는 새 표가 없다.

## 4. 시험 결과(2026-12-21, Python 3.13 `/tmp/v`, Node 22, Chromium, docker `mysql:5.6.51 --max-allowed-packet=1048576`)
- `pytest` 전체(STOCKAPP_TEST_MYSQL56 지정): **642 수집 · 638 통과 · 4 건너뜀 · 실패 0**.
- 신규 `tests/test_stock06_backfill.py` 44개(모의 NAS 28 + MySQL 5.6 16) 통과: 이용조건 항목·상태 이름, 미확인 차단·후보 자동 적용 없음, 미리보기 token·준비 개수 전후·이력 보존, 조건부 허용 제한 사항 필수·야후 규칙, 지표별 예외 우선, 화면·계획 외부 호출 0·NAS 0, 관리자 권한, 수집→NAS(일별·관측·경제통계 발표판)·반복 실행 중복 0, 없는 데이터만 건너뛰기, 값 변경 시 수정 이력, 중복 작업 방지, NAS 끊김 → NAS 대기 → 재연결 이어받기(마지막 성공 구간 다음부터, 최종 건수 동일), 일시정지·이어받기·중지·재시작 복구·구간 사이 중지, 워커 1개, 하루 호출 상한 → 다음 날 이어받기, 제공 범위 끝 판정, 기간 밖 응답 저장 안 함, KRX 달력 누락 기록·누락 구간만 다시 받기·채워짐, 달력 없으면 누락 판정 안 함, 대기 중 이용조건 변경 재확인, 품질(OHLC·거래량·WTI 음수 정상·중복·기간 밖), 구간·기간 계산, 작은 패킷 한도 묶음, 야후 미리보기·이관·검증·재이관 중복 0·원본 불변·값 다름 검출, 상세 집계·페이지·차트, CLI, 마이그레이션 추가만.
- `npm run typecheck`·`npm run build` 통과.
- e2e: 신규 `stock06` **33/33**, `run` 32/32, `ux` 138/138, `stock03` 35/35(조건부 허용 제한 사항 입력 추가), `stock03a` 29/29, `stock04` 36/36(MySQL 지정), `stock05` 32/32, `stock05a` 33/33, `stock02` **43/44** — '관리자 미설정: /ops 오류 상자'가 이번에는 4번 연속 실패. 같은 시험을 STOCK-05A 기준 커밋(`ded3152`)에서 돌려도 같은 실패(원인: 관리자 미설정 서버에서 /ops 의 '데이터 공급처 설정' 칸이 `/api/data/providers` 403 오류 상자를 보임 — STOCK-03 이후 기존 동작, 이번 변경과 무관). 오류 상자 문구를 시험 출력에 함께 찍도록만 고쳤다.
- 화면 사진: [screens/STOCK-06](../screens/STOCK-06/)(합성 자료).

## 5. 변경 파일
- 신규: `src/stockapp/backfill/{__init__,policy,plan,store,standardize,engine,nasview,yahoo_migrate,service,routes,cli}.py`, `src/stockapp/migrations/{sqlite,postgres}/007_backfill.sql`, `web/src/pages/DataBackfill.tsx`, `tests/test_stock06_backfill.py`, `web/e2e/stock06.mjs`·`stock06_server.py`, 문서(이 파일, operations 5종), 화면 사진.
- 수정: `provider_registry.py`(이용조건 항목·상태 이름·조건부 규칙·개별 검토), `provider_hub.py`(제한 사항·`terms_effective`·검사·일괄 쓰기), `extract/readiness.py`(장기 저장 판정 문구), `extract/service.py`(`candidates(allow=)`), `extract/adapters.py`(한투 기간 밖 응답 수 `meta.outside`), `settings.py`, `api.py`(라우트 등록 1곳), `cli.py`(`md-backfill`), `web/src/{App.tsx,menu.ts,ui.tsx,styles.css}`, `web/src/pages/DataProviders.tsx`(이용조건 탭), `web/e2e/stock02.mjs`·`stock03.mjs`, 화면 번들.

## 6. 남은 문제·확인 필요
- [확인 필요] 운영 수집 워커 실행 방식(웹 컨테이너 안 `docker exec` vs 같은 이미지 별도 컨테이너)과 NAS(WireGuard) 경로(U31).
- [확인 필요] 한투 토큰: 워커 프로세스가 자기 토큰을 발급한다(웹과 별도). 발급 1분 1회·재발급 시 기존 토큰 영향 여부(U32). 표본 단계에서 웹 매크로 조회와 동시에 돌리지 않기.
- [확인 필요] 공급처별 구간 크기·하루 상한은 설계 제안(ECOS 공식 한도 미확인 U7, 공공데이터 일 10,000건 공유). 운영 표본으로 조정(U33).
- [확인 필요] FRED ALFRED 전체 발표판 행 수(예: CPI 수만 행) — 1구간 5페이지 상한에 걸리는지 표본으로 확인(U34).
- 야후 이관은 이용조건 '장기 데이터 저장'을 사용자가 정해야 가능(야후 후보는 '미확인', U15).
- READY 0 은 이용조건 미등록 때문(의도된 규칙). 화면에서 후보 미리보기 → 적용해야 수집 가능이 생긴다.
- 한투 국내 업종 일별의 오래된 범위·코스닥 등 코드(U26), Y0202 정의(U29), HY OAS 저장(U30) 그대로.
