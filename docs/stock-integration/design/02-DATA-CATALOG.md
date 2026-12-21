# 02. 금융데이터 전체 수집 대상 목록 (데이터 카탈로그)

- 상태: 설계 제안. 표준 데이터 ID 는 이 프로젝트가 정하는 내부 식별자이며 공급처 코드와 다르다.
- **STOCK-04 변경(2026-12-21, 사용자 확정 D-054)**: 신규 PostgreSQL 보류. 금융데이터 통합·장기 원본은 NAS MySQL `nuni_stock` 의 `md_` 표, OVH SQLite 는 실시간·임시·캐시. 이 문서의 PostgreSQL·`md_obs_daily`·`md_job`·`md_run`·`pg_dump` 언급은 이전 설계로 읽고, 현재 구현은 [operations/NAS-MARKET-DB](../operations/NAS-MARKET-DB.md)를 따른다.
- **STOCK-04 구현**: 이 목록 중 34개 지표가 코드 사전(`src/stockapp/mdcatalog.py` `SERIES`, 핵심 15개 우선순위 1)과 NAS `md_series` 에 등록됐다(기준정보만, 수집 아님). 원/달러 매매기준율 `FX.USDKRW.BOK_BASE`·실효 연방기금금리 `RATE.US.EFFR`·야후 원자재 6종(`CMD.BRENT` 등)을 추가했다(D-058). 나머지 항목은 해당 단계에서 추가한다.
- 공급처·API·코드·조회 기간은 [03-PROVIDER-MAPPING.md](03-PROVIDER-MAPPING.md) 에서 관리한다(이 문서는 "무엇을"만).
- 우선순위: 1 = 1차 핵심 15개 + 시장 달력, 2·3·4 = 단계, E = 이미 수집 중(우선순위와 무관하게 유지).

## 1. 표준 데이터 ID 규칙

`<분류>.<국가·시장>.<이름>[.<변형>]` — 대문자·숫자·밑줄, 최대 64자. 한 번 정하면 바꾸지 않는다(바꿀 때는 별칭 표에 옛 ID 유지).

| 분류 접두 | 뜻 | 예 |
|---|---|---|
| `IDX` | 주가·변동성 지수 | `IDX.KR.KOSPI`, `IDX.US.SOX` |
| `FX` | 환율·달러지수 | `FX.USDKRW`, `FX.DXY` |
| `RATE` | 금리·스프레드 | `RATE.US.UST10Y`, `RATE.KR.KTB3Y` |
| `CMD` | 원자재 | `CMD.WTI`, `CMD.GOLD` |
| `ECO` | 경제통계 | `ECO.US.CPI`, `ECO.KR.EXPORTS` |
| `FLOW` | 수급 | `FLOW.KR.KOSPI.FOREIGN_NET` |
| `EQ` | 개별 종목(시계열은 종목 코드 단위로 별도 표) | `EQ.KR.005930` |
| `CAL` | 시장 달력 | `CAL.KRX`, `CAL.NYSE` |
| `DRV` | 파생지표(계산값) | `DRV.US.UST_10Y2Y_SPREAD` |

## 2. 1차 핵심 데이터 (우선순위 1)

| # | 표준 ID | 한글명 | 영문명 | 분류 | 시장 | 단위 | 통화 | 주기 | 비고 |
|---|---|---|---|---|---|---|---|---|---|
| 01 | `IDX.KR.KOSPI` | 코스피 | KOSPI Composite | 지수 | KRX | 포인트 | KRW | 일(+분, 기존) | 분봉은 이미 수집(E) |
| 02 | `IDX.KR.KOSDAQ` | 코스닥 | KOSDAQ Composite | 지수 | KRX | 포인트 | KRW | 일(+분, 기존) | 토스 분봉 수집 중(E) |
| 03 | `IDX.US.DJI` | 다우존스 산업평균 | Dow Jones Industrial Average | 지수 | NYSE | 포인트 | USD | 일 | 저작권 지수 |
| 04 | `IDX.US.SPX` | S&P500 | S&P 500 | 지수 | NYSE | 포인트 | USD | 일 | 저작권 지수 |
| 05 | `IDX.US.COMP` | 나스닥 종합 | NASDAQ Composite | 지수 | NASDAQ | 포인트 | USD | 일 | |
| 06 | `IDX.US.SOX` | 필라델피아 반도체 | PHLX Semiconductor | 지수 | NASDAQ | 포인트 | USD | 일 | |
| 07 | `CMD.WTI` | WTI 원유 | WTI Crude Oil | 원자재 | NYMEX | 배럴당 | USD | 일 | 연속선물, 음수 가능(E: yahoo.db) |
| 08 | `CMD.GOLD` | 금 | Gold | 원자재 | COMEX | 트로이온스당 | USD | 일 | 연속선물(E) |
| 09 | `CMD.COPPER` | 구리 | Copper | 원자재 | COMEX | 파운드당 | USD | 일 | 연속선물(E) |
| 10 | `FX.USDKRW` | 원·달러 환율 | USD/KRW | 환율 | 서울 | 1달러당 원 | KRW | 일 | 기준(매매기준율·종가·15:30 등) 구분 필요 |
| 11 | `FX.DXY` | 달러인덱스(ICE) | US Dollar Index | 환율지수 | ICE | 지수 | — | 일 | 광의 달러지수(`FX.USD_BROAD`)와 별도 지표, 같은 값으로 취급 금지(D-026) |
| 12 | `RATE.US.UST2Y` | 미국 국채 2년 | US Treasury 2Y | 금리 | 미국 | % | USD | 일 | |
| 13 | `RATE.US.UST10Y` | 미국 국채 10년 | US Treasury 10Y | 금리 | 미국 | % | USD | 일 | |
| 14 | `RATE.KR.KTB3Y` | 한국 국고채 3년 | KTB 3Y | 금리 | 한국 | % | KRW | 일 | |
| 15 | `IDX.US.VIX` | VIX | CBOE Volatility Index | 변동성 | CBOE | 포인트 | — | 일 | |
| C1 | `CAL.KRX` | 한국 거래소 달력 | KRX calendar | 달력 | KRX | — | — | 연·일 | 기존 `trading_days` 와 연결 |
| C2 | `CAL.NYSE` | 미국 증시 달력 | US equity calendar | 달력 | NYSE·NASDAQ | — | — | 연·일 | 서머타임·조기 폐장 |
| C3 | `CAL.CME` | 미국 선물 달력 | CME/NYMEX/COMEX calendar | 달력 | CME | — | — | 연·일 | 원자재 거래일 판정용 |

## 3. 2차 데이터

### 3.1 해외 주요 지수
`IDX.US.NDX` 나스닥100, `IDX.US.RUT` 러셀2000, `IDX.JP.N225` 닛케이225, `IDX.CN.SHCOMP` 상해종합, `IDX.HK.HSI` 항셍, `IDX.TW.TAIEX` 대만 가권, `IDX.DE.DAX` DAX, `IDX.GB.FTSE` FTSE100, `IDX.EU.SX5E` 유로스톡스50(유럽 주요 지수 대표).

### 3.2 원자재(나머지, 기존 yahoo.db 9종 포함)
`CMD.BRENT` 브렌트유, `CMD.NATGAS` 천연가스(USD/MMBtu), `CMD.SILVER` 은, `CMD.CORN` 옥수수, `CMD.SOYBEAN` 대두, `CMD.WHEAT` 밀 — 농산물은 **센트/부셸** 원 단위 유지. 추가 원자재는 지표 마스터에 행만 추가하면 되도록 설계.

### 3.3 환율
`FX.JPYKRW`(100엔당 원), `FX.CNYKRW`, `FX.EURUSD`, `FX.USDJPY`, `FX.USDCNY`, `FX.USD_BROAD`(광의 달러지수, FRED DTWEXBGS — DXY 와 산출 방식 다름).
표시 방향 규칙: `FX.AAABBB` = 1 AAA 당 BBB 가격. 엔화는 시장 관행상 100엔 기준 → 지표 마스터 `unit_multiplier=100` 으로 명시.

### 3.4 금리·채권
`RATE.KR.BASE` 한국 기준금리, `RATE.US.FFTR_UPPER/LOWER` 미국 정책금리 목표 범위, `RATE.US.EFFR` 실효 연방기금금리, `RATE.KR.KTB5Y`, `RATE.KR.KTB10Y`, `RATE.US.UST5Y`, `RATE.US.UST30Y`, `RATE.KR.CORP_AA3Y` 회사채(AA-, 3년), `RATE.US.BREAKEVEN10Y` 기대인플레이션, `RATE.US.TIPS10Y` 실질금리.
파생: `DRV.US.UST_10Y2Y_SPREAD`, `DRV.KRUS_RATE_DIFF`(한미 금리차, 비교 대상 명시), `DRV.KR.CREDIT_SPREAD`.

### 3.5 경제통계(국내외)
`ECO.US.CPI`, `ECO.US.CORE_CPI`, `ECO.US.PPI`, `ECO.US.PCE`, `ECO.US.CORE_PCE`, `ECO.US.GDP`, `ECO.US.UNRATE`, `ECO.US.PAYEMS`(비농업 고용), `ECO.US.ICSA`(신규 실업수당), `ECO.US.INDPRO`, `ECO.US.RETAIL`, `ECO.US.UMCSENT`(소비자심리), `ECO.US.M2`, `ECO.US.FED_ASSETS`, `ECO.KR.CPI`, `ECO.KR.EXPORTS`, `ECO.KR.IMPORTS`, `ECO.KR.TRADE_BAL`, `ECO.KR.CURRENT_ACCOUNT`, `ECO.KR.FX_RESERVES`, `ECO.KR.BSI`, `ECO.KR.CLI`(경기선행지수 순환변동치), `ECO.KR.CSI`.
모든 경제통계는 **기준기간 ≠ 발표 시각**, 수정 발표가 있으므로 vintage(발표판) 관리 대상([04](04-DATABASE-DESIGN.md) 3.4).

### 3.6 국내 투자자별 수급
`FLOW.KR.KOSPI.{FOREIGN|INST|INDIV}_NET`, `FLOW.KR.KOSDAQ.*`(일별 순매수 금액). 종목별 수급은 3차.

## 4. 3차 데이터

| 표준 ID(접두) | 내용 | 비고 |
|---|---|---|
| `EQ.KR.*` 일봉 | 국내 전체 종목 일봉(원가격) | 토스 `toss_bars_1d` 3년분 NAS 에 이미 있음(E) |
| `IDX.KR.SECTOR.*` | 업종별 지수 | 키움 업종코드·토스 지표 |
| `IDX.KR.KOSPI200`, `IDX.KR.KOSDAQ150` | 대표 지수 | |
| 기업 재무·공시 | Open DART | 무료 키 필요 |
| ETF·ETN | 종목 마스터 `kind=etf` 확장 | 분봉은 이미 토스 수집 |
| 시장 폭 | 상승·하락 종목 수, 상·하한가, 신고·신저가 | 기존 일봉·분봉에서 **계산**(수집 불필요) |
| 프로그램·공매도·신용·대차·예탁금 | 토스 종목별 API(문서), 금융투자협회 등 | 제공 여부·조건 확인 필요 |
| 상장·폐지 이력, 기업행위 | 생존 편향 해소 | 공급처 확보 어려움 → 미확보 목록 |

## 5. 4차 데이터

경제사건(FOMC·금통위·지표 발표 일정·전쟁·감염병·정책·관세·실적·공시), 뉴스·이슈, 사건-시장 연결, 분봉·세부 거래 확장, 투자기법용 추가 데이터. 구조는 [09-AI-STORY.md](09-AI-STORY.md).

## 6. 기존에 이미 수집 중인 데이터(유지 대상, E)

| 데이터 | 저장 위치 | 공급처 |
|---|---|---|
| 국내 종목 1분봉(구독 종목) | Hot `bars_1m` → NAS | 키움 |
| 코스피 지수 1분봉 | Hot `index_1m` → NAS | 키움 |
| 체결 매수·매도 집계 | Hot `trade_side_1m` → NAS | 키움 |
| 전 종목 1분봉(30거래일 + 3년) | `toss.db` → NAS `toss_bars_1m` | 토스 |
| 전 종목 일봉(3년) | NAS `toss_bars_1d` | 토스 |
| KOSPI·KOSDAQ 1분봉(3년) | NAS `toss_index_1m` | 토스 |
| 전 종목 현재가·추세 | `quotes.db` | 토스 |
| 원자재 9종 일봉(2000~) | `yahoo.db` | 야후 |
| 종목·테마 마스터, 거래일 | Hot | 키움 |

## 7. 미확보 데이터 목록 (현재 공급처로 확보가 어렵거나 미확인)

| 데이터 | 이유 | 대안 |
|---|---|---|
| S&P500·다우 2000년부터 일봉 | FRED 는 최근 10년만, 저작권 사전 허락 필요. 한투 해외지수 일별 조회 기간 미확인 | 한투 과거 조회 범위 확인 → 안 되면 야후(보조, 이용조건 주의) |
| ICE 달러인덱스(DXY) | 공식 무료 API 미확인. FRED 는 광의 달러지수(다른 지표) | 야후 `DX-Y.NYB` 는 제공 여부·이용조건 확인(U16) 후에만 연결. 확보하지 못하면 "미확보"로 두고 **다른 지표로 대체하지 않는다**(사용자 확정 D-026) |
| 필라델피아 반도체 장기 이력 | 한투 조회 기간 미확인, FRED 미제공 | 한투 확인 후 야후 보조 |
| 경제통계 발표 당시 값(국내) | ECOS 는 수정 이력 미제공으로 알려짐(**확인 필요**) | 수집 시점부터 스냅샷 보관(앞으로의 vintage 만 확보) |
| 상장폐지 종목 과거 시세 | 토스·키움은 현재 상장 종목 위주 | data.go.kr 주식시세(2020~)로 일부 확인 필요 |
| 수정주가·기업행위 이력 | 무료 공식 출처 미확인 | 미확보로 표시, 원가격 기준 분석 제한 명시 |
| 국내 투자자별 수급 장기 이력 | 토스 투자자 매매 API 의 과거 범위 미확인 | 확인 후 결정 |
| 투자자 예탁금·신용잔고 | 금융투자협회 등 공식 API 미확인 | 미확보 |
| 원자재 현물 가격 | 연속선물만 보유 | 현물·선물 구분 표시, 현물은 미확보 |

## STOCK-05 갱신(2026-12-21)

- 지표 34개·핵심 15개 정의는 그대로(`mdcatalog`). 추출 검증 화면이 같은 정의를 쓴다. ICE DXY(`FX.DXY`)는 매핑 없음 → '공급처 미확정'(광의 달러지수로 대체하지 않음).
- FRED 후보 14개(DGS30·T10Y2Y·CPIAUCSL·CPILFESL·PCEPI·UNRATE·PAYEMS·ICSA·GDP·INDPRO·RSAFS·M2SL·WALCL·T10YIE)는 표준 ID 를 주지 않은 후보(`~FRED:코드`)로만 추출 검증한다. 이름·단위·주기는 FRED series 정보로 확인 후 STOCK-09 데이터 사전에서 등록.
- ECOS 통계는 항목 검색으로 찾은 후보(`~ECOS:표/항목:주기`)로 검증한다(D-073). 월·분기 통계의 날짜는 기준기간 시작일이며 발표일이 아니다.
