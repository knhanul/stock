# 인수인계 (최신)

- 갱신: 2026-12-20, STOCK-01 종료 시점(사용자 결정 Q1~Q12 반영 후)
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계 문서 순서로 읽는다. 이전 대화 기억에 의존하지 않는다.

## 1. 현재 개발 단계

STOCK-01(분석·설계) **설계 완료**, 사용자 결정 Q1~Q12 반영·설계 확정(DECISIONS D-020~D-032). STOCK-02 는 사용자가 요청하기 전에는 시작하지 않는다.

## 2. 마지막 완료 작업

기존 시스템 전수 분석(소스·문서·Git·테스트), 통합 설계, 프로젝트 문서 체계 구축. 이어서 사용자 결정 반영: 신규 금융데이터 PostgreSQL(SQLite `market_data.db` 안 기각), 관리자 미설정 시 데이터 관리 기본 차단, 전용 수집 워커, Pull 방식 AI 대기열, DXY·광의 달러지수 분리, 야후 이용 범위, 경제통계 발표판, 분봉 저장 범위 3가지 시나리오, 미확인 사항 U1~U18 정리, 관리자 진단 화면 설계.

## 3. 변경된 파일

- 신규: `CLAUDE.md`(저장소 루트), `docs/stock-integration/**`(README·PROJECT·ARCHITECTURE·ROADMAP·PROGRESS·DECISIONS·HANDOFF, analysis 5, design 10, stages/STOCK-01).
- 소스·설정·마이그레이션·빌드 산출물 변경 없음.
- Git: 사용자 결정(2026-12-20)에 따라 문서만 작업 브랜치 `claude/project-thread-42zgrq` 에 커밋·푸시(첫 커밋 `d69bdd4`, 결정 반영 커밋이 그 뒤). main 병합·PR·배포 없음.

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

- 미확인 사항 U1~U18 은 필요한 단계 전까지 미확인으로 둔다(임의 확정 금지). 항목별 확인 이유·방법·담당·필요 단계·영향·진행 가능 여부: [design/10-OPEN-ISSUES.md](design/10-OPEN-ISSUES.md) 2절.
- STOCK-02 에 직접 걸리는 미확인 사항은 없다. 운영 서버의 `STOCKAPP_OPS_ADMIN_SUBS` 설정 여부는 STOCK-02 의 사전 점검(아래 5번)으로 확인한다.

## 8. 다음 작업: STOCK-02 통합 메뉴 및 공통 UI/UX 구축

확정된 전제(사용자 결정): 관리자 = `STOCKAPP_OPS_ADMIN_SUBS` 의 본인 누니 ID 하나, 미설정 시 신규 데이터 관리 기본 차단(D-021) / 시장 이야기 `/stories/*`, `/story` 유지(D-027) / `/` 초기 화면 유지(D-028) / STOCK-02 는 메뉴·공통 UI/UX 기반만, 상세 기능은 해당 단계(D-031). DB 변경 없음.

구체 작업(제안, [ROADMAP](ROADMAP.md) STOCK-02):
1. `web/src/TopBar.tsx`: `GROUPS` 를 영역 배열(`AREAS = [{key:'stories'}, {key:'invest', groups: 기존 GROUPS}, {key:'data'}]`)로 감싸고 상위 탭 3개 추가. 기존 그룹·경로는 투자 분석 아래 그대로.
2. 데이터 관리 탭은 `/api/auth/me` 응답에 `admin`, `admin_configured` 플래그(ID 원문 없음)를 추가해 관리자에게만 표시(`api.py` `auth_me` 또는 `auth.py`). 관리자 미설정이면 탭 대신 "관리자 설정 필요" 안내.
3. `/data`, `/data/providers`, `/data/collect`, `/data/browse`, `/data/system` 틀: 기존 `Providers.tsx`·`Macro.tsx`·`Yahoo.tsx`·`DbView.tsx`·`Ops.tsx` 구역을 그대로 끼운다(코드 복사 금지, import).
4. `/stories` 틀: "준비 중" 안내 + 기존 오늘의 시장 링크.
5. 백엔드 `require_admin()`: 신규 `/api/data/*` 는 관리자만, **관리자 미설정 시 403 + `admin_not_configured`(기본 차단)**. 기존 `/api/ops/*`(`_keys_actor`·`_db_actor`·매크로·야후·백업)는 이 단계에서 동작을 바꾸지 않고, [design/01](design/01-MENU-DESIGN.md) 5.1절 전환 절차(0 사전 점검 → 1 사용자가 ID 설정 → 2 신규 영역만 적용 → 3 기존 기능은 기본 꺼진 스위치로만 엄격 적용)를 따른다. 사전 점검에서 미설정이면 3번은 하지 않는다.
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
- 신규 금융데이터는 PostgreSQL(D-022). 신규 SQLite 파일(`market_data.db`)을 만들지 말 것(기각된 안).
- 야후 원본은 외부 공개·외부 AI 전송 금지, 자동 수집은 U15 확인 전 금지(D-029). DXY 를 광의 달러지수로 대체하지 말 것(D-026).
- 합성 모드가 기본(`STOCKAPP_MODE=synthetic`) — 시험은 합성으로, 실제 호출 없이.
- 인증정보 원문을 출력·기록·커밋하지 말 것.

## 10. 확인해야 할 설계 문서

STOCK-02: [design/01-MENU-DESIGN.md](design/01-MENU-DESIGN.md)(특히 5절 권한·5.1절 전환 절차), [analysis/02-EXISTING-FEATURES.md](analysis/02-EXISTING-FEATURES.md), [analysis/01-CURRENT-SYSTEM.md](analysis/01-CURRENT-SYSTEM.md) 7절(권한), [DECISIONS.md](DECISIONS.md) D-021·D-027·D-028·D-031.
STOCK-04 이후: [design/04](design/04-DATABASE-DESIGN.md)(PostgreSQL), [design/06](design/06-DATA-POLICY.md), [design/07](design/07-COLLECTION-PLAN.md), [design/09](design/09-AI-STORY.md).

## 11. 사용자 결정 상태

Q1~Q12 는 모두 결정됨([design/10-OPEN-ISSUES.md](design/10-OPEN-ISSUES.md) 1절). 남은 것은 미확인 사항 U1~U18(같은 문서 2절)이며, 각 항목의 필요한 단계에서 확인한다.
