"""과거 금융데이터 일괄 수집·NAS 직접 적재(STOCK-06).

구성(기존 모듈이 이 패키지에 의존하지 않는다 — 웹 api.py 가 routes.register 로 붙이고, 끄면 붙이지 않음)
- policy: 공급처 이용조건 일괄 적용 미리보기·정책 후보(그록봇 조사 보고서 기반, 자동 승인 없음)·지표 ↔ 공급처 데이터 항목 매핑
- plan: 수집 기간·구간 나누기·공급처별 구간 크기·예상 호출 수(외부 호출 없음)
- store: OVH 운영 DB 의 작업·진행 상태 표(bf_*). 시세 값은 두지 않음
- standardize: 어댑터 표준 행 → NAS md_daily·md_observation·md_economic 행, 구간 품질 판정
- engine: 수집 워커(웹과 다른 프로세스). 구간마다 수신 → 품질 → 표준화 → NAS 트랜잭션 → 저장 결과 검증 → 완료 구간 기록
- nasview: 관리자 상세 조회(연도별 건수·집계 그래프·페이지 조회·누락·수집 이력) — 관리자 버튼에서만 NAS 읽기
- yahoo_migrate: yahoo.db(읽기 전용) → NAS md_daily 이관 미리보기·실행(워커)·대조
- service·routes: 웹 화면 /data/backfill 이 쓰는 얇은 계층(화면을 열 때 외부·NAS 연결 없음)
"""
