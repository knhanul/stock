"""금융데이터 자동 수집·누락 자동 복구(STOCK-07).

STOCK-06 수집 엔진(backfill: 대기열 bf_*·워커·이용조건·품질·NAS 적재)을 그대로 쓰고, 그 위에
'언제·무엇을·어느 기간' 받을지 정하는 계층만 더한다. 기존 모듈은 이 패키지에 의존하지 않는다(api.py 가 routes.register 로 붙이고,
STOCKAPP_MD_AUTO_ENABLED=0 이면 붙이지 않음).

- markets: 거래일 달력·시간대(서머타임 zoneinfo, 휴장일은 NAS 달력 표 — 코드에 적지 않음)
- rules: 데이터 유형 A~G 기본 정책·공개 지연·중첩 조회·재시도 간격·오류 분류
- planner: 연결별 상태·다음 실행·수집 기간 계산(순수 계산, 외부 0·NAS 0)
- state: 운영 DB ac_*(일정 변경분·연결 상태·실행 기록·누락 무시 요청)
- service: 화면·n8n·CLI 공통(실행 신호 tick = 대기열 등록, 결과 반영·재시도, 보고서)
- readiness: 시장 이야기 데이터 준비 상태(공통 서비스, STOCK-10~13 재사용)
- gaps·gap_service: 누락 탐색·상태(md_gap 그대로), 누락 데이터 관리 화면
- worker: STOCK-06 워커 확장(방식 auto·repair·scan, 과거 수집 양보, 달력·누락 요약)
- routes·cli: /api/data/autocollect/*·/api/data/gaps/*·내부 작업 md-auto, `stockapp md-auto`
"""
