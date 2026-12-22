# 인수인계 (최신)

- 갱신: 2026-12-21, STOCK-07 종료 시점
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계·운영 문서 순서로 읽는다. 이전 대화 기억에 의존하지 않는다.

## 1. 현재 개발 단계

STOCK-07(금융데이터 자동 수집 및 누락 데이터 자동 복구) **개발 완료(합성 검증 + 시험용 MySQL 5.6.51)**. 운영 서버 접속·운영 인증정보·운영 NAS 쓰기·운영 n8n 등록·운영 자동 수집 활성화·토스 백필 변경·main 병합 없음. STOCK-08 은 사용자 요청 후 시작.

- 브랜치: `claude/project-thread-s7bdbw`(STOCK-06 `9bf2d43` 위). PR·main 병합·배포 없음. 최종 커밋은 이 문서를 포함한 브랜치 최신 커밋(`git log -1`).
- STOCK-06 운영 배포·대량 적재 완료 근거는 찾지 못했다(U38). STOCK-07 배포는 007·008 을 함께 적용할 수 있게 문서화했다.

## 2. 마지막 완료 작업

- 자동 수집 계층 `src/stockapp/autocollect/`: n8n 신호 하나(`/api/internal/jobs/md-auto`, 기존 토큰) → 웹 판단(운영 DB 만, 외부 0·NAS 0) → `bf_*` 대기열 → 수집 워커 `stockapp md-auto worker`(STOCK-06 `Worker` 상속, `md-backfill worker` 대체). 일정 주체는 설정 하나.
- 상태 기반 따라잡기(NAS 최종일 대 기대 최신일), 중첩 조회, 우선순위 5단계(백필 양보, 쉬는 시간은 백필에만), NAS 장애 때 공급처 호출 중지(OVH 임시 적재 0), 오류 14분류·재시도(5분·30분·2시간, `Retry-After` 우선, 인증 오류 보류 → 인증정보 개정 시 해제).
- 누락: NAS `md_gap` 상태 10종, 기대 날짜 대조, 달력 미확인 평일은 '누락 의심', 자동 복구(확정 3회·의심 1회), 무시·해제(운영 DB 메모 → 워커 반영).
- 달력: 시장 11곳 시간대·마감, `zoneinfo` 서머타임, 공식 휴장일 CSV 가져오기(`calendar-import --yes`).
- 시장 이야기 준비 상태(핵심 12지표, 상태 7종) 공통 서비스.
- 화면 `/data/schedule`(자동 수집 관리)·`/data/gaps`(누락 데이터 관리), 보고서 MD·JSON, n8n 가져오기 예시.
- 문서: [stages/STOCK-07](stages/STOCK-07.md), [STOCK-07-DEPLOY](operations/STOCK-07-DEPLOY.md)(그록봇 지시), [STOCK-07-OPERATIONS](operations/STOCK-07-OPERATIONS.md), [AUTO-COLLECTION](operations/AUTO-COLLECTION.md), [GAP-RECOVERY](operations/GAP-RECOVERY.md), [MARKET-CALENDAR](operations/MARKET-CALENDAR.md), [DATA-FRESHNESS](operations/DATA-FRESHNESS.md), [MARKET-STORY-READINESS](operations/MARKET-STORY-READINESS.md), [N8N-AUTO-COLLECTION](operations/N8N-AUTO-COLLECTION.md). 결정 D-101~D-112, 미확인 U35~U38.

## 3. 변경된 파일

- 신규: `src/stockapp/autocollect/`(12개 파일), `src/stockapp/migrations/{sqlite,postgres}/008_autocollect.sql`, `tests/test_stock07_autocollect.py`, `web/src/pages/DataSchedule.tsx`·`DataGaps.tsx`, `web/e2e/stock07.mjs`·`stock07_server.py`, `deploy/n8n/md-auto.workflow.example.json`, 위 문서.
- 수정: `src/stockapp/api.py`(extra_jobs·등록), `backfill/engine.py`(방식 확장·`Retry-After`·쉬는 시간 예외), `extract/model.py`·`extract/adapters.py`(`retry_after`), `settings.py`, `cli.py`, `web/src/App.tsx`·`menu.ts`, 빌드 결과 `src/stockapp/web/static/`, 문서 PROGRESS·ROADMAP·DECISIONS·design/01·design/10.

## 4. DB 변경 사항

- OVH 운영 DB: 마이그레이션 `008_autocollect.sql`(추가만) — `ac_schedule`, `ac_link`, `ac_run`, `ac_gap_note`. 웹 시작 시 자동 적용.
- NAS: 스키마 변경 없음. 쓰기는 워커 실행 시(`md_collection` job_kind `auto`, `md_gap`)와 관리자 `calendar-import --yes` 때만.

## 5. 테스트 결과(2026-12-21, Python 3.13 `/tmp/v`, Node 22, Chromium, docker `mysql:5.6.51 --max-allowed-packet=1048576`)

- `pytest`(STOCKAPP_TEST_MYSQL56 지정, 전체): 656 통과·6 건너뜀·실패 0(최종 코드 기준). 신규 `test_stock07_autocollect.py` 31개.
- `npm run typecheck`·`npm run build` 통과.
- e2e: 신규 `stock07` 27/27, `stock06` 33/33, `stock05a` 33/33, `stock05` 32/32, `stock04` 36/36(MySQL), `stock03a` 29/29, `stock03` 35/35, `run` 32/32, `ux` 138/138, `stock02` 43/44(아래 6절, 이번 변경과 무관함을 확인).
- `test_wide`: 이번 전체 실행에서 통과. 이 변경은 그 시험 대상 코드를 건드리지 않는다(STOCK-05 이후 가끔 일시 실패로 기록된 시험).
- 시험용 MySQL 암호에 흔한 낱말(예: `test`)을 쓰면 `test_stock04_api::test_storage_with_real_mysql56` 의 '암호가 응답에 없음' 검사가 다른 글자에 걸려 실패한다(코드 결함 아님). 고유한 암호를 쓴다.

## 6. 알려진 문제

- `stock02` e2e '관리자 미설정: /ops 오류 상자': 관리자 미설정 서버에서 /ops 의 '데이터 공급처 설정' 칸이 `/api/data/providers` 403 오류 상자를 보인다. 시험은 `#ops-general` 이 뜨자마자 오류 상자를 세므로 요청이 늦게 끝나면 통과하는 경합 시험이다. STOCK-06 기준 커밋 `9bf2d43` 에서 그대로 돌리면 3/3 통과했지만, 같은 커밋에 '4초 기다린 뒤 검사'만 넣으면 같은 실패가 난다 → 기존 화면 동작이고 STOCK-07 변경과 무관(이번 브랜치는 화면 묶음 크기 변화로 3/3 실패). 고치려면 /ops 의 그 칸을 관리자 미설정 때 '설정 필요' 안내로 바꾸거나 시험 기대값을 바꿔야 한다(사용자 판단, 실패 시험은 지우거나 건너뛰지 않았다).
- 공급처 반영 시각·경제통계 발표 지연은 설계 제안(U35·U37). 공식 휴장일 자료 미적재 시 평일 공휴일은 '누락 의심'(U36).
- 이전 U15·U21~U34 그대로.

## 7. 미완료 작업(사용자)

1. 배포 판단([STOCK-07-DEPLOY](operations/STOCK-07-DEPLOY.md)): 웹 교체(007·008 자동), 백필 워커를 `md-auto worker` 로 교체, 수집기·토스 워커 재시작 금지.
2. 이용조건 적용(STOCK-06 절차) → 소수 지표 활성화·관찰 → n8n 워크플로 하나 등록 → 단계별 활성화.
3. 공식 휴장일 CSV(KRX·NYSE 등 2027년) 가져오기 여부 결정(U36).

## 8. 다음 작업: STOCK-08 실시간 데이터 NAS 이관·로컬 정리(요청 받은 뒤)

1. 키움·토스 실시간 자료의 NAS 이관·대조 후 로컬 정리(자동 삭제 기본 꺼짐), 권장 보관 기간(U23) 사용자 결정.
2. 자동 수집 쪽 연결점: `autocollect/readiness.py`(준비 상태·`freshness`)는 실시간 자료를 1단계로 다루지 않는다. 이관 후 `mdquery` 로 화면 연결할 때 준비 상태에 실시간 최신성을 더할 수 있다.
3. `ac_run` 외 운영 DB 표(`bf_event` 등) 정리 정책은 STOCK-08 에서 같이 정한다(지금은 지우지 않음).

## 9. 다음 작업자 주의사항

- 시험·문서는 최소로(CLAUDE.md 테스트·문서 관리). 미룬 시험은 [FINAL-TEST-CHECKLIST](FINAL-TEST-CHECKLIST.md) 에 누적한다.
- 웹은 판단·상태 보기·대기열 등록만. 외부 호출·NAS 쓰기는 워커에서만. 화면·미리보기·판단·탐색 요청은 외부 0·NAS 0(시험·e2e 확인).
- 수집 가능 판정은 여전히 `backfill/policy.collect_permission` 한 곳. 판단 규칙은 `autocollect/planner.plan_link` 한 곳.
- 워커는 하나(같은 잠금). `md-backfill worker` 와 `md-auto worker` 를 동시에 띄우지 않는다(둘째는 종료됨).
- 오류를 추정 값으로 메우지 않는다. 공급처별로 따로 저장한다.

## 10. 확인해야 할 설계 문서

STOCK-08: [design/05](design/05-STORAGE-SYNC.md), [design/06](design/06-DATA-POLICY.md), [operations/STORAGE-POLICY](operations/STORAGE-POLICY.md), [operations/STORAGE-CAPACITY](operations/STORAGE-CAPACITY.md), [operations/NAS-MIGRATION](operations/NAS-MIGRATION.md), [design/10](design/10-OPEN-ISSUES.md) U9·U23.

## 11. 사용자 결정 상태

D-054·D-055 사용자 확정. D-056~D-112 는 개발자 제안(사용자 확인 전). 남은 사용자 결정: 웹 배포·main 병합 시점, 이용조건 적용, 자동 수집 활성화 범위·시점, n8n 등록, 워커 실행 방식(U11·U31), 공식 휴장일 적재(U36), 권장 보관 기간(U23).
