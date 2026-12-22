# 인수인계 (최신)

- 갱신: 2026-12-22, STOCK-13 종료 시점
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계 순서로 읽는다.

## 1. 현재 개발 단계

STOCK-10~13 **개발 완료(합성 검증)**. STOCK-08·09 는 사용자 지시로 보류(미구현). 운영 배포·운영 NAS 적용·실제 공급처 호출·실제 OpenClaw 연결·외부 AI 호출·main 병합 없음.

- 브랜치 `claude/project-thread-2kignz`(STOCK-11 `4d9ad32` 위), 단계별 커밋 2개(`git log`).

## 2. 구현 기능

- STOCK-12 `src/stockapp/aistory/`: 작업 대기열(`queue`), 전송 제한(`policy`), 결과 검증(`schema`), 사건·근거 수준(`events`), NAS 보관(`sync`), CLI `market-story`. 관리자 화면 `/data/ai`. 누니맥 프로그램 `deploy/nunimac/`. 분석 보완: 해외 종가 실제 수신시각 우선, 유사도 백분위(calc-v2), 수집 뒤 자동 계산(`analysis/auto.py`).
- STOCK-13 `src/stockapp/marketstory/`: 이야기 만들기(`build`·`words`), 버전·조회(`service`), 워커·CLI 조립(`factory`). 화면 `/stories`(여덟 장면)·`/stories/events`·`/stories/archive`.
- 사건 흐름: 조사 요청 → 누니맥이 가져가 이야기톡에 질문 → 서버 검증·저장 → 저장된 분석으로 이야기 새 버전. 상세는 [OPENCLAW-STORY-INTEGRATION](operations/OPENCLAW-STORY-INTEGRATION.md).

## 3. DB·설정

- NAS: `nas_md/003_event_story.sql`(추가만). 002 와 함께 운영자가 적용.
- 운영 DB: `010_ai_story.sql`(`ai_task`·`ai_task_attempt`·`st_*`). 웹 시작 때 자동 적용.
- 설정: `STOCKAPP_AI_CLIENT_TOKEN`(연동 토큰), `STOCKAPP_MD_ANALYSIS_AUTO`(기본 0), `STOCKAPP_MD_AI_ENABLED`·`STOCKAPP_MD_STORY_ENABLED`(기본 1), `STOCKAPP_MD_AI_CONFIG`. AI 한도는 `/data/ai`.

## 4. 그록봇 적용 순서(별도 요청 시)

1. 웹·수집 워커 교체(010 자동) → `stockapp nas-md plan` → `apply --yes`(002·003)
2. `stockapp md-analysis plan` → `build --yes`(첫 전체 계산)
3. `stockapp market-story build --yes` → 화면 확인 → `market-story sync --yes`
4. `md-auto` 워커에 `STOCKAPP_MD_ANALYSIS_AUTO=1`
5. 이야기톡 연결은 연동 지침 2·4·5절. 자동 조사는 시험 뒤 켠다

## 5. 최소 검증(2026-12-22)

- 신규 `test_stock12_aistory.py`·`test_stock13_story.py`, 영향 받은 `test_stock04_md`·`04_api`·`07`·`10`·`11` 통과(시험용 MySQL 5.6.51 포함). `npm run typecheck`·`build` 통과, 합성 자료로 화면 1회 확인(데스크톱·휴대폰 폭).
- 전체 pytest·e2e·회귀·실제 자료·실제 AI 는 하지 않음([FINAL-TEST-CHECKLIST](FINAL-TEST-CHECKLIST.md)).

## 6. 알려진 문제·제약

- 외부 AI 전송이 허용으로 확인된 공급처가 없어(U8b) AI 가 이야기를 다듬는 기능은 작동하지 않고 규칙 문장만 나온다. 사건 조사는 가능하다.
- PDF 출처는 자동 확인이 안 되어 관리자가 직접 확인해야 한다. 오래된 이야기는 분석 캐시(최근 60건)에서 밀려나면 조사 결과가 자동으로 들어가지 않고 '다시 만들기'가 필요하다.
- 국내 거래대금·업종지수 미확보, 수급 금액 단위 미확인. 휴장일 자료가 없으면 평일을 거래일로 본다(U36).
- `stock02` e2e 는 `/stories` 안내 화면을 기대하므로 최종 통합 테스트 때 고쳐야 한다. 기존 문제(/ops 1건, U21~U38)는 그대로.

## 7. 다음 단계 의존성

- STOCK-14 는 상태 축·사건(`st_event`)·이야기를 그대로 읽어 쓰면 된다. STOCK-08·09 는 요청 받은 뒤.

## 8. 사용자 결정 상태

사용자 확정과 개발자 제안은 [DECISIONS](DECISIONS.md) D-119~D-128 에 나누어 적었다. 남은 결정: 배포·main 병합 시점, 외부 AI 전송 이용조건, 이야기톡 도구 권한, 자동 조사 켜기, 휴장일 적재(U36).
