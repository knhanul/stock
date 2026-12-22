# 인수인계 (최신)

- 갱신: 2026-12-22, STOCK-11 종료 시점
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계 순서로 읽는다.

## 1. 현재 개발 단계

STOCK-10(시장 변화량·분석지표 엔진)·STOCK-11(과거 유사 시장 탐색·비교 화면) **개발 완료(합성 검증)**. STOCK-08·09 는 사용자 지시로 뒤로 미뤘다(미구현). 운영 배포·운영 NAS 적용·실제 공급처 호출·main 병합·외부 AI 호출 없음.

- 브랜치 `claude/project-thread-wa05bl`(main `6760f10` 위), 단계별 커밋 2개(`git log`).

## 2. 구현 기능

- `src/stockapp/analysis/`: 기준시점(`asof`), 계산(`calc`), 특징값(`features`), NAS 저장·읽기·캐시(`store`), 상태 축·문장(`state`), 유사도(`similar`), 이후 성과(`outcomes`), STOCK-12 전달 자료(`brief`), 서비스·API·CLI. 계산 기준은 [design/11](design/11-MARKET-ANALYSIS.md) 한 곳.
- 화면 `/stories/similar`(회원 전용): `web/src/pages/SimilarMarket.tsx`, `web/src/PathChart.tsx`. 화면 열기는 캐시만, '분석 실행'만 NAS 읽기.
- 수정: `api.py`(등록), `auth.py`(로그인 없이 보기 차단), `cli.py`, `mdnas.py`(표 목록·버전 2), `settings.py`, `menu.ts`, `App.tsx`, `styles.css`, 빌드 결과.

## 3. DB·설정

- NAS: `nas_md/002_feature.sql`(`md_feature_daily`·`md_feature_state`, 추가만). 운영자가 `stockapp nas-md apply --yes`.
- 운영 DB: `009_market_analysis.sql`(`an_result` 캐시). 웹 시작 때 자동 적용.
- 설정: `STOCKAPP_MD_ANALYSIS_ENABLED`(기본 켜짐), `STOCKAPP_MD_ANALYSIS_CONFIG`(가정 덮어쓰기 JSON), `STOCKAPP_MD_ANALYSIS_CACHE_KEEP`(60).

## 4. 운영 적용 순서(운영 담당자, 별도 요청 시)

1. 웹 교체(009 자동) → `stockapp nas-md plan`·`apply --yes`(002)
2. `stockapp md-analysis plan` → `build --yes`(첫 실행은 전체, 이후 바뀐 구간만). 자동 수집 뒤 반복은 `build --yes --loop-min N` 또는 호스트 예약(미정)
3. `/stories/similar` 에서 '분석 실행'

## 5. 최소 검증(2026-12-22)

- 신규 `test_stock10_analysis.py`·`test_stock11_similar.py`, 스키마 버전이 바뀐 `test_stock04_md.py`(기대값을 002 포함으로 갱신)·`test_stock04_api.py`·`test_stock05_extract.py`·`test_stock07_autocollect.py` 통과. 시험용 MySQL 은 5.6.33(Docker Hub 받기 제한으로 우분투 보관소 패키지 사용).
- `npm run typecheck`·`npm run build` 통과, 합성 자료로 화면 1회 확인(데스크톱·휴대폰 폭).
- 전체 pytest·e2e·회귀·실제 자료는 하지 않음([FINAL-TEST-CHECKLIST](FINAL-TEST-CHECKLIST.md)).

## 6. 알려진 문제·제약

- 특징값을 계산해 두지 않으면 화면은 이유와 함께 빈 상태다. 국내 거래대금·업종지수 미확보, 수급 금액 단위 미확인, 선물 월물 교체 영향, 정정된 과거 값은 정정 뒤 값으로 계산.
- 장전 분석에 간밤 미국 종가를 쓰려고 분석용 이용 가능 시각을 따로 둔다(D-113, 사용자 확인 필요).
- 기존 문제(`stock02` e2e /ops 1건, U21~U38)는 그대로.

## 7. 다음 단계 의존성(STOCK-12)

- 입력은 `GET /api/market-analysis/brief/{key}?audience=external`(또는 `AnalysisService.brief`). 사례의 `events` 는 빈 목록으로 비워 두었고 사건 자료가 생기면 채운다(화면은 비어 있으면 숨김).
- 선행: 공급처별 외부 AI 전송 이용조건 확인(U8b, 지금은 미확인이면 전부 차단), AI 작업 대기열(D-025), U17.
- STOCK-08(실시간 이관)·STOCK-09(데이터 사전)는 요청 받은 뒤.

## 8. 사용자 결정 상태

D-054·D-055 와 D-117 의 그룹 비중·충족률·간격은 사용자 확정. D-056~D-118 의 나머지는 개발자 제안. 남은 결정: 배포·main 병합 시점, 이용조건, 자동 수집 활성화, n8n 등록, 휴장일 적재(U36), 보관 기간(U23), D-113.
