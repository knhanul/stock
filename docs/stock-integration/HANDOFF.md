# 인수인계 (최신)

- 갱신: 2026-12-21, STOCK-04 종료 시점
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계·운영 문서 순서로 읽는다. 이전 대화 기억에 의존하지 않는다.

## 1. 현재 개발 단계

STOCK-04(NAS 중심 통합 금융데이터 저장체계) **개발 완료(합성 검증 + 시험용 MySQL 5.6.51 검증)**. 운영 NAS·운영 서버에는 아무것도 실행하지 않았다. STOCK-05 는 사용자가 요청하기 전에는 시작하지 않는다.

- 브랜치: `claude/project-thread-72kfv8`(STOCK-03A `fa43822` 위, main `072dfd0` 의 자손). PR·main 병합·배포 없음.
- **설계 변경(사용자 확정 2026-12-21, D-054)**: 신규 PostgreSQL 보류. 금융데이터 통합·장기 원본 = NAS MySQL 5.6.30 `nuni_stock`(`md_` 표), OVH SQLite = 실시간·임시·캐시, 재수집 가능 자료는 대규모 백업 없이 재수집 복구(D-055).

## 2. 마지막 완료 작업

- NAS 신규 표 12개 `src/stockapp/migrations/nas_md/001_md_core.sql`(자동 적용 안 됨, `stockapp nas-md apply --yes`).
- 지표 사전 `mdcatalog.py`(지표 34개, 핵심 15개, 시장 4개, 저장 위치 21, 보관정책 20, 로컬 의존 기능 7), 등록부 std_id 보강(`provider_registry.py`).
- NAS 공통 접근 `mdnas.py`, 통합 조회 `mdquery.py`, 저장공간 `storage.py`, CLI `stockapp nas-md status|plan|apply|seed|verify`.
- API `GET /api/data/storage`, `POST /api/data/storage/nas-check`(관리자). 화면 데이터 관리 > 시스템 관리 > 저장공간 관리 `/data/storage`(탭 5), 품질 관리 > 데이터 보관정책 `/data/retention`. 시스템 진단에 저장 요약 구역·내려받기 `storage`.
- 문서: [stages/STOCK-04](stages/STOCK-04.md), [operations/NAS-MARKET-DB](operations/NAS-MARKET-DB.md), [NAS-MIGRATION](operations/NAS-MIGRATION.md)(그록봇 지시서 포함), [STORAGE-POLICY](operations/STORAGE-POLICY.md), [STORAGE-CAPACITY](operations/STORAGE-CAPACITY.md). 결정 D-054~D-063.

## 3. 변경된 파일

[stages/STOCK-04.md](stages/STOCK-04.md) 17절.

## 4. DB 변경 사항

- OVH SQLite·PostgreSQL 마이그레이션: **없음**. 운영 DB `meta` 표에 키 2개(`md.nas.last_check`, `md.nas.last_ok`)를 쓰기 시작(관리자가 NAS 확인 버튼을 누를 때만).
- NAS: 신규 `md_` 12개 표 정의(운영 미적용). 기존 20개 표 변경 없음.

## 5. 테스트 결과(2026-12-21, Python 3.13 `/tmp/v`, Node 22, Chromium, docker `mysql:5.6.51`)

- `pytest`: MySQL 미지정 469 통과·22 건너뜀, MySQL 5.6.51 지정 486 통과·6 건너뜀(psycopg 3, MySQL 전용의 SQLite 매개변수 3), 실패 0. 신규 `tests/test_stock04_md.py`·`test_stock04_api.py`.
- `npm run typecheck`·`npm run build` 통과.
- e2e: 신규 `stock04.mjs` 36/36(사진 [screens/STOCK-04](screens/STOCK-04/)), 기존 `run` 32/32, `ux` 138/138, `stock02` 44/44, `stock03` 35/35, `stock03a` 29/29.
- 실행법: `docker run -d --name my56 -p 127.0.0.1:33306:3306 -e MYSQL_ROOT_PASSWORD=<시험용> mysql:5.6.51`, `STOCKAPP_TEST_MYSQL56=127.0.0.1:33306:root:<시험용> pytest`, `STOCKAPP_TEST_MYSQL56=… PYTHON=/tmp/v/bin/python node web/e2e/stock04.mjs`. 5.6.30 이미지는 manifest v1 이라 받을 수 없음.

## 6. 알려진 문제

- 시험 서버는 5.6.51. 운영 5.6.30 에서 `nas-md plan`·`verify` 확인 필요(U21). 운영 sql_mode 미확인(U22, 앱이 세션 엄격 모드로 보호).
- 기존 화면(시장 다시보기 등)은 아직 `mdquery` 를 쓰지 않는다(STOCK-08).
- 보관 기간은 바꾸지 않았다. 권장(토스 21·키움 20거래일) 적용은 사용자 결정(U23). 5거래일은 추세 기능을 깨뜨림.
- 워커 이미지 버전 불일치(수집기 `ca3aa76`, 토스 `e22a62b`)는 `live/` 코드 동일(운영 실측) → 통일하지 않음. 워커에 `STOCKAPP_OPS_ADMIN_SUBS` 등 없음(백필 완료 후 판단).
- 이전 단계 알려진 문제(관리자 미설정 시 공급처 키 화면 차단 등)는 그대로.

## 7. 미완료 작업(사용자)

1. 배포 판단: 웹만 배포해도 됨(수집기·토스 워커 무영향, 새 환경변수 모두 선택). 토스 3년 백필(완료 예상 2026-12-27) 중에는 워커 재시작 금지.
2. NAS 스키마 적용: [NAS-MIGRATION](operations/NAS-MIGRATION.md) 3절 순서(백필 쉬는 시간). 결과로 U21·U22 갱신.
3. NAS 자체 백업 확인(U9). 디스크 정리(Docker 미사용 이미지·`backups/pre-yahoo-*`)는 운영자 판단([STORAGE-CAPACITY](operations/STORAGE-CAPACITY.md) 6절).

## 8. 다음 작업: STOCK-05 공급처별 데이터 추출·수신 검증(요청 받은 뒤)

1. 핵심 15개 + 야후 9종을 주 공급처에서 소량 실호출(사용자 승인 후). 결과를 `md_series_source.verify_status`·`supply_status` 에 기록(`mdnas` 사용).
2. `ProviderAdapter`·조회 경로 허용 목록(D-046). FRED·ECOS·한투 어댑터. 토스는 토스 워커에 위임.
3. 운영 NAS 에 md 스키마가 아직 없으면 STOCK-05 결과는 화면 표시까지만(적재는 STOCK-06).

## 9. 다음 작업자 주의사항

- NAS 쓰기는 `mdnas` 공통 함수만(묶음 UPSERT·수정 이력·세션 엄격 모드·길이 검사). 행 단위 쓰기·전체 COUNT 금지. 5.6 규칙은 [NAS-MARKET-DB](operations/NAS-MARKET-DB.md) 4절.
- 새 NAS 표는 `migrations/nas_md/NNN_*.sql` 에 `CREATE TABLE IF NOT EXISTS md_*` 만(그 밖의 문장은 apply 가 거부). `migrations/mysql/` 에 넣으면 archive-nas·백필이 자동 적용하므로 금지.
- 지표를 추가할 때는 `provider_registry` std_id 와 `mdcatalog.SERIES` 를 함께(시험이 대조). 기준정보만 등록된 지표를 수집 완료로 표시하지 않는다.
- 웹은 NAS 없이 동작해야 한다: 화면을 열 때 NAS 접속 금지, 버튼·작업에서만, 제한시간·쉬는 시간 적용.
- 자동 삭제·VACUUM·WAL 삭제·다른 서비스 파일 정리 금지. 야후 원본 외부 공개·AI 전송 금지(D-029). 토스·키움 토큰 웹 발급 금지.

## 10. 확인해야 할 설계 문서

STOCK-05: [design/03](design/03-PROVIDER-MAPPING.md), [design/02](design/02-DATA-CATALOG.md), [design/07](design/07-COLLECTION-PLAN.md), [operations/NAS-MARKET-DB](operations/NAS-MARKET-DB.md), [design/10](design/10-OPEN-ISSUES.md) U5~U7·U21~U23, [DECISIONS](DECISIONS.md) D-039~D-063.

## 11. 사용자 결정 상태

D-054·D-055 사용자 확정(2026-12-21). 개발자 제안 D-056~D-063 은 사용자 확인 전(뒤집을 수 있음). 남은 사용자 결정: 운영 NAS 스키마 적용 시점, 웹 배포·main 병합 시점, 권장 보관 기간 적용(U23), 엄격 모드, 이용조건 실제 값, STOCK-13 이후 초기 화면.
