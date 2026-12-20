# 인수인계 (최신)

- 갱신: 2026-12-20, STOCK-01 종료 시점
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계 문서 순서로 읽는다. 이전 대화 기억에 의존하지 않는다.

## 1. 현재 개발 단계

STOCK-01(분석·설계) **설계 완료**. STOCK-02 는 사용자가 요청하기 전에는 시작하지 않는다.

## 2. 마지막 완료 작업

기존 시스템 전수 분석(소스·문서·Git·테스트), 통합 설계, 프로젝트 문서 체계 구축.

## 3. 변경된 파일

- 신규: `CLAUDE.md`(저장소 루트), `docs/stock-integration/**`(README·PROJECT·ARCHITECTURE·ROADMAP·PROGRESS·DECISIONS·HANDOFF, analysis 5, design 10, stages/STOCK-01).
- 소스·설정·마이그레이션·빌드 산출물 변경 없음.
- Git: 사용자 결정(2026-12-20, 카드 선택)에 따라 문서만 작업 브랜치 `claude/project-thread-42zgrq` 에 커밋·푸시. main 병합·PR 없음.

## 4. DB 변경 사항

없음.

## 5. 테스트 결과

- 기존 테스트 기준선: `PYTHONPATH=src pytest` → 403개 수집, 실패 0, 건너뜀 2(+모듈 1개 조건부 건너뜀), 종료 코드 0 (2026-12-20, Python 3.13, 임시 가상환경 `/tmp/v`, 저장소 밖). 경고: starlette TestClient·websockets DeprecationWarning 2건.
- 프런트 빌드·e2e 는 실행하지 않음(변경 없음).

## 6. 알려진 문제(기존 시스템)

- 운영 API 권한이 둘로 나뉨: 공급처 키·DB 보기는 `STOCKAPP_OPS_ADMIN_SUBS` 확인, 매크로·야후·백업은 로그인 회원이면 허용.
- `ops_log`, `ai_logs`, `job_runs`, `alerts` 삭제 정책 없음(무한 증가).
- `yahoo_daily` 재수집 시 이전 값을 덮어씀(수정 이력 없음).
- 매크로 데이터는 조회만 하고 저장하지 않음. 국가별 시장 달력 없음(국내 `trading_days` 만).
- 원본 공통 지침 CLAUDE.md v1.0(`/mnt/project-files/`)은 이 환경에 없었음 → 관례로 재구성.

## 7. 미완료 작업

- DataCheck 소스 분석(접근 불가), `yahoo.db` 실제 건수 확인(파일 없음), 운영 DB 종류·크기 확인, 토스 최신 OpenAPI 명세 확인(네트워크 차단), 한투·ECOS 코드·조회 범위 확인. 목록: [design/10-OPEN-ISSUES.md](design/10-OPEN-ISSUES.md) 2절.

## 8. 다음 작업: STOCK-02 통합 메뉴 및 공통 UI/UX 구축

시작 전 사용자에게 확인할 것: Q2(관리자 ID 설정), Q8(시장 이야기 경로), Q12(로드맵 순서).

구체 작업(제안, [ROADMAP](ROADMAP.md) STOCK-02):
1. `web/src/TopBar.tsx`: `GROUPS` 를 영역 배열(`AREAS = [{key:'stories'}, {key:'invest', groups: 기존 GROUPS}, {key:'data'}]`)로 감싸고 상위 탭 3개 추가. 기존 그룹·경로는 투자 분석 아래 그대로.
2. 데이터 관리 탭은 `/api/auth/me` 응답에 `admin` 플래그를 추가해 관리자에게만 표시(`api.py` `auth_me` 또는 `auth.py`).
3. `/data`, `/data/providers`, `/data/collect`, `/data/browse`, `/data/system` 틀: 기존 `Providers.tsx`·`Macro.tsx`·`Yahoo.tsx`·`DbView.tsx`·`Ops.tsx` 구역을 그대로 끼운다(코드 복사 금지, import).
4. `/stories` 틀: "준비 중" 안내 + 기존 오늘의 시장 링크.
5. 백엔드 `require_admin()` 하나로 `_keys_actor`·`_db_actor` 의 관리자 판정 통합, `/api/ops/macro/*`·`/api/ops/yahoo/*`·`/api/ops/backup` 에도 적용(영향: 비관리자 로그인 회원의 기존 접근이 막힘 → 관리자 ID 미설정 시 현행 유지되게).
6. `auth.py` `GUEST_BLOCK_GET` 에 `/api/data/` 추가.
7. 데이터 관리 화면에서 기준 시각 모드 비활성 + 안내.
8. `/ops#ops-*` 는 그대로 동작하게 두고, 데이터 관리 화면에 같은 기능 링크.
9. 시험: pytest 권한 시험 추가, e2e 메뉴 선택자 갱신, 모바일 폭(390·360) 상단 바 넘침 확인(이력 있음, 커밋 `1b51692`).
10. 빌드 산출물 `src/stockapp/web/static` 재생성 후 커밋.

## 9. 다음 작업자 주의사항

- 기존 기능 보존: 투자 분석 경로(`/`, `/theme`, `/symbol`, `/watch`, `/lab`, `/story`, `/trend-lab`, `/experiment`, `/replay`, `/batch`, `/ops`)를 바꾸지 말 것.
- 토스 키로 웹에서 토큰을 발급하지 말 것(토스 워커 토큰 무효화).
- 키움 토큰 발급도 수집기 세션 영향 미검증 → 웹에서 자동 호출 금지(기존 스위치 유지).
- NAS 는 MySQL 5.6: JSON·CTE·윈도우 함수·CHECK 금지.
- 합성 모드가 기본(`STOCKAPP_MODE=synthetic`) — 시험은 합성으로, 실제 호출 없이.
- 인증정보 원문을 출력·기록·커밋하지 말 것.

## 10. 확인해야 할 설계 문서

STOCK-02: [design/01-MENU-DESIGN.md](design/01-MENU-DESIGN.md), [analysis/02-EXISTING-FEATURES.md](analysis/02-EXISTING-FEATURES.md), [analysis/01-CURRENT-SYSTEM.md](analysis/01-CURRENT-SYSTEM.md) 7절(권한).

## 11. 사용자 결정이 필요한 사항

[design/10-OPEN-ISSUES.md](design/10-OPEN-ISSUES.md) 1절 Q1~Q12.
