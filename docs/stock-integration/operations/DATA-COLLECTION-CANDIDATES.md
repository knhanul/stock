# 금융데이터 수집 대상 후보(STOCK-05A, 2026-12-21)

- 원본은 코드(`provider_registry` → `mdcatalog.SERIES` → `extract/sources`)이고 이 표는 2026-12-21 시점 사본이다. 최신 목록과 준비 상태는 관리자 화면 `/data/extract` '수집 대상 현황'에서 보거나 `stockapp extract candidates --format md` 로 뽑는다(외부 호출·NAS 접속 없음).
- 표준 지표 62개 / 공급처 연결 77개(+ 조사 항목 14개, [MARKET-SUPPLY-DEMAND](MARKET-SUPPLY-DEMAND.md)).
- 주·보조 공급처는 준비 상태가 가장 앞선 연결 → 선호 순위 순(실제 수신 결과에 따라 바뀜). 아래는 검증 기록·인증정보가 없는 시험 DB 기준이라 운영 화면과 다르다.
- 운영 수신 결과(보고서 2026-12-21): 한투 17개·ECOS 9개 코드·공공데이터 지수/주식 V3 수신, FRED 키 미등록, 공공데이터 ETF V3 활용 신청 필요. 운영 NAS 에는 `rebuild-verify --execute` 후 반영된다.

| 표준 ID | 이름 | 분류 | 주 공급처 | 보조 | 단위·주기 | 공식 시작(사전 값, 없으면 —) | NAS 대상 표 |
|---|---|---|---|---|---|---|---|
| IDX.KR.KOSPI | 코스피 | 국내 시장 | kiwoom | toss, datago, kis | 포인트 · D | — | md_daily |
| IDX.KR.KOSDAQ | 코스닥 | 국내 시장 | toss | datago, kis, kiwoom | 포인트 · D | — | md_daily |
| IDX.US.DJI | 다우존스 산업평균 | 해외 시장 | kis | — | 포인트 · D | — | md_daily |
| IDX.US.SPX | S&P500 | 해외 시장 | kis | — | 포인트 · D | — | md_daily |
| IDX.US.COMP | 나스닥 종합 | 해외 시장 | kis | — | 포인트 · D | — | md_daily |
| IDX.US.SOX | 필라델피아 반도체 | 해외 시장 | kis | — | 포인트 · D | — | md_daily |
| CMD.WTI | WTI 원유 | 원자재 | yahoo | kis | USD/배럴 · D | — | md_daily |
| CMD.GOLD | 금 | 원자재 | yahoo | kis | USD/트로이온스 · D | — | md_daily |
| CMD.COPPER | 구리 | 원자재 | yahoo | kis | USD/파운드 · D | — | md_daily |
| FX.USDKRW | 원·달러 환율 | 환율 | kis | — | 원(1달러당) · D | — | md_daily |
| FX.DXY | 달러인덱스(ICE) | 환율 | — | — | 지수(1973-03=100) · D | — | md_daily |
| RATE.US.UST2Y | 미국 국채 2년 금리 | 금리 | fred | kis | % · D | — | md_observation |
| RATE.US.UST10Y | 미국 국채 10년 금리 | 금리 | fred | kis | % · D | — | md_observation |
| RATE.KR.KTB3Y | 한국 국고채 3년 금리 | 금리 | ecos | — | % · D | 1998-11-13 | md_observation |
| IDX.US.VIX | VIX | 해외 시장 | fred | kis | 포인트 · D | — | md_daily |
| CMD.BRENT | 브렌트유 | 원자재 | yahoo | kis | USD/배럴 · D | — | md_daily |
| CMD.NATGAS | 천연가스 | 원자재 | yahoo | kis | USD/MMBtu · D | — | md_daily |
| CMD.SILVER | 은 | 원자재 | yahoo | kis | USD/트로이온스 · D | — | md_daily |
| CMD.CORN | 옥수수 | 원자재 | yahoo | — | USd/부셸(센트) · D | — | md_daily |
| CMD.SOYBEAN | 대두 | 원자재 | yahoo | — | USd/부셸(센트) · D | — | md_daily |
| CMD.WHEAT | 밀 | 원자재 | yahoo | — | USd/부셸(센트) · D | — | md_daily |
| FX.USDKRW.BOK_BASE | 원·달러 매매기준율(한국은행) | 환율 | ecos | — | 원(1달러당) · D | — | md_observation |
| FX.USD_BROAD | 광의 달러지수 | 환율 | fred | — | 지수(2006-01=100) · D | — | md_observation |
| RATE.US.EFFR | 미국 실효 연방기금금리 | 금리 | fred | — | % · D | — | md_observation |
| RATE.US.UST30Y | 미국 국채 30년 | 금리 | fred | kis | % · D | — | md_observation |
| IDX.US.NDX | 나스닥100 | 해외 시장 | kis | — | 포인트 · D | — | md_daily |
| IDX.JP.N225 | 닛케이225 | 해외 시장 | kis | — | 포인트 · D | — | md_daily |
| IDX.CN.SHCOMP | 상하이종합 | 해외 시장 | kis | — | 포인트 · D | — | md_daily |
| IDX.HK.HSI | 항셍 | 해외 시장 | kis | — | 포인트 · D | — | md_daily |
| IDX.TW.TAIEX | 대만 가권 | 해외 시장 | kis | — | 포인트 · D | — | md_daily |
| IDX.DE.DAX | 독일 DAX | 해외 시장 | kis | — | 포인트 · D | — | md_daily |
| IDX.GB.FTSE | 영국 FTSE100 | 해외 시장 | kis | — | 포인트 · D | — | md_daily |
| FX.USDJPY | 엔·달러 | 환율 | kis | — | 엔(1달러당) · D | — | md_daily |
| FX.USDCNY | 위안·달러 | 환율 | kis | — | 위안(1달러당) · D | — | md_daily |
| IDX.KR.KOSPI200 | 코스피200 | 국내 시장 | kis | — | 포인트 · D | — | md_daily |
| IDX.KR.KOSDAQ150 | 코스닥150 | 국내 시장 | kis | — | 포인트 · D | — | md_daily |
| RATE.KR.KTB10Y | 한국 국고채 10년 금리 | 금리 | ecos | — | % · D | 2000-12-18 | md_observation |
| RATE.KR.CORP3Y_AAM | 회사채 3년(AA-) 금리 | 금리 | ecos | — | % · D | 1995-01-03 | md_observation |
| RATE.KR.BASE | 한국은행 기준금리 | 금리 | ecos | — | % · D | 1999-05-06 | md_observation |
| ECO.KR.CPI | 한국 소비자물가지수 | 경제통계 | ecos | — | 2020=100 · M | 1965-01 | md_economic |
| ECO.KR.PPI | 한국 생산자물가지수 | 경제통계 | ecos | — | 2020=100 · M | 1965-01 | md_economic |
| ECO.KR.EXPORT | 한국 수출금액 | 경제통계 | ecos | — | 천불 · M | 2000-01 | md_economic |
| ECO.KR.IMPORT | 한국 수입금액 | 경제통계 | ecos | — | 천불 · M | 2000-01 | md_economic |
| ECO.KR.M2_AVG | 한국 통화량 M2(평잔, 원계열) | 경제통계 | ecos | — | 십억원 · M | 2003-10 | md_economic |
| RATE.US.T10Y2Y | 미국 장단기 금리차(10년-2년) | 금리 | fred | — | % · D | — | md_observation |
| RATE.US.T10Y3M | 미국 장단기 금리차(10년-3개월) | 금리 | fred | — | % · D | — | md_observation |
| RATE.US.FFR_TARGET_UPPER | 미국 정책금리 목표 상단 | 금리 | fred | — | % · D | 2008-12-16 | md_observation |
| RATE.US.FFR_TARGET_LOWER | 미국 정책금리 목표 하단 | 금리 | fred | — | % · D | — | md_observation |
| RATE.US.HY_OAS | 미국 하이일드 스프레드 | 금리 | fred | — | % · D | 최근 3년(FRED 제한) | md_observation |
| ECO.US.CPI | 미국 소비자물가지수 | 경제통계 | fred | — | Index 1982-1984=100 · M | — | md_economic |
| ECO.US.PCEPI | 미국 PCE 물가지수 | 경제통계 | fred | — | Index 2017=100 · M | — | md_economic |
| ECO.US.CORE_PCEPI | 미국 근원 PCE 물가지수 | 경제통계 | fred | — | Index 2017=100 · M | — | md_economic |
| ECO.US.UNRATE | 미국 실업률 | 경제통계 | fred | — | % · M | — | md_economic |
| ECO.US.PAYEMS | 미국 비농업 고용자 수 | 경제통계 | fred | — | Thousands of Persons · M | — | md_economic |
| ECO.US.GDP | 미국 명목 GDP | 경제통계 | fred | — | Billions of Dollars · Q | — | md_economic |
| ECO.US.GDPC1 | 미국 실질 GDP | 경제통계 | fred | — | Billions of Chained 2017 Dollars · Q | — | md_economic |
| ECO.US.M2 | 미국 통화량 M2 | 경제통계 | fred | — | Billions of Dollars · M | — | md_economic |
| ECO.US.ICSA | 미국 신규 실업수당 청구 | 경제통계 | fred | — | Number · W | — | md_economic |
| FLOW.KR.KOSPI.FOREIGN_NET | 코스피 외국인 순매수 | 투자자 수급 | kis | — | 확인 필요(공급처 단위 미표기) · D | — | md_observation |
| FLOW.KR.KOSPI.INSTITUTION_NET | 코스피 기관 순매수 | 투자자 수급 | kis | — | 확인 필요(공급처 단위 미표기) · D | — | md_observation |
| FLOW.KR.KOSPI.INDIVIDUAL_NET | 코스피 개인 순매수 | 투자자 수급 | kis | — | 확인 필요(공급처 단위 미표기) · D | — | md_observation |
| FLOW.KR.KOSPI.PENSION_NET | 코스피 연기금(기금) 순매수 | 투자자 수급 | kis | — | 확인 필요(공급처 단위 미표기) · D | — | md_observation |

## 구현 상태 구분

- **구현(표본 조회 가능)**: 위 62개 중 코드가 있는 연결 전부, 한투 국내 업종 후보 코드(관리자 입력), KRX 상장종목 표본(`~DATAGO:listed`, 오퍼레이션 이름 추정).
- **정의만(코드 미확인)**: 코스피200·코스닥150(한투 업종코드 미확인), ICE DXY(공급처 미확보).
- **조사만**: 수급·유동성·시장 폭 14개 항목.
- 대량 수집은 이번 단계에서 실행하지 않는다(STOCK-06).
