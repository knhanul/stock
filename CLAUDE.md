# CLAUDE.md — 이야기가 있는 스톡 공통 개발 지침

이 저장소는 운영 중인 개인 전용 주식 분석 웹서비스다. 모든 개발은 이 저장소를 확장한다(새 프로젝트를 만들지 않는다).
상세 요구·설계는 `docs/stock-integration/` 에 있다. 이 파일은 짧게 유지한다.

## 개발 시작 시

1. `docs/stock-integration/HANDOFF.md` → 해당 단계의 `ROADMAP.md` 항목 → 관련 `design/*.md` 를 읽는다.
2. `git status` 로 커밋되지 않은 사용자 변경을 확인하고 임의로 되돌리지 않는다.
3. 단계 문서 `docs/stock-integration/stages/STOCK-NN.md` 를 만든다.

## 기술 스택

- 백엔드: Python ≥3.11, FastAPI(`src/stockapp/api.py`), ORM 없음(`db.Database` 어댑터 + 원시 SQL, `?` 자리표시자), 마이그레이션 `src/stockapp/migrations/<방언>/NNN_*.sql`.
- 프런트: React 18 + TypeScript + Vite(`web/`), 빌드 결과 `src/stockapp/web/static` 커밋. 공통 UI `web/src/ui.tsx`, 차트 `web/src/Chart.tsx`, 스타일 `web/src/styles.css`. 외부 UI 라이브러리 추가하지 않는다.
- 저장(D-054, 2026-12-21): **금융데이터 통합·장기 원본은 NAS MySQL 5.6 `nuni_stock`**(`md_` 접두 표, `migrations/nas_md/`, `stockapp nas-md apply --yes` 로만 적용). OVH SQLite(WAL)는 실시간·임시·캐시와 기존 기능. 신규 PostgreSQL 은 보류(기존 선택 PG 기능은 유지). 신규 SQLite 파일 금지. `yahoo.db` 는 읽기 전용 보존.
- NAS MySQL 5.6 규칙: JSON 열·CTE·윈도우 함수·CHECK 금지, 인덱스 키 767바이트(utf8mb4 VARCHAR ≤191), 표마다 utf8mb4 명시, 쓰기 연결은 세션 엄격 sql_mode, 문장 제한시간은 `mdnas.timed_query`. 접근은 `mdnas` 공통 모듈로(행 단위 쓰기·전체 COUNT 금지).
- 프로세스: `stockapp serve`(웹), `collect`(키움), `toss-collect`(토스, 토스 호출·토큰 발급 유일), 신규 데이터 수집 워커(수집·검증·NAS 저장·재처리, STOCK-07). 배치는 n8n → `/api/internal/jobs/<job>`. 같은 작업의 일정 주체는 하나.
- 패키지·프레임워크 변경은 사용자 승인 후.

## 저장 구조 원칙(사용자 확정 2026-12-21)

- OVH 디스크 사용은 최소화. 실시간이 아닌 금융데이터는 NAS 에 바로 적재, 실시간 데이터는 NAS 이관·대조 후 로컬 정리.
- OVH 에는 요약·캐시·분석에 필요한 최근 구간만. 재수집·재계산 가능한 자료는 별도 대규모 백업 없이 재수집으로 복구(D-055).
- 웹은 NAS 없이도 동작해야 한다(화면을 열 때 NAS 접속 금지, 마지막 확인 결과 표시). 자동 삭제·자동 VACUUM 금지, 정리 후보만 표시.
- 구조는 단순하게: 같은 정의는 한 곳(지표 사전 = `provider_registry` std_id → `mdcatalog`).

## 기존 기능 보존

- 기존 URL·API 응답 형식·저장 데이터·로그인(누니 ID)·Docker 구성을 유지한다. 바꿔야 하면 영향 범위를 먼저 적는다.
- 신규 기능은 독립 모듈로 두고 기존 모듈이 신규 모듈에 의존하지 않게 한다. 설정으로 끌 수 있게 한다.
- 마이그레이션은 추가만 한다. 기존 표 삭제·변경은 별도 승인.
- 같은 기능을 다시 만들기 전에 `docs/stock-integration/analysis/05-REUSE-PLAN.md` 를 확인한다.

## 인증정보 보호

- 키·시크릿·토큰·암호는 서버 환경변수 또는 Fernet 암호문(`provider_keys.py`)으로만. Git·문서·로그·응답·화면에 원문 금지(`stockp0.secrets.REDACTOR`).
- 주문·계좌 API 코드를 두지 않는다. 외부 API 호출은 조회 경로만. 웹의 외부 호출은 `extract/allowlist.py` 허용 목록(`GuardedTransport`)을 거친다(새 경로는 목록에 먼저 추가, 화면에서 주소 입력 금지).
- 데이터 관리 기능은 `STOCKAPP_OPS_ADMIN_SUBS` 관리자만. 설정이 없으면 신규 데이터 관리 기능은 차단하고 "설정 필요"를 안내한다.
- 공급처별 데이터 이용 범위(자동 수집·원본 저장·외부 공개·외부 AI 전송)를 확인한 뒤 사용한다. 야후 원본은 외부 공개·외부 AI 전송 금지.
- 토스 키는 토스 워커 한 프로세스만 토큰을 발급한다. 웹에서 토스·키움 토큰을 임의로 발급하지 않는다.

## 데이터 무결성

- 저장은 멱등 UPSERT, 값이 바뀌면 이전 값을 남긴다. 삭제는 대조 일치 후 작은 단위로만, 자동 삭제는 기본 꺼짐.
- 오류를 합성·추정 값으로 바꾸지 않는다. 추정 값(예: 거래대금 = 종가×거래량)은 추정으로 표시.
- 공급처마다 산출 기준이 다르면 값 차이를 오류로 판정하지 않는다.

## 과거 시점 데이터 처리

- 과거 재현·검증에는 그 시점에 알 수 있던 정보만 쓴다: 분봉 `avail ≤ as_of`, 일별 `avail_at ≤ T`, 경제통계는 그 시점 발표판.
- 거래일(현지)·발표 시각·수신 시각을 구분해 저장한다. 시간대·서머타임·휴장일은 달력 표로 계산하고 하드코딩하지 않는다.
- 유사도·신호 계산에 미래 수익률을 넣지 않는다. 생존 편향·자료 부족은 결과에 표시한다.
- 데이터 관리(수집·검증·동기화)에는 재생·시각 고정 모드를 적용하지 않는다.

## 테스트

- 기본은 합성 모드(`STOCKAPP_MODE=synthetic`)와 모의 공급처. 실제 인증정보로 대량 호출하지 않는다.
- 변경 후 `pytest`(관련 시험 → 전체), 화면 변경 시 `npm run typecheck`·`npm run build`·`web/e2e`.
- NAS MySQL 5.6 시험: `docker run -d -p 127.0.0.1:33306:3306 -e MYSQL_ROOT_PASSWORD=… mysql:5.6.51` 후 `STOCKAPP_TEST_MYSQL56=127.0.0.1:33306:root:…` 로 pytest·`web/e2e/stock04.mjs`. 운영 NAS 주소를 시험에 넣지 않는다.
- 실패한 시험을 건너뛰거나 지우지 않는다.

## 상태 표기

- 구현 상태: 실제 운영 검증 / 합성 검증 / 구현만 완료 / 미구현.
- 근거: 실제 소스 확인 / 공식 문서 확인(출처·확인일) / 설계 제안 / 확인 필요. 확인하지 못한 API 경로·TR·코드·한도는 지어내지 않는다.

## 문서 관리

- 단계 종료 시 갱신: `docs/stock-integration/PROGRESS.md`, `HANDOFF.md`(최신 상태로 덮어씀), `DECISIONS.md`(추가), 바뀐 `design/*`, `stages/STOCK-NN.md`(결과·시험).
- 사용자 확정과 개발자 제안을 구분한다. 일회성 요구는 이 파일에 넣지 않는다.
- 화면 문구는 쉬운 한국어, 단위·기준 시각·출처를 함께 쓴다.
