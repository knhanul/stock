# STOCK-03A 운영환경 사전 점검 및 중간 배포 준비

- 위치: STOCK-03 과 STOCK-04 사이의 **운영환경 검증 단계**. STOCK-04~15 번호는 바꾸지 않는다.
- 기간: 2026-12-20. 상태: **개발 완료(합성 검증)**. 실제 운영 서버 배포·main 병합·운영 DB 변경·운영 환경변수 변경은 하지 않았다(별도 지시 후).
- 브랜치: `claude/project-thread-20bs8i`(main `072dfd0` 위).

## 1. 목적

STOCK-01·02·03 결과를 운영에 반영하기 전에 운영환경을 진단할 수 있는 관리자 화면·호스트 점검 스크립트를 만들고, 배포·백업·되돌리기·공급처 확인 절차를 저장소 기준으로 정리한다. PostgreSQL 도입(STOCK-04) 전에 확인할 사항을 모은다.

## 2. 기존 상태 확인 결과 [실제 소스 확인]

- STOCK-03 브랜치 `claude/project-thread-ay9i2m` = `072dfd0`, STOCK-02 `b4f7194` 포함.
- **main 도 `072dfd0`** 이다. GitHub 활동 기록상 2026-12-20 20:48 UTC 에 사용자 계정 푸시로 main 이 `77d5614 → 072dfd0` 로 앞으로 감겼다(PR 없음). 즉 STOCK-02·03 은 이미 main 에 있다. 운영 서버에 배포됐는지는 **미확인**(배포 자동화 없음).
- STOCK-02 이전 main(`77d5614`)과의 차이·신규 환경변수·마이그레이션·영향·충돌: [operations/PRECHECK.md](../operations/PRECHECK.md) 2절.
- 이 작업 브랜치에 사용자 미커밋 변경 없음(시작 시 `git status` 깨끗).

## 3. 구현: 시스템 진단(데이터 관리 > 시스템 관리 > 시스템 진단)

- 화면 `/data/system`(`web/src/pages/DataSystem.tsx`, 메뉴 `data-system`), API·조립 `src/stockapp/sysdiag.py`, 경로 `src/stockapp/api.py`.
- 기존에 "시스템 진단" 전용 화면은 없었다(운영·설정 > 진단은 서버 상태·품질 대조). 기존 화면은 그대로 두고 새 화면을 추가했다. 재사용: 관리자 판정(`AdminPolicy`), 공급처 상태(`ProviderHub.rows`), 수집기 상태(`State.collector`, `read_toss_status`), NAS 접속 설정(`archive.nas_config`/`connect_mysql`), 비밀값 가림(`REDACTOR`), 야후 종목표(`yahoo.COMMODITIES`).

| API | 권한 | 동작 |
|---|---|---|
| `GET /api/data/system` | 관리자(`_require_admin`) | 전체 진단(조회 전용, 외부 호출 없음) |
| `GET /api/data/system/export?format=md\|json` | 관리자 | 허용 목록 필드만 내려받기(`attachment`, `no-store`) |
| `POST /api/data/system/nas-check` | 관리자 | 설정된 NAS 에 `SELECT VERSION()` 한 번(주소·포트 입력 없음) |

| 구역 | 내용 | 비고 |
|---|---|---|
| 애플리케이션 | 앱 버전, 화면 빌드(번들 해시), 배포 커밋(`STOCKAPP_BUILD_COMMIT` 있으면), Python, 운영 모드, 서버 시각, 가동 시간, 로그인 사용, 관리자 설정, 관리자 권한 확인 결과, 엄격 모드, 데이터 관리 영역, 화면 키 암호화 준비 | 회원 ID·비밀값 없음 |
| 서버 자원 | cgroup 기준 CPU 제한·사용률(짧은 표본), 메모리 제한·사용, 웹 프로세스 RSS, 데이터 폴더 파일시스템 전체·사용·남음 | **컨테이너 안에서 본 값**으로 표시. 호스트 전체 자원으로 쓰지 않음 |
| 운영 DB | 종류·버전·연결·용량·표 목록·표별 행 수(실제 조회/추정/계산 생략)·표 용량(PG)·주요 자료 기간·마지막 기록·적용 마이그레이션·005 적용·공급처 표 4개 존재 | SQLite 는 읽기 전용 연결, 표마다 0.5초 한도, 64MB 이상 파일은 전체 COUNT 안 함(sqlite_stat1·rowid 추정). PG 는 `reltuples` 추정, 20만 행 미만만 COUNT. 인증정보 값은 읽지 않음 |
| 기존 SQLite | stockapp·toss·quotes·toss_deep·yahoo — 설정으로 정해진 파일만. 있음·용량·표 수·자료 기간·파일 수정 시각·마지막 기록 | 파일 탐색 없음, 없는 파일을 만들지 않음, 경로는 파일 이름만 |
| 야후 원자재 | 9종 코드·건수·처음/마지막 기준일·단위·통화·NULL(열별)·중복(기본키 기준)·마지막 저장·마지막 동기화 결과 | 읽기 전용, 야후 호출 없음, 시세 값은 싣지 않음 |
| 수집기·워커 | 키움 수집기(하트비트·마지막 1분봉·지연·최근 오류), 토스 워커(하트비트·마지막 거래일·현재가 갱신·최근 오류), n8n 내부 작업 5종 마지막 실행(job_runs), 스케줄러 | 기록이 없으면 **미확인**(정상 아님). 오류 문구는 가림·경로 생략 |
| 공급처 상태 | 7곳 인증정보·인증·수신·판정·마지막 확인 | 저장된 결과만 |
| PostgreSQL 준비 | 현재 DB 종류, PG 사용 여부, psycopg 설치·버전, `STOCKAPP_PG_DSN` 설정 여부, PG 마이그레이션 목록·SQLite 와 일치, 확인할 것 | 설치·생성 안 함 |
| NAS 준비 | 접속 설정 여부, PyMySQL, 마지막 연결 확인 결과(버튼), MySQL 버전, 최근 archive-nas 결과, 디스크 여유(확인 불가로 표시) | 버튼을 누를 때만 접속 |
| 엄격 모드 영향 | 현재 켜짐/꺼짐, 켜기 안전 여부(관리자 설정+본인 관리자), 영향 받는 기능·API 수(실제 등록 경로에서 계산), 영향 없는 기능 | 환경변수는 바꾸지 않음 |
| 확인 필요 항목 | 위 결과에서 계산 | — |

## 4. 진단 결과 내려받기

- 화면 위 **Markdown 내려받기**·**JSON 내려받기**(파일 이름 `stockapp-sysdiag-YYYYMMDD-HHMMSS.md|json`).
- 내보내기는 `sysdiag.EXPORT_SPEC` 허용 목록을 거친 필드만 담는다(목록에 없는 필드는 버림, 문자열은 `REDACTOR` 로 한 번 더 가림). API 키·시크릿·토큰·비밀번호·회원 ID·DB 접속 문자열·서버 내부 경로·환경변수 값·야후 시세 값은 담지 않는다. Markdown 은 이미 걸러진 JSON 으로만 만든다.

## 5. 관리자 권한 전환 준비

- 실제 적용 구조 [소스]: `admin.AdminPolicy` 가 `STOCKAPP_OPS_ADMIN_SUBS`(관리자 ID 목록)·`STOCKAPP_OPS_ADMIN_STRICT`(기존 운영 API 에도 적용)·`STOCKAPP_DATA_AREA`(데이터 관리 영역 끄기)를 웹 시작 때 읽는다. `STOCKAPP_SECRETS_KEY` 는 `provider_keys` 의 Fernet 키(없으면 화면 키 등록 불가, 환경변수 키는 그대로 사용).
- 관리자 미설정이면 데이터 관리 전체와 기존 운영·설정 > 데이터 공급처 연결이 막힌다(STOCK-03, 의도).
- 엄격 모드 영향 점검 결과와 전환 절차: [operations/DEPLOY-STOCK-03.md](../operations/DEPLOY-STOCK-03.md) 5절. 일반 회원 투자 분석·헬스 체크·n8n 내부 작업·수집기·토스 워커는 영향 없음을 시험으로 확인.
- 운영 서버 환경변수는 바꾸지 않았다.

## 6. 운영환경 진단 스크립트

`deploy/diag/host-precheck.sh` — 호스트 OS·CPU·메모리·디스크, Docker 버전·컨테이너 목록/상태·`docker stats --no-stream`·`docker system df`·볼륨 이름, PostgreSQL/MySQL 컨테이너 유무·호스트 서비스, compose 서비스 이름, 앱 백업 파일 수·최근 파일 이름, crontab 백업 관련 줄 수(내용 없음). 읽기 전용, `-o 파일` 로 저장, 확인 못 하면 "미확인". 설치·재시작·삭제·환경변수 출력·`docker inspect`·`docker compose config` 출력·외부 전송 없음. 출력에 비밀값 모양(`…KEY=`, `password:` 등)이 섞이면 가린다. 이 작업 컨테이너(Ubuntu 24.04, Docker 권한 없음)에서 문법·실행·미확인 처리만 확인했다 — **운영 호스트 실행은 미검증**.

## 7. 산출 문서

- [operations/PRECHECK.md](../operations/PRECHECK.md) — 사전 점검·main 비교·005 점검·발견 사항
- [operations/DEPLOY-STOCK-03.md](../operations/DEPLOY-STOCK-03.md) — 서비스 구성·볼륨·이미지·환경변수·엄격 모드·배포 순서·마이그레이션
- [operations/ROLLBACK.md](../operations/ROLLBACK.md) — 백업·복원·되돌리기
- [operations/PROVIDER-VERIFY.md](../operations/PROVIDER-VERIFY.md) — 배포 후 공급처 7곳 확인

## 8. 시험(2026-12-20, Python 3.13 임시 가상환경, Node 22, Chromium)

- 신규 `tests/test_stock03a_sysdiag.py` 17개: 관리자 접근, 일반 회원·손님·비로그인 차단, 관리자 미설정, 로그인 없는 실시세 서버 차단, 영역 끄기, 시장 기준 시각 거부, SQLite 진단·005·공급처 표, 큰 파일 추정(전체 COUNT 안 함), 적용 전 마이그레이션 표시, PostgreSQL 드라이버 없음, NAS 미설정, NAS 버튼으로만 접속·주소 입력 무시·오류 가림, 워커 기록 없음=미확인, 워커 기록 있음, yahoo.db 없음(만들지 않음), 야후 기준값·시세 값 미포함·파일 불변, 내려받기 형식·허용 목록·비밀값/회원 ID/경로 미포함, 허용 목록 단위 시험, 소켓 차단 상태에서 진단·내려받기(외부 연결 0), 엄격 모드 영향·영향 없는 기능, 합성 서버.
- 신규 `web/e2e/stock03a.mjs` 29개: 메뉴, 11개 구역, 005·야후·토스 표시, NAS 버튼 비활성, 외부 호출 0회, 비밀값 미표시, Markdown·JSON 내려받기, 모바일 넘침 없음, 일반 회원 차단·API 403, 비로그인 401, 브라우저 오류 없음. 사진: [screens/STOCK-03A](../screens/STOCK-03A/)(가짜 자료).
- 전체 결과: 10절.

## 9. 변경 파일

| 파일 | 변경 |
|---|---|
| `src/stockapp/sysdiag.py` | 신규: 진단 조립·자원·DB·SQLite·야후·워커·PG·NAS·엄격 모드·허용 목록 내보내기 |
| `src/stockapp/api.py` | 진단 API 3개(관리자) 추가. 기존 경로 변경 없음 |
| `web/src/pages/DataSystem.tsx` | 신규 화면 |
| `web/src/App.tsx`, `web/src/menu.ts`, `web/src/ui.tsx` | 경로·메뉴 한 줄·상태 표시 이름 추가 |
| `src/stockapp/web/static/*` | 화면 빌드 |
| `tests/test_stock03a_sysdiag.py`, `web/e2e/stock03a.mjs` | 신규 시험 |
| `deploy/diag/host-precheck.sh` | 신규 호스트 점검 스크립트 |
| `docs/stock-integration/operations/*`, `stages/STOCK-03A.md`, `screens/STOCK-03A/*` | 신규 문서·사진 |
| `HANDOFF.md`, `PROGRESS.md`, `ROADMAP.md`, `DECISIONS.md`, `design/10-OPEN-ISSUES.md` | 갱신 |

- DB 마이그레이션 추가 없음. 패키지 추가 없음. Docker 구성 변경 없음. 신규 환경변수(선택): `STOCKAPP_BUILD_COMMIT`, `STOCKAPP_BUILD_TIME`.

## 10. 시험 결과

| 시험 | 결과 |
|---|---|
| `PYTHONPATH=src pytest`(전체) | **439 통과, 실패 0, 건너뜀 4**(psycopg·mysqld 없음). STOCK-03 기준 422 + 신규 17 |
| `npm run typecheck` · `npm run build` | 통과(번들 `index-*.js` 갱신) |
| `web/e2e/run.mjs` | 32/32 |
| `web/e2e/ux.mjs` | 138/138 |
| `web/e2e/stock02.mjs` | 첫 실행 43/44(“관리자 미설정: 기존 운영·설정 접근”에서 오류 상자 1개 감지), **재실행 44/44**. 이번 변경은 `/ops` 화면·운영 API 를 건드리지 않아 일시적 현상으로 판단(원인 미확정, 기록만) |
| `web/e2e/stock03.mjs` | 35/35 |
| `web/e2e/stock03a.mjs`(신규) | 29/29 |
| `deploy/diag/host-precheck.sh` | `bash -n` 통과, 이 작업 컨테이너에서 실행(Docker 권한 없음 → Docker 이후 구역 '미확인' 처리 확인), 비밀값 모양 가림 확인. 운영 호스트 미실행 |

## 11. 미구현·미검증

- 운영 서버에서의 진단 화면·호스트 스크립트 실행: **미검증**(운영 접근 없음).
- 호스트 전체 자원은 웹 화면에 표시하지 않는다(설계상, 스크립트로 보완).
- NAS 디스크 여유: MySQL 연결로 알 수 없어 "확인 불가"로 표시(NAS 관리 화면에서 확인).
- PostgreSQL 운영 Hot DB 에서의 진단: 코드만(이 환경에 psycopg·PG 없음, 시험은 SQLite).
- 예시 compose 의 토스 볼륨 연결점 불일치: 문서화만, 파일은 고치지 않음(운영 파일 확인 전).
