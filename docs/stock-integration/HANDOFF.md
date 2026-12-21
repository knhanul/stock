# 인수인계 (최신)

- 갱신: 2026-12-21, STOCK-06 종료 시점
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계·운영 문서 순서로 읽는다. 이전 대화 기억에 의존하지 않는다.

## 1. 현재 개발 단계

STOCK-06(금융데이터 과거 이력 일괄 수집 및 NAS 통합 적재) **개발 완료(합성 검증)**. 운영 서버 접속·운영 인증정보·운영 NAS 쓰기·실제 과거 데이터 대량 수집·자동 일정 등록·토스 백필 변경·main 병합 없음. STOCK-07 은 사용자 요청 후 시작.

- 브랜치: `claude/project-thread-ozqchx`(운영 배포된 STOCK-05A `ded3152` 위). PR·main 병합·배포 없음. 최종 커밋은 이 문서를 포함한 브랜치 최신 커밋(`git log -1`).
- 운영 보고서 묶음 STOCK-05A-ALL-REPORTS 원본은 저장소에 커밋하지 않았다. 필요한 사실은 [stages/STOCK-06](stages/STOCK-06.md) 1절에 요약(62·77·74 차이 설명 포함).

## 2. 마지막 완료 작업

- 이용조건 관리 보완(`/data/providers` > 이용조건): 8항목(내부 웹서비스 표시 추가), 상태 허용/조건부 허용/금지/운영 정책상 금지/미확인, 확인 URL·확인일·근거·제한 사항·관리자 메모, 공급처 기본값 + 지표별 예외, 일괄 변경, 미리보기(token) → 적용, 그록봇 조사 후보(자동 적용 안 함), VIXCLS·BAMLH0A0HYM2 개별 검토, 야후 외부 공개·AI 전송 금지 고정. 새 표 `provider_terms_detail`.
- 과거 데이터 수집 화면 `/data/backfill`(연결 77줄 단위): 요약·필터·대상 표·기간/방식 선택·계획 미리보기(외부 호출 0)·작업 목록·일시정지/이어받기/중지/실패만 다시·상세(NAS 집계·페이지·차트·누락·수정 이력)·야후 이관 카드.
- 수집 엔진 `src/stockapp/backfill/`: 별도 워커 프로세스(`stockapp md-backfill worker`), 작업 큐는 운영 DB `bf_*` 표(Redis/MQ 없음), 공급처별 구간(최신→과거)·간격·하루 상한·조용한 시간, 빈 구간 연속으로 제공 범위 끝 판정, 구간마다 NAS 트랜잭션·건수/해시 확인·기록, NAS 끊김 시 'NAS 대기' 후 재연결 이어받기, 재시작 복구, 워커 잠금 1개.
- NAS 적재: 기존 `md_daily`·`md_observation`·`md_economic`·`md_collection`·`md_gap`·`md_value_revision` 에 `mdnas.upsert_*`(1MiB 묶음). NAS 스키마 변경 없음. FRED 는 ALFRED 발표판, ECOS 는 수신 스냅샷(snapshot_guard).
- 야후 `yahoo.db`(읽기 전용) → NAS 이관 미리보기·실행·검증(이용조건 장기 저장이 허용·조건부일 때만).
- 문서: [stages/STOCK-06](stages/STOCK-06.md), [STOCK-06-DEPLOY](operations/STOCK-06-DEPLOY.md)(그록봇 지시), [STOCK-06-OPERATIONS](operations/STOCK-06-OPERATIONS.md), [BACKFILL-GUIDE](operations/BACKFILL-GUIDE.md), [DATA-QUALITY](operations/DATA-QUALITY.md), [DATA-STORAGE-MAPPING](operations/DATA-STORAGE-MAPPING.md). 결정 D-087~D-100, 미확인 U31~U34.

## 3. 변경된 파일

[stages/STOCK-06.md](stages/STOCK-06.md) 5절.

## 4. DB 변경 사항

- OVH 운영 DB: 마이그레이션 `007_backfill.sql`(추가만) — `provider_terms_detail`, `bf_job`, `bf_task`, `bf_event`, `bf_lock`. 웹 시작 시 자동 적용.
- NAS: 스키마 변경 없음. 쓰기는 워커 실행 시에만(`md_collection` job_kind `backfill`/`yahoo_migrate`). 웹은 NAS 에 쓰지 않는다.

## 5. 테스트 결과(2026-12-21, Python 3.13 `/tmp/v`, Node 22, Chromium, docker `mysql:5.6.51 --max-allowed-packet=1048576`)

- `pytest`(STOCKAPP_TEST_MYSQL56 지정, 전체): 642 수집·638 통과·4 건너뜀·실패 0.
- 신규 `tests/test_stock06_backfill.py` 44개(모의 NAS 28 + MySQL 5.6 16) 통과.
- `npm run typecheck`·`npm run build` 통과.
- e2e: 신규 `stock06` 33/33, `run` 32/32, `ux` 138/138, `stock03` 35/35(조건부 허용 제한 사항 입력 추가), `stock03a` 29/29, `stock04` 36/36(MySQL), `stock05` 32/32, `stock05a` 33/33, `stock02` 43/44 — '관리자 미설정 /ops 오류 상자' 실패는 기준 커밋 `ded3152` 에서도 같게 재현되는 기존 문제(이번 변경과 무관, 아래 6절).

## 6. 알려진 문제

- `stock02` e2e '관리자 미설정: /ops 오류 상자': 관리자 미설정 서버에서 /ops 의 '데이터 공급처 설정' 칸이 `/api/data/providers` 403 오류 상자를 보여 실패. STOCK-05A 기준에서도 재현. 시험 기대값 또는 화면 처리 정리가 필요(사용자 판단).
- READY 0 은 이용조건 장기 저장 허용 기록이 없기 때문(의도된 규칙). 이용조건 후보 미리보기 → 적용해야 수집 대상이 생긴다.
- U31(워커 실행 방식·NAS 경로), U32(워커의 한투 토큰 발급), U33(구간 크기·하루 상한 조정), U34(FRED ALFRED 행 수) 확인 필요. 이전 U15·U21~U30 그대로.

## 7. 미완료 작업(사용자)

1. 웹 배포 판단([STOCK-06-DEPLOY](operations/STOCK-06-DEPLOY.md)): 웹 교체(마이그레이션 007 자동), 수집기·토스 워커 재시작 금지.
2. 이용조건: 그록봇 조사 후보를 미리보기로 확인 후 적용(공급처 기본값 → 지표별 예외, VIXCLS·BAMLH0A0HYM2 개별 결정, 야후 장기 저장 결정).
3. 소량 표본 수집(배포 문서 절차, 공급처별 1~2개 지표·짧은 기간) → 건수·품질 확인 → 공급처별 구간·상한 조정.
4. 토스 3년 백필 완료(12/27 전후 예상) 뒤 P1 → P2 → P3 순서로 장기 수집.

## 8. 다음 작업: STOCK-07 자동 수집·누락 검사·재수집(요청 받은 뒤)

1. STOCK-06 워커(`backfill/engine.py`)와 `bf_*` 큐를 일별 증분 수집의 실행 틀로 재사용(일정 주체는 하나: n8n 또는 워커).
2. 누락 구간(`md_gap`, KRX 달력) 자동 재수집, 디스크 단계·임시 상한 준수.

## 9. 다음 작업자 주의사항

- 웹은 작업 등록·상태 보기만. 외부 호출·NAS 쓰기는 워커에서만. 화면 열기·조건 변경·계획 미리보기는 외부 호출 0·NAS 0(e2e 확인).
- 수집 가능 판정은 `backfill/policy.collect_permission` 한 곳(이용조건 지표별 예외 → 공급처 기본값, 자동 수집과 장기 저장을 따로 봄). 대기 중 이용조건이 바뀌면 실행 직전에 다시 확인.
- 공급처별로 따로 저장(같은 지표라도 덮어쓰지 않음, D-082). 오류를 추정 값으로 바꾸지 않는다. 기간 밖 응답은 저장하지 않는다.
- 토스·키움은 백필 대상이 아니다(토스 백필은 토스 워커 몫, 웹·백필 워커에서 토큰 발급 금지).

## 10. 확인해야 할 설계 문서

STOCK-07: [design/07](design/07-COLLECTION-PLAN.md), [operations/BACKFILL-GUIDE](operations/BACKFILL-GUIDE.md), [operations/DATA-STORAGE-MAPPING](operations/DATA-STORAGE-MAPPING.md), [operations/DATA-QUALITY](operations/DATA-QUALITY.md), [design/10](design/10-OPEN-ISSUES.md) U10·U11·U31~U34, [DECISIONS](DECISIONS.md) D-087~D-100.

## 11. 사용자 결정 상태

D-054·D-055 사용자 확정. D-056~D-100 은 개발자 제안(사용자 확인 전). 남은 사용자 결정: 웹 배포·main 병합 시점, 이용조건 적용(특히 야후 장기 저장, VIXCLS·HY OAS), 표본·장기 수집 실행 시점, 워커 실행 방식(U31), 권장 보관 기간(U23).
