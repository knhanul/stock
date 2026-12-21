# 04. 통합 데이터베이스 및 데이터 모델 설계

- 상태: STOCK-04 에서 0절로 갱신(2026-12-21, NAS 중심, D-054). 1절 이후는 이전 설계 기록. 원래 상태: 설계 제안 + 사용자 확정 반영(2026-12-20: PostgreSQL D-022, 발표판 D-030, 이용 범위 D-029). **이번 단계에서 DB 를 바꾸지 않는다.** 실제 DDL 은 STOCK-04 에서 마이그레이션으로 작성한다.
- 기존 표와 기존 DB 파일은 그대로 둔다. 기존 표와 같은 역할의 신규 표는 만들지 않는다(아래 1절 재사용 표).

## 0. STOCK-04 실제 구현(2026-12-21, D-054 — 아래 1절 이후의 PostgreSQL 설계를 대체)

| 저장소 | 역할 |
|---|---|
| NAS MySQL 5.6.30 `nuni_stock` | **금융데이터 통합·장기 원본**. 기존 20개 표 유지 + 신규 `md_` 12개 표(`migrations/nas_md/001_md_core.sql`) |
| OVH SQLite(기존 5개 파일) | 실시간·임시·캐시 + 사용자·운영 데이터. 신규 SQLite 파일 없음 |
| 신규 PostgreSQL | 보류. 기존 `db.Database("postgres")` 선택 기능은 유지 |
| `yahoo.db` | 읽기 전용 원본 보존(이관은 STOCK-06 검토) |
| 인증정보 | Hot DB 그대로. NAS 로 보내지 않음 |

이 문서 3절의 표 이름은 다음처럼 바뀌었다: `md_series`(유지), `md_series_source`(유지, 유효 기간 PK), `md_obs_daily` → **`md_daily`**(OHLCV) + **`md_observation`**(단일 값), `md_econ_obs` → **`md_economic`**(ALFRED 방식 realtime_start/end), `md_calendar_def/day` → **`md_market_calendar`**(시장 정의는 코드 `mdcatalog.MARKETS`), 수정 이력 → **`md_value_revision`**, `md_run`·`md_job` → **`md_collection`**(실행 기록·이어받기, 대기열은 STOCK-07), 품질 누락 → **`md_gap`**, 보관 → **`md_retention`**, 저장 위치 → **`md_storage_catalog`**. `md_usage_policy` 는 만들지 않고 Hot DB `provider_terms` 를 원본으로 유지(NAS 에는 `md_provider.terms_ref` 참조 이름만). 상세·ERD: [operations/NAS-MARKET-DB](../operations/NAS-MARKET-DB.md).

## 1. 저장 위치와 DB 역할 (사용자 확정 D-022, 2026-12-20 — **대체됨: D-054**, 기록 보존)

| 저장소 | 역할 | 비고 |
|---|---|---|
| 기존 DB(Hot `stockapp.db`, `toss.db`, `quotes.db`, `toss_deep.db`) | **기존 기능** 그대로 | 바꾸지 않음. 전체 이전 없음 |
| **신규 금융데이터 PostgreSQL**(OVHCloud PostgreSQL 컨테이너) | **신규 금융데이터 운영·분석**: 일별 지표·경제통계(발표판)·달력·파생·수집 작업·품질·동기화 상태·보관정책·사전·사건·AI 이야기·AI 작업 대기열 | 처음부터 PostgreSQL. 설치·DB 생성은 STOCK-04 |
| NAS MySQL 5.6 `nuni_stock` | **장기 보관**(기존 분봉 원본 + 신규 `md_*` 사본) | 기존 이관 방식 재사용 |
| `yahoo.db` | 이전 완료까지 **원본 보존**(읽기 전용) | 삭제·수정 금지(D-014) |
| 공급처 인증정보 | 기존 Hot `provider_credentials`, `provider_state` 재사용 | 신규 PG 로 옮기지 않음, NAS 로 보내지 않음 |

- 이전 제안(신규 SQLite 파일 `market_data.db`, D-007)은 **기각**됐다. 신규 금융데이터용 SQLite 파일과 SQLite 방언 마이그레이션은 만들지 않는다.
- 배치(STOCK-04 에서 U1·U14 확인 후 결정): (가) 운영 Hot DB 가 SQLite 이면 → 신규 PostgreSQL 컨테이너(`story-stock-pg`, 가칭) + DB `story_market`(가칭). (나) 운영 Hot DB 가 이미 PostgreSQL 이면 → 같은 인스턴스에 **별도 DB**(권장, 백업·권한 분리 쉬움) 또는 별도 스키마 `md` 를 검토. 어느 쪽이든 앱 접속 계정은 신규 DB 에만 권한.
- 연결: 기존 `db.Database("postgres", dsn=...)` 어댑터 재사용(실제 소스 확인: `src/stockapp/db.py` 가 `psycopg` 로 PG 를 지원, `?`→`%s` 변환). 신규 설정 `STOCKAPP_MD_PG_DSN`(가칭, 서버 환경변수, 원문 출력 금지). 기존 `STOCKAPP_DB_BACKEND`·`STOCKAPP_PG_DSN` 과는 별개 설정이라 기존 Hot DB 선택에 영향 없음.
- 드라이버: `psycopg` 는 현재 `pyproject.toml` 의 `pg` 선택 묶음에만 있고 운영 `ops` 묶음에는 없다(실제 소스 확인). 운영 이미지 포함 여부 확인(U18) 후 묶음 추가는 사용자 승인 대상.
- 마이그레이션: `src/stockapp/migrations/market_data/postgres/NNN_*.sql`(운영) + `src/stockapp/migrations/market_data/mysql/NNN_*.sql`(NAS 사본, 5.6 호환). 기록 표는 신규 DB 안의 `schema_migrations`.
- 쓰기 주체: **데이터 수집 워커**(D-023)와 토스 워커(토스 작업 결과만). 웹은 읽기 + 작업 요청 행 기록만. AI 결과는 내부 API 를 거쳐 웹이 검증 후 기록.
- 시험: 기존 `tests/test_stockapp_service.py::test_postgres_migrations_and_same_results` 방식(임시 PostgreSQL 바이너리로 격리 서버를 띄우고, 바이너리가 없으면 이유를 적고 건너뜀)을 따른다. 순수 계산 로직(표준화·품질·시점 규칙)은 DB 없이 시험한다. 운영 DB 로 시험하지 않는다.
- PG 기능 사용 원칙: NAS 5.6 사본과 같은 논리 구조를 유지하려고 핵심 표에는 PG 전용 형식을 최소화한다(시각은 `BIGINT` epoch UTC, 값 `DOUBLE PRECISION`, 날짜 `DATE`). 운영 전용 표(작업 대기열·원본 응답)는 `JSONB`·부분 인덱스·`FOR UPDATE SKIP LOCKED` 를 쓸 수 있다(NAS 로 보내지 않음).
- 용량 관리: 큰 표(`md_obs_daily`, 향후 분봉 확장 시)는 연도 단위 선언적 파티션을 검토(STOCK-04 에서 행 수 추정 후 결정, [06](06-DATA-POLICY.md)).

## 2. 논리 데이터 모델

```mermaid
erDiagram
  md_series ||--o{ md_series_source : "공급처 코드"
  md_series ||--o{ md_obs_daily : "일별 관측"
  md_series ||--o{ md_econ_obs : "경제통계(발표판)"
  md_series }o--|| md_calendar_def : "거래 달력"
  md_calendar_def ||--o{ md_calendar_day : "날짜"
  md_obs_daily ||--o{ md_obs_revision : "값 변경 이력"
  md_job ||--o{ md_run : "실행"
  md_run ||--o{ md_run_item : "지표별 진행"
  md_run_item ||--o{ md_raw_response : "원본 응답"
  md_series ||--o{ md_quality_result : "검사"
  md_series ||--o{ md_gap : "누락"
  md_series ||--o{ md_retention : "보관정책"
  md_series ||--|| md_dictionary : "설명"
  md_event ||--o{ md_event_link : "관련 지표·종목·국가"
  md_story ||--o{ md_story_evidence : "근거"
  md_sync_state }o--|| md_series : "NAS 동기화"
```

공급처 자체(`provider`)는 코드의 `ProviderRegistry` + 기존 `provider_state` 로 관리한다(별도 표를 만들지 않음). 공급처 설명·한도 메모가 필요하면 `md_dictionary` 에 `kind='provider'` 로 둔다.

## 3. 표 설계(주요 열)

### 3.1 지표 마스터 `md_series`
| 열 | 뜻 |
|---|---|
| `series_id` PK | 표준 ID(`IDX.US.SPX`) |
| `name_ko`, `name_en`, `category`(IDX/FX/RATE/CMD/ECO/FLOW/DRV), `country`, `market` | |
| `unit`, `unit_multiplier`, `currency`, `quote_convention`(예: `USDKRW=1USD당KRW`) | 단위·표시 방향 |
| `frequency`(D/W/M/Q), `value_kind`(price/level/rate/yield/index/flow) | 변화율 계산 방식 결정에 사용 |
| `instrument`(spot/future_cont/index/stat), `roll_rule`(연속선물 연결 방식 설명) | |
| `calendar_id`, `tz`(거래소 시간대), `close_time_local` | 기준 시점 계산 |
| `negative_allowed`, `near_zero_rule` | 음수 가격·0 근처 금리 처리 |
| `priority`(1~4), `active`, `created_at` | |

### 3.2 공급처 코드 매핑 `md_series_source`
`(series_id, provider)` PK, `provider_code`, `role`(primary/secondary/compare), `request_params`(TEXT JSON), `basis`(근거 문서·확인일), `status`(analysis/04 의 상태 용어), `first_available`(확인된 경우만), `verified_at`, `note`.

### 3.3 일별 관측 `md_obs_daily` (시장 데이터 공통)
| 열 | 뜻 |
|---|---|
| `series_id`, `obs_date`(거래소 현지 거래일), `provider` | **PK** — 공급처별 값을 따로 둔다(공급처 간 비교 가능) |
| `open`, `high`, `low`, `close`, `volume` | 지표형(금리·환율 매매기준율)은 `close` 만 |
| `avail_at` | 이 값을 시스템이 **알 수 있게 된 가장 이른 시각(epoch, UTC)** — 미국 지수는 현지 마감+지연, 국내 장 마감 후 등 규칙으로 계산 + 실제 수신 시각 중 늦은 값 |
| `fetched_at`, `run_id`, `row_hash`(원본 값 해시), `revision`(값 변경 횟수) | 수집 추적 |
| `is_final` | 장중 임시 값(0)과 확정 종가(1) 구분 |
| `flags` | 추정·대체·이상치 표시 |

시계열마다 표를 만들지 않는다. 일별 지표 전부가 이 한 표에 들어간다(연 수만 행 규모, [06](06-DATA-POLICY.md) 계산).
인덱스: `(series_id, obs_date)`, `(obs_date)`, `(run_id)`.

### 3.4 경제통계 관측 `md_econ_obs` (발표판 관리, 사용자 확정 D-030)
| 열 | 뜻 |
|---|---|
| `series_id`, `provider`, `period_start`(기준기간 시작일), `vintage_seq`(같은 기준기간의 발표 순번: 1=최초 발표) | **PK** |
| `period_end`, `period_label`(예: `2026-11`, `2026Q3`) | 기준기간 |
| `value`, `is_first_release`(최초 발표값 여부), `revision_of`(이전 발표판 순번) | 최초 발표값·수정 발표값 |
| `release_date`(공식 발표일), `release_at`(확인 가능한 발표 시각, epoch UTC — 공식 일정으로 확인된 경우만, 없으면 NULL), `release_time_basis`(`official`/`date_only`/`unknown`) | 발표 시점 |
| `valid_from`, `valid_to` | **적용 가능 기간**: 이 값이 "그 시점의 최신 발표값"이던 기간. ALFRED `realtime_start`/`realtime_end` 와 같은 뜻. 다음 발표판이 나오면 `valid_to` 가 채워짐 |
| `fetched_at`(수집 시각), `run_id`, `row_hash` | 수집 추적 |
| `source_vintage`(`alfred`/`snapshot`/`provider_revision`) | 공급처가 준 발표판인지, 수집 시점 스냅샷인지 |

- "T 시점에 알 수 있던 값" = `valid_from ≤ T < valid_to`(또는 `valid_to IS NULL`) 이면서 `release_at`(없으면 `release_date` 의 장 마감 이후 보수적 시각) `≤ T` 인 행.
- 미국: ALFRED 발표판 사용. 국내(ECOS 등): 발표판 API 가 확인되지 않아 **수집 시작일부터 스냅샷**으로만 쌓는다 → 수집 시작 이전 시점의 분석에는 "최신값 사용(발표판 없음) — 재현 한계" 표시.
- 표는 STOCK-04 에서 만들고, 수집·사용은 STOCK-10 에서 한다.
### 3.5 값 변경 이력 `md_obs_revision`
`md_obs_daily` 값이 다시 받은 값과 다를 때 이전 값을 남긴다: `(series_id, obs_date, provider, changed_at)` PK, `old_*`, `new_*`, `run_id`. 덮어쓰기로 이전 값을 잃지 않게(기존 `yahoo_daily` 문제 D6 해결).

### 3.6 시장 달력 `md_calendar_def`, `md_calendar_day`
- `md_calendar_def`: `calendar_id`(KRX/NYSE/CME…), `tz`, `regular_open`, `regular_close`, `source`.
- `md_calendar_day`: `(calendar_id, date)` PK, `is_open`, `open_at`, `close_at`(UTC epoch, 서머타임·조기 폐장 반영), `reason`, `source`, `known_at`.
- 시간대·서머타임: `md_calendar_def.tz` 에 IANA 시간대 이름(`Asia/Seoul`, `America/New_York`, `America/Chicago`)을 두고 `open_at/close_at` 은 날짜별로 계산해 UTC epoch 로 저장한다. 서머타임 전환일·조기 폐장은 표에 들어간 값으로만 판단하고 코드에 하드코딩하지 않는다.
- 달력 출처는 확인된 것만 쓴다(토스 market-calendar KR/US 는 U5 확인 후, 거래소 공식 휴장일 공지). 출처가 없는 날은 `is_open` NULL(판단 보류).
- 기존 Hot `trading_days` 는 그대로 두고 KRX 달력과 매일 대조(불일치 경고).
- STOCK-04 범위(D-031): 표 구조 + KRX·NYSE·CME 정의 + 확인된 범위의 날짜 적재.

### 3.7 수집 작업 `md_job`, `md_run`, `md_run_item`, `md_raw_response`
- `md_job`: 작업 정의 — `job_id`, `kind`(backfill/incremental/gap_fill/check), `series_filter`, `provider`, `schedule`(cron 문자열, 실행은 n8n 또는 워커), `daily_budget`, `enabled`.
- `md_run`: 실행 — `run_id`, `job_id`, `trigger`(manual/n8n/worker), `state`(queued/running/paused/done/failed/cancelled), `started_at`, `finished_at`, `progress`, `error`.
- `md_run_item`: 지표 단위 진행 — `(run_id, series_id, provider)` PK, `cursor`(다음 시작일), `rows_new`, `rows_changed`, `rows_same`, `state`, `error_kind`(인증/권한/한도/통신/응답/자료 없음).
  - **이어받기**: 같은 작업 재실행 시 `state != done` 인 항목만 `cursor` 부터. 저장은 멱등 UPSERT 라 재실행해도 중복 없음.
- `md_raw_response`: 원본 응답(gzip, 비밀값 가린 요청 정보) — 짧은 보관([06](06-DATA-POLICY.md)).
- 우선순위·동시 실행(D-023): `md_run.priority`(0=실시간 보정 … 9=장기 백필), `md_run.lane`(`incremental`/`backfill`/`sync`/`check`), 워커 설정 `lane 별 최대 동시 실행 수`(예: backfill 1). 장중에는 backfill lane 을 멈춘다(달력 기준).
- 중복 실행 방지: 워커가 `SELECT … FOR UPDATE SKIP LOCKED` 로 실행 하나를 가져가고 `lease_until`(임대 만료 시각)을 둔다. 만료되면 다른 워커가 이어받는다(`cursor` 부터).
- `md_worker_heartbeat`: `worker_id`, `kind`(data/toss), `started_at`, `last_seen_at`, `version`, `current_run_id` — 진단 화면의 "워커 응답 없음" 판정용.
- 일정 주체 하나: `md_job.scheduler`(`worker`/`n8n`) 열로 작업마다 일정 주체를 하나만 지정. 다른 주체가 같은 작업을 요청하면 기록만 하고 실행하지 않는다.
- 기존 `job_runs`(Hot)는 그대로. 대시보드는 두 곳을 함께 읽는다.

### 3.8 품질 `md_quality_result`, `md_gap`
- `md_quality_result`: `(series_id, provider, check_kind, checked_at)`, `status`(ok/warn/fail), `detail`.
- `md_gap`: `(series_id, provider, gap_date)` PK, `reason`(missing/holiday_unknown/provider_absent), `resolved_at`.

### 3.9 동기화 `md_sync_state` (NAS)
- 기존 `archive_table_log` 방식(날짜·표 단위 건수 + 열 합 대조)을 그대로 따르되, 일별 지표는 **표·연월 단위**로 묶어 대조값 = 행 수, `SUM(CRC32(row_hash))` 등 정수 합, 최대 `fetched_at`.
- 상세는 [05-STORAGE-SYNC.md](05-STORAGE-SYNC.md).

### 3.10 보관정책·사전 `md_retention`, `md_dictionary`
- `md_retention`: `(target_kind, target_id, location)` PK, `keep_rule`(예: `all`, `days:90`), `state`(현재 적용 중/적용 예정/권장 정책/미설정/관리자 검토 필요), `auto_delete`(기본 0), `decided_by`, `decided_at`.
- `md_dictionary`: `(kind, key)` PK — 지표 설명·시장에서의 의미·수집 목적·누락 시 영향 등 **사람이 쓴 설명만**. 건수·최초일·최종일 같은 수치는 저장하지 않고 화면이 DB 에서 계산([06](06-DATA-POLICY.md) 4절).

### 3.11 파생지표
- 별도 표를 만들지 않고 `md_obs_daily` 에 `series_id='DRV.…'`, `provider='calc:<버전>'` 로 넣는다. `avail_at` = 입력값들의 `avail_at` 최댓값(미래 참조 방지).
- 장기간 다수 지표 × 여러 기간 변화율은 행이 많아지므로 **조회 시 계산 + 캐시**를 기본으로 하고, 유사 시장 검색용 특징 행렬만 저장([08](08-MACRO-ANALYSIS.md)).

### 3.12 사건·AI 이야기·AI 작업 대기열
`md_event`, `md_event_link`, `md_story`, `md_story_evidence`, `ai_task`, `ai_task_attempt`, `ai_prompt_version` — [09-AI-STORY.md](09-AI-STORY.md).

### 3.13 공급처별 데이터 이용 범위 `md_usage_policy` (사용자 확정 D-029)
| 열 | 뜻 |
|---|---|
| `provider`, `scope_key`(공급처 전체=`*` 또는 지표·코드) | **PK** |
| `internal_view`, `internal_analysis` | 개인 내부 조회·분석 허용(1/0/NULL=미확인) |
| `auto_collect`, `raw_store`, `long_term_keep` | 자동 수집·원본 저장·장기 보관 허용(미확인이면 NULL) |
| `external_publish`, `external_ai` | 외부 공개·외부 AI 전송 허용. **야후는 0 고정** |
| `attribution`(출처 표시 문구), `basis`(근거 문서·확인일), `decided_by`(`user`/`terms`), `updated_at` | |

- 판정: 값이 1 인 경우만 허용, NULL(미확인)은 **허용하지 않음**으로 처리한다. 수집 작업·AI 작업 생성·내보내기(CSV/JSON) 전에 이 표를 확인한다.
- 초기값(STOCK-03 시드 제안): 야후 — 내부 조회·분석 1, 자동 수집·원본 저장·장기 보관 NULL(U15), 외부 공개·외부 AI 0. 기존 `yahoo.db` 데이터는 이 값과 관계없이 삭제하지 않는다.

## 4. 기존 표와의 관계

| 기존 | 신규와의 관계 |
|---|---|
| Hot `symbols` | 종목 마스터는 그대로. 신규 `md_series` 는 지표용(종목 아님) |
| Hot `trading_days` | KRX 달력과 대조만, 대체하지 않음 |
| Hot `index_1m`, NAS `toss_index_1m` | 코스피·코스닥 일별 값은 토스 일봉 수집이 기본. 분봉에서 일별을 만들면 `provider='calc:from_1m'` 비교용 |
| NAS `toss_bars_1d` | 종목 일봉은 기존 표 유지(3차에서 종목 일봉 표를 새로 만들지 않음) |
| Hot `job_runs` | 유지. 신규 수집은 `md_run` |
| Hot `provider_credentials/state` | 재사용, 공급처 목록만 확장 |
| `yahoo.db` | 읽기 전용 보존, 데이터는 PostgreSQL `md_obs_daily` 로 복사(6절) |
| Hot `ai_logs` | 유지. AI 이야기 결과·근거는 `md_story` 로 |

## 5. MySQL 5.6(NAS) 호환 규칙

JSON 열 대신 TEXT, CHECK·CTE·윈도우 함수 금지, 인덱스 키 767바이트(utf8mb4 VARCHAR(191) 이하), `series_id VARCHAR(64)`, 값은 `DOUBLE`, 시각은 `BIGINT` epoch, 날짜는 `DATE`. 기존 `tests/test_archive_nas.py` 의 정적 검사를 신규 MySQL 마이그레이션에도 적용.

## 6. 기존 Yahoo 데이터 이전 설계

| 단계 | 내용 | 검증 |
|---|---|---|
| 전제 | 야후 원본 저장·장기 보관에 대한 사용자 판단 기록(U15, `md_usage_policy`). 판단 전에는 이전을 실행하지 않는다 | 판단 기록 있음 |
| 0 | 운영 `yahoo.db` 사본 + SHA-256, 원본은 손대지 않음 | 사본 해시 = 원본 해시 |
| 1 | 심볼별 건수·최초/최종일·NULL·통화·단위 집계(읽기 전용) | 사용자 확인값(약 57,699건, 대부분 2000~, 브렌트 2007~)과 대조 |
| 2 | `md_series` 9개 행 + `md_series_source(provider='yahoo', provider_code='CL=F'…)` | 매핑 9건 |
| 3 | `yahoo.db` 사본을 SQLite 읽기 전용으로 열어 `yahoo_daily` → PostgreSQL `md_obs_daily(provider='yahoo')` 로 복사. `obs_date=trade_date`(거래소 현지일), `avail_at` = 거래소 마감 시각 기준 규칙값, `fetched_at` = 원본 `fetched_at`, `run_id` = 이전 실행 ID, `row_hash` 계산 | PostgreSQL `INSERT … ON CONFLICT DO NOTHING`(묶음 단위 트랜잭션) |
| 4 | 전후 비교: 심볼별 건수, 최초·최종일, `SUM(close)`, 키 집합 해시, 무작위 100행 값 비교 | 모두 일치해야 완료 |
| 5 | 품질 검사: OHLC 정합성, 음수(WTI 2020-04) 표시, 휴장일 외 누락, 중복 0 | 결과를 `md_quality_result` 에 |
| 6 | 병행: 기존 야후 화면은 `yahoo.db` 를 계속 읽음. 신규 조회 화면과 일정 기간 값 비교 | 차이 0 |
| 실패 복구 | `DELETE FROM md_obs_daily WHERE run_id=<이전 실행>` 및 매핑 행 삭제. 원본 파일 무변경이므로 다시 시도 가능 | |
| 이후 | 신규 야후 수집은 `md_obs_daily` 로 저장. `yahoo.db` 신규 쓰기 중단 시점은 사용자 결정 | |
