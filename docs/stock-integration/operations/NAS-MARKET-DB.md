# NAS 금융데이터 DB(nuni_stock) 구조

- 작성: STOCK-04 (2026-12-21). 근거 표기: **소스 확인**(이 저장소 코드) / **운영 실측**(사용자 제공 2026-12-21 실사 보고서 2종) / **설계 제안** / **확인 필요**.
- 대상: NAS MySQL **5.6.30**(운영 실측) 데이터베이스 `nuni_stock`. 시험은 docker `mysql:5.6.51`(5.6.30 이미지는 manifest v1 이라 받을 수 없음 → 같은 5.6 계열로 대체, 차이는 4절).
- 원칙(사용자 확정 2026-12-21, D-054): NAS MySQL 이 **금융데이터 통합·장기 원본**. OVH SQLite 는 실시간·임시·캐시. 신규 PostgreSQL 은 보류.

## 1. 기존 NAS 표 20개 (소스 확인: `src/stockapp/migrations/mysql/001~003`, `archive.py`)

생성 경로: `NasStore.migrate()` 가 `migrations/mysql/*.sql` 을 **자동** 적용(`stockapp archive-nas`, `stockapp nas-migrate`, 토스 3년 백필 `tossdeep` 이 NAS 연결 시 호출). 기록은 `schema_migrations`.

| 표 | 설명 | PK | 보조 인덱스 | 쓰는 곳 | 원본/집계 | 보관 | 신규 체계 재사용 |
|---|---|---|---|---|---|---|---|
| symbols | 종목 마스터 | symbol | — | archive-nas(REF) | 원본(참조) | 영구 | 그대로(종목 ID 원본) |
| themes | 테마 정의 | theme_id | — | archive-nas | 원본(참조) | 영구 | 그대로 |
| theme_membership | 테마 편입 이력 | theme_id, symbol, valid_from | idx_membership_symbol(symbol) | archive-nas | 원본 | 영구 | 그대로 |
| trading_days | 국내 실거래일 | date | — | archive-nas, tossdeep | 원본(토스 일봉 기준) | 영구 | `md_market_calendar` KRX 개장일 씨앗(4절) |
| bars_1m | 키움/한투 1분봉(상위 구독) | symbol, date, m | idx_bars_date(date, m) | archive-nas | 원본 | 영구 | 그대로(통합 조회에서 읽음) |
| index_1m | 지수 1분봉(키움) | date, m | — | archive-nas | 원본 | 영구 | 그대로 |
| prev_close | 전일 종가 | symbol, date | idx_prev_close_date | archive-nas | 원본 | 영구 | 그대로 |
| feed_gaps | 수신 공백 기록 | date, symbol, start_m, end_m, kind | — | archive-nas | 품질 기록 | 영구 | `md_gap` 과 별개 유지(분봉 전용) |
| archive_log | 날짜별 이관 결과 | date | — | archive-nas | 작업 기록 | 영구 | 저장공간 화면이 마지막 이관일로 읽음 |
| toss_bars_1m | 토스 1분봉(전 종목) | date, symbol, t | idx_toss1m_symbol(symbol, date) | archive-nas(EXTRA), tossdeep | 원본 | 영구 | 분봉 장기 원본. **월 파티션**(`stockapp nas-partition`, 운영 적용됨) |
| toss_bars_5m | 토스 5분봉 | date, symbol, t | idx_toss5m_symbol | archive-nas | 집계(1분봉에서) | 영구 | 재계산 가능 |
| trade_side_1m | 체결 강도 1분 집계 | date, symbol, m | idx_side_symbol | archive-nas | 집계 | 영구 | 원본 체결은 저장 안 함 |
| trend_market | 시장 추세 스냅샷 | date, at | — | archive-nas | 계산 결과 | 영구 | 재계산 가능 |
| trend_theme | 테마 추세 스냅샷 | date, at, theme_id | idx_trend_theme | archive-nas | 계산 결과 | 영구 | 재계산 가능 |
| archive_table_log | 표·날짜별 이관 대조 결과 | date, tbl | — | archive-nas, tossdeep | 작업 기록 | 영구 | 보관정책 "NAS 대조 완료" 판정 근거 |
| toss_bars_1d | 토스 일봉(3년) | symbol, date | idx_toss1d_date | tossdeep | 원본 | 영구 | 일봉 장기 원본 |
| toss_index_1m | 토스 지수 1분봉 | date, code, t | — | tossdeep | 원본 | 영구 | 코스피·코스닥 분봉 원본 |
| trend_market_hist | 과거 재계산 시장 추세 | date, at | — | trendhist | 계산 결과 | 영구 | 재계산 가능 |
| trend_theme_hist | 과거 재계산 테마 추세 | date, at, theme_id | idx_trend_theme_hist | trendhist | 계산 결과 | 영구 | 재계산 가능 |
| schema_migrations | 적용한 마이그레이션 | (파일 이름) | — | migrate, nas-md apply | 관리 | 영구 | 신규 md 이름 `nas_md/NNN_*.sql` 도 여기 기록 |

운영 실측(2026-12-21): 20개 표 약 24.89 GiB. `toss_bars_1m` 약 2.435억 행(데이터 19.37 + 인덱스 5.35 GiB, 행당 ~109 B), `toss_bars_1d` 약 272.7만 행(238 MiB), `toss_index_1m` 약 57만 행, `bars_1m` 약 19.1만 행. 3년 백필 35청크 중 12 완료, 완료 예상 2026-12-27(추정). 3년 완료 시 `toss_bars_1m` 70~80 GiB 추정(보고서 추정). NAS 여유 899 GiB.

**STOCK-04 는 위 20개 표를 만들지도, 바꾸지도, 지우지도 않는다.** 읽기만 한다(상태 확인·KRX 달력 씨앗).

## 2. 신규 md_ 표 12개 (소스: `src/stockapp/migrations/nas_md/001_md_core.sql`)

같은 DB `nuni_stock` 에 `md_` 접두로 둔다(사용자 지시). 모두 `ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci`(서버 기본이 utf8 이라 표마다 명시). 적용은 **자동이 아니라** `stockapp nas-md apply --yes`(D-056).

| 표 | 역할 | PK | 보조 인덱스 |
|---|---|---|---|
| md_provider | 공급처(등록부 `provider_registry.PROVIDERS` + 내부 계산 `calc`) | provider_id | — |
| md_series | 지표 사전(표준 ID, 분류, 국가·시장·통화·단위·배수·주기·시간대·달력·가격 기준·음수 허용·우선순위·재수집 가능) | series_id | (category, priority) |
| md_series_source | 지표↔공급처 코드(우선순위, 원 단위, 공급 상태, 검증 상태, 유효 기간) | series_id, provider_id, valid_from | (provider_id, provider_code) |
| md_market_calendar | 시장별 거래일(현지 개장·마감 + UTC 초, 조기 폐장, 휴장 사유, 출처, 검증 상태). `is_open` NULL = 미확인 | market_id, trade_date | — |
| md_daily | 일별 OHLCV(가격 지표). NULL 허용, `quality`, `is_final`, `avail_at`(알 수 있게 된 시각), `revision`, `row_hash`, `run_id` | series_id, provider_id, trade_date, adjust | (trade_date) |
| md_observation | 단일 값 관측(금리·지수값 등 OHLC 없는 지표) | series_id, provider_id, obs_date | (obs_date) |
| md_economic | 경제통계 발표판(ALFRED 방식 realtime_start/end, 첫 발표 여부, 발표 순번, 발표 시각·기준) | series_id, provider_id, period_start, realtime_start | (series_id, realtime_start) |
| md_value_revision | 값이 바뀌기 전 값(JSON 열 대신 TEXT 직렬화) | target, series_id, provider_id, ref_date, sub_key, revision | — |
| md_collection | 수집 실행 기록(대상 기간, 성공·실패·중복·변경 수, 이어받기 위치, 상태) | run_id | (provider_id, series_id, job_kind, state), (started_at) |
| md_gap | 누락 구간(종류, 재수집 가능, 시도 횟수, 상태) | series_id, provider_id, gap_from, gap_kind | (state) |
| md_storage_catalog | 데이터별 저장 위치·원본/임시/캐시·재수집 가능·사용 화면 | dataset_key, store_kind, location | — |
| md_retention | 데이터별 현재·권장 보관정책(`auto_delete` 기본 0, `apply_state`) | dataset_key, policy_kind | — |

향후 단계 표(이번에 만들지 않음, 설계만): `md_flow`(수급, STOCK-10), `md_corporate`(기업 이벤트), `md_event`·`md_event_source`(사건, STOCK-12), `md_feature_daily`(파생 특징, STOCK-10), `md_similarity`(유사 시장, STOCK-11), `md_story`·`md_story_source`(이야기, STOCK-12/13), `md_strategy_feature`(기법 연계, STOCK-14). 모두 같은 규칙(md_ 접두, utf8mb4, 5.6 호환, 추가만)으로 `nas_md/NNN_*.sql` 에 추가한다.

## 3. 관계도(ERD)

```mermaid
erDiagram
  md_provider ||--o{ md_series_source : "제공"
  md_series ||--o{ md_series_source : "코드 매핑"
  md_series ||--o{ md_daily : "일별 OHLCV"
  md_series ||--o{ md_observation : "단일 값"
  md_series ||--o{ md_economic : "발표판"
  md_series }o--|| md_market_calendar : "calendar_id = market_id"
  md_daily ||--o{ md_value_revision : "이전 값"
  md_observation ||--o{ md_value_revision : "이전 값"
  md_economic ||--o{ md_value_revision : "이전 값"
  md_collection ||--o{ md_daily : "run_id"
  md_series ||--o{ md_gap : "누락"
  md_storage_catalog }o--o{ md_retention : "dataset_key"
  trading_days ||--o{ md_market_calendar : "KRX 개장일 씨앗(읽기)"
```

외래 키 제약은 두지 않는다(5.6 + 대량 적재 성능, 기존 표와 같은 방식). 일관성은 앱이 검사한다(`upsert_daily` 는 `md_series` 에 없는 지표를 거부).

## 4. MySQL 5.6 호환 규칙과 확인 결과

| 규칙 | 처리 | 확인 |
|---|---|---|
| JSON 열 금지 | TEXT(`meta`, `old_values`) | `archive.check_mysql56` 정적 검사 + 시험 |
| CTE·윈도우 함수·CHECK 금지 | 쓰지 않음(발표 순번·realtime_end 는 Python 계산) | 정적 검사 |
| 인덱스 키 767바이트(`innodb_large_prefix=0`) | utf8mb4 4바이트 × VARCHAR ≤ 191. 키 열은 VARCHAR(32~120) | 정적 검사 + 5.6.51 실제 생성 |
| 서버 문자셋 utf8(운영 실측) | 표마다 utf8mb4 명시, 연결 charset utf8mb4(`connect_mysql`). 기존 표 변환 안 함 | 시험: 이모지·한글 왕복 |
| sql_mode 비엄격 가능(운영 미확인, 시험 서버는 NO_ENGINE_SUBSTITUTION) | 쓰기 연결마다 `SET SESSION sql_mode='STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION'` + 앱 쪽 길이 검사(조용한 잘림 방지) | 시험: 길이 초과 거부 |
| 문장 시간 제한 없음(5.6) | `timed_query`: 타이머 + 별도 연결 `KILL QUERY` | 시험: SLEEP·BENCHMARK 중단 |
| DDL 암묵적 커밋 | DDL 은 `CREATE TABLE IF NOT EXISTS md_*` 만, 파일 단위 기록·재실행 안전 | 시험: 중간 실패 후 재실행 |
| SSL 꺼짐(운영 실측) | WireGuard 터널 안에서만 접속(기존과 같음) | 운영 |

5.6.30 과 5.6.51 차이: 5.6 계열 안의 버그 수정 판으로 위 규칙에 영향 없는 것으로 보나 **운영 5.6.30 에서 `nas-md plan`·`verify` 로 한 번 더 확인 필요**(U21).

## 5. 시간 기준

- `trade_date`: 현지 거래일. `avail_at`: 값을 알 수 있게 된 UTC 초(과거 재현 시 `avail_at ≤ as_of`). `fetched_at`: 수신 시각. `release_at`: 경제통계 발표 시각(`release_time_basis` 로 공식/추정 구분).
- 달력 `open_at`/`close_at`: `zoneinfo` 로 서머타임 반영 계산(하드코딩 없음). CME 처럼 전날 저녁 개장은 `close ≤ open` 이면 전날 개장으로 계산.
- KRX 달력 씨앗은 NAS `trading_days`(실거래 기록)의 개장일만 넣고 `verify_status='실거래 기록'`. 휴장일은 공식 확인 전이라 넣지 않는다(빈 날 = 미확인).
