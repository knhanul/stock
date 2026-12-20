# STOCK-02·03·03A 운영 배포 절차

- 작성: 2026-12-20, STOCK-03A. **이 문서는 절차만 정리한다. 실제 배포·main 병합은 사용자의 별도 지시 후.**
- 근거: **[소스]** 저장소 확인, **[예시]** 저장소 예시 파일(`deploy/*.example*`) 기준, **[미확인]** 운영 서버 실제 설정. 운영 서버에 접근하지 못해 실제 compose·.env·이미지 빌드 방식은 확인하지 못했다.
- 사전 점검: [PRECHECK.md](PRECHECK.md). 되돌리기: [ROLLBACK.md](ROLLBACK.md). 배포 후 확인: [PROVIDER-VERIFY.md](PROVIDER-VERIFY.md).

## 1. 현재 서비스 구성 [예시·소스]

| 서비스(compose) | 명령 | 역할 | 쓰는 파일 | 외부 연결 |
|---|---|---|---|---|
| `story-stock` | `stockapp serve --host 0.0.0.0 --port 8765` | 화면+API, n8n 이 부르는 내부 작업 API(`/api/internal/jobs/*`), NAS 이관(archive-nas 작업) | `stockapp.db`(읽기·운영 기록), `yahoo.db`(야후 저장 버튼), 읽기: `toss.db`·`quotes.db` | 버튼을 누를 때만 공급처 조회, NAS(WireGuard) |
| `story-stock-collector` | `stockapp collect` | 키움 WebSocket·REST 장중 수집(한투 보완) | `stockapp.db`(Hot DB 쓰기, 하트비트 `meta.collector_status`) | 키움·한투 |
| `story-stock-toss` | `stockapp toss-collect` | 토스 분봉·현재가·추세, 30일 백필, 3년 백필→NAS. **토스 토큰 발급 유일 프로세스** | `toss.db`, `quotes.db`, `toss_deep.db` | 토스, NAS |
| n8n(별도) | — | 08:40 sync-master, 15:40 reconcile, 16:00 archive-nas, 03:00 backup → `POST /api/internal/jobs/<job>`(`X-Internal-Token`) | — | 웹 API 만 |

- 웹 포트는 `127.0.0.1:8765` 에만 열고 리버스 프록시 뒤에서 공개 [예시]. 리버스 프록시·WireGuard 실제 설정 **[미확인]**(U11).
- 헬스 체크: 웹 컨테이너가 `/api/health` 를 60초마다 [예시].

## 2. 영구 볼륨과 DB 위치(논리 구성) [예시·소스]

| 논리 이름 | 파일(데이터 폴더 기준) | 쓰는 프로세스 | 읽는 프로세스 | 앱 백업 포함 |
|---|---|---|---|---|
| 기존 운영 DB(Hot) | `stockapp.db` (+`-wal`) | 수집기, 웹(운영 기록·키 저장), 배치 | 웹 | 포함(`backups/stockapp-*.db`) |
| 토스 분봉 | `toss.db` | 토스 워커 | 웹(시장 폭·진단) | **미포함** |
| 현재가·추세 | `quotes.db` | 토스 워커 | 웹 | **미포함** |
| 3년 백필 작업 | `toss_deep.db` | 토스 워커 | 웹(DB 보기·진단) | **미포함**(임시 성격) |
| 야후 원자재 | `yahoo.db` | 웹(저장 버튼) | 웹 | **미포함** |
| 앱 백업 | `backups/` | 웹(backup 작업) | — | — |
| NAS MySQL `nuni_stock` | NAS(호스트 밖) | 웹(archive-nas)·토스 워커(3년 백필) | 웹(DB 보기·진단 버튼) | NAS 자체 백업 **[미확인]**(U9) |

- 데이터 폴더 = `STOCKAPP_DATA_DIR`(예시 `/data/stockapp`), Docker 이름 있는 볼륨 `stockapp-data` [예시].
- **토스 DB 공유**: 웹과 토스 워커가 같은 `toss.db` 를 봐야 한다. 예시 파일의 볼륨 연결점이 서로 달라(웹 `/data`, 토스 `/data/stockapp`) 같은 `STOCKAPP_DATA_DIR` 에서 서로 다른 위치가 된다 → 운영 파일 확인 필요([PRECHECK](PRECHECK.md) 4절 1).
- 설정 파일: `./config:/config:ro`(`krx_holidays.txt` 등) [예시].

## 3. 웹 이미지 빌드 [예시·소스]

- 화면 빌드 결과(`src/stockapp/web/static`)는 저장소에 커밋되어 있어 **이미지 빌드 때 Node 가 필요 없다**. STOCK-03A 브랜치의 화면 번들: `index-*.js` 이름은 [stages/STOCK-03A.md](../stages/STOCK-03A.md) 9절.
- 예시 Dockerfile: `python:3.13-slim`, `pip install ".[ops]"`, `stockapp serve`. 운영 이미지가 같은 방식인지 **[미확인]**.
- 세 서비스가 같은 이미지(`story-stock:latest`)를 쓴다 [예시] → 이미지를 새로 만들면 세 컨테이너 모두 새 코드가 된다(재시작할 때).

```bash
# 운영 서버, 저장소 폴더에서(예시). 브랜치·태그 이름은 배포 지시 때 정한다.
git fetch origin && git checkout <배포할 커밋>
git rev-parse --short HEAD                    # 배포 기록에 남김
docker tag story-stock:latest story-stock:before-stock03   # 되돌리기용 이전 이미지 보존(ROLLBACK 1절)
docker build -f <운영 Dockerfile> -t story-stock:latest .
```

- (선택) 진단 화면에 커밋을 보이려면 `.env` 또는 compose `environment` 에 `STOCKAPP_BUILD_COMMIT=<git rev-parse HEAD 값>` 을 넣는다. 커밋 해시는 비밀값이 아니다. 넣지 않아도 동작에는 영향 없음.

## 4. 환경변수 전달 [예시·소스]

- 비밀값은 `env_file: .env`(Git 제외)로만. compose `environment` 에는 `STOCKAPP_MODE`·`STOCKAPP_DATA_DIR`·`TZ` 같은 비밀 아닌 값만 [예시].
- 웹·수집기는 같은 `.env`, 토스 워커는 `TOSS_CLIENT_ID`·`TOSS_CLIENT_SECRET` 를 가진다(토스 키를 쓰는 프로세스는 하나) [예시].

### 4.1 이번 반영에 필요한 웹 `.env`

| 변수 | 필수 | 값 | 비고 |
|---|---|---|---|
| `STOCKAPP_AUTH_MODE` | 기존 | `nuni_id` | 기존 유지 |
| `STOCKAPP_ALLOWED_NUNI_SUBS`, `NUNI_ID_*`, `STOCKAPP_SESSION_SECRET` | 기존 | 기존 값 | 변경 없음 |
| `STOCKAPP_SECRETS_KEY` | 기존 | **기존 값 그대로** | 바꾸면 화면에 등록한 키를 복호화하지 못함. 재암호화 하지 않음 |
| `STOCKAPP_OPS_ADMIN_SUBS` | **필수(이번)** | 본인 누니 회원 ID | 없으면 데이터 관리 전체와 기존 운영·설정 > 데이터 공급처 연결이 **차단** |
| `STOCKAPP_OPS_ADMIN_STRICT` | 선택 | 처음엔 넣지 않음(꺼짐) | 5절 절차로 나중에 켬 |
| `STOCKAPP_DATA_AREA` | 선택 | 넣지 않음(켜짐) | `0` 이면 데이터 관리 영역만 끔(문제 시 즉시 끄기) |
| `FRED_API_KEY` | 선택 | — | 화면 등록으로 대신 가능(U12) |
| `STOCKAPP_INTERNAL_TOKEN` | 기존 | 기존 값 | n8n 내부 작업 |
| `NAS_STOCK_DB_*` | 기존 | 기존 값 | 진단 화면 NAS 버튼이 같은 값을 씀(표시 안 함) |
| `STOCKAPP_BUILD_COMMIT`·`STOCKAPP_BUILD_TIME` | 선택(STOCK-03A) | 커밋 해시·빌드 시각 | 진단 표시용 |

수집기·토스 워커 `.env` 는 **변경 없음**.

## 5. 관리자 엄격 모드 전환 절차

엄격 모드(`STOCKAPP_OPS_ADMIN_STRICT=1`)는 기존 운영 API(`/api/ops/*`, `/api/settings`)에도 관리자 판정을 적용한다. 기본 꺼짐, 끄면 즉시 원복(웹 재시작).

| 기능 | 지금(꺼짐) | 켜면 |
|---|---|---|
| 운영·설정 > 일반 설정·진단·품질 대조·백업 버튼 | 로그인 회원 | 관리자만 |
| 운영·설정 > 데이터 공급처 연결 | 관리자만(STOCK-03) | 관리자만 |
| DB 보기 | 관리자만(관리자 설정 시) | 관리자만 |
| 매크로 데이터 조회·CSV(외부 조회 포함) | 로그인 회원 | 관리자만 |
| 야후 원자재 조회·저장(외부 조회 포함) | 로그인 회원 | 관리자만 |
| 투자 분석·시장 이야기·기법 연구소·시뮬레이션·다시보기 | 회원/손님 기존대로 | **영향 없음** |
| `/api/health`(도커 헬스 체크) | 누구나 | **영향 없음** |
| `/api/internal/jobs/*`(n8n) | 내부 토큰 | **영향 없음** |
| 키움 수집기·토스 워커 | 웹 API 를 쓰지 않음 | **영향 없음** |

시험으로 확인: `tests/test_stock03a_sysdiag.py::test_strict_impact_and_unaffected_functions`, `tests/test_stock02_data_admin.py::test_strict_switch_applies_admin_to_existing_ops`.

순서:
1. `STOCKAPP_OPS_ADMIN_SUBS` 를 넣고 웹 재시작(엄격 모드 꺼진 채).
2. 본인 계정으로 로그인 → 상단 **데이터 관리**가 보이는지 → **데이터 관리 > 시스템 관리 > 시스템 진단**에서 "관리자 권한 확인 **확인됨**", "관리자 엄격 모드 영향" 카드의 안내가 "엄격 모드를 켜도 본인은 기존 운영·설정을 계속 쓸 수 있습니다"인지 확인.
3. 다른(일반) 회원이 매크로·야후 기능을 쓰고 있지 않은지 확인(개인 서비스라 보통 없음).
4. `.env` 에 `STOCKAPP_OPS_ADMIN_STRICT=1` 추가 → 웹만 재시작(`docker compose up -d story-stock`).
5. 진단 화면에서 "관리자 엄격 모드 **켜짐**", 투자 분석 화면 정상, `/api/health` 정상, 다음 n8n 작업 결과 정상 확인.
6. 문제가 있으면 변수를 지우고 웹 재시작(즉시 원복).

**실제 운영 서버의 환경변수 변경은 이 단계에서 하지 않았다.** 엄격 모드 적용 여부는 사용자 결정으로 남는다.

## 6. 배포 순서(지시가 있을 때)

장 마감 뒤(KST 평일 16:40 이후, n8n 작업 시각 피함) 또는 주말.

1. **사전 점검**: [PRECHECK.md](PRECHECK.md) 3절 P1~P12. `host-precheck.sh` 결과 저장.
2. **백업**: [ROLLBACK.md](ROLLBACK.md) 2절(앱 DB 온라인 백업 + 다른 SQLite 파일 복사 + 이전 이미지 태그).
3. **코드 반영**: 배포 지시된 커밋으로 이미지 빌드(3절). main 병합은 사용자 지시 후.
4. **.env 갱신**: `STOCKAPP_OPS_ADMIN_SUBS` 추가(엄격 모드는 넣지 않음). 다른 값 변경 없음.
5. **웹만 먼저 재시작**: `docker compose up -d story-stock` → 시작 로그에 오류 없는지, `/api/health` 200. 이때 `005_provider_hub.sql` 이 자동 적용된다(PRECHECK 5절).
6. **관리자 확인**: 로그인 → 시스템 진단: 마이그레이션 `005` 적용됨·공급처 표 4개 정상·기존 SQLite 파일 보임·야후 9종 건수가 배포 전과 같음·관리자 확인됨.
7. **수집기 재시작**: `docker compose up -d story-stock-collector`(키움 인증정보 개정 번호를 다시 읽음). 장중이 아닐 때.
8. **토스 워커**: 코드 변경 영향 없음. 같은 이미지라 재시작하면 새 코드지만 동작은 같다. 장 마감 뒤 재시작 권장(`stop_grace_period` 30초 동안 남은 분봉 저장).
9. **배포 후 확인**: 시스템 진단 **Markdown 내려받기**로 기록 남김 → [PROVIDER-VERIFY.md](PROVIDER-VERIFY.md) 순서로 공급처 확인.
10. **엄격 모드**: 필요하면 5절(별도 결정).

## 7. 마이그레이션 실행 방식 [소스]

- 별도 마이그레이션 명령은 없다. 웹(`serve`)과 키움 수집기(`collect`)가 시작할 때 `Repo.init_live()` 에서 `Database.migrate()` 가 아직 적용하지 않은 `migrations/<방언>/NNN_*.sql` 을 순서대로 한 번 적용하고 `schema_migrations` 에 기록한다. 토스 워커는 자기 `toss.db` 표만 만든다.
- 둘을 동시에 시작하면 경합 가능(PRECHECK 4절 2) → 6절 순서대로 웹 먼저.
- PostgreSQL Hot DB(선택 구성)일 때도 같은 방식으로 `migrations/postgres/` 가 적용된다. 운영이 PostgreSQL 인지 **[미확인]**(U1, 진단 화면으로 확인).

## 8. 배포 자동화

- 저장소에는 CI·CD·배포 스크립트가 없다 [소스]. 운영 서버에서 수동으로 빌드·재시작하는 것으로 보인다 **[미확인]**.
- n8n 은 배치 호출만 하고 배포는 하지 않는다 [소스: docs/live/runbook.md].
