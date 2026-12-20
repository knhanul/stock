# 03. 기존 데이터베이스 및 테이블 분석

- 작성: STOCK-01 (2026-12-20). 근거: `src/stockapp/migrations/**`, 각 모듈의 `SCHEMA` 문자열, `archive.py`, `jobs.py`.
- **운영 DB 에는 접근하지 않았다.** 실제 행 수·용량·인덱스 상태·운영 DB 종류는 "운영 확인 필요"로 남긴다.
- 사용자가 화면에서 본 `yahoo.db` 57,699건은 이번 작업환경에 파일이 없어 다시 세지 못했다.

## 1. 데이터베이스 목록

| DB | 종류 | 위치 | 쓰는 프로세스 | 읽는 프로세스 | 스키마 관리 |
|---|---|---|---|---|---|
| `stockapp.db` (Hot) | SQLite WAL (또는 PostgreSQL, `STOCKAPP_DB_BACKEND`) | `<STOCKAPP_DATA_DIR>/stockapp.db` | 수집기, 웹(서비스 상태), 배치 | 웹, 토스 워커(종목 목록만, 읽기 전용) | `migrations/sqlite|postgres` 001~004 + `schema_migrations` |
| `toss.db` | SQLite (WITHOUT ROWID) | `<data_dir>/toss.db` | 토스 워커 | 웹(추세 백테스트·전 종목 거래대금 비교), archive-nas | `live/tossstore.py` `SCHEMA` |
| `quotes.db` | SQLite | `<data_dir>/quotes.db` | 토스 워커 | 웹(읽기 전용) | `live/quotes.py`, `live/trend.py` |
| `toss_deep.db` | SQLite (임시 작업 파일) | `<data_dir>/toss_deep.db` (문서상 `/data/live/toss_deep.db`) | 토스 워커 3년 백필 | DB 보기 | `live/tossdeep.py` |
| `yahoo.db` | SQLite | `<data_dir>/yahoo.db` | 웹(야후 버튼) | 웹 | `yahoo.py` `SCHEMA` |
| `backups/stockapp-*.db` | SQLite 백업 | `<data_dir>/backups/` | backup 작업 | 복원 시 | 체크섬 manifest |
| `nuni_stock` (NAS) | MySQL 5.6.30 | NAS 192.168.0.250:3306 (WireGuard 경유) | archive-nas, 토스 3년 백필, trend-history | DB 보기(읽기 전용) | `migrations/mysql` 001~003 + `schema_migrations` |
| 합성 DB | SQLite | `runs/stockapp/stockapp.db` 등 | 합성 모드 | 합성 모드 | 같은 마이그레이션, `meta.origin='synthetic'` |

운영 Hot DB 가 SQLite 인지 PostgreSQL 인지는 **운영 확인 필요**(compose 예시·문서상 SQLite).

## 2. Hot DB(`stockapp.db`) 테이블

| 표 | 의미 | 주요 컬럼 | PK / FK / 인덱스 | 생성 경로 | 사용 화면 | 주기 | 보관·삭제 | 중복 가능성 | 통합·이전 |
|---|---|---|---|---|---|---|---|---|---|
| `meta` | 출처 잠금 등 키-값 | k, v | PK k | init | 전체 | 1회 | 영구 | 없음 | 유지 |
| `schema_migrations` | 적용 마이그레이션 | — | — | db.migrate | — | 배포 시 | 영구 | 없음 | 유지 |
| `symbols` | 종목 마스터(종류·시장·상장/폐지일·출처) | symbol, name, kind, market, listed_date, delisted_date, origin | PK symbol | sync-master(ka10099) | 전체 | 매 거래일 | 영구(NAS 사본) | 없음 | 표준 종목 마스터의 국내 부분으로 유지. 상장폐지 이력 보강 필요 |
| `themes`, `theme_membership` | 키움 테마·구성(유효기간, known_at) | theme_id, symbol, valid_from, valid_to, known_at | PK (theme_id, symbol, valid_from), FK→themes·symbols | sync-master(ka90001/90002) | 시장·테마·발굴 | 매 거래일 | 영구 | 없음 | 유지 |
| `trading_days` | 국내 거래일·개장/마감 epoch | date, prev_date, open_ts, close_ts | PK date | sync-master, 토스 백필(없는 날만) | 전체 | 매 거래일 | 영구 | 없음 | **국가별 시장 달력으로 일반화 필요**(현재 국내만) |
| `bars_1m` | 국내 종목 1분봉(390칸, avail 포함) | symbol, date, m, o,h,l,c, volume, value, avail, src | PK (symbol,date,m), IDX (date,m) | 수집기 WS·REST, reconcile, backfill | 시장·발굴·관찰·이야기·재생 | 장중 1분 | **OVH 30거래일**, NAS 대조 일치 날만 삭제 | UPSERT 멱등 | 유지(분봉 전용) |
| `index_1m` | 코스피 지수 1분봉(키움 ka20005) | date, m, value, avail | PK (date,m) | 수집기 | 시장 | 1분 | 30거래일, NAS 이관 | 없음 | 유지. 코드 열 없음(코스피 한 개만) |
| `prev_close` | 전일 종가 | symbol, date, close | PK (symbol,date) | sync-master | 등락률 | 매 거래일 | 30거래일 | 없음 | 유지 |
| `feed_gaps` | 수신 공백 | date, symbol, start_m, end_m, kind | IDX date (PK 없음 → SQLite 에서 중복 가능, NAS 는 PK) | 수집기 | 품질·재생 | 발생 시 | 30거래일 | **있음(OVH)** | 유지 |
| `trade_side_1m` | 매수/매도 체결 1분 집계·체결강도 | date, symbol, m, buy_*, sell_*, strength | PK (date,symbol,m) | 수집기 WS 0B | 관찰·지표(exec_strength) | 1분 | 30거래일 | 없음 | 유지 |
| `candidate_snapshots` | 발굴 스냅샷 | date, as_of, filter_hash, payload | PK snap_id, UNIQUE(date,as_of,filter_hash,data_version) | 사용자 | 종목 | 사용자 | 영구(삭제 로직 없음) | 없음 | 유지 |
| `strategies`, `strategy_versions` | 투자기법·불변 버전 | spec(JSON 문자열), spec_hash, status, analysis | PK (strategy_id, version), FK | 사용자·기본 기법 | 연구소·관찰·실험 | 사용자 | 영구 | 없음 | **반드시 보존** |
| `watchlist`, `alerts` | 관찰 목록·로컬 알림 | watch_id, symbol, strategy_id, version / alert_key, state | PK | 사용자·monitor | 관찰 | 사용자·1분 | 영구(삭제 없음) | 반복 억제 | 보존 |
| `experiments`, `batch_runs`, `recorded_signals` | 실험·일괄 검증·재생 기록 | params, result(JSON 문자열), result_hash | PK | 사용자 | 시뮬레이션 | 사용자 | 영구 | 없음 | 보존 |
| `ai_logs` | AI 검증 기록 | kind, verdict, request, response | PK id | ai.py | 운영 | 요청 시 | **삭제 로직 없음** | 없음 | AI 이야기 저장소 설계 시 흡수 검토 |
| `ops_log` | 운영 기록 | kind, detail | PK id | 전체 | 운영 | 수시 | **삭제 로직 없음(무한 증가)** | 없음 | 보관정책 대상 |
| `job_runs` | 배치 실행 이력 | job, triggered_by, status, detail | PK run_id, IDX (job, started_at) | jobs.py | 운영 | 배치마다 | 삭제 없음 | 없음 | **수집 실행 이력 표로 확장 후보** |
| `provider_credentials` | 화면 등록 공급처 키(Fernet 암호문) | provider, field, value, encrypted | PK (provider, field) | 공급처 화면 | 운영 | 사용자 | 영구 | 없음 | **공급처 인증정보 저장소로 재사용**(토스·FRED 추가) |
| `provider_state` | 키 개정 번호·마지막 연결 확인 | provider, revision, check_at, check_json | PK provider | 공급처 화면 | 운영 | 사용자 | 영구 | 없음 | 공급처 상태 표로 확장 |

## 3. 분리 SQLite 파일

| 파일·표 | 의미 | PK / 인덱스 | 생성 | 보관·삭제 | 비고 |
|---|---|---|---|---|---|
| `toss.db` `toss_bars_1m` | 전 종목 1분봉(KRX+NXT, t=봉 끝 분, session) | PK (date,symbol,t) | 토스 워커 | 최근 `toss_keep_1m_days`(30) 거래일. 그 이전은 NAS 대조 일치 후 삭제(표마다 회당 최대 3일) | 거래대금 추정 |
| `toss.db` `toss_bars_5m` | 예전 5분봉 묶기 결과 | PK (date,symbol,t) | `toss_compact_5m`(기본 끔) | — | 현재 신규 생성 안 함 |
| `toss.db` `toss_state`, `toss_meta` | 백필 커서·워커 상태 | PK symbol / k | 워커 | 영구 | 이어받기 |
| `quotes.db` `quotes`, `quotes_meta` | 전 종목 현재가(종목당 1줄)·지수 마지막 값 | PK symbol / k | 워커 1분 | 덮어쓰기 | 시계열 아님 |
| `quotes.db` `trend_ref`, `trend_now`, `trend_market`, `trend_theme` | 장중 추세 | PK 각각 | 워커 | `trend_market/theme` 5거래일, NAS 이관 | |
| `toss_deep.db` `deep_chunks`, `deep_state`, `deep_daily`, `deep_days` + 임시 `toss_bars_1m` | 3년 백필 진행·임시 분봉 | PK | 워커 | NAS 대조 일치한 날만 삭제 | 작업 파일 |
| `yahoo.db` `yahoo_daily` | 원자재 9종 일봉 | PK (symbol, trade_date) | 야후 버튼 sync | **삭제 로직 없음** | open/high/low/close REAL, volume, currency, unit, name, fetched_at |
| `yahoo.db` `yahoo_sync` | 심볼별 마지막 동기화 | PK symbol | 야후 버튼 | 덮어쓰기 | last_status, market_price |

### 3.1 `yahoo.db` 상세 (이전 대상)

```sql
CREATE TABLE yahoo_daily (
  symbol TEXT NOT NULL, trade_date TEXT NOT NULL,
  open REAL, high REAL, low REAL, close REAL NOT NULL, volume INTEGER,
  currency TEXT, unit TEXT, name TEXT, fetched_at INTEGER NOT NULL,
  PRIMARY KEY (symbol, trade_date));
CREATE TABLE yahoo_sync (symbol TEXT PRIMARY KEY, name TEXT, yahoo_name TEXT, currency TEXT, unit TEXT,
  last_synced_at INTEGER, last_period TEXT, last_status TEXT, last_message TEXT, market_price REAL, market_time INTEGER);
```

- `trade_date`: 야후 `timestamp` 를 응답 `meta.exchangeTimezoneName`(없으면 `gmtoffset`, 없으면 UTC) 시간대로 바꾼 날짜(`yahoo.parse_chart`). 거래소 현지 거래일이다(KST 아님).
- 단위: 코드 상수(`COMMODITIES`) — 에너지 USD/배럴·USD/MMBtu, 귀금속 USD/트로이온스, 구리 USD/파운드, **농산물 USd/부셸(센트)**. 값 변환은 하지 않는다(원 단위 그대로 저장).
- 연속 선물(`=F`) 값이며 월물 교체 규칙은 야후 내부 기준(미공개). **2020-04-20 WTI 음수 가격** 가능성이 있으며 `close REAL` 이라 저장은 가능.
- 수정 이력 없음: 다시 받으면 UPSERT 로 덮어쓴다(이전 값 보존 안 됨, `fetched_at` 만 갱신).
- 이전 계획: [design/04-DATABASE-DESIGN.md](../design/04-DATABASE-DESIGN.md) 6절, [analysis/05-REUSE-PLAN.md](05-REUSE-PLAN.md) 4절.

## 4. NAS MySQL(`nuni_stock`) 테이블

| 마이그레이션 | 표 | 의미 | PK·인덱스 |
|---|---|---|---|
| 001 | `symbols`, `themes`, `theme_membership`, `trading_days` | 기준 표 사본(archived_at) | Hot 와 같음 |
| 001 | `bars_1m`, `index_1m`, `prev_close`, `feed_gaps` | 키움 분봉 등 장기 누적 | `bars_1m` PK(symbol,date,m)+IDX(date,m) |
| 001 | `archive_log` | 거래일별 이관 대조값·상태·OVH 삭제 시각 | PK date |
| 002 | `toss_bars_1m` | 토스 1분봉 원본(월 파티션 전환 명령 있음) | PK(date,symbol,t)+IDX(symbol,date) |
| 002 | `toss_bars_5m`, `trade_side_1m`, `trend_market`, `trend_theme` | 확장 이관 | 각 PK + (symbol,date) 인덱스 |
| 002 | `archive_table_log` | 표·날짜별 대조(rows_n, sum_a, sum_b) | PK(date,tbl) |
| 003 | `toss_bars_1d` | 토스 일봉(원가격, prev_c) | PK(symbol,date)+IDX date |
| 003 | `toss_index_1m` | 토스 KOSPI·KOSDAQ 1분봉 | PK(date,code,t) |
| 003 | `trend_market_hist`, `trend_theme_hist` | 추세 재계산(params 구분) | PK |

- 문자셋 `utf8mb4_unicode_ci`, InnoDB. 5.6 제약: JSON·CTE·윈도우 함수·CHECK 미사용, 인덱스 키 767바이트.
- 원본 책임(현재): **NAS 가 분봉·토스 자료의 원본**(문서 "NAS MySQL 이 원본이다", `docs/live/toss.md`). OVH 는 최근분 캐시 역할.
- 운영 확인 필요: 실제 MySQL 버전(문서상 5.6.30), 표별 행 수·용량, 파티션 전환 여부, 디스크 여유, 백업 여부.

## 5. 기존 구조에서 확인된 문제와 개선점

| # | 문제 | 영향 | 개선 방향(설계 문서) |
|---|---|---|---|
| D1 | 매크로·원자재·해외지수·환율·금리·경제통계 **저장 표 없음**(매크로는 조회만, 원자재는 별도 `yahoo.db`) | 장기 축적·분석 불가 | 공통 시계열 표 + 표준 지표 ID (`04-DATABASE-DESIGN`) |
| D2 | `trading_days` 가 국내만, 해외 휴장·서머타임 정보 없음 | 해외 지표 기준 시점 계산 불가 | 시장 달력 표 |
| D3 | 수집 실행 이력이 `job_runs`(배치), `toss_meta`, `toss_deep.db`, `yahoo_sync`, `provider_state` 로 흩어짐 | 대시보드 집계 어려움 | 수집 작업 정의·실행·결과 공통 표(기존 표는 유지, 읽기 집계 뷰 우선) |
| D4 | `ops_log`, `ai_logs`, `job_runs`, `alerts` 삭제 정책 없음 | 장기적으로 Hot DB 증가 | 보관정책(`06-DATA-POLICY`) — 자동 삭제는 기본 꺼짐 |
| D5 | 경제통계 수정 이력·발표 시각 개념 없음 | 과거 재현 정확도 | 관측값 vintage 열 (`04`, `08`) |
| D6 | `yahoo_daily` 덮어쓰기(이전 값 소실 가능) | 수정 감지 불가 | 이전 시 원본 보존 + 값 변경 시 수정 이력 |
| D7 | `feed_gaps` OVH 에 PK 없음 | 중복 행 가능(NAS 는 PK 로 흡수) | 유지(영향 작음), 신규 설계 시 참고 |
| D8 | 상장폐지 종목 이력·수정주가·기업행위 없음 | 생존 편향(기존 문서도 명시) | 3차 데이터(`07-COLLECTION-PLAN`) |
| D9 | 공급처 키 화면 등록 대상 4곳 고정(토스 제외) | 공급처 추가 시 코드 수정 | 공급처 레지스트리 일반화(`03-PROVIDER-MAPPING`) |

## 6. PostgreSQL 도입 여부 검토

> **결정됨(사용자 확정 D-022, 2026-12-20): 안 B 채택** — 신규 금융데이터는 처음부터 PostgreSQL(OVH 컨테이너). 기존 DB 는 유지하고 전체 이전(안 C)은 하지 않는다. 아래의 "A + SQLite `market_data.db`" 권장안은 **기각**됐으며 검토 이력으로만 남긴다. 현재 설계는 [design/04](../design/04-DATABASE-DESIGN.md) 1절.

| 안 | 내용 | 장점 | 단점 |
|---|---|---|---|
| A. 현행 유지(SQLite Hot + 분리 파일 + NAS MySQL) | 신규 매크로 시계열도 SQLite 새 파일(또는 Hot DB 표)로 | 변경 최소, 이미 운영 중, 백업 단순(파일 복사) | 다중 프로세스 쓰기 경합, 파일이 계속 늘어남, 대시보드 교차 집계 불편 |
| B. 신규 금융데이터만 PostgreSQL(OVH Docker) | 기존 Hot DB 유지, 신규 데이터 관리 모듈만 PG | 동시 쓰기·인덱스·파티션·JSONB, 이미 `db.py`·마이그레이션 PG 방언 존재 | 컨테이너·백업 체계 추가, 운영 메모리 사용 |
| C. Hot DB 전체를 PostgreSQL 로 전환 | `STOCKAPP_DB_BACKEND=postgres` | 코드상 이미 지원(서비스 시험 통과) | 기존 운영 데이터 이전 필요, `ops.backup` 이 PG 미지원, 위험 큼 |

**(기각된 당시 권장안)** A 로 시작하되 신규 금융데이터는 별도 SQLite 파일 `market_data.db`(가칭)에 공통 시계열 구조로 두고, 저장소 계층을 `db.Database` 어댑터로 감싸 B 로 옮길 수 있게 만든다.
근거: 1차 핵심 15개 지표 + 2차 지표의 일별 자료는 연 수만 행 수준(`06-DATA-POLICY` 계산)이라 SQLite 로 충분하다. 쓰기 프로세스를 하나(수집 워커)로 두면 경합도 없다. 분봉·틱 규모 확장(3·4차) 때 PG 전환을 다시 판단한다. 최종 결정은 사용자([10-OPEN-ISSUES](../design/10-OPEN-ISSUES.md) Q3).

(참고, 기각안 기준) PG 로 옮길 때의 이전 방법: 같은 마이그레이션의 PG 방언 적용 → 표별 `SELECT` → `COPY`/배치 INSERT → 표별 건수·키 집합 해시·값 합 비교 → 앱 설정 전환 → 일정 기간 SQLite 읽기 전용 보존.
