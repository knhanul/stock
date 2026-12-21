# STOCK-04 NAS 중심 통합 금융데이터 저장체계 구축

- 기간: 2026-12-21. 상태: **개발 완료(합성 검증 + 시험용 MySQL 5.6.51 실제 검증)**. 운영 NAS·운영 서버에는 아무것도 실행하지 않았다.
- 브랜치: `claude/project-thread-72kfv8`(STOCK-03A `fa43822` 위). main 병합·배포 없음.
- 설계 변경(사용자 확정, D-054·D-055): 신규 PostgreSQL 보류, NAS MySQL `nuni_stock` 이 금융데이터 통합·장기 원본, OVH SQLite 는 실시간·임시·캐시, 재수집 가능한 자료는 별도 대규모 백업 없이 재수집·재계산으로 복구.
- 상태 표기: 실제 운영 검증 / 합성 검증 / 구현만 완료 / 미구현. 근거: 소스 확인 / 운영 실측(2026-12-21 실사 보고서 2종) / 설계 제안 / 확인 필요.

## 1. 결과 요약

| 영역 | 결과 | 상태 |
|---|---|---|
| 기존 NAS 20개 표 분석·문서화 | [operations/NAS-MARKET-DB](../operations/NAS-MARKET-DB.md) 1절 | 소스 확인 + 운영 실측 |
| 신규 md_ 표 12개(5.6 호환, utf8mb4) | `migrations/nas_md/001_md_core.sql` | 합성 검증 + MySQL 5.6.51 검증 |
| 기준정보(공급처 8, 지표 34, 매핑 46, 저장 위치 21, 보관정책 40, KRX 달력) | `mdcatalog.py`, `nas-md seed` | MySQL 5.6.51 검증(재실행 변경 0) |
| NAS 공통 접근 모듈 | `mdnas.py`(상태·제한시간·재시도·오류 분류·쉬는 시간·묶음 쓰기·수정 이력·발표판·이어받기·누락) | 합성 + MySQL 5.6.51 검증 |
| 실시간·과거 통합 조회 | `mdquery.py`(중복 우선순위, 형성 중 봉, NAS 장애 시 로컬+빠진 구간) | 합성 검증 |
| 저장공간 관리 | `storage.py`(WAL·freelist·보유 날짜·정리 후보·단계·임시 상한), 자동 삭제 없음 | 합성 검증 |
| 관리자 화면 | 저장공간 관리 `/data/storage`(탭 5), 데이터 보관정책 `/data/retention` | 화면 시험 36/36 |
| 시스템 진단 확장 | 저장 요약 구역, MD/JSON 내려받기 `storage`(허용 목록), PostgreSQL "보류" | 합성 검증 |
| 운영 CLI | `stockapp nas-md status|plan|apply --yes|seed [--yes]|verify` | MySQL 5.6.51 검증 |
| 문서 | CLAUDE.md, PROJECT, ARCHITECTURE, ROADMAP, PROGRESS, DECISIONS(D-054~D-063), HANDOFF, design 02·03·04·06·07·10, 신규 operations 4종 | — |

## 2. 기존 NAS 이관 모듈 분석(소스 확인)

- `archive.py`: `NasStore`(mysql/sqlite 모의 방언), `migrate()` 가 `migrations/mysql/001~003` **자동** 적용, `archive_to_nas`(REF 표 + 날짜별 DAY 표 + EXTRA 토스 표, 건수 대조 일치 후 로컬 삭제), `check_mysql56`(정적 검사), 월 파티션(`partition_by_month`, `ensure_month_partitions`).
- `connect_mysql`: PyMySQL, charset utf8mb4, 연결·읽기 제한시간. `nas_config`: `NAS_STOCK_DB_*` 환경변수, 비밀번호는 `Secret` 로 감쌈.
- `cli.py`: `archive-nas`, `nas-migrate`, `nas-partition`. `live/tossdeep.py`: 3년 백필이 NAS 에 직접 적재·대조. `trendhist.py`: 과거 추세 재계산을 NAS `*_hist` 로.
- n8n: `/api/internal/jobs/archive-nas` 로 매일 이관(워크플로 변경 없음).
- 표별 설명·PK·인덱스·생성 경로·보관·재사용 판단: [NAS-MARKET-DB](../operations/NAS-MARKET-DB.md) 1절.

## 3. MySQL 5.6 호환

[NAS-MARKET-DB](../operations/NAS-MARKET-DB.md) 4절. 시험 서버: docker `mysql:5.6.51`(utf8 서버, `NO_ENGINE_SUBSTITUTION`, `innodb_large_prefix=0`) — 운영 5.6.30 이미지는 받을 수 없어(manifest v1) 같은 계열로 대체. 시험 중 발견: 비엄격 sql_mode 에서 VARCHAR 가 조용히 잘림 → 세션 엄격 모드 + 앱 길이 검사(D-059).

## 4. 신규 데이터 모델

[NAS-MARKET-DB](../operations/NAS-MARKET-DB.md) 2·3절(ERD). 향후 표(md_flow·md_corporate·md_event·md_event_source·md_feature_daily·md_similarity·md_story·md_story_source·md_strategy_feature)는 설계만.

## 5. 기준정보(지표 사전)

- 핵심 15개(우선순위 1): IDX.KR.KOSPI, IDX.KR.KOSDAQ, IDX.US.DJI, IDX.US.SPX, IDX.US.COMP, IDX.US.SOX, CMD.WTI, CMD.GOLD, CMD.COPPER, FX.USDKRW, FX.DXY, RATE.US.UST2Y, RATE.US.UST10Y, RATE.KR.KTB3Y, IDX.US.VIX.
- 야후 원자재 9종: WTI·금·구리는 핵심 15개와 **같은 ID**(중복 없음, 기준 = 선물 연속물), 브렌트·천연가스·은·옥수수·대두·밀은 우선순위 2.
- 기존 매크로 지표 재사용: 나스닥100·닛케이·상해종합·항셍·대만가권·DAX·FTSE·엔/달러·위안/달러·미국 30년·실효 연방기금금리(EFFR) 등.
- 분리: 원/달러 시장 환율 `FX.USDKRW` vs 한국은행 매매기준율 `FX.USDKRW.BOK_BASE`, 광의 달러지수 `FX.USD_BROAD` vs `FX.DXY`(D-026, D-058).
- 원본은 코드(`provider_registry` std_id → `mdcatalog`), NAS 는 사본(D-057). 등록부의 std_id 와 사전이 어긋나면 시험이 실패한다.
- **기준정보만 등록된 지표는 화면에서 '기준정보만'**(수집 완료 아님). 공급처 코드가 확인되지 않은 매핑은 `verify_status='코드 미확인'`.

## 6. NAS 공통 접근 모듈(`mdnas.py`)

| 요구 | 구현 |
|---|---|
| 연결 상태·제한시간 | 연결 제한 `STOCKAPP_MD_NAS_CONNECT_TIMEOUT_S`(5), 조회 제한 `…_QUERY_TIMEOUT_S`(10, 타이머 + `KILL QUERY`) |
| 종료 | `try/finally close`, 웹은 확인마다 연결을 열고 닫음(상주 연결 없음) |
| 묶음·트랜잭션 | `executemany` 500행 묶음, 쓰기 함수마다 한 트랜잭션 |
| 중복 방지 | PK 기준 UPSERT(`ON DUPLICATE KEY`), 같은 값은 건너뜀(`row_hash`) |
| 재시도 제한 | 연결·끊김만 `STOCKAPP_MD_NAS_RETRIES`(1)회 |
| 오류 분류 | auth / timeout / disconnected / connect / not_configured / schema / sql / unknown(한국어 이름), 메시지에서 비밀번호·호스트 가림 |
| 메타데이터·스키마 버전 | `status()`(READ ONLY 트랜잭션, information_schema 추정 행 수 — 전체 COUNT 없음), `SCHEMA_VERSION_LATEST` |
| 웹 무관 | 웹 시작 시 NAS 접속 없음. NAS 없이 모든 기존 화면 동작 |

## 7. NAS 장애 처리

연속 2회 실패 → 쉬는 시간 `STOCKAPP_MD_NAS_COOLDOWN_S`(300초) 동안 즉시 거절(화면은 429, 마지막 실패 사유 보존). 마지막 확인·마지막 성공은 운영 DB `meta`(`md.nas.last_check`, `md.nas.last_ok`)에 저장해 화면이 "마지막 성공 기준"으로 보여 줌. 신규 수집 워커용 임시 저장 상한 `STOCKAPP_MD_TEMP_MAX_MB`(512, STOCK-07 에서 사용). 수집 실행은 `md_collection.cursor_pos` 로 이어받기(시험: 연결 끊김 후 재실행 중복 0).

## 8. 실시간·과거 데이터 조회 분리와 통합

- 실시간: 기존 SQLite(`toss.db`, `stockapp.db`) 그대로. 과거: NAS(`toss_bars_1m`, `bars_1m`, `md_*`).
- `mdquery.read_minute_bars`: 로컬과 NAS 를 읽어 `merge`(확정 > 공급처 우선순위 > 개정 > 수신 시각), 충돌 따로 표시, 당일 형성 중 봉은 `is_final=0`. NAS 장애 시 로컬 범위만 + 빠진 평일 구간 표시. 최대 31일.
- 과거 재현: `daily_range(as_of=…)`·`economic_as_of(T)` 는 `avail_at ≤ as_of`·발표판 기준(미래 값 차단).
- 기존 화면은 아직 이 계층을 쓰지 않는다(연결은 STOCK-08, 기존 화면 무변경).

## 9. 저장공간 관리

`storage.local_report`: 파일별 본 파일·WAL·SHM, freelist(재사용 공간), 보유 거래일(건너뛰기 조회), 날짜당 용량(추정), 권장 기준 정리 후보(NAS 대조 완료일만), 단계 60/70/75/80(`STOCKAPP_STORAGE_LEVELS`), 논리 삭제 / SQLite 재사용 / 실제 파일 회수 / WAL 구분. 자동 VACUUM·WAL 삭제·자동 삭제 없음. 다른 서비스 파일은 보지 않음. [STORAGE-CAPACITY](../operations/STORAGE-CAPACITY.md).

## 10. 이용조건 연계

`provider_registry`·`provider_hub`·`provider_terms`·`provider_check_log`·`terms_allow` 그대로. NAS `md_provider.terms_ref` 는 참조 이름만(이용조건 본문·인증정보는 NAS 로 보내지 않음). 야후는 `md_series.purpose` 에 내부 분석 전용 표시, 외부 공개·외부 AI 전송 금지 유지(D-029).

## 11. 관리자 화면

데이터 관리 > 시스템 관리 > **저장공간 관리**(`/data/storage`): 통합 저장 현황 / 금융데이터 보유 현황 / 데이터별 보관정책 / OVH 저장공간 / NAS 연결 상태(지금 확인 버튼). 품질 관리 > **데이터 보관정책**(`/data/retention`, 같은 화면). 관리자만(`STOCKAPP_OPS_ADMIN_SUBS`), 비밀값 없음, 모바일 대응. 시스템 진단에 "저장공간·NAS 금융데이터" 구역과 내려받기 허용 목록 추가.

화면(가짜 자료): [01 통합 저장 현황](../screens/STOCK-04/01-storage-overview.jpg) · [02 보유 현황](../screens/STOCK-04/02-holdings.jpg) · [03 보관정책](../screens/STOCK-04/03-retention.jpg) · [04 OVH 저장공간](../screens/STOCK-04/04-ovh-storage.jpg) · [05 NAS 연결](../screens/STOCK-04/05-nas-connected.jpg) · [06 NAS 미연결](../screens/STOCK-04/06-nas-offline.jpg) · [07 모바일](../screens/STOCK-04/07-mobile.jpg) · [08 NAS 미설정](../screens/STOCK-04/08-nas-not-configured.jpg)

## 12. 백업 정책 변경

D-055. 재수집 가능(시세·지수·환율·금리·원자재·재계산 가능한 파생)은 NAS 원본 + 재수집으로 복구, OVH 에 대규모 복제 없음. 재수집 어려움(체결 집계, AI 생성물, 발표 당시 경제통계 일부, 수집 기록)은 `md_storage_catalog` 에 표시 — 이 자료의 NAS 자체 백업 여부는 **확인 필요(U9)**. 기존 운영 DB 백업(`stockapp.db`)·`yahoo.db` 보존은 그대로.

## 13. 마이그레이션 도구

[NAS-MIGRATION](../operations/NAS-MIGRATION.md). 별도 폴더·명시 적용·추가만·멱등·재실행 가능·미리 보기(plan, seed 미리 보기)·검증(verify). 웹 시작 시 적용하지 않음(D-056).

## 14. 운영 호환성(운영 실측 기준: 웹 `072dfd0`, 수집기 `ca3aa76`, 토스 워커 `e22a62b`)

| 항목 | 영향 |
|---|---|
| `src/stockapp/live/`·`archive.py`·SQLite/PG 마이그레이션 | **변경 없음** → 수집기·토스 워커·archive-nas·3년 백필 동작 동일 |
| NAS 자동 마이그레이션 | 기존 001~003 그대로. md 표는 자동 적용 안 됨 |
| 웹만 배포 | 가능. 새 화면은 NAS 확인 전까지 "확인 안 함"·"기준정보만" 표시 |
| 새 환경변수(모두 선택, 기본값 있음) | `STOCKAPP_MD_NAS_ENABLED`(1), `STOCKAPP_MD_NAS_CONNECT_TIMEOUT_S`(5), `STOCKAPP_MD_NAS_QUERY_TIMEOUT_S`(10), `STOCKAPP_MD_NAS_COOLDOWN_S`(300), `STOCKAPP_MD_NAS_RETRIES`(1), `STOCKAPP_MD_TEMP_MAX_MB`(512), `STOCKAPP_STORAGE_LEVELS`(60,70,75,80) |
| 패키지 | 추가 없음(PyMySQL 은 기존 `nas` 선택 의존성, 운영 이미지 1.2.4 실측) |
| 등록부 std_id 변경 | `ecos_usdkrw` 의 std_id 가 `FX.USDKRW` → `FX.USDKRW.BOK_BASE`(표시용 ID, 저장 데이터 없음). 야후 6종·기존 매크로 항목에 std_id 추가 |
| 워커 이미지 통일 | 하지 않음(사용자 지시: 무조건 통일 금지). 백필 완료 후 별도 판단 |

## 15. 시험(2026-12-21, Python 3.13 `/tmp/v`, Node 22, Chromium, docker mysql:5.6.51)

- `pytest` 전체(MySQL 미지정): 469 통과, 22 건너뜀(MySQL·psycopg 전용), 실패 0. 전체(MySQL 5.6.51 지정 `STOCKAPP_TEST_MYSQL56=127.0.0.1:33306:root:…`): **486 통과**, 6 건너뜀(psycopg 3, SQLite 매개변수의 MySQL 전용 3), 실패 0.
- 신규 `tests/test_stock04_md.py`(SQLite 모의·MySQL 5.6 양쪽 매개변수): 스키마 정적 검사·추가만·자동 적용 안 됨·재적용·중간 실패 재개·비 md 문장 거부·핵심 15·야후 중복 없음·등록부 일치·seed 멱등/미리 보기/사용자 값 보존·길이 거부·KRX 달력·서머타임·NULL/음수/개정·as_of·관측·발표판·이어받기·누락·오류 분류·쉬는 시간·비밀 미노출·KILL QUERY 제한시간·연결 끊김 재실행 중복 0·utf8mb4 이모지·WAL/freelist·정리 후보·단계·병합.
- 신규 `tests/test_stock04_api.py`: 권한(비로그인 401·회원 403·관리자 미설정 차단·영역 꺼짐 404), NAS 미설정·접속 실패·쉬는 시간 429·비밀 미노출·진단 내려받기, MySQL 5.6 실제 연결.
- 기존 시험 수정 2건(기대값 변경, 건너뛰기·삭제 없음): `test_stock03a_sysdiag`(PostgreSQL 신규 DB 상태 "보류", 진단 Markdown 절 번호), `test_archive_nas`(외부 MySQL 사용 시 DB 이름을 `DATABASE()` 로).
- 화면: `npm run typecheck`·`npm run build` 통과. e2e 신규 `stock04.mjs` 36/36, 기존 `run` 32/32·`ux` 138/138·`stock02` 44/44·`stock03` 35/35·`stock03a` 29/29.

## 16. 로컬 보관 기간 분석

[STORAGE-POLICY](../operations/STORAGE-POLICY.md) 3절. 요약: 5거래일로 줄이면 오늘의 시장 추세 점수(직전 20거래일 기준표)와 추세 백테스트가 동작하지 않고, 기법 평가 상대 거래량(직전 5일 + 당일)도 판정 보류가 생긴다. 권장 토스 21·키움 20거래일(미적용).

## 17. 변경 파일

신규: `src/stockapp/{mdcatalog,mdnas,mdquery,storage}.py`, `src/stockapp/migrations/nas_md/001_md_core.sql`, `web/src/pages/DataStorage.tsx`, `tests/test_stock04_{md,api}.py`, `web/e2e/stock04.mjs`, `web/e2e/stock04_prep.py`, 문서(operations 4종, 이 문서, screens/STOCK-04).
수정: `api.py`(저장공간 API·진단 연결), `cli.py`(nas-md), `settings.py`(선택 설정 7개), `sysdiag.py`(PG 보류·저장 요약·내려받기), `provider_registry.py`(std_id), `web/src/{App.tsx,menu.ts,ui.tsx,styles.css}`, 빌드 결과 `src/stockapp/web/static`, `tests/{mysqltemp.py,test_archive_nas.py,test_stock03a_sysdiag.py}`, `web/e2e/stock03_server.py`(시험용 NAS 환경변수 전달).

## 18. 미확인·다음 단계

- U21(신규): 운영 5.6.30 에서 `nas-md plan`·`verify` 결과(시험은 5.6.51). U9: NAS 자체 백업. U19: 운영 실측으로 마운트 불일치 **없음** 확인(예시 파일만 다름) → 해소. U20: 배포 여부.
- 하지 않은 것(지시 23절): 신규 PG 설치·컨테이너·드라이버, 운영 SQLite 이전, 운영 NAS 변경 실행, 데이터 삭제, 백필 중단, 재시작·설정 변경, 대량 수집·스케줄, n8n 변경, 대규모 백업, 배포, main 병합.
- 다음: STOCK-05 공급처별 추출 검증(사용자 요청 후).
