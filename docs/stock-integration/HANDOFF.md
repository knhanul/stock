# 인수인계 (최신)

- 갱신: 2026-12-21, STOCK-05 종료 시점
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계·운영 문서 순서로 읽는다. 이전 대화 기억에 의존하지 않는다.

## 1. 현재 개발 단계

STOCK-05(공급처별 금융데이터 추출 검증) **개발 완료(합성 검증)**. 외부 공급처 응답은 모두 가짜로 시험했고, 운영 서버·운영 NAS·실제 키에는 아무것도 하지 않았다. STOCK-06 은 사용자가 요청하기 전에는 시작하지 않는다.

- 브랜치: `claude/project-thread-t9084h`(STOCK-04 `7e03312` 위). PR·main 병합·배포 없음.
- 운영 실측(2026-12-21 사용자 제공): 웹 `7e03312`, 수집기 `ca3aa76`, 토스 `e22a62b`, NAS MySQL 5.6.30 `max_allowed_packet` 1MiB, 토스 3년 백필 진행 중(완료 예상 12/27 전후).

## 2. 마지막 완료 작업

- 화면 데이터 관리 > 수집 관리 > **데이터 추출 검증** `/data/extract`(요약 7칸, 조건·계획·실행·중지·실패만 다시, 결과표·상세·그래프·품질·범위 탐색·비교, CSV/JSON, 보고서 MD/JSON, ECOS 항목 찾기, 공급처 6차원 상태, 허용 목록, 이력).
- 공통 계층 `src/stockapp/extract/`(어댑터 7, 조회 전용 허용 목록, 품질 검사, 비교, 실행 제한). API `/api/data/extract/*`(관리자만).
- 운영 DB `extract_check`(006, 메타데이터만). NAS 는 새 표 없이 CLI `stockapp extract push-nas --yes` 로 `md_collection`·`md_series_source.verify_status`.
- `mdnas.executemany` 1MiB 바이트 분할, seed 가 `검증:` 값을 덮어쓰지 않음. 시스템 진단 보완(토스 '—~—', NAS '확인 전', CLI·웹 가동 시간, 배포 커밋 빌드 인자). CLI `stockapp diag`.
- 문서: [stages/STOCK-05](stages/STOCK-05.md), [operations/EXTRACTION-VERIFY](operations/EXTRACTION-VERIFY.md), [PROVIDER-COVERAGE](operations/PROVIDER-COVERAGE.md), [STOCK-05-DEPLOY](operations/STOCK-05-DEPLOY.md)(그록봇 지시서). 결정 D-064~D-073, 미확인 U24·U25 추가.

## 3. 변경된 파일

[stages/STOCK-05.md](stages/STOCK-05.md) 7절.

## 4. DB 변경 사항

- OVH 운영 DB: `migrations/sqlite/006_extract_check.sql`(+postgres 동일), 웹 시작 시 자동 적용. 새 표 `extract_check`(추가만).
- NAS: 스키마 변경 없음. 쓰기는 CLI 에서만(사용자 승인 후).

## 5. 테스트 결과(2026-12-21, Python 3.13 `/tmp/v`, Node 22, Chromium, docker `mysql:5.6.51`)

- `pytest`(MySQL 미지정): 498 통과·23 건너뜀. `tests/test_wide.py::test_quote_round_batches_and_change` 가 전체 실행 중 1회 실패 → 단독 재실행 통과(STOCK-04 기준선 때도 같은 일시 실패, 이번 변경과 무관).
- 시험용 MySQL 5.6.51 지정: `test_stock04_md`·`test_stock04_api`·`test_stock05_extract`·`test_archive_nas` 82 통과·3 건너뜀.
- `npm run typecheck`·`npm run build` 통과.
- e2e: 신규 `stock05.mjs` 32/32(사진 [screens/STOCK-05](screens/STOCK-05/)), 기존 `run` 32/32, `ux` 138/138, `stock02` 44/44(첫 실행 '관리자 미설정 /ops' 1건 일시 실패 → 재실행 통과, 기존에 알려진 일시 실패), `stock03` 35/35, `stock03a` 29/29, `stock04` 7/7(MySQL 미지정 구간).

## 6. 알려진 문제

- 모든 외부 공급처의 실제 수신은 미확인(U25). 공공데이터 주식·ETF V3 오퍼레이션 이름 추정(U24), ECOS 국고채 3년 코드(U7), 한투 원자재·국채 값 종류(U6), FRED 키(U12).
- 추출 결과 값은 서버 메모리(웹 재시작 시 사라짐, 메타데이터 이력만 남음).
- 웹의 기존 매크로·공급처 연결 확인도 허용 목록을 거치게 바뀜(같은 경로라 동작 같음). 새 공급처 경로를 쓰려면 `extract/allowlist.py` 에 먼저 추가해야 한다.
- 이전 단계 알려진 문제(U21~U23, 워커 이미지 버전 불일치 유지 등)는 그대로.

## 7. 미완료 작업(사용자)

1. 웹 배포 판단([STOCK-05-DEPLOY](operations/STOCK-05-DEPLOY.md)): 웹만 교체, 수집기·토스 워커 재시작 금지.
2. 배포 후 관리자가 `/data/extract` 에서 핵심 15개·야후 9개 1회 실행 → 보고서 MD 로 U6·U7·U24·U25 확정.
3. (선택) NAS md 스키마 적용 후 `stockapp extract push-nas --yes`.

## 8. 다음 작업: STOCK-06 과거 데이터 NAS 직접 적재(요청 받은 뒤)

1. 대상은 추출 검증에서 실제 수신이 확인된 공급처만(`verify_status` `검증:실제 수신`). U8a·U15 확인 전 대량 수집 금지.
2. 범위 탐색 결과로 백필 호출 수 재계산(design/07 6절). `mdnas.upsert_*` 로 NAS 직접 적재, `md_collection` 이어받기.
3. 추출 어댑터(`extract/adapters.py`)의 페이지·오류 분류를 백필 작업에서 재사용(새로 만들지 않기).

## 9. 다음 작업자 주의사항

- 외부 호출은 `extract/allowlist.py` 목록 경로만. 주문·계좌 경로는 넣지 않는다. 화면에서 주소를 받지 않는다.
- 화면 열기·조건 변경에 외부·NAS 호출을 넣지 않는다(시험이 호출 수 0 을 확인).
- NAS 쓰기는 `mdnas` 공통 함수(묶음·1MiB 분할·세션 엄격 모드). 웹은 NAS 에 쓰지 않는다.
- 미확인 코드는 하드코딩하지 않는다(ECOS 는 항목 찾기, 공공데이터는 `confirmed=False`).
- 토스·키움 토큰 웹 발급 금지, 야후 원본 외부 공개·AI 전송 금지(D-029).

## 10. 확인해야 할 설계 문서

STOCK-06: [design/07](design/07-COLLECTION-PLAN.md), [design/03](design/03-PROVIDER-MAPPING.md), [operations/PROVIDER-COVERAGE](operations/PROVIDER-COVERAGE.md), [operations/NAS-MARKET-DB](operations/NAS-MARKET-DB.md), [design/10](design/10-OPEN-ISSUES.md) U8a·U15·U21·U24·U25, [DECISIONS](DECISIONS.md) D-054~D-073.

## 11. 사용자 결정 상태

D-054·D-055 사용자 확정. D-056~D-073 은 개발자 제안(사용자 확인 전). 남은 사용자 결정: 웹 배포·main 병합 시점, 운영 NAS 스키마 적용, 운영 추출 검증 실행, 권장 보관 기간(U23), 엄격 모드, 이용조건 실제 값.
