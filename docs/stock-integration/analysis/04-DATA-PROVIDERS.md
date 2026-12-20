# 04. 현재 외부 공급처 연결 및 API 구현 현황

- 작성: STOCK-01 (2026-12-20). 근거: 소스(`stockp0/providers/*`, `stockapp/live/*`, `stockapp/macro.py`, `stockapp/yahoo.py`, `stockapp/provider_keys.py`), 기존 문서(`docs/phase0/evidence.md`, `docs/live/*`, `docs/ops/*`), 공식 문서 조사(아래 7절).
- **인증정보 실제 값은 보지 않았고 기록하지 않는다.** 이번 단계에서 실제 인증정보로 외부 API 를 호출하지 않았다.
- 상태 용어: `실제 수신 확인(문서)` = 기존 문서·커밋에 운영 실측으로 기재 / `기존 소스 구현 확인` / `공식 문서 확인` / `인증정보 확인 필요` / `API 구현 확인 필요` / `제공 여부 확인 필요` / `이용조건 확인 필요` / `미지원 확인`

## 1. 공급처별 요약

| 공급처 | 사용 중인 기능 | 인증 | 인증정보 저장 위치 유형 | 상태 |
|---|---|---|---|---|
| 키움증권 REST·WS | 장중 체결(0B)·분봉·지수 분봉·종목 마스터·테마·거래대금 순위 | 앱키+시크릿 → `au10001` 토큰 | 서버 환경변수 또는 Hot DB 암호문(화면 등록) | 기존 소스 구현 확인. 운영 수집 중이라는 기재 있음(`docs/live/*`, 커밋 `2026-12-18 실측`) |
| 한국투자증권 KIS | 당일 분봉 보조(FHKST03010200), 해외지수·환율·국채 일별(FHKST03030100, 버튼 조회) | 앱키+시크릿 → `/oauth2/tokenP` | 환경변수 또는 Hot DB 암호문 | 기존 소스 구현 확인. 실서버 연결 확인 결과는 문서상 미검증 |
| 토스증권 Open API | 전 종목 1분봉·일봉, 현재가, KOSPI·KOSDAQ 지수 분봉, 3년 백필 | client_credentials → `/oauth2/token` | **환경변수만**(`TOSS_CLIENT_ID/SECRET`). STOCK-03: 웹은 토스 워커 기록 `toss.db` `toss_meta.toss_status` 를 읽기 전용으로 읽어 상태만 표시 | 실제 수신 확인(문서: 2026-12-18 실측 기재). 개발자 API 접근 권한 있음으로 판단(운영 수집 기재) |
| 한국은행 ECOS | 원/달러 매매기준율(731Y001/0000001) 버튼 조회 | URL 경로의 인증키 | 환경변수 또는 Hot DB 암호문 | 기존 소스 구현 확인. 공개 시험키(sample)로 경로 확인 기재 |
| 공공데이터포털 | 금융위원회_지수시세정보 코스피·코스닥 버튼 조회 | 쿼리 `serviceKey`(디코딩 키) | 환경변수 또는 Hot DB 암호문 | 기존 소스 구현 확인. 활용 신청 승인·idxNm 일치 미검증 |
| Yahoo Finance | 원자재 9종 일봉 → `yahoo.db` | 없음(공개 chart 엔드포인트, 브라우저형 User-Agent) | 해당 없음 | 기존 소스 구현 확인. 사용자 화면에서 저장 확인(약 57,699건, 사용자 확인). 공식 API 아님 |
| NAS MySQL | 장기 보관(공급처는 아니지만 외부 연결) | 사용자/암호 | 환경변수 `NAS_STOCK_DB_*` | 기존 소스 구현 확인 |
| 누니 ID(OIDC) | 로그인 | 클라이언트 시크릿 | 환경변수 | 기존 소스 구현 확인 |
| OpenClaw(AI) | 해설 다듬기 | 미정 | `ai_endpoint` 설정(기본 빈 값) | **연결 안 됨**(BlockedTransport, `openclaw.invalid`) |
| FRED | 미 국채 10년·2년·연방기금 실효금리 연결 확인(DGS10→DGS2→DFF 최근 5개, STOCK-03). 수집·ALFRED 는 STOCK-05/10 | API Key → 주소 인자 `api_key`(API v1) | 환경변수 `FRED_API_KEY` 또는 Hot DB 암호문(다른 공급처와 같은 저장소) | **구현만 완료(연결 확인, 합성 검증)** STOCK-03 `src/stockapp/fred.py`. 실제 키 연결 미검증(U12·U13) |
| Open DART | — | — | — | **미구현**(소스에 없음, 검색 결과 0건) |
| KRX 정보데이터시스템 | — | — | — | 미구현, 유료 구매 계획 없음 |

## 2. 키움증권

| 기능 | API ID / 경로 | 사용 위치 | 저장 | 화면 |
|---|---|---|---|---|
| 토큰 | `au10001` POST `/oauth2/token` | `stockp0/providers/kiwoom.py` | 메모리(만료 5분 전 재발급) | — |
| 거래대금 상위 | `ka10032` `/api/dostk/rkinfo` | 수집기 구독 대상 | 메모리 | 발굴 |
| 테마 그룹·구성 | `ka90001`, `ka90002` `/api/dostk/thme` | sync-master | `themes`, `theme_membership` | 시장·테마 |
| 종목 정보 | `ka10099` `/api/dostk/stkinfo` | sync-master | `symbols`, `prev_close` | 전체 |
| 분봉 | `ka10080` `/api/dostk/chart` | 수집기 보완·reconcile·backfill | `bars_1m` | 전체 |
| 업종 분봉 | `ka20005` `/api/dostk/chart` | 수집기(코스피 001) | `index_1m` | 시장 |
| 업종 일봉 | `ka20006` `/api/dostk/chart` | 매크로 버튼(기본 꺼짐) | 저장 안 함 | 매크로 |
| 실시간 체결 | WS `0B` `wss://api.kiwoom.com:10000/api/dostk/websocket` | 수집기 | `bars_1m`, `trade_side_1m` | 전체 |

- 호출 제한: 공유 `RateLimiter`(`stockp0/ratelimit.py`), 오류코드 1700·1701·1702 → 호출 제한, 8005·8031·8103 → 토큰 무효. 조회 TR 초당 5회는 **저장본 문서 기준**(evidence K7, 직접 재확인 실패).
- 재시도: `RetryPolicy`(제한된 재시도), WS 재접속 지수 백오프.
- 중복 호출 위험: 웹(연결 확인·매크로)에서 새 토큰을 발급하면 수집기 세션에 영향 가능 → 미검증이라 매크로 키움 직접 호출을 기본 꺼 둠.
- 미구현: 조건검색(`ka10171~4`), 투자자 수급(`ka10064`, `ka10065` 등), 일봉(`ka10081` 계열)은 소스에 없다. 키움 조건검색은 HTS 저장 조건식 필요(소스 주석).

## 3. 한국투자증권 KIS

| 기능 | TR / 경로 | 사용 위치 | 저장 |
|---|---|---|---|
| 토큰 | `/oauth2/tokenP`(1분 1회 발급 제한, 공식 GitHub README) | `stockp0/providers/kis.py`, `macro.py` | 메모리(웹 프로세스 재사용, EGW00123/121 이면 1회 재발급) |
| 당일 분봉 | `FHKST03010200` `/uapi/domestic-stock/v1/quotations/inquire-time-itemchartprice` | 수집기 보조 | `bars_1m`(src=kis_rest) |
| 해외지수·환율·국채 일별 | `FHKST03030100` `/uapi/overseas-price/v1/quotations/inquire-daily-chartprice`, 시장 구분 N/X/I/S | 매크로 버튼 | **저장 안 함** |

- 매크로 카탈로그(`macro.CATALOG`)에서 코드가 확인된 지표: 다우(.DJI), S&P500(SPX), 나스닥 종합(COMP), 나스닥100(NDX), 필라델피아 반도체(SOX), VIX(VIX), 닛케이(JP#NI225), 상해(SHANG), 항셍(HK#HS), 대만(TW#WT), DAX(GR#DAX), FTSE(GB#FTSE), 원/달러(FX@KRW), 엔/달러(FX@JPY), 위안/달러(FX@CNY), 미 국채 10년(Y0202), 30년(Y0201). 근거: 공식 해외지수 마스터 `frgn_code.mst`(2026-12-19 내려받음, 소스 주석).
- `API 구현 확인 필요`: 원자재 6종(WTI·브렌트·금·은·구리·천연가스) — 마스터에 후보 코드만 있고 시장 구분 코드 미확인. 미국 2년물 — 마스터에 없음.
- 미국 10년물 값이 수익률인지 가격인지 수신 값으로 미확인(마스터 표기는 수익률).
- 과거 조회 가능 기간·1회 최대 건수: **확인 필요**(이번 단계에서 호출하지 않음).
- 한투 포털(apiportal)은 해외 IP 에서 열람 실패(evidence S5) → 공지·약관 국내 PC 재확인 필요.

## 4. 토스증권 Open API

| 기능 | 경로 | 사용 위치 | 저장 |
|---|---|---|---|
| 토큰 | POST `/oauth2/token`(client_credentials) | `live/toss.py` | 메모리. 새 발급 시 이전 토큰 무효화 가능 → 프로세스 1개 |
| 종목 캔들 | GET `/api/v1/candles`(interval 1m·1d, 최대 200, `nextBefore`) | 토스 워커, tossdeep | `toss.db`, NAS `toss_bars_1m`, `toss_bars_1d` |
| 지수 캔들 | GET `/api/v1/market-indicators/{KOSPI|KOSDAQ}/candles` | quotes·tossdeep | `quotes_meta`, NAS `toss_index_1m` |
| 현재가 | GET `/api/v1/prices`(최대 200종목) | quotes | `quotes.db` |

- 호출 제한: 응답 헤더 `X-RateLimit-*` 를 읽어 간격 조절, 429·5xx 3회 재시도, 401 이면 1회 재발급. 실측 초당 20(캔들)·15(현재가) 기재.
- **공식 문서에서 새로 확인한 제공 범위**(overview.md 저장본, 아래 7절): 국내 지수·국채 지표 시세(`/api/v1/market-indicators/prices`), 원↔달러 환율(`/api/v1/exchange-rate`), 한국·미국 시장 달력(`/api/v1/market-calendar/KR|US`), 종목별 투자자 매매·프로그램·공매도·신용·대차(`/api/v1/stocks/{symbol}/investor-trading` 등, 국내만), 지수 투자자 매매(KOSPI·KOSDAQ), 미국 주식 실시간·주문. **소스에는 아직 쓰지 않는다.**
- 그룹별 초당 한도(문서): `MARKET_DATA` 15, `MARKET_DATA_CHART` 20, `MARKET_INDICATOR` 10, `MARKET_INDICATOR_CHART` 5, `MARKET_INFO` 3, `STOCK_TRADING_TREND` 10 등. "예고 없이 바뀔 수 있음, 실제 한도는 `X-RateLimit-Limit`".
- 접근 조건(문서): WTS 로그인 → 설정 > Open API 에서 클라이언트 등록, **허용 IP 등록 필수**(미등록 IP 403). 사용자 가입 상태: 운영 수집 기재로 보아 Open API 클라이언트 보유로 판단되나, 어떤 서비스(계좌 종류 등)에 가입했는지는 **사용자 확인 필요**.
- 데이터 저장·재배포 조건: overview 에 없음 → **이용조건 확인 필요**.
- 주문·계좌 API 는 코드에 없음. 같은 클라이언트로 주문 API 가 열려 있으므로 수집 코드에서 주문 경로 호출을 막는 검사(허용 경로 목록)를 설계에 포함([design/03](../design/03-PROVIDER-MAPPING.md) 4절).

## 5. 한국은행 ECOS · 공공데이터포털

| 공급처 | 구현 | 요청 | 오류 처리 |
|---|---|---|---|
| ECOS | `StatisticSearch/{key}/json/kr/1/400/{stat}/D/{start}/{end}/{item}` — 731Y001/0000001(원/달러) | 버튼 조회만 | 공급처 오류 코드 분류(INFO-200 등) |
| data.go.kr | `GetMarketIndexInfoService_V3/getStockMarketIndex_V3` idxNm 코스피·코스닥, numOfRows 200 | 버튼 조회만 | 포털 공통 오류(30·20·22·31·32) + HTTP 401 구분 |

- data.go.kr 지수시세 서비스: 2020-01-01 이후 자료, 기준일 다음 영업일 13시 이후 제공, 공공누리 제1유형(출처표시) — 공식 페이지 확인(7절).
- 금리(국고채 3년)·기준금리 등 ECOS 통계 코드는 소스에 없다 → [design/03](../design/03-PROVIDER-MAPPING.md) 에서 "공식 확인 필요"로 둠.

## 6. Yahoo Finance

- 경로: `https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1&period2&interval=1d`(실패 시 query2). `range=max` 는 월봉이라 쓰지 않고 `period1=0`.
- 브라우저형 User-Agent 필요(기본 urllib UA 는 429, 2026-12-20 OVH 실측 기재). 호출 간격 0.35초, 429 시 2초 후 1회 재시도.
- **공식 공개 API 가 아니다.** 널리 쓰이는 yfinance 도 "Yahoo 와 무관, Yahoo 이용약관을 따를 것, 개인 용도"라고 명시(7절). 사전 예고 없이 경로·차단 정책이 바뀔 수 있다.
- 권장: 개인 서비스 보조 공급처로 유지, 가능한 지표는 공식 API(FRED·ECOS·KIS·토스)를 주 공급처로 삼고 야후는 비교·대체용([design/03](../design/03-PROVIDER-MAPPING.md)).

## 7. 공식 문서 확인 기록 (2026-12-20 조회)

| 출처 | 확인 내용 | 비고 |
|---|---|---|
| [FRED API 오류 문서](https://fred.stlouisfed.org/docs/api/fred/errors.html) | 분당 120회 초과 시 429 | WebFetch 저장본(2026-12-19) |
| [FRED API Terms of Use](https://fred.stlouisfed.org/docs/api/terms_of_use.html) | 제3자 저작권 시리즈는 개인 용도 외 사용 시 소유자 허락 필요, "This product uses the FRED® API but is not endorsed…" 표시 의무 | |
| [FRED SP500](https://fred.stlouisfed.org/series/SP500), [DJIA](https://fred.stlouisfed.org/series/DJIA) | 최근 10년만 제공(2016-12-19~), S&P DJI 저작권 사전 허락 필요 | 2000년부터 이력은 FRED 로 불가 |
| [FRED NASDAQCOM](https://fred.stlouisfed.org/series/NASDAQCOM) | 1971-02-05~, 저작권 표시 | |
| [FRED VIXCLS](https://fred.stlouisfed.org/series/VIXCLS) | 1990-01-02~, CBOE 저작권 | |
| [FRED DGS2](https://fred.stlouisfed.org/series/DGS2) | 1976-06-01~, H.15, 퍼센트 | DGS10 은 같은 계열(코드만 기재, 페이지 미조회) |
| [FRED DTWEXBGS](https://fred.stlouisfed.org/series/DTWEXBGS) | 광의 달러지수 2006-01-02~, 2006년1월=100 | ICE 달러인덱스(DXY)와 다른 지표 |
| [토스 developers llms.txt](https://developers.tossinvest.com/llms.txt), overview.md(저장본 2026-10-27) | 제공 범주·그룹별 한도·IP 허용 등록 | 최신 openapi.json 은 이 작업환경 네트워크에서 차단되어 미조회 |
| [data.go.kr 지수시세정보 15094807](https://www.data.go.kr/data/15094807/openapi.do) | 2020-01-01~, T+1 13시 이후, 공공누리 1유형 | 일일 트래픽은 페이지에 없음 |
| [data.go.kr 주식시세정보 15094808](https://www.data.go.kr/data/15094808/openapi.do) | 종목 시세, T+1 13시 이후, 공공누리 1유형 | |
| [yfinance README](https://raw.githubusercontent.com/ranaroussi/yfinance/main/README.md) | "not affiliated with Yahoo… intended for personal use only" | 야후 공식 문서 아님 |
| ECOS 호출 한도 | 비공식 라이브러리 문서에 "300회/180초" 기재 | **공식 확인 필요**(ECOS 개발 가이드 직접 확인 못함) |

## 8. 추가 인증·가입·확인이 필요한 항목

| 항목 | 필요한 조치 | 우선 |
|---|---|---|
| FRED API Key | 무료 발급(fredaccount) 후 서버 환경변수 또는 화면 등록 | 1차(미 국채 2·10년, VIX, 달러지수 보조) |
| ECOS 운영 키 | 이미 등록돼 있는지 화면 상태로 확인 | 1차(국고채 3년, 원/달러) |
| data.go.kr 활용 신청 | 지수시세·주식시세 서비스 승인 상태 확인 | 2차 |
| 토스 Open API 범위 | 시장 지표·환율·시장 달력·투자자 매매 API 를 현재 클라이언트로 호출 가능한지, 저장 이용조건 | 1차(달력·국내 지수·국채) |
| 토스 서비스 가입 내역 | 사용자가 어떤 토스 서비스·계좌에 가입했는지 | 정보 |
| 한투 해외 원자재·2년물 | 시장 구분 코드·제공 여부(국내 PC 에서 포털 확인 또는 소량 시험 호출) | 2차 |
| 키움·한투 약관 | 시세 장기 보관·재배포 조항(기존 evidence 에서도 미확인) | 운영 전 |
| Open DART | 3차(공시) 착수 시 무료 키 발급 검토 | 3차 |


## STOCK-03 갱신(2026-12-20)

- 공급처 정의·제공 데이터·이용조건 기본값의 단일 출처: `src/stockapp/provider_registry.py`. 상태 계산: `src/stockapp/provider_hub.py`. 자세한 내용 [stages/STOCK-03](../stages/STOCK-03.md).
- 키움 연결 확인은 웹 토큰 발급을 멈추고 수집기 기록으로 판정(CLAUDE.md 토큰 규칙). 야후는 화면을 열거나 확인해도 외부 요청 없음.
- FRED 공식 문서 재확인(2026-12-20): series/observations 인자(api_key·series_id·file_type·sort_order·limit), 오류 형식 `error_code`·`error_message`(400/404/423/429/500), 분당 120회. 결측 표기는 문서에서 확인 못 함 → 숫자가 아닌 값은 결측으로 처리(0 으로 바꾸지 않음). API v2 인증 방식 미확인 → v1 사용.
