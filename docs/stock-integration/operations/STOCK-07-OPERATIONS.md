# STOCK-07 자동 수집 운영 안내

- 작성: 2026-12-21. 배포는 [STOCK-07-DEPLOY](STOCK-07-DEPLOY.md), 규칙은 [AUTO-COLLECTION](AUTO-COLLECTION.md)·[GAP-RECOVERY](GAP-RECOVERY.md).

## 1. 구성 [구현]

| 구성 | 일 |
|---|---|
| n8n `md-auto`(15분) | 신호만 |
| 웹 `/data/schedule`·`/data/gaps` | 상태 보기·설정·대기열 등록(외부 0·NAS 0) |
| 수집 워커 `stockapp md-auto worker` | 자동 수집·누락 복구·누락 탐색·과거 일괄 수집(STOCK-06) 모두 처리. 하나만 실행 |
| 운영 DB(OVH) | `ac_*`(설정·상태·신호 기록·누락 메모), `bf_*`(대기열), meta 요약(달력·누락) |
| NAS | 시세·지표 값, `md_collection`, `md_gap`, `md_market_calendar` |

## 2. 매일 점검(5분)

1. `/data/schedule` 상단: 경고(신호 끊김·워커 꺼짐·일시정지) 없는지, '오늘의 시장 이야기 준비 현황' 확보 수.
2. 요약 '실패'·'재시도 예정' 0 이 아니면 목록에서 '현재 상태' 사유 확인. 인증·이용조건 문제는 관리자 조치 전까지 재시도하지 않는다(정상).
3. `/data/gaps`: '관리자 확인 필요'가 늘었는지.
4. 주 1회 `stockapp md-auto report --period 7d --format md --out …` 로 공급처별 성공률·호출 수 기록.

## 3. 자주 하는 일

| 일 | 화면 | CLI |
|---|---|---|
| 지표 켜기·끄기 | 선택 후 활성화·중지, 공급처·분류별 일괄 | `md-auto enable/disable --links S@P,… | --provider P | --group G` |
| 시간·주기 바꾸기 | '수집 시간·주기 변경' | — |
| 지금 받기 | 선택 즉시 수집 | `md-auto run --links …` |
| 실패만 다시 | 실패 항목 다시 수집 | — |
| 계획 보기 | 실행 계획 미리보기 | `md-auto due`, `md-auto tick --dry-run` |
| 누락 탐색·복구 | `/data/gaps` | `md-auto gaps-scan --all`, `gaps-repair --links …` |
| 공식 휴장일 넣기 | — | `md-auto calendar-import --market … --file … --source … --yes` |

## 4. 우선순위와 기존 작업

- 실시간 시세(키움·토스 수집기)는 이 워커와 무관하다. 토스 3년 백필은 토스 워커 몫이라 건드리지 않는다.
- 자동 수집·누락 복구가 과거 일괄 수집보다 먼저다. 백필은 구간 사이에서 양보하고 이어받는다.
- 쉬는 시간(`--quiet`)은 과거 일괄 수집에만 적용된다.

## 5. 기록

- 실행 신호: `ac_run`(보관 45일 기본). 연결별 마지막 상태: `ac_link`. 처리 사건: `bf_event`(종류 plan·gap_scan·gap_repair·done·error 등).
- 보고서(MD·JSON)는 인증정보·토큰·접속 문자열·회원 ID·IP 를 넣지 않는다.

## 6. 하지 않는 것

- 자동 삭제·VACUUM·보관 기간 변경(STOCK-08). 미확인 이용조건 강제 활성화. 웹에서 토스·키움 토큰 발급. 추정 값으로 누락 메우기.
