# 인수인계 (최신)

- 갱신: 2026-12-20, STOCK-03 종료 시점
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계 문서 순서로 읽는다. 이전 대화 기억에 의존하지 않는다.

## 1. 현재 개발 단계

STOCK-03(금융데이터 공급처 및 인증정보 통합 관리) **개발 완료(합성 검증)**. 실제 공급처 연결·운영 서버 반영은 하지 않았다(U13 운영 확인 필요). STOCK-04 는 사용자가 따로 요청하기 전에는 시작하지 않는다.

- 브랜치: `claude/project-thread-ay9i2m`(STOCK-02 `b4f7194` 포함). main 병합·PR·배포 없음.

## 2. 마지막 완료 작업

- 7개 공급처(토스·한투·키움·ECOS·공공데이터포털·FRED 신규·야후) 공통 등록부 `src/stockapp/provider_registry.py`, 상태 계산 한 곳 `src/stockapp/provider_hub.py`(D-039), FRED 연결 확인 `src/stockapp/fred.py`(D-044).
- `/data/providers` 목록·요약·상세(기본·인증정보·제공 데이터·연결 확인·최근 이력·이용조건·문서), 대시보드가 같은 계산 사용.
- 신규 API `/api/data/clock`, `/api/data/providers`, `/{pid}`, `/{pid}/history`, `/{pid}/credentials`(POST·DELETE), `/{pid}/check`, `/{pid}/terms` — 모두 `_require_admin`. 기존 `/api/ops/providers*` 도 관리자만(D-040).
- 키움 웹 토큰 발급 중단 → 수집기 기록 판정, 토스는 워커 기록 읽기(D-041).
- 이용조건 9항목 이력 표(D-043), 상태 집계 규칙(D-042), 서버 시각 동기화·일반 회원 메뉴 수정(D-045).
- STOCK-02 UX-05·UX-07: 기능 오류 아님(시험의 옛 이름·구역 수). 시험 선택자만 현재 화면에 맞춤.
- 자세한 결과: [stages/STOCK-03.md](stages/STOCK-03.md).

## 3. 변경된 파일

[stages/STOCK-03.md](stages/STOCK-03.md) 11절.

## 4. DB 변경 사항

마이그레이션 `005_provider_hub.sql`(sqlite·postgres): 표 `provider_check_log`(연결 확인 이력), `provider_terms`(이용조건 이력) 추가만. 기존 표·인증정보·암호화 키 변경 없음. 신규 DB·SQLite 파일 없음.

## 5. 테스트 결과(2026-12-20, Python 3.13 임시 가상환경 `/tmp/v`, Node 22, Chromium)

- `PYTHONPATH=src pytest`: 422 통과, 실패 0, 건너뜀 4(psycopg·mysqld 없음).
- `npm run typecheck`·`npm run build` 통과.
- `node web/e2e/run.mjs` 32/32, `ux.mjs` 138/138(UX-05·UX-07 포함), `stock02.mjs` 44/44, 신규 `stock03.mjs` 35/35.
- 화면 사진(가짜 자료): [screens/STOCK-03](screens/STOCK-03/).
- 실행법: `python -m venv /tmp/v && /tmp/v/bin/pip install -e '.[app,dev,live,nas]'`, `cd web && npm ci && npm run build`, `PYTHON=/tmp/v/bin/python node web/e2e/stock03.mjs --shots /tmp/s03`(시험 전용 서버 `web/e2e/stock03_server.py`, 가짜 키·가짜 응답).

## 6. 알려진 문제

- 관리자 설정(`STOCKAPP_OPS_ADMIN_SUBS`)이 없는 서버에서는 기존 운영·설정 > 데이터 공급처도 막힌다(이번 변경, 의도).
- 공공데이터포털 주식시세·증권상품시세 연결 확인 미구현(호출 경로 확인 필요). 서비스별 활용 신청 상태는 응답 기준 추정.
- `/api/ops/macro/run` 은 로그인 회원이 저장된 키로 외부 조회 가능(기존 동작, 엄격 모드와 함께 사용자 결정).
- `provider_check_log` 보관 정책 없음(STOCK-08). 기존 문제(`ops_log` 등 삭제 정책 없음, `yahoo_daily` 덮어씀, 국가별 달력 없음)는 그대로.

## 7. 미완료 작업

- 운영 반영 전 점검(사용자): [stages/STOCK-03](stages/STOCK-03.md) 13절(관리자 설정, 기존 키 표시, 공급처별 연결 확인 1회, 키움 수집기·토스 `toss.db` 볼륨).
- U12(FRED 키), U13(7개 공급처 운영 확인), 이용조건 실제 확인(U8a·U8b·U15): 미확인 유지. [design/10](design/10-OPEN-ISSUES.md) 2절.
- 엄격 모드 적용 여부: 사용자 결정.

## 8. 다음 작업: STOCK-04 금융데이터 통합 DB(요청 받은 뒤)

1. ROADMAP STOCK-04 와 [design/04](design/04-DATABASE-DESIGN.md). PostgreSQL 설치·DB 생성은 이 단계(D-022), 운영 설치 전 U1·U14·U18 확인.
2. `md_usage_policy` 를 만들면 Hot DB `provider_terms` 를 원본으로 삭제 없이 이전.
3. 데이터 사전·`series_source` 매핑은 `provider_registry.DATASETS` 의 `std_id` 를 기준으로.
4. 신규 자동 수집은 `ProviderHub.terms_allow(pid, "auto_collect", dataset)` 가 참인 항목만.

## 9. 다음 작업자 주의사항

- 공급처 추가·상태 규칙 변경은 `provider_registry.py`·`provider_hub.py` 한 곳과 `tests/test_stock03_providers.py` 를 함께.
- 토스·키움 토큰을 웹에서 발급하지 말 것(시험이 확인). 데이터 관리 화면은 열 때 외부 연결을 하지 않는다.
- 기존 투자 분석 경로를 바꾸지 말 것. 메뉴는 `menu.ts` 에서만. 좌측 메뉴 CSS 는 `.snav*`, 공급처 화면은 `.pv-*`.
- 데이터 관리 API 에 `mode/date/t` 를 쓰지 않는다(D-011). 신규 금융데이터는 PostgreSQL(D-022). 야후 원본 외부 공개·외부 AI 전송 금지(D-029).
- 합성 모드 기본, 인증정보 원문 출력·기록·커밋 금지. 시험의 회원 ID·키는 가짜.

## 10. 확인해야 할 설계 문서

STOCK-04: [design/04](design/04-DATABASE-DESIGN.md), [design/06](design/06-DATA-POLICY.md), [design/02](design/02-DATA-CATALOG.md), [design/03](design/03-PROVIDER-MAPPING.md) 끝 절, [DECISIONS](DECISIONS.md) D-022·D-030·D-039~D-046.

## 11. 사용자 결정 상태

Q1~Q12 결정됨, D-033 확정. 개발자 제안 D-034~D-046 은 사용자 확인 전(뒤집을 수 있음). 남은 사용자 결정: 엄격 모드 적용 여부(매크로 조회 관리자 전용 포함), 이용조건 실제 값, STOCK-13 이후 초기 화면 전환.
