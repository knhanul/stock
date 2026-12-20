# 인수인계 (최신)

- 갱신: 2026-12-20, STOCK-02 종료 시점
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계 문서 순서로 읽는다. 이전 대화 기억에 의존하지 않는다.

## 1. 현재 개발 단계

STOCK-02(통합 메뉴·공통 UI/UX) **개발 완료(합성 검증)**. 운영 서버 반영·실제 누니 ID 관리자 로그인 확인은 하지 않았다(운영 환경 확인 필요). STOCK-03 은 사용자가 따로 요청하기 전에는 시작하지 않는다.

## 2. 마지막 완료 작업

- 상단 대분류 `[시장 이야기][투자 분석][데이터 관리]`, 좌측 접이식 메뉴, 메뉴 중앙 정의 `web/src/menu.ts`(D-034).
- 기존 경로 11개 유지·투자 분석 아래 재배치(D-035), `/` 초기 화면 유지(D-028), `/story` 유지(D-027).
- `/stories` 안내 화면, `/data` 대시보드·`/data/providers`·`/data/collect`·`/data/browse`(기존 운영·설정 구역 재사용), 시스템 관리=`/ops`.
- 관리자 공통 판정 `src/stockapp/admin.py`(D-021·D-037), `/api/data/overview`(`src/stockapp/dataarea.py`, 외부 호출 없음·비밀값 없음·`mode/date/t` 400).
- U8 을 U8a(시세 장기 저장, STOCK-06 착수 전)·U8b(외부 AI 전송, STOCK-12)로 나눔(D-033).
- 자세한 결과·매핑표·시험: [stages/STOCK-02.md](stages/STOCK-02.md).

## 3. 변경된 파일

[stages/STOCK-02.md](stages/STOCK-02.md) 5절. 핵심: `web/src/{menu.ts,SideNav.tsx,icons.tsx,App.tsx,TopBar.tsx}`, `web/src/pages/{Stories,Data}.tsx`, `src/stockapp/{admin,dataarea}.py`, `api.py`, `auth.py`, 빌드 산출물 `src/stockapp/web/static`, 시험 `tests/test_stock02_data_admin.py`·`web/e2e/stock02.mjs`.

## 4. DB 변경 사항

없음(마이그레이션·표·신규 DB 없음).

## 5. 테스트 결과(2026-12-20, Python 3.13 임시 가상환경 `/tmp/v`, Node 22, Chromium)

- `PYTHONPATH=src pytest`: 412개 실패 0, 건너뜀 4(psycopg·mysqld 없음).
- `npm run typecheck`·`npm run build` 통과.
- `node web/e2e/run.mjs`: 32/32(변경 전과 같음). `node web/e2e/ux.mjs`: 변경 전부터 있던 실패 2건(UX-05 클릭 시간 초과, UX-07 운영·설정 구역 수 검사) 외 통과 — 고치거나 지우지 않았다.
- `node web/e2e/stock02.mjs`: 44/44(관리자·일반 회원·비로그인·손님·관리자 미설정, 1920/1440/1366/1024/390). 화면 사진: [screens/STOCK-02](screens/STOCK-02/).
- 실행법: `python -m venv /tmp/v && /tmp/v/bin/pip install -e '.[app,dev,live,nas]'`, `cd web && npm ci && npm run build`, `PYTHON=/tmp/v/bin/python node web/e2e/stock02.mjs --shots /tmp/s02`.

## 6. 알려진 문제

- 기존 시스템: 운영 API 권한이 둘로 나뉨(공급처 키·DB 보기는 관리자 설정이 있으면 관리자만, 매크로·야후·백업·서버 상태·설정은 로그인 회원). STOCK-02 는 기본 동작을 바꾸지 않고 `STOCKAPP_OPS_ADMIN_STRICT=1`(기본 꺼짐)로만 통일할 수 있게 했다.
- `ops_log`·`ai_logs`·`job_runs`·`alerts` 삭제 정책 없음, `yahoo_daily` 재수집 시 덮어씀, 매크로 데이터 비저장, 국가별 시장 달력 없음(STOCK-01 기록 그대로).
- STOCK-02: 일반 회원이 `/data/*` 직접 접근 시 좌측 메뉴에 "시스템 관리"만 보임(안내 화면, 기능 문제 없음). 운영 시각은 브라우저 시계.

## 7. 미완료 작업

- 운영 반영 전 사전 점검(사용자): 운영 `.env` 에 `STOCKAPP_OPS_ADMIN_SUBS`(본인 누니 회원 ID) 설정 여부 확인. 없으면 데이터 관리가 막힌 채로 뜬다(설계대로). 확인 방법: 배포 후 로그인해 데이터 관리 메뉴가 보이는지, 대시보드 "권한 > 관리자 설정: 설정됨". 값 원문은 어디에도 출력하지 않는다.
- 엄격 모드 적용 여부: 사용자 결정(위 확인 뒤).
- 미확인 U1~U18(U8 은 U8a·U8b): [design/10-OPEN-ISSUES.md](design/10-OPEN-ISSUES.md) 2절. U8a 는 STOCK-06 대량 수집 전 필수.

## 8. 다음 작업: STOCK-03 데이터 공급처 및 인증정보 통합 관리(요청 받은 뒤)

1. 화면: `web/src/menu.ts` 의 `data-providers` 항목(현재 `/data/providers` 가 기존 `ProvidersPanel` 을 그대로 보여 줌)을 확장. 새 메뉴는 `MENU` 한 줄 + `App.tsx` `Route` 한 줄(`<DataGate>` 로 감쌀 것).
2. API: 신규는 모두 `/api/data/*` 아래에 두고 첫 줄에서 `_require_admin(request)`(api.py) 호출 → 관리자 판정·`mode/date/t` 거부가 함께 적용된다. 응답에 비밀값을 싣지 않는 시험을 같이 쓴다(`tests/test_stock02_data_admin.py` 참고).
3. 대시보드 상태 규칙(D-038)은 `dataarea.provider_rows` 한 곳. 공급처 추가 시 여기와 시험을 함께 고친다.
4. 공급처별 이용 범위 메타데이터(D-029), U13 확인. 인증정보 일괄 이전·암호화 키 변경은 하지 않는다(필요하면 설계 먼저).
5. 기존 `/ops` 구역은 지우지 않는다. `/ops#ops-x → /data/...` 이동은 데이터 관리 화면이 완전히 대체한 뒤 사용자와 결정.

## 9. 다음 작업자 주의사항

- 기존 투자 분석 경로(`/`, `/theme`, `/symbol`, `/watch`, `/lab`, `/story`, `/trend-lab`, `/experiment`, `/replay`, `/batch`, `/ops`)를 바꾸지 말 것. 메뉴 이름·위치는 `menu.ts` 에서만.
- 좌측 메뉴 CSS 는 `.snav*`(기존 화면이 `.col.side` 를 씀 — `.side` 를 새로 쓰면 기법 연구소 배치가 깨진다).
- 데이터 관리 화면·API 에는 시장 기준 시각(`mode/date/t`)을 쓰지 않는다(D-011).
- 토스·키움 토큰을 웹에서 발급하지 말 것. 대시보드는 열 때 외부 연결을 하지 않는다(D-038).
- 신규 금융데이터는 PostgreSQL(D-022), 신규 SQLite 파일 금지. 야후 원본 외부 공개·외부 AI 전송 금지(D-029).
- 합성 모드 기본, 인증정보 원문 출력·기록·커밋 금지. 시험의 회원 ID·세션 값은 가짜.

## 10. 확인해야 할 설계 문서

STOCK-03: [design/03-PROVIDER-MAPPING.md](design/03-PROVIDER-MAPPING.md), [design/01-MENU-DESIGN.md](design/01-MENU-DESIGN.md) 0·8절, [analysis/04-DATA-PROVIDERS.md](analysis/04-DATA-PROVIDERS.md), [DECISIONS](DECISIONS.md) D-029·D-033~D-038.
STOCK-04 이후: [design/04](design/04-DATABASE-DESIGN.md), [design/06](design/06-DATA-POLICY.md), [design/07](design/07-COLLECTION-PLAN.md), [design/09](design/09-AI-STORY.md).

## 11. 사용자 결정 상태

Q1~Q12 결정됨. STOCK-02 지시로 D-033(U8 분리·앞당김) 확정. 개발자 제안 D-034~D-038 은 사용자 확인 전(뒤집을 수 있음). 남은 사용자 결정: 엄격 모드 적용 여부, STOCK-13 이후 초기 화면 전환.
