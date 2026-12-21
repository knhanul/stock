# 공급처별 추출 범위(STOCK-05, 2026-12-21)

근거: 실제 소스 확인 / 공식 문서 확인(출처·확인일) / 설계 제안 / 확인 필요. 구현 상태는 모두 **합성 검증**(가짜 응답). 운영 실제 수신은 관리자 실행 후 확정.

| 공급처 | 구현 상태 | 지원 데이터(표준 ID) | 공식 근거 | 인증정보 | 검증 방법 | 과거 범위 확인 | 미지원·미확인 |
|---|---|---|---|---|---|---|---|
| 한국투자증권 | 합성 검증 | 해외지수 12(다우·S&P500·나스닥·NDX·SOX·VIX·닛케이·상해·항셍·대만·DAX·FTSE), 환율 3(원·엔·위안), 미 국채 10·30년(값 종류 미확인) | 공식 GitHub `koreainvestment/open-trading-api` `inquire_daily_chartprice`(TR FHKST03030100), `kis_auth`(tokenP) — 기존 `macro.py` | `KIS_APP_KEY`·`KIS_APP_SECRET`·`KIS_ENV` | 일별 조회, 종료일 이동 최대 5페이지, rt_cd·msg_cd 분류 | 표본 8구간(1구간=1회 이상) | 원자재 6(시장코드 미확인 → '구현 확인 필요'), 미 2년물(마스터에 없음), 국채 가격/수익률 구분(U6) |
| 키움 | 합성 검증(저장 자료) | 코스피(수집기 `index_1m` 날짜별 마지막 값) | 실제 소스 확인(`macro.stored_kospi_daily`) | 수집기 관리 | 저장 자료 읽기(외부 호출 0) | DB 최초·최종일만 | 코스닥·업종 일봉·투자자 수급('워커 연동 필요'), 웹 토큰 발급 금지 |
| 토스 | 합성 검증(저장 자료) | 코스피·코스닥 지수(quotes.db 마지막 값, 선택 시 NAS `toss_index_1m` 일별 마지막 값) | 실제 소스 확인 | 토스 워커만 | 저장 자료 읽기(외부 호출 0, NAS 는 '실행'에서만) | DB 최초·최종일(NAS 는 기본키 양 끝 1행) | 웹에서 토스 API 호출(금지), 환율·달력·수급(U5) |
| 한국은행 ECOS | 합성 검증 | 원/달러 매매기준율 `731Y001/0000001`(D). 통계표·항목 검색으로 후보 추가(D/M/Q/A 구분) | ECOS Open API(기존 `macro.py`, 공개 시험키로 경로 확인 2026-12-19) | `BOK_ECOS_API_KEY` | StatisticSearch 1,000행×최대 3구간, INFO-200(자료 없음)·INFO-100(인증)·ERROR-602(한도) | 표본 구간 | 국고채 3년·기준금리 항목 코드(U7 — 하드코딩 안 함, 검색으로 확인), 공식 호출 한도 |
| 공공데이터포털 | 합성 검증 | 코스피·코스닥 지수(지수시세 V3 `getStockMarketIndex_V3`) | 포털 Swagger(기존 `macro.py`, 2026-12-19). 주식시세 `GetStockSecuritiesInfoService_V3`·증권상품 `GetSecuritiesProductInfoService_V3` 서비스 주소는 공식 페이지 확인(2026-12-21) | `DATA_GO_KR_SERVICE_KEY`(서비스별 활용 신청) | pageNo·numOfRows 1,000·totalCount, 최대 3페이지. resultCode·인증 오류 분류. 다음 영업일 13시 이후 갱신 → 최근 1~2일 없음은 지연 | 표본 구간 | 주식·ETF V3 오퍼레이션 이름(`getStockPriceInfo_V3`·`getETFPriceInfo_V3`)은 V2 명명에서 **추정**(U24). 활용 신청과 실제 수신은 별개 |
| FRED | 합성 검증 | DGS2·DGS10·DFF·VIXCLS·DTWEXBGS(등록), 후보 14(DGS30·T10Y2Y·CPIAUCSL·CPILFESL·PCEPI·UNRATE·PAYEMS·ICSA·GDP·INDPRO·RSAFS·M2SL·WALCL·T10YIE) | FRED API v1 `series/observations`·`series`·`series/vintagedates`(2026-12-20 확인), 분당 120회 | `FRED_API_KEY` | series 정보(단위·주기·시작일) + 관측값, '.' = 결측(0 아님), ALFRED `realtime_start=end=기준일` | 공식 `observation_start` + 표본 | 키 미등록(U12). 후보의 이름·단위는 series 정보로 확인 후 등록 |
| 야후 | 합성 검증(저장 자료) | 원자재 9(CL·BZ·NG·GC·SI·HG·ZC·ZS·ZW, 선물 연속 근월물) | 실제 소스 확인(`yahoo.py`) | 불필요 | yahoo.db 읽기(외부 호출 0, 파일 없으면 만들지 않음) | DB 최초·최종일·건수(고정값 아님) | 신규 자동 수집(U15), ICE 달러인덱스(U16 — FRED 광의 지수로 대체하지 않음), 외부 공개·AI 전송 금지 |

## 표준 ID 별 주·보조 공급처(핵심 15개, 개발자 제안 — 실제 수신 결과로 바꿈)

| 지표 | 주 공급처 후보 | 보조 | 비고 |
|---|---|---|---|
| 코스피·코스닥 | 키움 저장 / 토스 저장 | 공공데이터포털 | 분봉 마지막 값 ≠ 공식 종가 가능 |
| 다우·S&P500·나스닥종합·SOX | 한투 | — | |
| VIX | 한투 | FRED VIXCLS | 비교 대상 |
| WTI·금·구리 | 야후 저장 | 한투(코드 미확인) | 선물 연속물 |
| 원/달러 | 한투(시장 환율) | ECOS 매매기준율은 별도 ID | 서로 다른 지표 |
| DXY | 미확정 | — | ICE DXY, 광의 달러지수와 별개 |
| 미 2년 | FRED DGS2 | — | 한투 코드 없음 |
| 미 10년 | FRED DGS10 | 한투 Y0202(가격/수익률 미확인) | 기준 미확인이면 오류로 판정 안 함 |
| 국고 3년 | 미확정 | ECOS(코드 확인 필요) | |

## 같은 값으로 보지 않는 쌍

- 국채 **수익률**과 국채 **가격**(한투 Y0202 는 확인 전까지 '기준 미확인').
- 시장 환율(한투)과 한국은행 **매매기준율**(ECOS).
- ICE **DXY** 와 FRED **광의 달러지수**(DTWEXBGS).
- **선물 연속물**(야후)과 현물·특정 월물.
- 분봉 **마지막 값**(키움·토스)과 공식 **일 종가**.
- **수정 주가**와 수정 전 주가, 계절조정·비조정 통계, **최초 발표값**과 수정 발표값.
