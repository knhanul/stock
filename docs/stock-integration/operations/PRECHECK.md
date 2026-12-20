# 운영 반영 사전 점검(STOCK-03A)

- 작성: 2026-12-20, STOCK-03A. 근거 표기: **[소스]** 실제 저장소 확인, **[예시]** 저장소의 예시 파일 기준(운영 실제 파일과 다를 수 있음), **[미확인]** 운영 서버에서 확인 필요.
- 이 문서는 배포 **전에** 확인할 것만 담는다. 배포 순서는 [DEPLOY-STOCK-03.md](DEPLOY-STOCK-03.md), 되돌리기는 [ROLLBACK.md](ROLLBACK.md), 배포 후 공급처 확인은 [PROVIDER-VERIFY.md](PROVIDER-VERIFY.md).

## 1. 점검 도구 두 가지

| 도구 | 어디서 | 무엇을 | 무엇을 못 보는가 |
|---|---|---|---|
| 데이터 관리 > 시스템 관리 > **시스템 진단** (`/data/system`, 관리자) | 웹 화면 | 앱 버전·화면 빌드·Python·운영 모드·관리자 판정·엄격 모드, 웹 컨테이너 CPU·메모리·데이터 디스크, 운영 DB 종류·버전·용량·표별 행 수·마이그레이션·공급처 표, 기존 SQLite 5개 파일, yahoo.db 원자재 9종, 키움 수집기·토스 워커·n8n 내부 작업 기록, 공급처 저장 상태, PostgreSQL·NAS 준비, 엄격 모드 영향 | 호스트 전체 자원·다른 컨테이너·Docker 저장 공간·PostgreSQL 컨테이너 유무(웹은 Docker 소켓에 접근하지 않음) |
| `deploy/diag/host-precheck.sh` | OVH 호스트 셸(운영자) | 호스트 CPU·메모리·디스크, 컨테이너 목록·상태·자원, Docker 저장 공간, 볼륨 이름, PostgreSQL·MySQL 컨테이너 유무, compose 서비스 이름, 앱 백업 파일 수 | 앱 DB 내용(화면 진단으로) |

둘 다 **읽기 전용**이다. 화면 진단은 외부 공급처에 연결하지 않고, NAS 는 "NAS 연결 확인" 버튼을 누를 때만 서버 설정의 NAS 한 곳에 `SELECT VERSION()` 만 한다. 스크립트는 설치·재시작·삭제·환경변수 출력·`docker inspect`·`docker compose config` 출력을 하지 않는다.

```bash
# 호스트에서(저장소를 받아 둔 폴더 또는 스크립트만 복사해도 됨)
PRECHECK_COMPOSE_DIR=/운영/compose/폴더 PRECHECK_WEB=story-stock bash deploy/diag/host-precheck.sh -o precheck-$(date +%Y%m%d).txt
```

결과 파일은 서버에 남고 외부로 보내지 않는다. 외부 AI 검토가 필요하면 결과 파일과 화면 진단 **Markdown 내려받기** 파일을 사용자가 직접 확인한 뒤 전달한다(둘 다 비밀값·회원 ID·접속 문자열·환경변수 값을 담지 않도록 만들었지만, 공유 전 눈으로 확인).

## 2. 현재 저장소·브랜치 상태 (2026-12-20 확인) [소스]

| 항목 | 값 |
|---|---|
| STOCK-03 브랜치 | `claude/project-thread-ay9i2m` = `072dfd0` (STOCK-02 `b4f7194` 포함) |
| **main** | **`072dfd0`** — 2026-12-20 20:48 UTC 사용자 푸시로 main 이 STOCK-03 커밋까지 앞으로 감기됨(GitHub 활동 기록 `77d5614 → 072dfd0`). 즉 STOCK-02·03 은 **이미 main 에 있다** |
| STOCK-02 이전 main | `77d5614`(PR #8, STOCK-01 문서) — 코드 기준으로는 `f6a1e89`(DB 보기 NAS) 이후 변경 없음 |
| STOCK-03A 브랜치 | `claude/project-thread-20bs8i`(main `072dfd0` 위) |
| 배포 자동화 | 저장소에 없음(`.github/workflows` 없음, CI·CD 없음). 운영 서버 반영은 수동 [소스] |
| 운영 서버가 지금 어느 커밋인지 | **[미확인]** — 이미지에 커밋 정보가 없었다. STOCK-03A 부터 `STOCKAPP_BUILD_COMMIT` 를 넘기면 진단 화면에 표시 |

### 2.1 `77d5614`(STOCK-02 이전) → `072dfd0`(STOCK-03) 비교 [소스]

- 전체 88개 파일, +5,410 / −443 줄. 이 중 문서·화면 사진 외 코드·시험·배포 파일 38개(+2,132 / −98, `src`·`tests`·`deploy`·`pyproject.toml` 기준 19개).
- STOCK-03A 추가분은 [stages/STOCK-03A.md](../stages/STOCK-03A.md) 9절.

| 구분 | 내용 |
|---|---|
| 신규 기능 | 3영역 상단 메뉴(시장 이야기·투자 분석·데이터 관리)와 좌측 접이식 메뉴, `/stories` 안내, `/data` 대시보드, `/data/providers`(공급처 7곳·인증정보·연결 확인·이력·이용조건), `/data/collect`·`/data/browse`(기존 화면 재사용), FRED 연결 확인, 관리자 판정(`admin.py`) |
| 신규 백엔드 모듈 | `admin.py`, `dataarea.py`, `provider_registry.py`, `provider_hub.py`, `fred.py` (+ STOCK-03A `sysdiag.py`) |
| 신규 API | `/api/data/overview`, `/api/data/clock`, `/api/data/providers*` (+ STOCK-03A `/api/data/system`, `/export`, `/nas-check`) — 모두 관리자만 |
| 기존 기능 변경 | ① `/api/ops/providers*`(운영·설정 > 데이터 공급처 연결): 관리자 설정이 없으면 **차단**(이전: 허용 회원 전체) ② 키움 연결 확인: 웹이 토큰을 발급하지 않고 수집기 기록으로 판정 ③ `/api/auth/me` 에 `admin`·`admin_configured`·`admin_reason`·`admin_strict`·`data_area` 필드 추가(기존 필드 유지) ④ `/ops` 화면은 관리자에게 데이터 관리 > 시스템 관리로 보임(경로 유지) |
| 기존 URL | 모두 유지(`/`, `/theme`, `/symbol`, `/watch`, `/lab`, `/story`, `/trend-lab`, `/experiment`, `/replay`, `/batch`, `/ops`) |
| 신규 환경변수 | `STOCKAPP_OPS_ADMIN_STRICT`(기본 꺼짐), `STOCKAPP_DATA_AREA`(기본 켜짐), `FRED_API_KEY`(선택, 화면 등록 가능). 의미가 바뀐 기존 변수: `STOCKAPP_OPS_ADMIN_SUBS`(이제 데이터 관리·공급처 키에 **필수**). STOCK-03A: `STOCKAPP_BUILD_COMMIT`·`STOCKAPP_BUILD_TIME`(선택, 진단 표시용) |
| 신규 마이그레이션 | `005_provider_hub.sql`(sqlite·postgres): `provider_check_log`, `provider_terms` 두 표 **추가만** |
| 패키지 | 변경 없음(`pyproject.toml` 의 변경은 STOCK-02 이전 커밋에서 이미 반영된 `cryptography` 등. STOCK-02·03·03A 는 패키지 추가 없음) |
| Docker 구성 | 변경 없음(예시 compose 주석 2줄만, STOCK-02 이전) |
| 충돌 가능성 | main 이 이미 `072dfd0` 이므로 STOCK-03A 브랜치는 main 위에서 **빨리 감기 병합 가능**(충돌 없음). 운영 서버에 커밋되지 않은 수정본이 있다면 [미확인] |

## 3. 배포 전 확인 목록

표의 "확인" 칸은 운영자가 채운다. 확인 못 한 것은 **미확인**으로 둔다.

| # | 항목 | 확인 방법 | 기대값 | 확인 |
|---|---|---|---|---|
| P1 | 운영 서버의 현재 커밋·이미지 | `docker images story-stock`, 배포 기록 | 기록 | 미확인 |
| P2 | 운영 compose 파일 위치·서비스 이름 | `host-precheck.sh` 6절 | story-stock·story-stock-collector·story-stock-toss | 미확인 |
| P3 | **웹과 토스 워커가 같은 폴더를 보는지** | compose 의 `volumes`·`STOCKAPP_DATA_DIR` 비교(값만 눈으로) | 두 컨테이너에서 `toss.db` 가 같은 파일 | 미확인 — 예시 파일은 어긋나 있음(4절) |
| P4 | 호스트 남은 디스크 | `host-precheck.sh` 3절 | 백업 1벌 + 여유(백업 크기 ≈ stockapp.db 크기) | 미확인 |
| P5 | 호스트 메모리·컨테이너 사용량 | `host-precheck.sh` 2·4절 | — | 미확인(U14) |
| P6 | `.env` 에 `STOCKAPP_SECRETS_KEY` 있음(값 출력 금지) | `docker exec story-stock sh -c 'test -n "$STOCKAPP_SECRETS_KEY" && echo 있음 \|\| echo 없음'` | 있음. **바꾸지 않는다**(바꾸면 화면 등록 키를 못 읽음) | 미확인 |
| P7 | `.env` 에 `STOCKAPP_OPS_ADMIN_SUBS` 준비 | 본인 누니 회원 ID(로그인 상태에서 상단 이름에 마우스) | 본인 ID 1개 | 미확인 |
| P8 | `STOCKAPP_OPS_ADMIN_STRICT` 없음(처음엔 끔) | `.env` 확인 | 없음 또는 0 | 미확인 |
| P9 | 운영 DB 종류 | 현재 운영 `/api/ops/status` 의 `db_backend` 또는 배포 후 진단 화면 | sqlite(예상) | 미확인(U1) |
| P10 | 백업 완료 | [ROLLBACK.md](ROLLBACK.md) 2절 | 파일·체크섬 | 배포 당일 |
| P11 | 장 시간 피하기 | KST 평일 08:00~16:40 외(키움 수집·토스 채우기·16:00 이관) | 장 마감 뒤 또는 주말 | 배포 당일 |
| P12 | n8n 작업과 겹치지 않기 | 03:00 backup, 08:40 sync-master, 15:40 reconcile, 16:00 archive-nas(runbook 기준) | 그 시각 피함 | 배포 당일 |

## 4. 저장소에서 발견한 확인 필요 사항

1. **토스 DB 공유 볼륨(예시 파일)** [예시]: `deploy/docker-compose.live.example.yml` 에서 웹은 `stockapp-data:/data` + `STOCKAPP_DATA_DIR=/data/stockapp`(파일은 볼륨 안 `stockapp/` 폴더), 토스 워커는 `stockapp-data:/data/stockapp` + 같은 `STOCKAPP_DATA_DIR`(파일은 볼륨 맨 위)로 적혀 있다. 이대로면 웹이 보는 `toss.db`·`quotes.db` 와 토스 워커가 쓰는 파일이 **다른 위치**다. 운영 화면에 토스 자료가 보이고 있다면 운영 compose 는 이미 맞게 되어 있을 것이다 → 배포 후 진단 화면 "토스 워커" 가 **미확인**이면 이 문제를 먼저 본다. 예시 파일은 이 단계에서 고치지 않았다(운영 실제 파일 확인 전, Docker 구성 유지 원칙).
2. **동시 시작 시 마이그레이션 경합** [소스]: 웹(`serve`)과 키움 수집기(`collect`)가 둘 다 시작할 때 `Repo.init_live()` → `Database.migrate()` 를 부른다. 같은 순간에 시작하면 늦은 쪽이 `schema_migrations` 기록에서 중복 오류로 한 번 종료될 수 있다(`restart: unless-stopped` 로 다시 뜨며 두 번째엔 적용된 것으로 보고 넘어감, 표는 `IF NOT EXISTS` 라 데이터 영향 없음). → 배포 순서에서 **웹 먼저, 정상 확인 뒤 수집기**.
3. **앱 백업 범위** [소스]: `backup` 작업·`stockapp backup` 은 `stockapp.db` 만 백업한다. `toss.db`·`quotes.db`·`toss_deep.db`·`yahoo.db` 는 포함되지 않는다 → [ROLLBACK.md](ROLLBACK.md) 2절에서 따로 복사.
4. **psycopg 미포함** [소스]: 운영 이미지 묶음 `.[ops]` 에 PostgreSQL 드라이버가 없다(U18). STOCK-04 전 결정(패키지 변경은 사용자 승인).
5. **커밋 정보 없음** [소스]: 이미지에 커밋 정보를 남기는 장치가 없었다. STOCK-03A 진단은 `STOCKAPP_BUILD_COMMIT` 환경변수가 있으면 표시한다(선택, [DEPLOY](DEPLOY-STOCK-03.md) 3절).

## 5. 005_provider_hub.sql 점검 [소스]

| 항목 | 결과 |
|---|---|
| 내용 | `CREATE TABLE IF NOT EXISTS provider_check_log`, `provider_terms` + 색인 2개. 기존 표 변경·삭제 없음 |
| SQLite·PostgreSQL 차이 | 기본키 열만 다름(`INTEGER PRIMARY KEY` / `BIGINT GENERATED BY DEFAULT AS IDENTITY`). 나머지 같음 |
| 적용 방법 | 별도 명령 없음. 웹·수집기 시작 시 `Database.migrate()` 가 `schema_migrations` 에 없는 파일만 순서대로 한 번 적용(한 트랜잭션, SQLite 는 `BEGIN IMMEDIATE`) |
| 중복 실행 안전 | `schema_migrations` 로 한 번만. 기록이 없어도 `IF NOT EXISTS` 라 다시 실행해도 오류 없음(시험 `test_pending_migration_reported` 에서 기록을 지운 뒤 재시작 시 재적용 확인) |
| 기존 데이터 | 보존. 인증정보 표(`provider_credentials`·`provider_state`)·암호화 키는 건드리지 않음 |
| 되돌리기 | 이전 이미지로 돌아가면 두 표는 남지만 이전 코드는 읽지 않음(영향 없음). 표를 지울 필요 없음 |
| 확인 | 배포 후 진단 화면 > 운영 DB > `005_provider_hub.sql` **적용됨**, 공급처 표 4개 **정상** |
