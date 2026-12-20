# 04. 통합 데이터베이스 및 데이터 모델 설계

- 상태: 설계 제안. **이번 단계에서 DB 를 바꾸지 않는다.** 실제 DDL 은 STOCK-04 에서 마이그레이션으로 작성한다.
- 기존 표와 기존 DB 파일은 그대로 둔다. 기존 표와 같은 역할의 신규 표는 만들지 않는다(아래 1절 재사용 표).

## 1. 저장 위치 결정(제안)

| 데이터 | 위치 | 이유 |
|---|---|---|
| 분봉·체결·토스 분봉/일봉·추세(기존) | 기존 그대로(Hot `stockapp.db`, `toss.db`, `quotes.db`, NAS) | 이미 운영 중, 바꾸지 않음 |
| 공급처 인증정보 | 기존 Hot `provider_credentials`, `provider_state` 재사용 | 암호화·우선순위·개정 번호 구조가 이미 있음 |
| **신규 금융데이터(일별 지표·경제통계·달력·파생·수집 이력·품질·사건·AI 이야기)** | 신규 SQLite 파일 `<data_dir>/market_data.db` (가칭) | 화면 DB 와 분리(기존 `yahoo.db`·`toss.db` 와 같은 방식), 독립 백업·복구, 단계별 되돌리기 쉬움 |
| 장기 보관 사본 | NAS `nuni_stock` 에 같은 이름의 표(`md_*`) | 기존 이관 방식 재사용 |

`db.Database` 어댑터로 열어 SQLite/PostgreSQL 방언을 함께 쓴다 → 나중에 PostgreSQL 로 옮겨도 코드 변경이 작다([analysis/03](../analysis/03-CURRENT-DATABASE.md) 6절).
쓰기 프로세스는 **수집 워커 하나**(STOCK-07 에서 결정: 토스 워커 확장 또는 새 `story-stock-data` 컨테이너)로 한정하고, 웹은 읽기 + 작업 요청 기록만 한다.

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

### 3.4 경제통계 관측 `md_econ_obs` (발표판 관리)
| 열 | 뜻 |
|---|---|
| `series_id`, `period_start`(기준기간 시작일), `vintage_date`(이 값이 공표된 날, ALFRED `realtime_start` 와 같은 뜻) | **PK** |
| `value`, `release_at`(공식 발표 시각, 확인된 경우), `fetched_at`, `is_first_release` | |
| `source_vintage`(`alfred`/`snapshot`) | 공급처가 준 발표판인지, 우리가 수집 시점에 찍은 스냅샷인지 |

- "그 시점에 알 수 있던 값" = `vintage_date ≤ 기준일` 중 최신. ALFRED 가 없는 국내 통계는 **수집을 시작한 날부터** 스냅샷으로만 쌓인다(과거 재현 한계 표시).

### 3.5 값 변경 이력 `md_obs_revision`
`md_obs_daily` 값이 다시 받은 값과 다를 때 이전 값을 남긴다: `(series_id, obs_date, provider, changed_at)` PK, `old_*`, `new_*`, `run_id`. 덮어쓰기로 이전 값을 잃지 않게(기존 `yahoo_daily` 문제 D6 해결).

### 3.6 시장 달력 `md_calendar_def`, `md_calendar_day`
- `md_calendar_def`: `calendar_id`(KRX/NYSE/CME…), `tz`, `regular_open`, `regular_close`, `source`.
- `md_calendar_day`: `(calendar_id, date)` PK, `is_open`, `open_at`, `close_at`(UTC epoch, 서머타임·조기 폐장 반영), `reason`, `source`, `known_at`.
- 기존 Hot `trading_days` 는 그대로 두고 KRX 달력과 매일 대조(불일치 경고).

### 3.7 수집 작업 `md_job`, `md_run`, `md_run_item`, `md_raw_response`
- `md_job`: 작업 정의 — `job_id`, `kind`(backfill/incremental/gap_fill/check), `series_filter`, `provider`, `schedule`(cron 문자열, 실행은 n8n 또는 워커), `daily_budget`, `enabled`.
- `md_run`: 실행 — `run_id`, `job_id`, `trigger`(manual/n8n/worker), `state`(queued/running/paused/done/failed/cancelled), `started_at`, `finished_at`, `progress`, `error`.
- `md_run_item`: 지표 단위 진행 — `(run_id, series_id, provider)` PK, `cursor`(다음 시작일), `rows_new`, `rows_changed`, `rows_same`, `state`, `error_kind`(인증/권한/한도/통신/응답/자료 없음).
  - **이어받기**: 같은 작업 재실행 시 `state != done` 인 항목만 `cursor` 부터. 저장은 멱등 UPSERT 라 재실행해도 중복 없음.
- `md_raw_response`: 원본 응답(gzip, 비밀값 가린 요청 정보) — 짧은 보관([06](06-DATA-POLICY.md)).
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

### 3.12 사건·AI 이야기
`md_event`, `md_event_link`, `md_story`, `md_story_evidence` — [09-AI-STORY.md](09-AI-STORY.md).

## 4. 기존 표와의 관계

| 기존 | 신규와의 관계 |
|---|---|
| Hot `symbols` | 종목 마스터는 그대로. 신규 `md_series` 는 지표용(종목 아님) |
| Hot `trading_days` | KRX 달력과 대조만, 대체하지 않음 |
| Hot `index_1m`, NAS `toss_index_1m` | 코스피·코스닥 일별 값은 토스 일봉 수집이 기본. 분봉에서 일별을 만들면 `provider='calc:from_1m'` 비교용 |
| NAS `toss_bars_1d` | 종목 일봉은 기존 표 유지(3차에서 종목 일봉 표를 새로 만들지 않음) |
| Hot `job_runs` | 유지. 신규 수집은 `md_run` |
| Hot `provider_credentials/state` | 재사용, 공급처 목록만 확장 |
| `yahoo.db` | 읽기 전용 보존, 데이터는 `md_obs_daily` 로 복사(6절) |
| Hot `ai_logs` | 유지. AI 이야기 결과·근거는 `md_story` 로 |

## 5. MySQL 5.6(NAS) 호환 규칙

JSON 열 대신 TEXT, CHECK·CTE·윈도우 함수 금지, 인덱스 키 767바이트(utf8mb4 VARCHAR(191) 이하), `series_id VARCHAR(64)`, 값은 `DOUBLE`, 시각은 `BIGINT` epoch, 날짜는 `DATE`. 기존 `tests/test_archive_nas.py` 의 정적 검사를 신규 MySQL 마이그레이션에도 적용.

## 6. 기존 Yahoo 데이터 이전 설계

| 단계 | 내용 | 검증 |
|---|---|---|
| 0 | 운영 `yahoo.db` 사본 + SHA-256, 원본은 손대지 않음 | 사본 해시 = 원본 해시 |
| 1 | 심볼별 건수·최초/최종일·NULL·통화·단위 집계(읽기 전용) | 사용자 확인값(약 57,699건, 대부분 2000~, 브렌트 2007~)과 대조 |
| 2 | `md_series` 9개 행 + `md_series_source(provider='yahoo', provider_code='CL=F'…)` | 매핑 9건 |
| 3 | `yahoo_daily` → `md_obs_daily(provider='yahoo')` 복사. `obs_date=trade_date`(거래소 현지일), `avail_at` = 거래소 마감 시각 기준 규칙값, `fetched_at` = 원본 `fetched_at`, `run_id` = 이전 실행 ID, `row_hash` 계산 | `INSERT … ON CONFLICT DO NOTHING` |
| 4 | 전후 비교: 심볼별 건수, 최초·최종일, `SUM(close)`, 키 집합 해시, 무작위 100행 값 비교 | 모두 일치해야 완료 |
| 5 | 품질 검사: OHLC 정합성, 음수(WTI 2020-04) 표시, 휴장일 외 누락, 중복 0 | 결과를 `md_quality_result` 에 |
| 6 | 병행: 기존 야후 화면은 `yahoo.db` 를 계속 읽음. 신규 조회 화면과 일정 기간 값 비교 | 차이 0 |
| 실패 복구 | `DELETE FROM md_obs_daily WHERE run_id=<이전 실행>` 및 매핑 행 삭제. 원본 파일 무변경이므로 다시 시도 가능 | |
| 이후 | 신규 야후 수집은 `md_obs_daily` 로 저장. `yahoo.db` 신규 쓰기 중단 시점은 사용자 결정 | |
