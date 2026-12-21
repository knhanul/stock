# STOCK-07 금융데이터 자동 수집 및 누락 데이터 자동 복구

- 상태: **개발 완료(합성 검증 + 시험용 MySQL 5.6.51, `max_allowed_packet` 1MiB)** 2026-12-21. 운영 배포·운영 NAS 쓰기·운영 n8n 등록·운영 자동 수집 활성화 없음.
- 브랜치: `claude/project-thread-s7bdbw`(STOCK-06 `9bf2d43` = `claude/project-thread-ozqchx` 최신 위). main 병합·PR 없음.
- 근거 표기: [구현] 소스·시험으로 확인, [공식] 공식 문서 확인(출처·확인일), [제안] 설계 제안(운영 관측으로 조정), [확인 필요] 미확인.
- 함께 읽기: [AUTO-COLLECTION](../operations/AUTO-COLLECTION.md), [GAP-RECOVERY](../operations/GAP-RECOVERY.md), [MARKET-CALENDAR](../operations/MARKET-CALENDAR.md), [DATA-FRESHNESS](../operations/DATA-FRESHNESS.md), [MARKET-STORY-READINESS](../operations/MARKET-STORY-READINESS.md), [N8N-AUTO-COLLECTION](../operations/N8N-AUTO-COLLECTION.md), [STOCK-07-DEPLOY](../operations/STOCK-07-DEPLOY.md), [STOCK-07-OPERATIONS](../operations/STOCK-07-OPERATIONS.md).

## 1. 선행 확인

- STOCK-06 최신 커밋 `9bf2d43` 이 작업 브랜치에 들어 있음을 확인했다(작업 브랜치를 그 커밋으로 fast-forward, 조상 관계 확인). main 은 STOCK-03 `072dfd0` 이후 갱신 기록이 없다.
- **STOCK-06 운영 배포·대량 적재 완료 근거 없음.** 저장소·프로젝트 기록에 STOCK-06 배포 보고서가 없다. 따라서 이 단계는 "NAS 에 과거 이력이 아직 없을 수 있다"를 전제로 만들었다(자료가 없으면 최근 `initial_days`(기본 31일)만 받고, 긴 과거는 STOCK-06 백필 몫).
- 사전 커밋되지 않은 사용자 변경 없음.

## 2. 구조 [구현]

```
n8n(15분, 신호 하나) ──POST /api/internal/jobs/md-auto (X-Internal-Token, 기존 경로)──▶ 웹: tick
      tick = 운영 DB 만 읽고 "지금 받아야 할 지표" 계산 → bf_job/bf_task 대기열에 넣기만 (외부 호출 0, NAS 0)
수집 워커 stockapp md-auto worker (STOCK-06 Worker 상속, 같은 잠금 → 워커 하나)
      대기열 처리: 공급처 조회(허용 목록) → NAS md_* 멱등 UPSERT(1MiB 묶음) → 행 해시 검증 → md_collection
      마무리: 최근 lookback 구간 누락 탐색(md_gap) → 열린 누락 즉시 재수신(최대 10개) → 결과 요약을 운영 DB meta 로
화면 /data/schedule · /data/gaps : 운영 DB 만 읽음(외부 0, NAS 0)
```

- STOCK-06 엔진을 그대로 쓴다: 구간 처리·이어받기(`cursor_from` + `md_collection`)·NAS 대기(`waiting_nas`)·재시도·품질 검사·이용조건(`policy.collect_permission`)·하루 상한·조용한 시간. 새로 만든 것은 "언제·무엇을 받을지"(planner)와 "끝난 뒤 누락 확인"(gaps)뿐이다.
- 일정 주체는 하나: 설정 `STOCKAPP_MD_AUTO_SCHEDULER=n8n`(기본, 워커는 신호를 만들지 않음) 또는 `worker`(워커가 `tick_min` 마다 스스로 판단, n8n 신호는 무시하고 `skipped:"scheduler"`).
- **상태 기반 따라잡기**: 판단은 "NAS 최종일(운영 DB 기록) 대 지금 받을 수 있어야 하는 날(달력 + 공개 지연)"의 비교다. 신호를 몇 번 놓쳤는지와 무관하게, 다음 신호 한 번이 빠진 기간 전체(상한 `max_catchup_days`)를 계획한다.

## 3. 구현 내용

### 3.1 패키지 `src/stockapp/autocollect/` [구현]

| 파일 | 역할 |
|---|---|
| `markets.py` | 시장 11곳(KRX·NYSE·미국채·JPX·SSE·HKEX·TWSE·LSE·XETRA·CME·외환) 시간대·정규장 마감, `Calendar`(NAS 달력 요약), 공개 시각 `avail_ts`, 기대 최신일 `expected_latest`, 서머타임은 `zoneinfo` |
| `rules.py` | 데이터 유형 A~G, 주기 방식 4종, 핵심 12지표, 우선순위 5단계, 재시도 간격, 연결별 기본 일정 `defaults`, 관리자 변경 검사 `validate`, 오류 14분류 `classify_error` |
| `state.py` | 운영 DB 상태(`ac_*` 표, meta 요약, tick 잠금은 `bf_lock` 재사용) |
| `planner.py` | 연결 하나의 판정(꺼짐·이용조건·일시정지·진행 중·보류·재시도 대기·상한·지금 수집·발표 대기·휴장·최신)과 수집 기간 계산 |
| `service.py` | 화면·CLI·n8n 공통 서비스(`overview`·`tick`·`reconcile`·활성화·일정 변경·복원·즉시 수집·실패 재수집·일시정지·미리보기·보고서) |
| `worker.py` | `AutoWorker`: 방식 `auto`·`repair`·`scan` 추가, 끝난 뒤 누락 탐색·복구, 백필 양보, 달력 요약 갱신 |
| `gaps.py`·`gap_service.py` | 누락 탐색(NAS 만 읽음)·기록(`md_gap`)·상태 10종, 누락 화면 서비스 |
| `readiness.py` | 시장 이야기 준비 상태(핵심 12지표, AI 생성 없음) |
| `routes.py`·`cli.py` | 관리자 API·내부 신호 등록, CLI `stockapp md-auto` |

### 3.2 기존 파일 수정(작게) [구현]

- `backfill/engine.py`: 방식 목록을 클래스 속성으로(하위 클래스 확장), `_dispatch`·`_job_kind` 분리, 호출 제한 시 공급처 `Retry-After` 우선(상한 600초). 동작 변화 없음(STOCK-06 시험 통과).
- `extract/model.py`·`extract/adapters.py`: `ExtractError.retry_after`, 429 응답의 `Retry-After` 헤더 읽기.
- `api.py`: `app.state.extra_jobs`(신규 모듈이 기존 `/api/internal/jobs/<job>` 토큰 검사 그대로 작업 등록), `STOCKAPP_MD_AUTO_ENABLED` 일 때만 자동 수집 경로 등록. 기존 작업·잠금·`job_runs` 는 그대로.
- `settings.py`·`cli.py`: 설정 4개, `stockapp md-auto` 명령.
- 기존 모듈은 `autocollect` 에 의존하지 않는다(api 등록부만 예외, 설정으로 끔).

### 3.3 화면 [구현]

- `/data/schedule` 자동 수집 관리(메뉴 데이터 관리 > 수집 관리, 기존 '준비 중' 항목 `/data/schedules` 를 실제 화면으로, 예전 주소는 새 주소로 이동): 요약 10칸, '오늘의 시장 이야기 준비 현황', 관리(전체 활성화·전체 일시정지/재개·선택 활성화/중지·공급처별·분류별 일괄·시간/주기 변경·즉시 수집·실패 다시 수집·계획 미리보기·지금 판단 실행·기본 설정 복원), 목록 13열(+선택), 상세(설정·최근 기록), 최근 실행 신호, 보고서(MD·JSON)·시장 달력.
- `/data/gaps` 누락 데이터 관리: 요약 8칸, 탐색(전체·선택·기간)·선택 재수집·자동 복구 켜기/끄기·무시(사유 필수)/해제, 목록 11열, 처리 기록, 최근 작업.
- 두 화면 모두 관리자 전용(`STOCKAPP_OPS_ADMIN_SUBS`), 화면 열기·계획·판단·탐색 요청은 외부 호출 0·NAS 0(e2e 확인).

### 3.4 CLI `stockapp md-auto` [구현]

`worker`(수집 워커, `md-backfill worker` 를 대체·같은 잠금) · `status` · `due`(지금 수집 대상) · `plan`(전체 판정) · `tick [--dry-run]` · `run --links|--provider|--series`(즉시) · `gaps-scan` · `gaps-repair` · `pause`·`resume` · `enable`·`disable` · `report --period --format --out` · `readiness` · `calendar-show` · `calendar-import --market --file --source [--yes]` · `calendar-refresh`. 특정 공급처·지표·분류는 `--provider`·`--series`·`--links`·`--group`.

### 3.5 설정(모두 선택) [구현]

| 환경변수 | 기본 | 뜻 |
|---|---|---|
| `STOCKAPP_MD_AUTO_ENABLED` | `1` | 0 이면 자동 수집 화면·API·내부 신호 등록 안 함 |
| `STOCKAPP_MD_AUTO_SCHEDULER` | `n8n` | 일정 주체(`n8n` 또는 `worker`) — 하나만 |
| `STOCKAPP_MD_AUTO_TICK_MIN` | `15` | 판단 간격(분). 신호 끊김 경고는 이 값 × 3 |
| `STOCKAPP_MD_AUTO_LOG_DAYS` | `45` | `ac_run`(실행 신호 기록) 보관 일수(최소 7). 다른 표는 지우지 않음 |

### 3.6 운영 DB(OVH) 마이그레이션 008, 추가만 [구현]

`ac_schedule`(관리자가 바꾼 항목만), `ac_link`(연결별 마지막 시도·성공·실패 분류·재시도 예정·보류), `ac_run`(실행 신호 기록), `ac_gap_note`(무시·해제·재시도 초기화 메모 → 워커가 NAS 에 반영). 모두 작은 표(연결 77개 단위). 시세 값은 OVH 에 저장하지 않는다.

### 3.7 NAS [구현]

**스키마 변경 없음.** 기존 `md_daily`·`md_observation`·`md_economic`·`md_collection`(job_kind `auto`)·`md_gap`(state 값에 `provider_absent`·`limited`·`review`·`ignored` 문자열 사용, 열 변경 없음)·`md_market_calendar`(관리자 CSV 가져오기 때만 쓰기).

## 4. 장애 시나리오별 동작 [구현, 시험 이름은 5절]

| 상황 | 동작 |
|---|---|
| OVH(웹·워커) 3일 중단 | 다시 뜬 뒤 첫 판단에서 NAS 최종일 − 중첩일부터 기대 최신일까지 한 번에 계획 → 구간 처리. 중복 0(멱등) |
| NAS 7일 중단 | 워커는 연결 실패 시 task 를 'NAS 대기'로 두고 **공급처를 호출하지 않는다**(받아도 둘 곳이 없으므로 OVH 임시 적재 없음). 판단은 계속하되 같은 연결의 진행 중 task 가 있으면 새로 넣지 않음. NAS 복구 후 이어받기 |
| 인터넷 끊김·공급처 장애 | 오류 분류 `network`·`provider_server` → 5분·30분·2시간 재시도 → 다음 주기 |
| 호출 한도 | `rate_limit`, 공급처 `Retry-After` 우선(상한 600초), 하루 상한(STOCK-06 `PROFILES`)은 다음 날 이어받기 |
| 인증 만료 | `auth_expired` — 무한 재시도 안 함, 7일 보류. 관리자가 인증정보를 고치면(`provider_state.revision` 변화) 다음 판단에서 바로 재시도 |
| n8n 미실행 | 화면 경고 '신호 끊김'. 신호가 돌아오면 상태 기반으로 빠진 기간 전체를 따라잡음 |
| 수집 중 프로세스 종료 | STOCK-06 이어받기(마지막 성공 구간 다음부터), 잠금 180초 뒤 넘겨받기 |
| 일시정지 후 재개 | 전체 일시정지는 새 대기열을 만들지 않고 대기 중 auto 작업도 멈춤. 재개 후 첫 판단이 빠진 기간을 계획 |
| n8n 중복 신호·수동/자동 충돌 | tick 잠금(`md-auto-tick`) + 연결 단위 중복 작업 금지(`create_job`). 두 번째 신호는 `skipped:"busy"` 또는 '진행 중 작업 있음' |
| 백필과 증분 충돌 | 같은 연결에 진행 중 작업이 있으면 새 작업 안 만듦. 서로 다른 연결이면 우선순위(누락·최근 −40~−20 < 백필 1~3)로 auto 먼저, 백필 task 는 더 급한 auto 가 대기 중이면 구간 사이에서 양보(일시정지 → 다음 차례에 이어받기) |

긴 누락은 STOCK-06 구간 크기(공급처별)로 잘게 나눠 처리하고, 한 번에 `max_catchup_days`(기본 400일) 넘게 계획하지 않는다(넘는 부분은 다음 판단·백필 몫, 화면에 표시).

## 5. 시험 결과(2026-12-21, Python 3.13, Node 22, Chromium, docker `mysql:5.6.51 --max-allowed-packet=1048576`)

- 신규 `tests/test_stock07_autocollect.py` 31개(모의 NAS + MySQL 5.6 변형) 통과. 지시서 17절 대응:

| 지시 | 시험 |
|---|---|
| 계획 외부 호출 0 | `test_overview_preview_no_external_no_nas_and_disabled_by_default`, `test_gap_scan_request_makes_no_external_calls` |
| 증분·반복·3일 서버 중단 | `test_incremental_collect_repeat_and_catchup_after_3day_outage`(중첩 시작일, 수정 이력, 반복 rows_new 0) |
| 중간 누락 | `test_mid_gap_found_and_repaired_with_calendar_holiday_not_gap`(휴장일은 누락 아님), `test_suspect_gap_without_calendar_repaired_once_then_absent` |
| 7일 NAS 중단 | `test_nas_outage_7days_waits_then_resumes_without_duplicates` |
| 공급처 장애·호출 제한 | `test_provider_failure_retry_schedule_then_recovers`, `test_error_classes_and_retry_after` |
| 인증 만료 | `test_auth_expired_not_retried_until_credentials_change` |
| 프로세스 종료·중복 스케줄·수동/자동 충돌 | `test_process_killed_mid_task_resumes_and_duplicate_signals` |
| 백필 충돌·우선순위 | `test_backfill_and_auto_do_not_collide_and_auto_goes_first` |
| 휴장일·DST·국가별 휴장 | `test_us_dst_and_market_timezones`, `test_different_holidays_kr_closed_us_open` |
| 경제지표 지연·수정 | `test_economic_release_lag_no_repeated_calls_and_revision_overlap` |
| 자동 수집 미허용 차단 | `test_enable_all_never_forces_unconfirmed_terms` |
| 관리자 권한·내부 신호 | `test_admin_only_and_not_configured`, `test_internal_signal_token_and_single_scheduler` |
| MySQL 5.6·1MiB | NAS 를 쓰는 시험의 MySQL 변형(`STOCKAPP_TEST_MYSQL56`, 서버 `--max-allowed-packet=1048576`) |
| 그 밖 | `test_readiness_partial_data_never_raises`, `test_schedule_edit_validation_and_restore`, `test_cli_md_auto`, `test_migration_008_additive` |

- 전체 pytest(MySQL 지정): 656 통과·6 건너뜀·실패 0. 기존 e2e 회귀 결과·stock02 기존 실패 분석은 [HANDOFF](../HANDOFF.md) 5·6절.
- e2e 신규 `web/e2e/stock07.mjs` 27/27: 요약·열 구성, 화면 열기·미리보기·활성화·판단·누락 탐색 외부 호출 0, 전체 활성화가 미확인 이용조건을 켜지 않음, 판단 → 워커 수신 → 최종 정상 수집 기록, 재판단 시 새 대기열 0, 보고서 비밀값 없음, 예전 주소 이동, 내부 신호 토큰 필요, 회원 403, 모바일 가로 넘침 없음.
- e2e 중 찾은 화면 결함 1건 수정: '지금 판단 실행' 결과의 `skipped` 가 배열일 때도 '건너뜀'으로 표시하던 문제. 누락 탐색 끝을 기대 최신일까지로 제한(공개 전 날짜를 '누락 의심'으로 세던 문제) — 시험 추가.

## 6. 남은 문제·확인 필요

- 공급처별 반영 시각(FRED 17:30 NY 다음 영업일, ECOS 18:00, 공공데이터 다음 영업일 13:00, 한투 마감 + 60/90분)은 [제안]. 운영 관측으로 조정(U35).
- 해외 거래소 공식 휴장일 자료는 자동으로 받지 않는다. 관리자가 공식 페이지를 보고 CSV 로 가져온다(`calendar-import`). 가져오기 전에는 평일 빈 날이 '누락 의심'(확정 아님)(U36).
- 경제통계 발표 지연일(`RELEASE_LAG`)은 보수적 [제안]. 공식 발표 일정 자동 연동 없음(관리자가 `release_dates` 입력 가능)(U37).
- n8n 운영 등록·워커 컨테이너 방식은 그록봇 몫([STOCK-07-DEPLOY](../operations/STOCK-07-DEPLOY.md)). STOCK-06 의 U31·U32 그대로.
- '2주 무인 운영 누락 0 또는 원인 표시'(ROADMAP 완료 기준)는 운영 확인 필요.
