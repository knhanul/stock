# 진행 기록 (STOCK-01B-12, 1B~12차)

세션이 끊기면 **"다음에 할 일"의 첫 미완료 항목부터** 재개한다. 단계마다 변경 파일·검증·제약·인터페이스를 아래에 쌓는다.

- 브랜치: `claude/project-thread-d101pb` (main `fd122fb`에서 시작)
- 지시서: STOCK-01B-12.md (프로젝트 업로드), 공통 지침: `/mnt/project-files/CLAUDE.md` v1.0 (수정하지 않음, 저장소 루트에 없음)
- 상태 구분: **실제 운영 검증** / **합성 검증** / **구현만 완료** / **미구현**
- 이번 실행은 합성 전용: 실제 키·증권사 호출·외부 AI·실제 알림·배포 없음

## 시작 상태 (2026-12-17 15:2x KST)

- main에 0차(PR 1·2)와 1A(PR 3) 병합 확인. 1A 중복 구현 없음.
- `pytest` → 113 passed (1A 보고서의 113개와 같음).
- 환경: Linux 4코어, Python 3.13.18, Node 22, PostgreSQL 16 바이너리(/usr/lib/postgresql/16/bin) 있음.
- 기존 CLI 도움말 10종(stockp0)·5종(stockp1a) 기준본 저장 후 대조.

## 단계 상태표

| 단계 | 상태 | 비고 |
|---|---|---|
| 첫 작업 `stockp0 live --diagnostics` | 합성 검증 | 실서버 미검증(내일 첫 실행). 문서 `docs/diagnostics/runbook.md` |
| 1B 수집·저장 | 미구현 | |
| 2차~12차 | 미구현 | |

## 첫 작업: 진단 모드 (완료)

- 변경: `src/stockp0/diagnostics.py`(신규), `realtime.py`(`Received.perf_ns` 기본 None, `RealtimeSession.diag` 기본 None, `WebsocketsConnection(diag_stamps=False)`·`backlog()`), `measurement.py`(diag 있을 때만 조회 정체 기록), `runner.run_live(diagnostics=False)`, `cli.py`(`live --diagnostics`).
- 기본 경로: `diag is None`이면 기존 코드 그대로 실행. `stockp0` 도움말 10종 중 `live`만 옵션 1줄 추가.
- 시험: `tests/test_diagnostics.py` 10개(구간 경계·빈 구간·메모리 상한·폭주·정체·on/off 결과 동일·민감값 없음·로컬 WebSocket 수신 스레드). 전체 123 passed.
- 제약: 실제 증권사 서버와 Windows에서 미실행. websockets 17에서 DeprecationWarning 1줄(동작 영향 없음).
- 인터페이스: `LiveDiagnostics.report()` → `diagnostics.json` (`diag_version: diag-1`). 비교 도구가 이 파일을 읽는다.

## 다음에 할 일

1. 1B: PostgreSQL 저장소(묶음·멱등·충돌·체크포인트 원자성·as-of 재조회), 격리 임시 클러스터 통합 시험, 계측 메모리 상한, 설정 분리, 부하 비교
2. 제품 패키지 `stockapp`(FastAPI+SQLite/PG, React) 골격과 합성 시장 생성기
3. 2차~12차 순서대로
