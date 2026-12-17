# 단계 보고: 실제 시세 적재 · OVH/NAS 2단 저장 · n8n 배치 (STOCK-LIVE-01)

2026-12-17 · 브랜치 `claude/project-thread-akozas` (main `69e4f96` 기준) · 검증 구분: **모의 검증만, 실제 연결 검증 없음**

## 1. 요청 범위와 완료 항목

| 요청 | 상태 | 구현 |
|---|---|---|
| `STOCKAPP_MODE=synthetic\|live` 전환, 합성 전용 잠금 해제 | 모의 검증 | `settings.mode`, 마이그레이션 002(`symbols.origin` 에 `live` 허용), `Repo.init_live`·`assert_origin`(출처가 모드와 다른 DB는 열지 않음) |
| Hot 보관 N거래일(`STOCKAPP_HOT_RETENTION_DAYS`, 기본 30) | 모의 검증 | `archive.archive_to_nas` 롤링 삭제(대조 일치 날만) |
| 장중 화면·지표는 OVH 로컬만 | 모의 검증 | 화면 서버는 증권사·NAS 에 붙지 않음. 실시세 모드는 실제 시계, 오늘 분봉 5초 캐시 갱신 |
| NAS MySQL 5.6 스키마 `migrations/mysql/` | 임시 MariaDB 10.11 실행 + 5.6 정적 검사 | 8개 표 + `archive_log`, InnoDB·utf8mb4_unicode_ci, 키 767바이트 이하 |
| 멱등 UPSERT 이관·건수 대조·미이관 자동 재개 | 모의 NAS + 임시 MariaDB | 거래일 단위 커밋, 대조값(건수·거래량 합·종가 합 등) 다른 날만 이관 |
| 수집 워커 `stockapp collect`(키움 WS·REST, 한투 보조, 백오프 재접속, feed_gaps) | 모의 키움·한투·WS | `stockapp/live/collector.py`, `source.py`, `store.py` |
| 배치 CLI + 내부 API(`X-Internal-Token`) | 모의 검증 | `stockapp/jobs.py`, `POST /api/internal/jobs/{sync-master,reconcile,archive-nas,backup}` |
| `/api/health` 에 모드·수집기 상태·`last_bar_ts` | 모의 검증 | `api.health`, 수집기 하트비트(meta) |
| 주문·계좌 코드 금지, 비밀값 비출력 | 시험으로 확인 | 계좌 관련 변수·API 없음. 로그·상태·job_runs 에 키·토큰·NAS 암호 없음 시험 |

## 2. 변경 파일·결정·영향

- 신규: `src/stockapp/live/{__init__,source,store,collector,labelcheck}.py`, `src/stockapp/jobs.py`, `src/stockapp/archive.py`,
  `src/stockapp/migrations/{sqlite,postgres}/002_live.sql`, `src/stockapp/migrations/mysql/001_init.sql`,
  `tests/{live_fakes,mysqltemp}.py`, `tests/test_{live_collect,archive_nas,live_jobs_api}.py`, `deploy/*.example*`, `docs/live/*`.
- 수정: `stockapp/{settings,repo,db,api,cli,ops,replay,timeutil,auth}.py`, `stockp0/providers/kiwoom.py`(TR 2개·메서드 2개 추가, 기존 경로 불변), `pyproject.toml`(`nas`·`ops` 선택 의존성), `.env.example`.
- 주요 결정
  - 분 인덱스 규칙은 기존(m=0..389, 봉 시작 기준) 유지. 15:30 단일가 체결은 m=389, 15:20~15:29 는 비어 있는 게 정상(실시세 품질 규칙·수신 상태 판단에 반영).
  - 거래대금: WebSocket 집계 봉은 체결가×수량 합(정확), REST 봉은 종가×거래량 **추정**(`src` 로 구분, 품질 결과에 건수 표시).
  - 부분 봉(구독 직후·재접속·끊김 분)은 저장하지 않고 REST 봉으로 채운다. `avail` 은 실제 저장 시각(재생 시 미래 참조 방지). 지수 분봉은 값만 갱신하고 처음 avail 유지.
  - 서비스 상태 표는 OVH 에만, 시세 4표 + 기준 4표만 NAS 로. 거래일·종목·테마 표는 OVH 에서 지우지 않는다.
  - 실시세 품질 대조(`ops.quality_live`)는 합성 규칙 중 실시세에 맞지 않는 두 규칙(거래대금=종가×거래량, 390분 모두 존재)을 정보로 돌렸다.
  - 내부 API 는 누니 ID 로그인 잠금과 별개로 토큰으로만 보호(`/api/internal/` 경로는 로그인 미들웨어 통과, 토큰 없으면 503).
  - `stockapp backup` CLI 는 `--keep`·`STOCKAPP_BACKUP_KEEP`·실시세 모드일 때만 오래된 백업을 정리(합성 기본 동작은 그대로).
- 기존 동작 영향: 합성 모드 기본값·출력 동일(`/api/health` 에 `mode`·`collector`·`last_bar_ts` 필드만 추가). `stockp0` 도움말 5종 해시 동일.

## 3. 실행한 명령과 결과 (자료: 모의만)

- `pytest` 전체 **292 passed**(신규 21개 포함, 임시 PostgreSQL 16 클러스터·임시 MariaDB 10.11 서버 실제 실행 포함).
- `node web/e2e/run.mjs` 32/32, `node web/e2e/ux.mjs` 138/138 (합성 모드 화면 회귀).
- 모의 시험 구간: 2026-12-17(목) 15:00~15:32 가상 시각(FakeClock), 5종목·10초 간격 체결, 끊김 1회(15:10:25)+재접속 거부 5회.
- `stockp0 {,synthetic,preflight,live,summarize} --help` 변경 전후 동일.

## 4. 미검증·제약 (설정 이름만)

- 실제 키움(`KIWOOM_ENV=real`)·한투(`KIS_ENV=real`)·NAS(`NAS_STOCK_DB_*`) 연결: 이 컨테이너는 증권사 호스트·NAS 에 닿지 않아 **실행하지 않음**.
- MySQL 5.6.30 실서버 DDL 실행(시험은 MariaDB 10.11). 분봉 시각 표기(end/start, `STOCKAPP_KIWOOM_BAR_LABEL`·`STOCKAPP_KIS_BAR_LABEL`) — 첫 실측일 `stockapp check-bar-label` 로 확정.
- 장중 1일 연속 부하(구독 100~200종목), ka10032 페이지 크기, ka10080 페이지당 범위, 키움 호출 한도 실측.
- 휴장일 파일(`STOCKAPP_HOLIDAYS_FILE`) 미설정 시 공휴일 판단 불가. 원천 자료 장기 보관 이용 권한 확인은 사람 몫.

## 5. 다음 단계 인터페이스

- 운영: `docs/live/runbook.md` 3~6절 순서. n8n 은 `POST /api/internal/jobs/<job>` + `X-Internal-Token`.
- NAS 분석: `nuni_stock.bars_1m`(PK symbol,date,m / KEY date,m), `archive_log`(일자별 대조값·상태·OVH 삭제 시각).
- 후속 후보(지시 전 미구현): 호가(0D)·체결강도 적재, NXT·통합 시세 동시 수집, NAS 를 이용한 장기 재생·일괄 검증, 다중 WebSocket 세션(200종목 초과).
