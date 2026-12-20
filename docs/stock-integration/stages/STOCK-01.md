# STOCK-01 기존 시스템 분석 및 통합 프로젝트 설계

- 기간: 2026-12-20 (KST)
- 상태: 설계 완료(사용자 검토 대기)

## 1. 요구사항 요약

기존 '이야기가 있는 스톡'을 기준으로 시장 이야기·투자 분석·데이터 관리 3영역 통합 서비스를 설계한다. 이번 단계는 분석·설계·문서·인수인계 체계까지. 운영 소스·DB·배포 변경, 대량 수집, 인증정보 변경, 커밋·푸시·병합은 하지 않는다. (원문 지시는 프로젝트 스레드에 있다. 이 문서에는 전문을 복사하지 않는다.)

## 2. 수행 내용

1. 기존 지침·문서 확인: `README.md`, `docs/progress.md`, `docs/live/*`, `docs/ops/*`, `docs/auth-nuni-id.md`, `docs/phase0/evidence.md`, `docs/ux/final-review.md`. 저장소에 CLAUDE.md·AGENTS.md 없음.
2. Git: 브랜치 `claude/project-thread-42zgrq` = `main` = `f6a1e89`, 작업 트리 깨끗, 미병합 브랜치 1개(`claude/toss-minute-collector`, 이후 v2 로 대체됨).
3. 소스 분석: `src/stockapp/**`, `src/stockp0/**`, `web/src/**`, 마이그레이션 3방언, compose 예시.
4. 공식 문서 조사: FRED(오류·약관·시리즈), 토스 개발자 문서(llms.txt·overview 저장본), 공공데이터포털 2개 서비스, yfinance 고지. ECOS 한도는 비공식 출처만.
5. 기존 테스트 기준선 실행(5절).
6. 문서 작성(6절).

## 3. 분석 결과 요약

- 실제 구현: [analysis/01](../analysis/01-CURRENT-SYSTEM.md), [02](../analysis/02-EXISTING-FEATURES.md)
- DB: [analysis/03](../analysis/03-CURRENT-DATABASE.md)
- 공급처: [analysis/04](../analysis/04-DATA-PROVIDERS.md)
- 재사용·DataCheck·야후 이전: [analysis/05](../analysis/05-REUSE-PLAN.md)

## 4. 접근하지 못한 자료

| 자료 | 상태 |
|---|---|
| DataCheck 소스 | 접근 불가(저장소 범위 밖, 업로드 없음) |
| 운영 `yahoo.db`, 운영 DB 전체 | 이 작업환경에 없음 |
| 원본 CLAUDE.md v1.0 | 프로젝트 파일 폴더 비어 있음 |
| 토스 최신 `openapi.json` | 네트워크 정책으로 차단(`openapi.tossinvest.com`). overview 저장본(2026-10-27)으로 대체 |
| 한투 API 포털 | 이전 단계 기록상 해외 IP 열람 실패 |

## 5. 테스트 결과

| 항목 | 결과 |
|---|---|
| `PYTHONPATH=src pytest -q -x -p no:cacheprovider` | 403 수집, 실패 0, 건너뜀 2 + 모듈 1(조건부), 종료 코드 0 |
| 환경 | Python 3.13.18, 저장소 밖 임시 가상환경(fastapi·uvicorn·httpx·cryptography·websockets·PyMySQL·pytest) |
| 저장소 영향 | 없음(`git status` 상 신규 문서 폴더 외 변경 없음, 캐시 비활성) |
| 프런트 | 실행 안 함(변경 없음) |

## 6. 산출물

`CLAUDE.md`, `docs/stock-integration/` 아래 README·PROJECT·ARCHITECTURE·ROADMAP·PROGRESS·DECISIONS·HANDOFF, analysis 01~05, design 01~10, stages/STOCK-01.

## 7. 완료 판단

- [x] 분석 문서 5종, 설계 문서 10종, 공통 문서 작성
- [x] 실제 파일·클래스·함수·API·표 근거 포함
- [x] 확인 못한 항목은 사유·확인 방법 기록
- [x] 소스·DB·설정 무변경
- [ ] 사용자 검토 및 결정(Q1~Q12)
