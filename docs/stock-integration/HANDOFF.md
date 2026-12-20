# 인수인계 (최신)

- 갱신: 2026-12-20, STOCK-03A 종료 시점
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계 문서 순서로 읽는다. 이전 대화 기억에 의존하지 않는다.

## 1. 현재 개발 단계

STOCK-03A(운영환경 사전 점검 및 중간 배포 준비, STOCK-03 과 04 사이) **개발 완료(합성 검증)**. 실제 운영 배포·main 병합·운영 DB 변경·운영 환경변수 변경은 하지 않았다. STOCK-04 는 사용자가 따로 요청하기 전에는 시작하지 않는다.

- 브랜치: `claude/project-thread-20bs8i`(main `072dfd0` 위). PR 없음.
- **main 상태**: 2026-12-20 20:48 UTC 사용자 푸시로 main 이 `072dfd0`(STOCK-03)까지 앞으로 감김 → STOCK-02·03 은 이미 main 에 있다. 운영 서버 배포 여부는 미확인(U20). STOCK-03A 는 main 위 빨리 감기 병합 가능.

## 2. 마지막 완료 작업

- 데이터 관리 > 시스템 관리 > **시스템 진단** `/data/system`(관리자): 앱·자원(컨테이너 기준)·운영 DB·기존 SQLite 5개·yahoo.db 9종·수집기/워커/n8n·공급처·PostgreSQL 준비·NAS 준비·엄격 모드 영향·확인 필요 항목. 조회 전용, 외부 공급처 호출 없음, NAS 는 버튼으로만.
- API `GET /api/data/system`, `GET /api/data/system/export?format=md|json`(허용 목록 `sysdiag.EXPORT_SPEC`), `POST /api/data/system/nas-check`. 코드 `src/stockapp/sysdiag.py`, 화면 `web/src/pages/DataSystem.tsx`.
- 호스트 읽기 전용 점검 `deploy/diag/host-precheck.sh`.
- 운영 문서: [operations/PRECHECK](operations/PRECHECK.md)·[DEPLOY-STOCK-03](operations/DEPLOY-STOCK-03.md)·[ROLLBACK](operations/ROLLBACK.md)·[PROVIDER-VERIFY](operations/PROVIDER-VERIFY.md). 결과: [stages/STOCK-03A.md](stages/STOCK-03A.md). 결정 D-047~D-053.

## 3. 변경된 파일

[stages/STOCK-03A.md](stages/STOCK-03A.md) 9절.

## 4. DB 변경 사항

없음(마이그레이션 추가 없음). 진단은 읽기 전용 연결만 쓴다. `005_provider_hub.sql` 점검 결과: 추가만·멱등·기존 데이터 보존([PRECHECK](operations/PRECHECK.md) 5절).

## 5. 테스트 결과(2026-12-20, Python 3.13 임시 가상환경 `/tmp/v`, Node 22, Chromium)

- `PYTHONPATH=src pytest`: 439 통과, 실패 0, 건너뜀 4(psycopg·mysqld 없음). 신규 `tests/test_stock03a_sysdiag.py` 17개.
- `npm run typecheck`·`npm run build` 통과.
- e2e: `run.mjs` 32/32, `ux.mjs` 138/138, `stock02.mjs` 44/44(첫 실행 43/44 일시 실패 1건, 재실행 통과 — STOCK-03A 10절), `stock03.mjs` 35/35, 신규 `stock03a.mjs` 29/29. 사진(가짜 자료): [screens/STOCK-03A](screens/STOCK-03A/).
- 실행법: `python -m venv /tmp/v && /tmp/v/bin/pip install -e '.[app,dev,live,nas]'`, `cd web && npm ci && npm run build`, `PYTHON=/tmp/v/bin/python node web/e2e/stock03a.mjs`.

## 6. 알려진 문제

- 예시 compose(`deploy/docker-compose.live.example.yml`)의 토스 워커 볼륨 연결점이 웹과 달라 `toss.db` 위치가 어긋난다(예시 파일 기준). 운영 파일 확인 필요(U19). 예시 파일은 고치지 않았다.
- 웹·수집기 동시 시작 시 마이그레이션 기록 경합 가능(재시작으로 회복, 데이터 영향 없음) → 웹 먼저 시작(D-053).
- 앱 백업은 `stockapp.db` 만. `toss.db`·`quotes.db`·`yahoo.db` 는 [ROLLBACK](operations/ROLLBACK.md) 2.3절로 따로.
- 운영 이미지에 psycopg 없음(U18). 이전 단계 알려진 문제(관리자 미설정 시 공급처 키 화면 차단, 공공데이터포털 주식·증권상품 확인 미구현 등)는 그대로.

## 7. 미완료 작업(사용자)

1. 배포 지시 시 [DEPLOY-STOCK-03](operations/DEPLOY-STOCK-03.md) 6절 순서. 필수 환경변수 추가: `STOCKAPP_OPS_ADMIN_SUBS`(본인 ID). `STOCKAPP_SECRETS_KEY` 는 그대로.
2. 배포 후 시스템 진단 Markdown 내려받기 보관, `host-precheck.sh` 실행, [PROVIDER-VERIFY](operations/PROVIDER-VERIFY.md) 7개 확인 → U1·U2·U13·U14·U18·U19·U20 갱신.
3. 엄격 모드 적용 여부 결정(DEPLOY 5절 절차).

## 8. 다음 작업: STOCK-04 금융데이터 통합 DB(요청 받은 뒤)

1. 착수 전 운영 진단 결과로 U1(운영 DB 종류)·U14(호스트 자원·PG 컨테이너 유무)·U18(psycopg) 확인. 미확인이면 설치 단계 진행 불가로 표시.
2. ROADMAP STOCK-04 와 [design/04](design/04-DATABASE-DESIGN.md). PostgreSQL 설치·DB 생성은 이 단계(D-022).
3. `md_usage_policy` 는 Hot DB `provider_terms` 를 원본으로 삭제 없이 이전, 데이터 사전은 `provider_registry.DATASETS` 의 `std_id` 기준.
4. 진단 화면 PostgreSQL 구역(`sysdiag.postgres_readiness`)에 신규 금융데이터 DB 연결 상태를 이어 붙인다.

## 9. 다음 작업자 주의사항

- 진단은 조회 전용 원칙 유지: 임의 명령·임의 파일 탐색·Docker 소켓·임의 주소 접속 금지(D-048). 내보낼 필드는 `EXPORT_SPEC` 에 명시적으로 추가해야 나간다(D-050). 새 DB 파일을 진단에 넣을 때는 `sysdiag.KNOWN_FILES` 에 한 줄.
- 큰 표 전체 COUNT 금지(D-049). 기록 없는 상태를 정상으로 표시하지 않는다.
- 이전 단계 주의사항 유지: 토스·키움 토큰 웹 발급 금지, 데이터 관리 API 에 `mode/date/t` 금지(D-011), 신규 금융데이터는 PostgreSQL(D-022), 야후 원본 외부 공개·외부 AI 전송 금지(D-029), 메뉴는 `menu.ts` 에서만.

## 10. 확인해야 할 설계 문서

STOCK-04: [design/04](design/04-DATABASE-DESIGN.md), [design/06](design/06-DATA-POLICY.md), [design/02](design/02-DATA-CATALOG.md), [design/03](design/03-PROVIDER-MAPPING.md), [design/10](design/10-OPEN-ISSUES.md) U1·U14·U18·U19·U20, [DECISIONS](DECISIONS.md) D-022·D-030·D-039~D-053, [operations/](operations/).

## 11. 사용자 결정 상태

Q1~Q12 결정됨, D-033·D-047 확정. 개발자 제안 D-034~D-046·D-048~D-053 은 사용자 확인 전(뒤집을 수 있음). 남은 사용자 결정: 실제 배포·main 병합 시점, 엄격 모드 적용 여부, 이용조건 실제 값, STOCK-13 이후 초기 화면 전환.
