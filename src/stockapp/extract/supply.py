"""국내 투자자 수급·시장 유동성·시장 강도 데이터 조사 결과(STOCK-05A 6절).

상태(지시서 6절 분류)
- db_have: 기존 DB 보유 · calc: 기존 자료로 계산 가능 · provider_api: 기존 공급처 API 수집 가능 · need_apply: 추가 활용 신청 필요
- new_provider: 신규 공급처 필요 · unknown: 확인 불가
근거 표기: '공식 예제'=한국투자증권 공식 GitHub examples_llm(2026-12-21 확인), '포털'=공공데이터포털 서비스 페이지(2026-12-21 확인).
자체 계산은 과거 시점 상장 종목(상장폐지 포함)이 있어야 한다 — 현재 종목 목록만으로 과거 시장을 계산하지 않는다.
표본 조회가 구현된 항목은 series_id 가 있다(데이터 추출 검증에서 실행). 나머지는 조사 결과·후속 개발 항목.
"""

from __future__ import annotations

SUPPLY_STATUS = {"db_have": "기존 DB 보유", "calc": "기존 자료로 계산 가능", "provider_api": "기존 공급처 API 수집 가능",
                 "need_apply": "추가 활용 신청 필요", "new_provider": "신규 공급처 필요", "unknown": "확인 불가"}

_KIS = "한투 공식 GitHub examples_llm/domestic_stock"
_PIT = "과거 계산은 그날 상장 종목 목록(상장폐지 포함)이 있어야 함 — 현재 목록으로 계산하면 생존 편향"
_TOSS1D = "NAS toss_bars_1d(토스 3년 일봉, 2023-12~, 원가격)"

SUPPLY_ITEMS: list[dict] = [
    # ---------------- 투자자별 매매
    {"id": "FLOW.KR.KOSPI.FOREIGN_NET", "series_id": "FLOW.KR.KOSPI.FOREIGN_NET", "name": "코스피 외국인 순매수", "section": "투자자별 매매", "group": "flow",
     "status": "provider_api", "candidate_provider": "kis", "evidence": f"{_KIS}/inquire_investor_daily_by_market(FHPTJ04040000) frgn_ntby_tr_pbmn",
     "ready": "NEED_VERIFICATION", "reason": "표본 조회 구현(데이터 추출 검증). 금액 단위·제공 기간 운영 확인 필요", "nas_target": "md_observation"},
    {"id": "FLOW.KR.KOSPI.INSTITUTION_NET", "series_id": "FLOW.KR.KOSPI.INSTITUTION_NET", "name": "코스피 기관 순매수", "section": "투자자별 매매", "group": "flow",
     "status": "provider_api", "candidate_provider": "kis", "evidence": f"{_KIS}/inquire_investor_daily_by_market orgn_ntby_tr_pbmn",
     "ready": "NEED_VERIFICATION", "reason": "표본 조회 구현", "nas_target": "md_observation"},
    {"id": "FLOW.KR.KOSPI.INDIVIDUAL_NET", "series_id": "FLOW.KR.KOSPI.INDIVIDUAL_NET", "name": "코스피 개인 순매수", "section": "투자자별 매매", "group": "flow",
     "status": "provider_api", "candidate_provider": "kis", "evidence": f"{_KIS}/inquire_investor_daily_by_market prsn_ntby_tr_pbmn",
     "ready": "NEED_VERIFICATION", "reason": "표본 조회 구현", "nas_target": "md_observation"},
    {"id": "FLOW.KR.KOSPI.PENSION_NET", "series_id": "FLOW.KR.KOSPI.PENSION_NET", "name": "코스피 연기금(기금) 순매수", "section": "투자자별 매매", "group": "flow",
     "status": "provider_api", "candidate_provider": "kis", "evidence": f"{_KIS}/inquire_investor_daily_by_market fund_ntby_tr_pbmn(기금)",
     "ready": "NEED_VERIFICATION", "reason": "표본 조회 구현. '기금'이 연기금 전체와 같은 정의인지 확인 필요", "nas_target": "md_observation"},
    {"id": "R.FLOW.KOSDAQ", "name": "코스닥 투자자별 순매수", "section": "투자자별 매매", "group": "flow", "status": "provider_api", "candidate_provider": "kis",
     "evidence": f"{_KIS}/inquire_investor_daily_by_market — 시장 KSQ(공식 예제 설명), 코스닥 업종코드는 마스터 확인 필요",
     "ready": "NEED_IMPLEMENTATION", "reason": "코스닥 업종코드 확인 후 등록(추측 등록 안 함)", "nas_target": "md_observation"},
    {"id": "R.FLOW.PROGRAM", "name": "프로그램 매매(차익·비차익)", "section": "투자자별 매매", "group": "flow", "status": "provider_api", "candidate_provider": "kis",
     "evidence": f"{_KIS}/comp_program_trade_daily(FHPPG04600001) — 경로·TR 확인, 응답 필드·과거 범위 미확인",
     "ready": "NEED_IMPLEMENTATION", "reason": "허용 목록·어댑터 미구현(후속: STOCK-06 전 표본 조회 추가)", "nas_target": "md_observation"},
    {"id": "R.FLOW.KIWOOM", "name": "키움 투자자별 매매(시장)", "section": "투자자별 매매", "group": "flow", "status": "provider_api", "candidate_provider": "kiwoom",
     "evidence": "키움 REST(수집기 토큰) — 웹은 키움 토큰 발급 금지", "ready": "NEED_IMPLEMENTATION", "reason": "워커 연동 필요", "nas_target": "md_observation"},
    # ---------------- 시장 유동성
    {"id": "R.LIQ.DEPOSIT", "name": "투자자 예탁금", "section": "시장 유동성", "group": "flow", "status": "need_apply", "candidate_provider": "datago",
     "evidence": "포털 '금융위원회_금융투자협회종합통계정보'(data.go.kr 15094809) 증시자금추이 — 서비스 주소 GetKofiaStatisticsInfoService, 오퍼레이션 이름 미확인",
     "ready": "NEED_PERMISSION", "reason": "서비스 활용 신청 + 오퍼레이션 이름 확인 필요", "nas_target": "md_observation"},
    {"id": "R.LIQ.CREDIT", "name": "신용융자 잔고", "section": "시장 유동성", "group": "flow", "status": "need_apply", "candidate_provider": "datago",
     "evidence": "같은 서비스 '신용공여잔고추이'(포털 15094809)", "ready": "NEED_PERMISSION", "reason": "서비스 활용 신청 + 오퍼레이션 이름 확인 필요",
     "nas_target": "md_observation"},
    {"id": "R.LIQ.SHORT", "name": "공매도 거래대금(시장 합계)", "section": "시장 유동성", "group": "flow", "status": "provider_api", "candidate_provider": "kis",
     "evidence": f"{_KIS}/daily_short_sale(FHPST04830000) — 종목별 일별. 시장 합계는 종목 합산 필요", "ready": "NEED_IMPLEMENTATION",
     "reason": "종목별 API 라 시장 합계는 전 종목 호출 필요(대량) — KRX 시장 합계 공급처 확인 또는 수집 설계 필요", "nas_target": "md_observation",
     "pit_note": _PIT},
    {"id": "R.LIQ.MKT_VALUE", "name": "시장별 거래대금·거래량", "section": "시장 유동성", "group": "flow", "status": "provider_api", "candidate_provider": "kis",
     "evidence": f"{_KIS}/inquire_daily_indexchartprice acml_vol·acml_tr_pbmn(코스피 0001 표본 조회 구현) · 공공데이터 지수시세 거래량·거래대금(2020년~)",
     "ready": "NEED_VERIFICATION", "reason": "코스피 일봉 표본 조회에서 함께 수신 — 단위·과거 범위 운영 확인", "nas_target": "md_daily(volume)"},
    # ---------------- 시장 강도(자체 계산 후보)
    {"id": "R.BREADTH.ADV_DEC", "name": "상승·하락·보합 종목 수", "section": "시장 강도", "group": "selfcalc", "status": "calc", "candidate_provider": "calc",
     "evidence": f"{_TOSS1D} 전일 대비 종가 비교로 계산. 한투 inquire_index_price(FHPUP02100000)는 당일 값만", "db_range": "2023-12~(토스 백필)",
     "ready": "NEED_IMPLEMENTATION", "reason": "자체 계산(외부 중복 수집 안 함). 상장폐지 종목 포함 여부 확인 후 계산기 구현(STOCK-10)",
     "nas_target": "md_observation(calc)", "pit_note": _PIT},
    {"id": "R.BREADTH.LIMIT", "name": "상한가·하한가 종목 수", "section": "시장 강도", "group": "selfcalc", "status": "calc", "candidate_provider": "calc",
     "evidence": f"{_TOSS1D} + 가격제한폭 규칙(시기별로 다름 — 규칙 표로 관리, 하드코딩 금지)", "db_range": "2023-12~(토스 백필)",
     "ready": "NEED_IMPLEMENTATION", "reason": "가격제한폭 규칙 표·과거 상장 목록 필요", "nas_target": "md_observation(calc)", "pit_note": _PIT},
    {"id": "R.BREADTH.HIGH_LOW", "name": "신고가·신저가 종목 수(52주)", "section": "시장 강도", "group": "selfcalc", "status": "calc", "candidate_provider": "calc",
     "evidence": f"{_TOSS1D} — 52주 창이 필요해 첫 1년은 계산 불가", "db_range": "2024-12~ 계산 가능(추정)", "ready": "NEED_IMPLEMENTATION",
     "reason": "수정주가가 아닌 원가격 — 액면분할·병합 보정 필요", "nas_target": "md_observation(calc)", "pit_note": _PIT},
    {"id": "R.BREADTH.SECTOR", "name": "업종별 지수", "section": "시장 강도", "group": "domestic", "status": "provider_api", "candidate_provider": "kis",
     "evidence": f"{_KIS}/inquire_daily_indexchartprice(업종코드별) — 업종코드 마스터 확인 필요", "ready": "NEED_IMPLEMENTATION",
     "reason": "업종코드 목록 확인 후 등록(관리자 코드 입력으로 표본 조회 가능)", "nas_target": "md_daily"},
    {"id": "R.REF.LISTED", "name": "과거 시점 상장 종목 목록", "section": "시장 강도", "group": "selfcalc", "status": "provider_api", "candidate_provider": "datago",
     "evidence": "포털 금융위원회_KRX상장종목정보(15094775) — 기준일자 조회. 오퍼레이션 이름 getItemInfo 추정(표본 조회 구현)",
     "ready": "NEED_VERIFICATION", "reason": "자체 계산의 전제(생존 편향 방지). 과거 기준일 제공 범위 운영 확인", "nas_target": "기존 symbols 사본 또는 신규 표(STOCK-06 설계)"},
]
