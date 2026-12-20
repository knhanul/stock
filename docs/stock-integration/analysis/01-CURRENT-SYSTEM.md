# 01. 현재 시스템 구조 분석

- 작성: STOCK-01 (2026-12-20, KST)
- 근거: 저장소 `knhanul/stock` 브랜치 `claude/project-thread-42zgrq` = `main` (`f6a1e89`) 소스·설정·문서
- 표기: **[소스]** 소스에서 확인 / **[문서]** 저장소 기존 문서 기재(운영 실측 포함 주장) / **[미확인]** 운영 환경 확인 필요

운영 서버(OVH)·NAS·실제 인증정보에는 이번 단계에서 접근하지 않았다. 운영 실측 수치는 기존 문서·커밋 메시지에 적힌 값을 옮긴 것이다.

## 1. 저장소 개요

| 항목 | 내용 | 근거 |
|---|---|---|
| 커밋 수 | 69 (2026-12-17 ~ 2026-12-20) | `git log` |
| 병합된 PR | #1~#7 (0차 검증 → 1A → 1B~12차 합성 서비스 → UX → 실시세·NAS → 공급처 키) | GitHub PR 목록 |
| 미병합 브랜치 | `claude/toss-minute-collector`(1커밋, "배포 보류") — 이후 `toss-collector-v2`로 대체되어 main 에 반영됨 | `compare main...` |
| 작업 트리 | 깨끗함(커밋되지 않은 변경 없음) | `git status` |
| 최상위 개발 지침 | **저장소에 CLAUDE.md·AGENTS.md 없음.** `docs/progress.md`는 "공통 지침: `/mnt/project-files/CLAUDE.md` v1.0(저장소 루트에 없음)"을 언급하나 이번 작업환경에는 해당 파일이 없음 | `docs/progress.md`, `/mnt/project-files/` 빈 폴더 |

### 1.1 디렉터리 구조

```
stock/
├─ README.md, pyproject.toml, .env.example, .gitignore
├─ deploy/                       Dockerfile.example, docker-compose.live.example.yml (실제 운영 파일 아님, 예시)
├─ src/
│  ├─ stockp0/                   0차 데이터 검증 도구(공급원 클라이언트·비밀값 가림·HTTP·호출한도·합성 시장)
│  │  ├─ providers/              kiwoom.py, kis.py, base.py  ← stockapp 실시세 수집이 재사용
│  │  ├─ phase1a/, phase1b/      합성 수집·저장·복구 벤치(stockp1a, stockp1b)
│  │  └─ secrets.py, http.py, ratelimit.py, config.py, clock.py, market_calendar.py …
│  └─ stockapp/                  서비스 본체(화면+API+수집 워커+배치)
│     ├─ api.py                  FastAPI 라우트 전체(73개 경로)
│     ├─ auth.py                 누니 ID(카카오) OIDC 로그인·세션·손님(읽기 전용) 모드
│     ├─ db.py, repo.py          DB 어댑터(SQLite/PostgreSQL)·시점(PIT) 데이터 접근
│     ├─ engine/                 지표 DAG(indicators.py)·조건 AST(conditions.py)·평가(evaluate.py)·기본 기법(library.py)
│     ├─ market.py, wide.py, discovery.py, monitor.py, story.py, lab.py, experiment.py, replay.py, batch.py
│     ├─ trendview.py, trendbt.py, trendhist.py   전 종목 추세(토스 기반)·추세 백테스트·추세 재계산
│     ├─ macro.py, provider_keys.py, yahoo.py, dbview.py   운영·설정(매크로·공급처 키·야후·DB 보기)
│     ├─ jobs.py, archive.py, ops.py               배치(n8n)·NAS 이관·백업/품질
│     ├─ ai.py                   AI 해설(OpenClaw 어댑터, 기본 차단)
│     ├─ live/                   collector(키움 WS)·source(키움/한투 REST)·toss*(토스 워커)·quotes·trend·universe·store
│     ├─ migrations/{sqlite,postgres,mysql}/NNN_*.sql
│     └─ web/static/             프론트엔드 빌드 결과(커밋되어 있음)
├─ web/                          React 18 + TypeScript + Vite 원본(src/pages/*.tsx), e2e(Playwright 스크립트)
├─ tests/                        pytest 41개 파일, 테스트 함수 381개
├─ docs/                         단계별 문서(phase0, phase1a/1b, integration, ux, live, ops, diagnostics)
└─ samples/synthetic/            합성 결과 표본
```

## 2. 기술 스택

| 영역 | 구현 | 근거 |
|---|---|---|
| 언어·런타임 | Python ≥3.11(Docker 예시 3.13), Node 22(빌드만) | `pyproject.toml`, `deploy/Dockerfile.example` |
| 백엔드 | FastAPI + uvicorn. 무거운 조회는 스레드풀, 헬스는 전용 스레드 | `stockapp/api.py` |
| 프론트엔드 | React 18.3, react-router-dom 6, TypeScript 5.6, Vite 5. 외부 UI·차트 라이브러리 없음(자체 `ui.tsx`·`Chart.tsx`·`styles.css`) | `web/package.json` |
| DB | OVH Hot: **SQLite(기본, WAL)** 또는 PostgreSQL(선택, `STOCKAPP_DB_BACKEND`). 기능별 별도 SQLite 파일 다수. NAS: MySQL 5.6.30 | `db.py`, `settings.py`, `.env.example` |
| 데이터 접근 | **ORM 없음.** `db.Database` 어댑터가 `?` 자리표시자를 백엔드별로 변환, 원시 SQL | `stockapp/db.py` |
| 마이그레이션 | `migrations/<방언>/NNN_*.sql` 순서 적용, `schema_migrations` 기록. SQLite 001~004, PG 001~004, MySQL 001~003 | `db.py`, `archive.py` |
| 외부 의존성 | 기본 의존성 0개(표준 라이브러리). 선택 묶음 `app`·`ops`·`nas`·`pg`·`live` | `pyproject.toml` |
| 암호화 | `cryptography` Fernet(공급처 키 화면 등록분) | `provider_keys.py` |

## 3. 실행 프로세스(컨테이너) 구성 [소스·문서]

```mermaid
flowchart LR
  subgraph OVH["OVH 서버 (Docker)"]
    W["story-stock<br/>stockapp serve<br/>화면+API+내부 배치 API"]
    C["story-stock-collector<br/>stockapp collect<br/>키움 WS·REST, 한투 보조"]
    T["story-stock-toss<br/>stockapp toss-collect<br/>토스 분봉·현재가·추세·3년 백필"]
    H[("stockapp.db<br/>Hot DB")]
    TD[("toss.db")]
    Q[("quotes.db<br/>현재가·trend_*")]
    DP[("toss_deep.db")]
    Y[("yahoo.db")]
  end
  N8N["n8n<br/>Cron → HTTP"] -->|X-Internal-Token| W
  C -->|쓰기| H
  W -->|읽기·서비스 상태 쓰기| H
  T --> TD & Q & DP
  W -.읽기 전용.-> Q & TD
  W -->|버튼 클릭 시| Y
  W -->|archive-nas 16:00| NAS[("NAS MySQL 5.6.30<br/>nuni_stock")]
  T -->|3년 백필 UPSERT| NAS
  C --> KW["키움 REST/WS"]
  C --> KIS["한투 REST"]
  T --> TOSS["토스 Open API"]
  W -->|버튼 클릭 시| EXT["한투·키움·ECOS·data.go.kr·Yahoo"]
```

| 컨테이너 | 명령 | 역할 | 비고 |
|---|---|---|---|
| `story-stock` | `stockapp serve` | 화면·API, n8n 내부 배치(`/api/internal/jobs/<job>`) | 8765 포트를 127.0.0.1 에만 노출, 리버스 프록시 뒤 |
| `story-stock-collector` | `stockapp collect` | 장중 키움 WebSocket 0B 체결 → 1분봉, ka10080/ka20005 REST 보완, 한투 FHKST03010200 보조 | 세션당 200종목 한도, 구독 종목 선택(`live/universe.py`) |
| `story-stock-toss` | `stockapp toss-collect` | 토스 전 종목 1분봉(10분 주기), 전 종목 현재가(1분), 전 종목 추세, 30일 백필, 3년 백필(NAS 직행) | 같은 토스 키를 쓰는 프로세스는 하나만 |
| n8n | 외부 | `sync-master` 08:40, `reconcile` 15:40, `archive-nas` 16:00, `backup` 03:00 | 호출·실패 알림만, 로직은 앱 안(`jobs.py`) |

실제 운영 compose 파일·이미지·리버스 프록시·WireGuard 설정은 저장소에 없다(예시만). **[미확인]**

## 4. API·실시간 처리

- REST API: `api.py` 73개 경로(+ `auth.py` 로그인 경로 5개). 목록과 화면 매핑은 [02-EXISTING-FEATURES.md](02-EXISTING-FEATURES.md).
- 모든 응답은 `_ok(st, ctx, data)`로 **맥락(출처·기준 시각·수신 상태·관측 범위·자료 버전)**을 함께 돌려준다.
- **브라우저 ↔ 서버 WebSocket·SSE 없음.** 화면은 `useTimed()`가 실시간 모드에서 5초 폴링(`web/src/hooks.ts`).
- 서버 → 외부 WebSocket: 키움 `wss://api.kiwoom.com:10000/api/dostk/websocket`(수집기 전용). 한투 실시간(ws://)은 평문이라 차단(`stockp0/realtime.py`).
- 비동기 구조: FastAPI 경로 대부분은 동기 함수(스레드풀). 공용 상태 `State.lock`(RLock), 외부 호출 서비스(매크로·야후·DB 보기)는 각자 "한 번에 하나" 잠금(`Busy` → 429).
- 장시간 작업: 내부 배치는 별도 DB 연결로 실행, 같은 작업 겹침 금지(409). 추세 백테스트는 웹 프로세스 백그라운드 스레드 1개.

## 5. 배치·스케줄러

| 작업 | 위치 | 주기 | 내용 |
|---|---|---|---|
| `sync-master` | `jobs.py` | n8n 평일 08:40 | 거래일·종목·테마 마스터·전일종가(키움 ka10099/ka90001/ka90002) |
| `reconcile` | `jobs.py` | n8n 평일 15:40 | 당일 분봉 REST 재조회·보정 + 품질 대조 |
| `archive-nas` | `jobs.py`, `archive.py` | n8n 평일 16:00 | 거래일 단위 UPSERT·대조값 비교·검증된 날만 OVH 삭제 |
| `backup` | `ops.py` | n8n 매일 03:00 | SQLite 온라인 백업 + 체크섬, `backup_keep`개 유지 |
| `backfill` | `jobs.py` | 수동 | 키움·한투 REST 과거 분봉 |
| 토스 워커 내부 일정 | `live/tossfeed.py`, `tossdeep.py`, `quotes.py`, `trend.py` | 상시 | 10분 채우기, 1분 현재가·추세, 쉬는 시간 백필 |

실행 이력: Hot DB `job_runs`. 토스 3년 백필 상태: `toss_deep.db`. NAS 이관 대조: NAS `archive_log`, `archive_table_log`.

**신규 매크로·원자재 데이터를 자동 수집하는 배치는 없다.** 매크로는 화면 조회 전용(저장 안 함), 야후는 버튼을 눌렀을 때만 저장.

## 6. 캐시

- `Repo`: 실시세 오늘 분봉을 `live_ttl_s`(5초) 주기로 다시 읽는 메모리 캐시.
- 시장 스냅샷·전 종목 블록(`WideMarket`)·추세(`TrendView`) 메모리 캐시, 추세 백테스트 하루 특징 캐시(최대 60개).
- 한투·키움 토큰: 프로세스 안 재사용(`MacroService`, 수집기). 토스 토큰: 워커 하나만.
- 외부 캐시 서버(Redis 등) 없음.

## 7. 인증·권한 [소스: `auth.py`, `api.py`]

| 항목 | 내용 |
|---|---|
| 로그인 | 누니 ID(id.nuni.co.kr) OIDC Authorization Code + PKCE, 카카오. `STOCKAPP_AUTH_MODE=nuni_id`. 서명 세션 쿠키 `stock_session`(7일) |
| 접속 허용 | `STOCKAPP_ALLOWED_NUNI_SUBS` 허용 목록(개인 서비스) |
| 손님 모드 | `STOCKAPP_PUBLIC_READ=1` 이면 미로그인도 GET 조회. `/api/settings`, `/api/ops/*`, `/api/ai/logs`, `/docs` 는 403. POST 는 일부(검사·추세 백테스트·이야기 초안)만 |
| 관리자 | **역할(role) 개념 없음.** `STOCKAPP_OPS_ADMIN_SUBS`(선택)를 공급처 키 API·DB 보기 API 에서만 확인. 매크로·야후·백업 API 는 "로그인 회원이면 허용" |
| 내부 API | `X-Internal-Token`(`STOCKAPP_INTERNAL_TOKEN`), `hmac.compare_digest` |
| 로그인 없는 서버 | `STOCKAPP_AUTH_MODE=none`(기본, 로컬). 공급처 키 API 는 이때 기본 차단 |

데이터 관리 영역 권한 설계에 쓰는 개선점은 [design/01-MENU-DESIGN.md](../design/01-MENU-DESIGN.md) 5절.

## 8. 환경변수·설정

- `Settings`(`settings.py`): 기본값 < JSON(`STOCKAPP_SETTINGS`) < 환경변수 `STOCKAPP_<이름>`. 약 90개 항목.
- 비밀값은 `Settings` 에 넣지 않고 각 모듈이 환경변수에서 직접 읽는다: `KIWOOM_*`, `KIS_*`, `TOSS_CLIENT_ID/SECRET`, `BOK_ECOS_API_KEY`, `DATA_GO_KR_SERVICE_KEY`, `NAS_STOCK_DB_*`, `NUNI_ID_CLIENT_SECRET`, `STOCKAPP_INTERNAL_TOKEN`, `STOCKAPP_SECRETS_KEY`, `STOCKAPP_SESSION_SECRET`.
- 화면 등록 키(공급처 4곳: 한투·키움·ECOS·data.go.kr)는 Hot DB 에 Fernet 암호문. **토스 키는 화면 등록 대상 아님(환경변수만).**
- `.env` 파일은 앱이 자동으로 읽지 않는다(compose `env_file`).

## 9. 외부 API 연결 방식

공통 HTTP 전송 `stockp0/http.py`(`UrllibTransport`, 재시도·시간 제한), 오류 분류 `stockp0/providers/base.py`(`AuthError`, `RateLimitedError`, `ProviderError`), 비밀값 가림 `stockp0/secrets.py`(`Secret`, `REDACTOR`).
**공급처 공통 인터페이스(어댑터 추상)는 없다.** 공급처마다 클라이언트가 따로 있다(`stockp0.providers.kiwoom/kis`, `live/toss.py`, `macro.py` 안의 ECOS·data.go.kr, `yahoo.py`). 상세는 [04-DATA-PROVIDERS.md](04-DATA-PROVIDERS.md).

## 10. 시점(PIT) 처리 — 기존 핵심 원칙 [소스]

- 모든 분봉·체결 집계에 `avail`(이용 가능 시각 = 실제 저장 시각) 열. `Repo` 는 `avail ≤ as_of` 만 보여 준다.
- `Ctx(date, as_of, feed, mode, scope)`. 화면 모드 `live | fixed | replay` 는 URL 쿼리(`mode`, `date`, `t`)로 유지(`web/src/ctx.tsx`).
- 재생 검증: `TruncatedRepo` 로 매 분 그 시각까지 자료만 남긴 계산과 전체 자료 계산의 신호·근거 해시 일치를 확인(`replay.py`).
- 테마 구성 `theme_membership.valid_from/valid_to/known_at`.
- 한계(기존 문서 명시): 토스 과거 분봉은 현재 상장 종목만(생존 편향), 수정주가 아님, 거래대금은 종가×거래량 추정.

이 구조는 매크로 데이터의 "발표 시각·수정 이력" 관리로 확장할 수 있다([design/04-DATABASE-DESIGN.md](../design/04-DATABASE-DESIGN.md)).

## 11. 테스트

| 종류 | 위치 | 비고 |
|---|---|---|
| 단위·통합 | `tests/*.py` (41 파일, 381 함수) | 모의 공급처(`live_fakes.py`), 임시 MariaDB(`mysqltemp.py`), 임시 PostgreSQL(`stockp0/phase1b/pgtemp.py`) |
| 브라우저 | `web/e2e/run.mjs`, `ux.mjs`, `ux-stages.mjs` | Playwright, 합성 모드 |
| 기준선 | [STOCK-01 단계 문서](../stages/STOCK-01.md) 4절에 이번 실행 결과 기록 | |

## 12. 장애 처리 구조 [소스·문서]

- 수집기: WS 재접속 지수 백오프(1→60초), 끊긴 구간 `feed_gaps`, REST 보완, SIGTERM 시 남은 봉 저장.
- NAS 단절: 화면·수집은 OVH 로컬만 읽음 → 영향 없음. 이관은 `aborted` 후 다음 실행에서 이어서, 검증 안 된 날은 삭제 안 함.
- 외부 공급처 오류: 공급처별 분류(인증 실패/권한/호출 제한/통신/응답 오류)를 화면에 그대로 표시, 합성 값으로 대체하지 않음.
- 서버 오류: 500 + 가린 사유(`REDACTOR`), `ops_log` 기록.
- 헬스: `/api/health` 이벤트 루프에서 직접 응답(무거운 조회와 분리).

## 13. 기존 개발 규칙(문서·코드에서 읽힌 관례)

기존 CLAUDE.md 원본이 없어, 코드·문서에서 반복 확인되는 규칙을 [CLAUDE.md](../../../CLAUDE.md)에 정리했다.

1. 상태 표기 구분: 실제 운영 검증 / 합성 검증 / 구현만 완료 / 미구현, 공식 문서 확인과 실측 분리.
2. 시점 정합성(이용 가능 시각 ≤ 기준 시각), 미래 참조 금지, 같은 입력 → 같은 결과(해시).
3. 비밀값은 환경변수·암호문, 응답·로그에서 가림. 주문·계좌 API 코드 없음.
4. 외부 호출은 사용자가 버튼을 누를 때만(운영 화면) 또는 정해진 워커만. 합성 모드에서는 실제 호출 차단.
5. 오류를 합성·추정 값으로 바꾸지 않고 그대로 표시. 추정 값은 "추정"으로 표시.
6. 멱등 UPSERT, 대조 후 삭제, 거래일 단위 커밋.
7. NAS MySQL 5.6 호환(JSON·CTE·윈도우 함수·CHECK 금지, 인덱스 키 767바이트).
8. 화면 문구는 쉬운 한국어, 단위·기준 시각 명시.

## 14. 확인하지 못한 사항

| 항목 | 이유 | 확인 방법 |
|---|---|---|
| 운영 Hot DB 종류(SQLite/PostgreSQL) | 운영 `.env` 미접근. compose 예시는 SQLite 기본 | 운영 서버 `docker exec story-stock stockapp settings` 의 `db_backend` |
| 운영 DB 파일 크기·행 수 | 운영 미접근 | 운영·설정 > DB 보기 또는 `ls -la /data/stockapp` |
| 실제 compose·이미지·프록시·WireGuard 구성 | 저장소에 예시만 | 운영 서버 파일 |
| 사용 중인 n8n 워크플로 | 저장소 밖 | n8n 화면 |
| 원본 CLAUDE.md v1.0 | 이 작업환경에 없음 | 사용자가 파일을 프로젝트에 올리면 비교·병합 |
