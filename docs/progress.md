# 진행 기록 (STOCK-01B-12, 1B~12차)

세션이 끊기면 **"다음에 할 일"의 첫 미완료 항목부터** 재개한다. 단계마다 변경 파일·검증·제약·인터페이스를 아래에 쌓는다.

- 브랜치: `claude/project-thread-d101pb` (main `fd122fb`에서 시작)
- 지시서: STOCK-01B-12.md (프로젝트 업로드), 공통 지침: `/mnt/project-files/CLAUDE.md` v1.0 (수정하지 않음, 저장소 루트에 없음)
- 상태 구분: **실제 운영 검증** / **합성 검증** / **구현만 완료** / **미구현**
- 이번 실행은 합성 전용: 실제 키·증권사 호출·외부 AI·실제 알림·배포 없음
- 통합 결과: [`docs/integration/report.md`](integration/report.md), 실행법: [`docs/integration/runbook.md`](integration/runbook.md)

## 시작 상태 (2026-12-17 15:2x KST)

- main에 0차(PR 1·2)와 1A(PR 3) 병합 확인. 1A 중복 구현 없음.
- `pytest` → 113 passed (1A 보고서의 113개와 같음).
- 환경: Linux 4코어, Python 3.13, Node 22, PostgreSQL 16 바이너리(/usr/lib/postgresql/16/bin).
- 기존 CLI 도움말 10종(stockp0)·5종(stockp1a) 기준본 저장 후 대조.

## 단계 상태표

실제 운영 검증은 어느 단계도 하지 않았다(실서버·실데이터 없음).

| 단계 | 상태 | 핵심 산출물 |
|---|---|---|
| 첫 작업 `stockp0 live --diagnostics` | 합성 검증 | `src/stockp0/diagnostics.py`, `docs/diagnostics/runbook.md` |
| 1B 수집·저장 | 합성 검증 (PostgreSQL은 격리 임시 클러스터에서 서버 실행 검증) | `src/stockp0/phase1b/`, `stockp1b` |
| 2차 시장 요약 | 합성 검증 | `stockapp/market.py`, 화면 "시장" |
| 2차 테마 흐름 | 합성 검증 | `market.theme_states`, 화면 "테마" |
| 3차 종목 발굴 | 합성 검증 | `stockapp/discovery.py`, 화면 "종목" |
| 4차 기법 분해·조합 검증 | 합성 검증 | `stockapp/engine/`(지표 DAG·조건 AST·충돌 검사), 12개 후보 |
| 5차 실시간 모니터링 | 합성 검증 | `stockapp/monitor.py`, 화면 "관찰" |
| 6차 이야기 차트 | 합성 검증 | `stockapp/story.py`, 화면 "이야기 차트" |
| 7차 기법 연구소 | 합성 검증 | `stockapp/lab.py`, 화면 "연구소" |
| 8차 가상 실험 | 합성 검증 | `stockapp/experiment.py`, 화면 "가상 실험" |
| 9차 재생 | 합성 검증 | `stockapp/replay.py`, 화면 "재생" |
| 10차 일괄 검증 | 합성 검증 | `stockapp/batch.py`, 화면 "일괄 검증" |
| 11차 AI 해설 | 구현만 완료(모의 응답기로 합성 검증, 실제 OpenClaw 미연결·기본 꺼짐) | `stockapp/ai.py` |
| 12차 운영 안정화 | 합성 검증(로컬), 실제 장중 안정성 미검증 | `stockapp/ops.py`, `stockapp` 명령, 화면 "운영" |
| 실측 비교 도구 | 합성 검증(가짜 결과·stockp0 합성 결과로) | `stockapp compare-runs` |

## 첫 작업: 진단 모드

- 변경: `src/stockp0/diagnostics.py`(신규), `realtime.py`(`Received.perf_ns` 기본 None, `RealtimeSession.diag` 기본 None, `WebsocketsConnection(diag_stamps=False)`·`backlog()`), `measurement.py`(diag 있을 때만 조회 정체 기록), `runner.run_live(diagnostics=False)`, `cli.py`(`live --diagnostics`).
- 기본 경로: `diag is None`이면 기존 코드 그대로 실행. `stockp0` 도움말 10종 중 `live`만 옵션 1줄 추가.
- 시험 `tests/test_diagnostics.py` 10개. 실제 증권사 서버·Windows 미실행.

## 1B

- `stockp0/phase1b/`: `pgtemp.TempPostgres`(유닉스 소켓만, 임시 폴더, 끝나면 삭제), `store_pg.PostgresStore`(SQLite 저장소와 같은 인터페이스, 재접속·재시도), `settings.CollectSettings`(STOCK_COLLECT_*), `cli`(`stockp1b bench|pg-verify|settings`).
- 1A 변경: 계측 표본 상한(`BoundedHistogram`), `run_session(store=…)`, `Scenario.burst`(기본 None).
- 시험 `tests/test_phase1b.py` 12개. 부하 결과 `docs/phase1b/bench_*.json`, 보고 `docs/phase1b/report.md`.

## 2~12차 (`src/stockapp/`)

- 공통: 합성 시장 생성기(`synth.py`, 18거래일·37종목·6테마·상장/폐지·구성 변경·수신 공백·거래정지), 시점 정합성(`repo.Ctx`, 이용 가능 시각 ≤ 기준 시각), 지표 DAG(같은 노드 한 번 계산), 조건 AST(AND·OR·NOT·THEN·HOLD·CROSS·COUNT, 구간 교집합 충돌 검사).
- API `stockapp/api.py`(모든 응답에 맥락), 명령 `stockapp/cli.py`, 화면 `web/`(React+TS, 빌드 결과 `src/stockapp/web/static`).
- 시험: `tests/test_stockapp_engine.py`(36), `tests/test_stockapp_service.py`(17, PostgreSQL 포함), 브라우저 `web/e2e/run.mjs`(31 항목).

## 마지막 검증 (2026-12-17 KST 저녁)

- `pytest` 전체 188 passed (websockets DeprecationWarning만).
- `npm run typecheck`·`npm run build` 통과, 브라우저 전체 흐름 31/31 통과(`docs/integration/screens/e2e-result.json`).
- 기존 CLI 회귀: stockp0 도움말 9종 동일, `live`만 `--diagnostics` 1줄 추가. stockp1a 도움말 5종 동일. `stockp0 synthetic --scenario all` 결과 JSON이 main과 같음(시각 필드 제외).
- 장시간 합성 부하: `docs/integration/soak.json` 참고.

## 다음에 할 일

1. 사용자: 내일 장 초반 `stockp0 live --segment early --window 600 --diagnostics` 실측(서비스·DB 설치 불필요). 이전 일반 장중 결과와 `stockapp compare-runs`로 비교.
2. 실측 결과로 `measured=true` 전환 여부 판단(사람 검토). 자동 확정하지 않음.
3. 이용 권한 검토, 운영 PostgreSQL 위치 결정, 실제 공급원 연결은 사용자 지시 후.

## 실시세 적재·NAS 이관 (STOCK-LIVE-01, 2026-12-17 밤)

- 브랜치 `claude/project-thread-akozas`. 보고 [`docs/live/report.md`](live/report.md), 운영 [`docs/live/runbook.md`](live/runbook.md).
- `STOCKAPP_MODE=live` 로 키움(주력)·한투(보조) 실시세 수집(`stockapp collect`), OVH Hot DB 30거래일 + NAS MySQL(nuni_stock) 장기 이관(`archive-nas`), n8n 배치 API.
- 검증: 모의 키움·한투·WebSocket·NAS, 임시 MariaDB·PostgreSQL 실행. **실제 연결 검증 없음.** pytest 292 passed, e2e 32/32·UX 138/138.
- 다음: OVH 배포 후 첫 실측일 확인 목록(runbook 6절), `check-bar-label` 로 분봉 시각 표기 확정.
