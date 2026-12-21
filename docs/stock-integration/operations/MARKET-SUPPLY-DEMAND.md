# 투자자 수급·유동성·시장 폭 조사(STOCK-05A 6절, 2026-12-21)

분류(6종): **기존 DB 보유** / **기존 자료로 계산 가능** / **기존 공급처 API 수집 가능** / **추가 활용 신청 필요** / **신규 공급처 필요** / **확인 불가**.
원본 정의는 코드 `src/stockapp/extract/supply.py`(화면 '수집 대상 현황'의 '조사' 행, 후보 내보내기에 포함). 자체 계산 가능 항목은 외부에서 중복 수집하지 않는다.
과거 시점 계산은 그날의 상장 종목 목록(상장폐지 포함)이 있어야 한다. 현재 목록으로 과거를 계산하면 생존 편향이 생긴다.

| 항목 | 분류 | 후보 공급처·근거 | 준비 상태 | 구현 | 남은 일 |
|---|---|---|---|---|---|
| 코스피 외국인·기관·개인·기금 순매수(거래대금) | 기존 공급처 API 수집 가능 | 한투 `inquire_investor_daily_by_market`(TR FHPTJ04040000, `/uapi/domestic-stock/v1/quotations/inquire-investor-daily-by-market`, `FID_INPUT_ISCD_1=KSP`). 필드 `frgn/orgn/prsn/fund_ntby_tr_pbmn` [공식 GitHub, 2026-12-21] | NEED_VERIFICATION | [구현] 표본 조회(FLOW.KR.KOSPI.*, 업종 0001) | 금액 단위·제공 기간·'기금'=연기금 정의 운영 확인 |
| 코스닥 투자자별 순매수 | 기존 공급처 API 수집 가능 | 같은 API `KSQ`, 코스닥 업종코드는 마스터 확인 | NEED_IMPLEMENTATION | 없음 | 코드 확인 후 등록 |
| 프로그램 매매(차익·비차익) | 기존 공급처 API 수집 가능 | 한투 `comp_program_trade_daily`(TR FHPPG04600001) — 경로·TR 확인, 응답 필드·범위 미확인 | NEED_IMPLEMENTATION | 없음 | 허용 목록·어댑터 추가 |
| 키움 투자자별 매매(시장) | 기존 공급처 API 수집 가능 | 키움 REST(수집기 토큰). 웹은 키움 토큰 발급 금지 | NEED_IMPLEMENTATION | 없음 | 워커 연동(STOCK-07) |
| 투자자 예탁금 | 추가 활용 신청 필요 | 공공데이터 '금융위원회_금융투자협회종합통계정보'(15094809) `GetKofiaStatisticsInfoService` 증시자금추이 — 오퍼레이션 이름 미확인 | NEED_PERMISSION | 없음 | 활용 신청 + 오퍼레이션 이름 확인(U28) |
| 신용융자 잔고 | 추가 활용 신청 필요 | 같은 서비스 '신용공여잔고추이' | NEED_PERMISSION | 없음 | 같음 |
| 공매도 거래대금(시장 합계) | 기존 공급처 API 수집 가능 | 한투 `daily_short_sale`(TR FHPST04830000) — 종목별 일별. 시장 합계는 전 종목 합산 | NEED_IMPLEMENTATION | 없음 | 시장 합계 공급처 확인(대량 호출 피하기) |
| 시장별 거래량·거래대금 | 기존 공급처 API 수집 가능 | 한투 지수 일별 `acml_vol`·`acml_tr_pbmn`(코스피 표본과 함께 수신) | NEED_VERIFICATION | [구현] 코스피 일별 표본에 포함 | 단위·과거 범위 확인 |
| 상승·하락·보합 종목 수 | 기존 자료로 계산 가능 | NAS `toss_bars_1d`(2023-12~ 원가격) 전일 대비. 한투 `inquire_index_price`(FHPUP02100000)는 당일 값만 | NEED_IMPLEMENTATION | 없음 | 과거 상장 목록 확보 후 계산기(STOCK-10) |
| 상한가·하한가 종목 수 | 기존 자료로 계산 가능 | 같은 일봉 + 가격제한폭 규칙표(시기별, 하드코딩 금지) | NEED_IMPLEMENTATION | 없음 | 규칙표·상장 목록 |
| 52주 신고가·신저가 종목 수 | 기존 자료로 계산 가능 | 같은 일봉, 첫 1년은 계산 불가, 액면분할·병합 보정 필요 | NEED_IMPLEMENTATION | 없음 | 보정 자료 |
| 업종별 지수 | 기존 공급처 API 수집 가능 | 한투 `inquire_daily_indexchartprice`(업종코드별) | NEED_IMPLEMENTATION | 화면 업종코드 후보로 표본 가능 | 업종코드 목록 확인 |
| 과거 시점 상장 종목 목록 | 기존 공급처 API 수집 가능 | 공공데이터 'KRX상장종목정보'(15094775) 기준일자 조회. 오퍼레이션 이름 `getItemInfo` **추정** | NEED_VERIFICATION | [구현] 표본(기준일 종목 수, `confirmed=False`) | 오퍼레이션 이름·과거 기준일 범위(U27) |

## 메모

- 기존 DB 보유로 분류할 수급 자료는 현재 없다(토스 일봉은 '계산 가능' 원자료로 분류).
- '확인 불가'·'신규 공급처 필요' 항목은 이번 조사에서 없음. KRX 정보데이터시스템 직접 수집은 허용 목록 밖이라 다루지 않았다.
