"""NAS 통합 금융데이터(STOCK-04) 기준정보 — 데이터 사전·공급처 매핑·저장 위치·보관정책·기존 기능의 로컬 자료 의존성.

관리 책임(D-057)
- 공급처 정의·공급처별 데이터 코드의 원본은 코드 `provider_registry`(STOCK-03) 이다. NAS `md_provider`·`md_series_source` 는
  `stockapp nas-md seed` 가 이 정의에서 만든 사본이며, 화면·작업은 코드 정의를 기준으로 쓴다(`nas-md verify` 가 차이를 보고).
- 표준 지표 정의(md_series)의 원본은 이 파일의 SERIES 다. 한 번 정한 series_id 는 바꾸지 않는다.
- 공급처 이용조건의 원본은 OVH 운영 DB `provider_terms`(STOCK-03) 이고 NAS 로 복제하지 않는다. 인증정보도 NAS 에 두지 않는다.

표기
- 모든 정의는 '기준정보'다. 여기 있다고 실제 수집·보유를 뜻하지 않는다(보유 여부는 저장 위치 측정값으로만 판정).
- 확인하지 못한 공급처 코드는 None 으로 두고 '미확인'으로 표시한다(지어내지 않음).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import provider_registry as reg

# ------------------------------------------------------------------ 상태 이름(화면과 같은 문구)
HOLD_REFERENCE_ONLY = "기준정보만"        # 사전에는 있으나 저장된 자료 없음(수집 완료로 표시하지 않음)
HOLD_HAS_DATA = "보유"
HOLD_PARTIAL = "일부 보유"
HOLD_COLLECTING = "수집 중"
HOLD_UNKNOWN = "확인 필요"

RECOLLECT = {"yes": "재수집 가능", "partial": "일부 재수집 가능", "no": "재수집 어려움", "unknown": "확인 필요"}
STORE_KINDS = {"ovh_sqlite": "OVH SQLite", "ovh_memory": "OVH 메모리 캐시", "nas_mysql": "NAS MySQL", "nas_file": "NAS 파일 아카이브(향후)"}
CATEGORY_KO = {"IDX": "지수", "FX": "환율", "RATE": "금리", "CMD": "원자재", "ECO": "경제통계", "FLOW": "수급", "DRV": "파생지표"}


# ------------------------------------------------------------------ 시장(달력) 정의 — 시간대는 IANA 이름, 개장·마감은 현지 시각
@dataclass(frozen=True)
class Market:
    id: str
    name: str
    tz: str
    open_local: str
    close_local: str
    source: str


MARKETS: tuple[Market, ...] = (
    Market("KRX", "한국거래소", "Asia/Seoul", "09:00", "15:30", "NAS trading_days(토스 일봉 기준 실제 거래일) — 개장일만, 휴장일 공식 확인 전"),
    Market("NYSE", "미국 증시(NYSE·NASDAQ)", "America/New_York", "09:30", "16:00", "공식 휴장일 자료 미적재(STOCK-05 이후) — 날짜는 미확인"),
    Market("CME", "미국 선물(CME·NYMEX·COMEX·CBOT)", "America/Chicago", "17:00", "16:00", "상품별 거래시간 상이, 날짜 미적재 — 미확인"),
    Market("ICE", "ICE 선물(달러인덱스·브렌트)", "America/New_York", "20:00", "17:00", "날짜 미적재 — 미확인"),
)
MARKET_BY_ID = {m.id: m for m in MARKETS}


# ------------------------------------------------------------------ 데이터 사전(md_series)
@dataclass(frozen=True)
class Series:
    series_id: str
    name_ko: str
    name_en: str
    category: str            # IDX·FX·RATE·CMD·ECO
    country: str | None
    market: str | None
    currency: str | None
    unit: str | None
    frequency: str           # D·W·M·Q
    tz: str | None
    calendar_id: str | None
    price_type: str          # 가격·값의 기준(공급처마다 다를 수 있으면 여기와 md_series_source 에 적음)
    instrument: str          # index·future_cont·spot·rate·fx·stat
    store_kind: str          # daily(md_daily) · observation(md_observation) · economic(md_economic)
    priority: int            # 1 = 1차 핵심 15개, 2 = 기존 시스템 등록 매크로·야후, 3 = 후보
    negative_allowed: bool = False
    recollectable: str = "yes"
    purpose: str = ""
    note: str = ""
    unit_multiplier: float | None = None
    description: str = ""


_KR, _US = "Asia/Seoul", "America/New_York"
_CORE = "1차 핵심 15개(사용자 지정)"
_FUT = "연속 근월물 선물 일별 종가(공급처 기준, 정산가와 다를 수 있음)"


def _idx(sid, ko, en, country, market, cur, tz, cal, prio, purpose, note=""):
    return Series(sid, ko, en, "IDX", country, market, cur, "포인트", "D", tz, cal, "지수 종가", "index", "daily", prio, purpose=purpose, note=note)


def _cmd(sid, ko, en, market, unit, prio, neg=False, note=""):
    return Series(sid, ko, en, "CMD", "US", market, "USD", unit, "D", "America/New_York", "CME", _FUT, "future_cont", "daily", prio,
                  negative_allowed=neg, purpose="원자재 가격 흐름·물가·경기 판단", note=note)


SERIES: tuple[Series, ...] = (
    # ---- 1차 핵심 15개
    _idx("IDX.KR.KOSPI", "코스피", "KOSPI Composite Index", "KR", "KRX", "KRW", _KR, "KRX", 1, f"{_CORE}: 국내 시장 기준", "분봉은 NAS toss_index_1m(기존)"),
    _idx("IDX.KR.KOSDAQ", "코스닥", "KOSDAQ Composite Index", "KR", "KRX", "KRW", _KR, "KRX", 1, f"{_CORE}: 국내 성장주 시장", "분봉은 NAS toss_index_1m(기존)"),
    _idx("IDX.US.DJI", "다우존스 산업평균", "Dow Jones Industrial Average", "US", "NYSE", "USD", _US, "NYSE", 1, f"{_CORE}: 미국 대형주", "저작권 지수(외부 공개 시 확인)"),
    _idx("IDX.US.SPX", "S&P500", "S&P 500", "US", "NYSE", "USD", _US, "NYSE", 1, f"{_CORE}: 미국 시장 대표"),
    _idx("IDX.US.COMP", "나스닥 종합", "NASDAQ Composite", "US", "NASDAQ", "USD", _US, "NYSE", 1, f"{_CORE}: 미국 기술주"),
    _idx("IDX.US.SOX", "필라델피아 반도체", "PHLX Semiconductor Index", "US", "NASDAQ", "USD", _US, "NYSE", 1, f"{_CORE}: 반도체 업황(국내 반도체주 연관)"),
    _cmd("CMD.WTI", "WTI 원유", "WTI Crude Oil (front-month futures)", "NYMEX", "USD/배럴", 1, neg=True,
         note="야후 CL=F 와 같은 근월물 기준. 현물(Cushing spot)은 다른 지표로 따로 등록해야 함. 2020-04-20 음수 가격 실재"),
    _cmd("CMD.GOLD", "금", "Gold (COMEX front-month futures)", "COMEX", "USD/트로이온스", 1, note="야후 GC=F 기준. 런던 현물(LBMA)은 다른 지표"),
    _cmd("CMD.COPPER", "구리", "Copper (COMEX front-month futures)", "COMEX", "USD/파운드", 1, note="야후 HG=F 기준(파운드당). LME 구리(톤당)는 다른 지표"),
    Series("FX.USDKRW", "원·달러 환율", "USD/KRW", "FX", "KR", "서울 외환시장", "KRW", "원(1달러당)", "D", _KR, "KRX",
           "시장 환율 일별 시가·고가·저가·종가(공급처 기준)", "fx", "daily", 1, purpose=f"{_CORE}: 외국인 수급·수출주 영향",
           note="한국은행 매매기준율은 FX.USDKRW.BOK_BASE 로 따로 관리(산출 기준이 다름)"),
    Series("FX.DXY", "달러인덱스(ICE)", "ICE U.S. Dollar Index", "FX", "US", "ICE", None, "지수(1973-03=100)", "D", _US, "ICE",
           "ICE 달러인덱스 종가", "index", "daily", 1, purpose=f"{_CORE}: 달러 강세·약세", note="광의 달러지수(FX.USD_BROAD)와 다른 지표(D-026). 공급처 미확정"),
    Series("RATE.US.UST2Y", "미국 국채 2년 금리", "US Treasury 2Y yield", "RATE", "US", None, "USD", "%", "D", _US, "NYSE",
           "만기 고정 수익률(공급처 기준)", "rate", "observation", 1, purpose=f"{_CORE}: 통화정책 기대"),
    Series("RATE.US.UST10Y", "미국 국채 10년 금리", "US Treasury 10Y yield", "RATE", "US", None, "USD", "%", "D", _US, "NYSE",
           "만기 고정 수익률(공급처 기준)", "rate", "observation", 1, purpose=f"{_CORE}: 장기 금리·성장주 할인율"),
    Series("RATE.KR.KTB3Y", "한국 국고채 3년 금리", "Korea Treasury Bond 3Y yield", "RATE", "KR", None, "KRW", "%", "D", _KR, "KRX",
           "ECOS 시장금리(일별) 수익률", "rate", "observation", 1, purpose=f"{_CORE}: 국내 금리",
           note="ECOS 817Y002/010200000(운영 항목 검색으로 확정, STOCK-05A — U7 해소)"),
    Series("IDX.US.VIX", "VIX", "CBOE Volatility Index", "IDX", "US", "CBOE", None, "포인트", "D", _US, "NYSE", "지수 종가", "index", "daily", 1,
           purpose=f"{_CORE}: 미국 시장 불안 심리", note="FRED VIXCLS 는 종가만(시가·고가·저가 없음). CBOE 저작권 표시"),
    # ---- 야후 원자재 9종 중 위에 없는 6종(WTI·금·구리는 같은 근월물 기준이라 위 ID 재사용)
    _cmd("CMD.BRENT", "브렌트유", "Brent Crude Oil (futures)", "NYMEX(BZ=F)", "USD/배럴", 2, neg=True, note="야후 BZ=F(NYMEX 브렌트 선물). ICE 브렌트와 상품이 다를 수 있음"),
    _cmd("CMD.NATGAS", "천연가스", "Henry Hub Natural Gas (futures)", "NYMEX", "USD/MMBtu", 2),
    _cmd("CMD.SILVER", "은", "Silver (COMEX futures)", "COMEX", "USD/트로이온스", 2),
    _cmd("CMD.CORN", "옥수수", "Corn (CBOT futures)", "CBOT", "USd/부셸(센트)", 2, note="센트 단위 원값 유지"),
    _cmd("CMD.SOYBEAN", "대두", "Soybeans (CBOT futures)", "CBOT", "USd/부셸(센트)", 2, note="센트 단위 원값 유지"),
    _cmd("CMD.WHEAT", "밀", "Wheat (CBOT futures)", "CBOT", "USd/부셸(센트)", 2, note="센트 단위 원값 유지"),
    # ---- 기존 시스템(매크로 카탈로그·FRED·ECOS)에 이미 있는 지표
    Series("FX.USDKRW.BOK_BASE", "원·달러 매매기준율(한국은행)", "USD/KRW base rate (BOK)", "FX", "KR", None, "KRW", "원(1달러당)", "D", _KR, "KRX",
           "매매기준율(하루 한 값)", "fx", "observation", 2, purpose="국내 공식 기준 환율", note="ECOS 731Y001/0000001"),
    Series("FX.USD_BROAD", "광의 달러지수", "Nominal Broad U.S. Dollar Index", "FX", "US", None, None, "지수(2006-01=100)", "D", _US, None,
           "연준 산출 지수", "index", "observation", 2, purpose="달러 가치(무역가중)", note="FRED DTWEXBGS. ICE 달러인덱스와 다른 지표(D-026)"),
    Series("RATE.US.EFFR", "미국 실효 연방기금금리", "Effective Federal Funds Rate", "RATE", "US", None, "USD", "%", "D", _US, None,
           "실효 금리", "rate", "observation", 2, purpose="미국 정책금리 수준", note="FRED DFF"),
    Series("RATE.US.UST30Y", "미국 국채 30년", "US Treasury 30Y", "RATE", "US", None, "USD", "%", "D", _US, "NYSE",
           "수익률(공급처별 산출 방식 다름)", "rate", "observation", 3, purpose="초장기 금리",
           note="한투 Y0201 운영 관측값이 수익률(%)로 확인(STOCK-05 운영 보고서). FRED DGS30(만기 고정 수익률)과는 산출 방식이 달라 병합하지 않음"),
    _idx("IDX.US.NDX", "나스닥100", "NASDAQ-100", "US", "NASDAQ", "USD", _US, "NYSE", 2, "미국 대형 기술주"),
    _idx("IDX.JP.N225", "닛케이225", "Nikkei 225", "JP", "TSE", "JPY", "Asia/Tokyo", None, 2, "아시아 시장"),
    _idx("IDX.CN.SHCOMP", "상하이종합", "SSE Composite", "CN", "SSE", "CNY", "Asia/Shanghai", None, 2, "중국 시장"),
    _idx("IDX.HK.HSI", "항셍", "Hang Seng Index", "HK", "HKEX", "HKD", "Asia/Hong_Kong", None, 2, "홍콩·중국 시장"),
    _idx("IDX.TW.TAIEX", "대만 가권", "TAIEX", "TW", "TWSE", "TWD", "Asia/Taipei", None, 2, "대만 반도체 공급망"),
    _idx("IDX.DE.DAX", "독일 DAX", "DAX", "DE", "XETRA", "EUR", "Europe/Berlin", None, 2, "유럽 시장", "한투 마스터 표기 'DAX 30'(2021년 40종목 확대 전 표기)"),
    _idx("IDX.GB.FTSE", "영국 FTSE100", "FTSE 100", "GB", "LSE", "GBP", "Europe/London", None, 2, "유럽 시장"),
    Series("FX.USDJPY", "엔·달러", "USD/JPY", "FX", "JP", None, "JPY", "엔(1달러당)", "D", "Asia/Tokyo", None, "공급처 기준", "fx", "daily", 2, purpose="엔화 흐름"),
    Series("FX.USDCNY", "위안·달러", "USD/CNY", "FX", "CN", None, "CNY", "위안(1달러당)", "D", "Asia/Shanghai", None, "공급처 기준", "fx", "daily", 2, purpose="위안화 흐름"),
)

def _rate(sid, ko, en, country, tz, cal, price_type, purpose, note="", neg=False, prio=2):
    return Series(sid, ko, en, "RATE", country, None, "KRW" if country == "KR" else "USD", "%", "D", tz, cal, price_type, "rate", "observation", prio,
                  negative_allowed=neg, purpose=purpose, note=note)


def _eco(sid, ko, en, country, unit, freq, purpose, note="", recollect="partial", neg=False):
    return Series(sid, ko, en, "ECO", country, None, "KRW" if country == "KR" else "USD", unit, freq, _KR if country == "KR" else _US, None,
                  "기준기간 값(발표일 아님)", "stat", "economic", 2, negative_allowed=neg, recollectable=recollect, purpose=purpose, note=note)


def _flow(sid, ko, en, purpose):
    return Series(sid, ko, en, "FLOW", "KR", "KRX", "KRW", "백만원", "D", _KR, "KRX", "일별 순매수(매수-매도) 거래대금",
                  "stat", "observation", 2, negative_allowed=True, recollectable="partial", purpose=purpose,
                  note="한투 시장별 투자자매매동향(일별) FHPTJ04040000. 금액 단위 백만원(KIS 공식 문서의 같은 필드 단위 표기, 2026-12-24 표본에서 외국인·기관·개인·기타법인 순매수 합 0 확인). 제공 기간은 운영 확인 전")


# STOCK-05A 추가 지표(운영 검증·지시서 4·5·6·7절). series_id 는 한 번 정하면 바꾸지 않는다.
SERIES = SERIES + (
    _idx("IDX.KR.KOSPI200", "코스피200", "KOSPI 200", "KR", "KRX", "KRW", _KR, "KRX", 2, "국내 대형주·선물옵션 기초지수", "공급처 코드 확인 전(한투 업종코드 마스터)"),
    _idx("IDX.KR.KOSDAQ150", "코스닥150", "KOSDAQ 150", "KR", "KRX", "KRW", _KR, "KRX", 2, "코스닥 대표 종목", "공급처 코드 확인 전(한투 업종코드 마스터)"),
    _rate("RATE.KR.KTB10Y", "한국 국고채 10년 금리", "Korea Treasury Bond 10Y yield", "KR", _KR, "KRX", "ECOS 시장금리(일별) 수익률", "국내 장기 금리·장단기 금리차"),
    _rate("RATE.KR.CORP3Y_AAM", "회사채 3년(AA-) 금리", "Corporate bond 3Y AA- yield", "KR", _KR, "KRX", "ECOS 시장금리(일별) 수익률",
          "신용 위험(국고채와의 차이 = 신용 스프레드)"),
    _rate("RATE.KR.BASE", "한국은행 기준금리", "Bank of Korea base rate", "KR", _KR, None, "정책금리(결정일에 바뀜, 일별 제공)", "통화정책 방향",
          "시장금리가 아닌 정책 목표 금리"),
    _eco("ECO.KR.CPI", "한국 소비자물가지수", "Korea CPI (all items)", "KR", "2020=100", "M", "물가·통화정책 기대"),
    _eco("ECO.KR.PPI", "한국 생산자물가지수", "Korea PPI (all items)", "KR", "2020=100", "M", "기업 원가·향후 소비자물가 선행"),
    _eco("ECO.KR.EXPORT", "한국 수출금액", "Korea exports (value)", "KR", "천불", "M", "수출 경기(반도체 등)"),
    _eco("ECO.KR.IMPORT", "한국 수입금액", "Korea imports (value)", "KR", "천불", "M", "내수·원자재 수입"),
    _eco("ECO.KR.M2_AVG", "한국 통화량 M2(평잔, 원계열)", "Korea M2 (average, NSA)", "KR", "십억원", "M", "시중 유동성", "계절조정 계열과 다른 지표"),
    _rate("RATE.US.T10Y2Y", "미국 장단기 금리차(10년-2년)", "10Y-2Y Treasury spread", "US", _US, "NYSE", "FRED 산출 차이(%p)", "경기 침체 신호(역전)", neg=True),
    _rate("RATE.US.T10Y3M", "미국 장단기 금리차(10년-3개월)", "10Y-3M Treasury spread", "US", _US, "NYSE", "FRED 산출 차이(%p)", "경기 침체 신호(역전)", neg=True),
    _rate("RATE.US.FFR_TARGET_UPPER", "미국 정책금리 목표 상단", "Fed funds target upper", "US", _US, None, "FOMC 정책 목표 범위 상단",
          "통화정책 결정", "실효 연방기금금리(RATE.US.EFFR)와 다른 지표"),
    _rate("RATE.US.FFR_TARGET_LOWER", "미국 정책금리 목표 하단", "Fed funds target lower", "US", _US, None, "FOMC 정책 목표 범위 하단",
          "통화정책 결정", "실효 연방기금금리(RATE.US.EFFR)와 다른 지표"),
    _rate("RATE.US.HY_OAS", "미국 하이일드 스프레드", "ICE BofA US High Yield OAS", "US", _US, None, "옵션조정 스프레드(ICE)", "신용 위험·위험 선호",
          "FRED 는 최근 3년만 제공(ICE 제한), 재배포 금지"),
    _eco("ECO.US.CPI", "미국 소비자물가지수", "US CPI-U (SA)", "US", "Index 1982-1984=100", "M", "물가·연준 정책"),
    _eco("ECO.US.PCEPI", "미국 PCE 물가지수", "US PCE price index", "US", "Index 2017=100", "M", "연준 물가 목표 지표"),
    _eco("ECO.US.CORE_PCEPI", "미국 근원 PCE 물가지수", "US core PCE price index", "US", "Index 2017=100", "M", "연준 물가 목표(근원)"),
    _eco("ECO.US.UNRATE", "미국 실업률", "US unemployment rate", "US", "%", "M", "고용·경기"),
    _eco("ECO.US.PAYEMS", "미국 비농업 고용자 수", "US nonfarm payrolls", "US", "Thousands of Persons", "M", "고용·경기"),
    _eco("ECO.US.GDP", "미국 명목 GDP", "US GDP (nominal)", "US", "Billions of Dollars", "Q", "경기 규모"),
    _eco("ECO.US.GDPC1", "미국 실질 GDP", "US real GDP", "US", "Billions of Chained 2017 Dollars", "Q", "실질 성장률"),
    _eco("ECO.US.M2", "미국 통화량 M2", "US M2", "US", "Billions of Dollars", "M", "유동성"),
    _eco("ECO.US.ICSA", "미국 신규 실업수당 청구", "US initial jobless claims", "US", "Number", "W", "고용 선행"),
    _flow("FLOW.KR.KOSPI.FOREIGN_NET", "코스피 외국인 순매수", "KOSPI foreign net buy", "외국인 수급"),
    _flow("FLOW.KR.KOSPI.INSTITUTION_NET", "코스피 기관 순매수", "KOSPI institution net buy", "기관 수급"),
    _flow("FLOW.KR.KOSPI.INDIVIDUAL_NET", "코스피 개인 순매수", "KOSPI individual net buy", "개인 수급"),
    _flow("FLOW.KR.KOSPI.PENSION_NET", "코스피 연기금(기금) 순매수", "KOSPI pension fund net buy", "연기금 수급"),
)
SERIES_BY_ID: dict[str, Series] = {s.series_id: s for s in SERIES}


# ------------------------------------------------------------------ 지표 해설(STOCK-05A 4절): 발표 시점·수정 가능 여부·시장 해석
# release_known=False 인 경제통계는 발표일을 모르므로 과거 시점 분석(as_of)에 쓰지 않는다(수신일 이후에만 '알려진 값').
# 근거: '운영'=STOCK-05 운영 보고서(2026-12-21), '공식'=공급처 공식 페이지, '관행'=일반 발표 관행(확인 필요).
INDICATOR_META: dict[str, dict[str, Any]] = {
    "RATE.KR.KTB3Y": {"official_start": "1998-11-13", "sample_seen": "2000-01-05~2026-12-18(운영 표본)", "release": "영업일 장 마감 후(일별)",
                      "release_known": True, "revisable": "거의 없음", "interpretation": "통화정책 기대가 먼저 반영되는 국내 단기 국채 금리"},
    "RATE.KR.KTB10Y": {"official_start": "2000-12-18", "sample_seen": "최근 20거래일(운영 표본)", "release": "영업일 장 마감 후(일별)", "release_known": True,
                       "revisable": "거의 없음", "interpretation": "장기 성장·물가 기대. 10년-3년 차이로 경기 기대를 봄"},
    "RATE.KR.CORP3Y_AAM": {"official_start": "1995-01-03", "sample_seen": "최근 20거래일(운영 표본)", "release": "영업일 장 마감 후(일별)",
                           "release_known": True, "revisable": "거의 없음", "interpretation": "국고채 3년과의 차이(신용 스프레드)가 벌어지면 신용 위험 확대"},
    "RATE.KR.BASE": {"official_start": "1999-05-06", "sample_seen": "2000-01-05~2026-12-18(운영 표본)", "release": "금융통화위원회 결정일",
                     "release_known": True, "revisable": "없음", "interpretation": "통화정책 방향. 시장금리와 차이로 인하·인상 기대를 봄"},
    "FX.USDKRW.BOK_BASE": {"official_start": None, "sample_seen": "2000-01-05~2026-12-21(운영 표본)", "release": "영업일(일별)", "release_known": True,
                           "revisable": "없음", "interpretation": "공식 매매기준율 — 시장 환율 종가와 다른 값"},
    "ECO.KR.CPI": {"official_start": "1965-01", "sample_seen": "2025-04~2026-11(운영 표본)", "release": "다음 달 초(통계청 발표, 관행 — 확인 필요)",
                   "release_known": False, "revisable": "기준연도 개편 시 전체 재작성", "interpretation": "물가 압력 → 기준금리 경로"},
    "ECO.KR.PPI": {"official_start": "1965-01", "sample_seen": None, "release": "다음 달 중순 무렵(한국은행, 관행 — 확인 필요)", "release_known": False,
                   "revisable": "잠정치 수정 가능", "interpretation": "기업 원가 → 소비자물가 선행"},
    "ECO.KR.EXPORT": {"official_start": "2000-01", "sample_seen": "2025-04~2026-10(운영 표본)", "release": "다음 달(관세청·산업부 발표, 관행 — 확인 필요)",
                      "release_known": False, "revisable": "확정치 수정 가능", "interpretation": "수출 경기·반도체 업황"},
    "ECO.KR.IMPORT": {"official_start": "2000-01", "sample_seen": "2025-04~2026-10(운영 표본)", "release": "다음 달(관행 — 확인 필요)", "release_known": False,
                      "revisable": "확정치 수정 가능", "interpretation": "내수·원자재 수입, 무역수지"},
    "ECO.KR.M2_AVG": {"official_start": "2003-10", "sample_seen": "2025-04~2026-10(운영 표본)", "release": "약 2개월 뒤(한국은행 통화 및 유동성, 관행 — 확인 필요)",
                      "release_known": False, "revisable": "수정 가능", "interpretation": "시중 유동성 증가율"},
    "ECO.US.CPI": {"release": "BLS 다음 달 중순(관행)", "release_known": True, "revisable": "계절조정 재추정 — ALFRED 발표판", "interpretation": "미국 물가 → 연준 정책"},
    "ECO.US.PCEPI": {"release": "BEA 다음 달 말(관행)", "release_known": True, "revisable": "수정 — ALFRED 발표판", "interpretation": "연준 물가 목표 지표"},
    "ECO.US.CORE_PCEPI": {"release": "BEA 다음 달 말(관행)", "release_known": True, "revisable": "수정 — ALFRED 발표판", "interpretation": "연준 물가 목표(근원)"},
    "ECO.US.UNRATE": {"release": "BLS 고용보고서(대개 다음 달 첫 금요일, 관행)", "release_known": True, "revisable": "계절조정 재추정", "interpretation": "고용·경기 판단"},
    "ECO.US.PAYEMS": {"release": "BLS 고용보고서(관행)", "release_known": True, "revisable": "2개월 수정 — ALFRED 발표판", "interpretation": "고용 증가 속도"},
    "ECO.US.GDP": {"release": "BEA 분기 뒤 약 1개월 속보(관행)", "release_known": True, "revisable": "잠정·확정·연간 수정", "interpretation": "경기 규모"},
    "ECO.US.GDPC1": {"release": "BEA 분기 뒤 약 1개월 속보(관행)", "release_known": True, "revisable": "잠정·확정·연간 수정", "interpretation": "실질 성장률"},
    "ECO.US.M2": {"release": "연준 H.6(관행)", "release_known": True, "revisable": "수정 가능", "interpretation": "유동성"},
    "ECO.US.ICSA": {"release": "매주 목요일(관행)", "release_known": True, "revisable": "다음 주 수정", "interpretation": "고용 선행 지표"},
    "RATE.US.FFR_TARGET_UPPER": {"official_start": "2008-12-16", "release": "FOMC 결정일", "release_known": True, "revisable": "없음",
                                 "interpretation": "정책 목표 상단. 실효 금리(DFF)는 이 범위 안에서 움직이는 시장 결과"},
    "RATE.US.HY_OAS": {"official_start": "최근 3년(FRED 제한)", "release": "다음 영업일", "release_known": True, "revisable": "드묾",
                       "interpretation": "신용 위험 선호. 장기 이력은 FRED 로 확보 불가(ICE 제한)"},
}


# 지표의 뜻(데이터 사전 화면, STOCK-09). NAS md_series.description 은 바꾸지 않는다
MEANING: dict[str, str] = {
    "IDX.KR.KOSPI": "유가증권시장에 상장된 보통주 전체의 시가총액을 1980년 1월 4일 = 100 으로 나타낸 지수",
    "IDX.KR.KOSDAQ": "코스닥시장 상장 종목 전체의 시가총액을 1996년 7월 1일 = 1,000 으로 나타낸 지수",
    "IDX.KR.KOSPI200": "유가증권시장 대표 200종목의 지수. 선물·옵션의 기준",
    "IDX.KR.KOSDAQ150": "코스닥시장 대표 150종목의 지수",
    "IDX.US.DJI": "미국 대표 기업 30곳의 주가를 평균한 지수",
    "IDX.US.SPX": "미국 대형주 500종목의 시가총액 가중 지수",
    "IDX.US.COMP": "나스닥 시장 상장 종목 전체의 시가총액 가중 지수",
    "IDX.US.NDX": "나스닥 상장 비금융 대형주 100종목의 지수",
    "IDX.US.SOX": "미국에 상장된 반도체 기업 30종목의 지수",
    "IDX.US.VIX": "S&P500 옵션 가격에서 계산한 앞으로 30일의 예상 변동성",
    "IDX.JP.N225": "도쿄증권거래소 대표 225종목의 주가 평균 지수",
    "IDX.CN.SHCOMP": "상하이증권거래소 상장 종목 전체의 지수",
    "IDX.HK.HSI": "홍콩 대표 대형주의 지수",
    "IDX.TW.TAIEX": "대만증권거래소 상장 종목의 시가총액 가중 지수",
    "IDX.DE.DAX": "독일 대표 40개 기업의 지수(배당 재투자 포함)",
    "IDX.GB.FTSE": "런던증권거래소 시가총액 상위 100개 기업의 지수",
    "CMD.WTI": "미국 서부텍사스산 원유의 가장 가까운 만기 선물 가격",
    "CMD.BRENT": "북해산 브렌트 원유의 가장 가까운 만기 선물 가격",
    "CMD.NATGAS": "미국 천연가스의 가장 가까운 만기 선물 가격",
    "CMD.GOLD": "금의 가장 가까운 만기 선물 가격",
    "CMD.SILVER": "은의 가장 가까운 만기 선물 가격",
    "CMD.COPPER": "구리의 가장 가까운 만기 선물 가격",
    "CMD.CORN": "옥수수의 가장 가까운 만기 선물 가격",
    "CMD.SOYBEAN": "대두의 가장 가까운 만기 선물 가격",
    "CMD.WHEAT": "밀의 가장 가까운 만기 선물 가격",
    "FX.USDKRW": "미국 1달러를 사는 데 필요한 원화 금액(시장 환율)",
    "FX.USDKRW.BOK_BASE": "한국은행이 제공하는 원·달러 매매기준율",
    "FX.DXY": "유로·엔·파운드 등 6개 통화에 대한 달러 가치(1973년 3월 = 100)",
    "FX.USD_BROAD": "미국의 주요 무역 상대국 통화 전체에 대한 달러 가치(2006년 1월 = 100)",
    "FX.USDJPY": "미국 1달러를 사는 데 필요한 엔화 금액",
    "FX.USDCNY": "미국 1달러를 사는 데 필요한 위안화 금액",
    "RATE.US.UST2Y": "미국 정부가 발행한 2년 만기 채권의 시장 수익률",
    "RATE.US.UST10Y": "미국 정부가 발행한 10년 만기 채권의 시장 수익률",
    "RATE.US.UST30Y": "미국 정부가 발행한 30년 만기 채권의 시장 수익률",
    "RATE.US.EFFR": "미국 은행끼리 하루 동안 돈을 빌릴 때 실제로 적용된 금리의 가중 중앙값",
    "RATE.US.FFR_TARGET_UPPER": "미국 연방준비제도가 정한 정책금리 범위의 위쪽 끝",
    "RATE.US.FFR_TARGET_LOWER": "미국 연방준비제도가 정한 정책금리 범위의 아래쪽 끝",
    "RATE.US.T10Y2Y": "미국 10년 국채 금리에서 2년 국채 금리를 뺀 값",
    "RATE.US.T10Y3M": "미국 10년 국채 금리에서 3개월 국채 금리를 뺀 값",
    "RATE.US.HY_OAS": "신용도가 낮은 미국 회사채 금리가 국채보다 얼마나 높은지 나타낸 값",
    "RATE.KR.KTB3Y": "한국 정부가 발행한 3년 만기 채권의 시장 수익률",
    "RATE.KR.KTB10Y": "한국 정부가 발행한 10년 만기 채권의 시장 수익률",
    "RATE.KR.CORP3Y_AAM": "신용등급 AA- 회사가 발행한 3년 만기 채권의 시장 수익률",
    "RATE.KR.BASE": "한국은행 금융통화위원회가 정하는 정책금리",
    "ECO.KR.CPI": "한국 가구가 사는 상품과 서비스의 가격 수준(2020년 = 100)",
    "ECO.KR.PPI": "한국 기업이 국내에 파는 상품과 서비스의 가격 수준(2020년 = 100)",
    "ECO.KR.EXPORT": "한 달 동안 해외로 판 상품의 금액",
    "ECO.KR.IMPORT": "한 달 동안 해외에서 산 상품의 금액",
    "ECO.KR.M2_AVG": "현금·예금·단기 금융상품을 합한 시중 통화량의 한 달 평균",
    "ECO.US.CPI": "미국 도시 소비자가 사는 상품과 서비스의 가격 수준(1982~1984년 = 100)",
    "ECO.US.PCEPI": "미국 개인소비지출에서 계산한 물가 수준",
    "ECO.US.CORE_PCEPI": "미국 개인소비지출 물가에서 식품과 에너지를 뺀 값",
    "ECO.US.UNRATE": "일자리를 찾는 사람 가운데 일하지 못하고 있는 사람의 비율",
    "ECO.US.PAYEMS": "농업을 뺀 미국 전체 일자리 수",
    "ECO.US.GDP": "미국에서 한 분기 동안 만들어진 상품과 서비스의 금액(연율, 물가 상승 포함)",
    "ECO.US.GDPC1": "미국에서 한 분기 동안 만들어진 상품과 서비스의 양(연율, 물가 상승 제외)",
    "ECO.US.M2": "미국의 현금·예금·소액 정기예금·개인 단기자금펀드를 합한 통화량",
    "ECO.US.ICSA": "한 주 동안 미국에서 실업수당을 처음 신청한 사람 수",
    "FLOW.KR.KOSPI.FOREIGN_NET": "코스피 시장에서 외국인이 산 금액에서 판 금액을 뺀 값",
    "FLOW.KR.KOSPI.INSTITUTION_NET": "코스피 시장에서 기관투자자가 산 금액에서 판 금액을 뺀 값",
    "FLOW.KR.KOSPI.INDIVIDUAL_NET": "코스피 시장에서 개인이 산 금액에서 판 금액을 뺀 값",
    "FLOW.KR.KOSPI.PENSION_NET": "코스피 시장에서 연기금이 산 금액에서 판 금액을 뺀 값",
}


def indicator_meta(series_id: str) -> dict[str, Any]:
    """지표 해설. 정의가 없으면 '확인 필요'. release_known 이 False 인 경제통계는 과거 시점 분석 불가로 표시."""
    s = SERIES_BY_ID.get(series_id)
    m = dict(INDICATOR_META.get(series_id, {}))
    m.setdefault("official_start", None)
    m.setdefault("sample_seen", None)
    m.setdefault("release", "확인 필요")
    m.setdefault("release_known", s is not None and s.category in ("IDX", "FX", "CMD", "RATE"))
    m.setdefault("revisable", "확인 필요")
    m.setdefault("interpretation", (s.purpose if s else "") or "")
    m["meaning"] = MEANING.get(series_id, "")
    m["pit_usable"] = bool(m["release_known"])
    m["pit_note"] = ("발표 시점 확인 — 그 시점 발표판·제공 시각으로 과거 시점 분석 가능" if m["release_known"] else
                     "발표일 미상 — 과거 시점 분석에 쓰지 않음(수신일 이후 값으로만 사용)")
    return m
CORE15 = [s.series_id for s in SERIES if s.priority == 1]


# ------------------------------------------------------------------ 공급처 코드 매핑(md_series_source) — provider_registry.DATASETS 에서 만든다
def _verify_status(ds: reg.Dataset) -> str:
    if not ds.code:
        return "코드 미확인"
    if ds.support == reg.SUP_OPS:
        return "운영 수신 확인(보고서)"
    if ds.support == reg.SUP_EXISTING:
        return "기존 구현 확인(값 수신 미검증)"
    if ds.support == reg.SUP_OFFICIAL:
        return "공식 문서 확인"
    return "미확인"


def _gran(freq: str | None) -> str | None:
    return {"일별": "1d", "분봉": "1m", "월별": "1M", "주별": "1w", "분기별": "1Q"}.get(freq or "", None)


def series_sources() -> list[dict[str, Any]]:
    """provider_registry.DATASETS 의 std_id 가 있는 항목 → md_series_source 행. 같은 공급처·같은 표준 ID 가 여러 번이면 첫 항목이 우선(priority 1)."""
    out: list[dict[str, Any]] = []
    seen: dict[tuple[str, str], int] = {}
    for pid, items in reg.DATASETS.items():
        for ds in items:
            sids = [ds.std_id] if ds.std_id else []
            if ds.id == "toss_index_minute":  # 한 항목이 코스피·코스닥 둘을 덮음
                sids = ["IDX.KR.KOSPI", "IDX.KR.KOSDAQ"]
            for sid in sids:
                if sid not in SERIES_BY_ID:
                    continue
                k = (sid, pid)
                n = seen.get(k, 0) + 1
                seen[k] = n
                code = ds.code
                if ds.id == "toss_index_minute":
                    code = "KOSPI" if sid.endswith("KOSPI") else "KOSDAQ"
                tcode, icode = (code.split("/", 1) + [None])[:2] if (pid == "ecos" and code and "/" in code) else (None, None)
                out.append({
                    "series_id": sid, "provider_id": pid, "valid_from": "1900-01-01" if n == 1 else f"1900-01-{n:02d}", "valid_to": None,
                    "provider_code": code, "table_code": tcode, "item_code": icode, "api_id": ds.service or None, "priority": n,
                    "source_unit": ds.unit, "granularity": _gran(ds.freq), "supply_status": ds.support, "verify_status": _verify_status(ds),
                    "registry_ref": f"{pid}:{ds.id}", "basis": (ds.basis or "")[:500] or None,
                })
    return out


# ------------------------------------------------------------------ 저장 위치 카탈로그(md_storage_catalog) — 기존 표를 복제하지 않고 등록
@dataclass(frozen=True)
class Stored:
    dataset_key: str
    store_kind: str          # ovh_sqlite · ovh_memory · nas_mysql · nas_file
    location: str            # 논리 위치 '<파일 또는 DB>:<표>'
    category: str
    description: str
    origin: bool = False     # 원본 저장소
    temp: bool = False       # 임시(이관 전)
    cache: bool = False
    recollectable: str = "unknown"
    used_by: str = ""
    purpose: str = ""
    note: str = ""
    file: str | None = None  # OVH 파일 키(sysdiag.file_paths 이름)
    table: str | None = None
    date_col: str | None = None  # 최초·최종일 계산 열(인덱스 있는 열만)


_SCREEN_TREND = "시장 현황(추세·국면)·추세 백테스트"
STORAGE: tuple[Stored, ...] = (
    # ---- OVH SQLite(실시간·임시)
    Stored("kr.stock.bars_1m.kiwoom", "ovh_sqlite", "stockapp.db:bars_1m", "국내 종목 분봉", "키움 실시간 1분봉(상위 구독 종목)", temp=True,
           recollectable="partial", used_by="시장 현황·종목·관찰·기법 평가·시장 다시보기·시뮬레이션", purpose="실시간 분석",
           note="hot_retention_days(기본 30) 밖은 NAS 대조 일치 뒤 archive-nas 가 삭제", file="stockapp", table="bars_1m", date_col="date"),
    Stored("kr.index.index_1m.kiwoom", "ovh_sqlite", "stockapp.db:index_1m", "국내 지수 분봉", "키움 코스피 1분 지수", temp=True, recollectable="partial",
           used_by="시장 현황·시장 다시보기", file="stockapp", table="index_1m", date_col="date"),
    Stored("kr.stock.trade_side_1m", "ovh_sqlite", "stockapp.db:trade_side_1m", "투자자·체결 수급", "실시간 체결 매수·매도 강도", temp=True, recollectable="no",
           used_by="종목·관찰", note="실시간 체결에서만 만들어짐(과거 재수집 불가)", file="stockapp", table="trade_side_1m", date_col="date"),
    Stored("app.user_data", "ovh_sqlite", "stockapp.db:strategies·watchlist·ai_logs 등", "사용자·운영 데이터", "사용자 작성 투자기법·관심 종목·설정·AI 기록",
           origin=True, recollectable="no", used_by="기법 연구소·관찰·운영", note="재수집 불가. 기존 stockapp.db 일일 백업(n8n backup) 유지", file="stockapp"),
    Stored("kr.stock.toss_bars_1m.recent", "ovh_sqlite", "toss.db:toss_bars_1m", "국내 종목 분봉", "토스 전 종목 1분봉 최근 창", temp=True, recollectable="partial",
           used_by=f"{_SCREEN_TREND}·시장 현황(전일 같은 시각 거래대금)", purpose="실시간 분석·기준표 계산",
           note="toss_keep_1m_days(기본 30) 밖은 NAS 대조 일치 뒤 archive-nas 가 삭제", file="toss", table="toss_bars_1m", date_col="date"),
    Stored("kr.stock.toss_bars_1m.backfill", "ovh_sqlite", "toss_deep.db:toss_bars_1m", "국내 종목 분봉", "토스 3년 백필 임시(받는 중인 구간만)", temp=True,
           recollectable="partial", used_by="없음(NAS 적재 전 임시)", note="구간 적재·대조 뒤 tossdeep 이 삭제", file="toss_deep", table="toss_bars_1m", date_col="date"),
    Stored("kr.stock.toss_daily.backfill", "ovh_sqlite", "toss_deep.db:deep_daily", "국내 종목 일봉", "토스 3년 일봉 받기 진행 상태(종목별)", temp=True,
           recollectable="yes", used_by="없음(진행 상태)", file="toss_deep", table="deep_daily"),
    Stored("kr.quotes.snapshot", "ovh_sqlite", "quotes.db:quotes·trend_*", "국내 종목 현재가", "전 종목 현재가·장중 추세 표", cache=True, recollectable="no",
           used_by="시장 현황", note="추세 엔진이 5일만 두고 스스로 정리. 추세 기록은 NAS trend_market·trend_theme", file="quotes", table="quotes"),
    Stored("cmd.yahoo_daily", "ovh_sqlite", "yahoo.db:yahoo_daily", "원자재", "야후 원자재 9종 일봉(2000~)", origin=True, recollectable="yes",
           used_by="데이터 수집(야후)", note="현재 유일한 원본(NAS 미이관). 장기 저장 제한으로 이관 보류(provider_policy). 외부 공개·외부 AI 전송 금지(D-029)",
           file="yahoo", table="yahoo_daily", date_col="trade_date"),
    # ---- NAS MySQL(장기 원본) — 기존 표 재사용
    Stored("kr.stock.toss_bars_1m", "nas_mysql", "nuni_stock:toss_bars_1m", "국내 종목 분봉", "토스 전 종목 1분봉 장기 원본(3년 백필 + 매일 이관)", origin=True,
           recollectable="partial", used_by="추세 기록 재계산·향후 과거 분석", note="공급처 조회 가능 기간이 지난 분봉은 재수집 어려움", table="toss_bars_1m", date_col="date"),
    Stored("kr.stock.toss_bars_1d", "nas_mysql", "nuni_stock:toss_bars_1d", "국내 종목 일봉", "토스 종목 일봉(원가격, 수정주가 아님)", origin=True,
           recollectable="yes", used_by="향후 과거 분석", table="toss_bars_1d", date_col="date"),
    Stored("kr.index.toss_index_1m", "nas_mysql", "nuni_stock:toss_index_1m", "국내 지수 분봉", "토스 KOSPI·KOSDAQ 1분봉", origin=True, recollectable="partial",
           table="toss_index_1m", date_col="date"),
    Stored("kr.stock.bars_1m.kiwoom", "nas_mysql", "nuni_stock:bars_1m", "국내 종목 분봉", "키움 실시간 분봉 장기 보관", origin=True, recollectable="partial",
           table="bars_1m", date_col="date"),
    Stored("kr.index.index_1m.kiwoom", "nas_mysql", "nuni_stock:index_1m", "국내 지수 분봉", "키움 코스피 1분 지수 장기 보관", origin=True, recollectable="partial",
           table="index_1m", date_col="date"),
    Stored("kr.stock.trade_side_1m", "nas_mysql", "nuni_stock:trade_side_1m", "투자자·체결 수급", "체결 강도 장기 보관", origin=True, recollectable="no",
           table="trade_side_1m", date_col="date"),
    Stored("kr.trend.realtime", "nas_mysql", "nuni_stock:trend_market·trend_theme", "파생지표", "실시간 추세 기록(시장 국면·테마 순위)", origin=True,
           recollectable="no", note="당시 지연·구독 조건 그대로의 기록", table="trend_market", date_col="date"),
    Stored("kr.trend.hist", "nas_mysql", "nuni_stock:trend_market_hist·trend_theme_hist", "파생지표", "과거 1분봉으로 다시 계산한 추세 기록", origin=True,
           recollectable="yes", note="재계산 가능", table="trend_market_hist", date_col="date"),
    Stored("kr.reference", "nas_mysql", "nuni_stock:symbols·themes·theme_membership·trading_days", "기준정보", "종목·테마·거래일 사본", recollectable="partial",
           table="trading_days", date_col="date"),
    Stored("md.daily", "nas_mysql", "nuni_stock:md_daily", "일별 시세", "통합 일별 시세(지수·원자재·환율)", origin=True, recollectable="yes",
           note="STOCK-04 신규. 수집은 STOCK-05~06", table="md_daily", date_col="trade_date"),
    Stored("md.observation", "nas_mysql", "nuni_stock:md_observation", "금리·관측값", "통합 단일 관측값", origin=True, recollectable="yes",
           note="STOCK-04 신규", table="md_observation", date_col="obs_date"),
    Stored("md.economic", "nas_mysql", "nuni_stock:md_economic", "경제통계", "경제통계 발표판(수정 이력 포함)", origin=True, recollectable="partial",
           note="과거 발표 당시 값은 ALFRED 등 발표판 제공 공급처만 재수집 가능", table="md_economic", date_col="period_start"),
)


# ------------------------------------------------------------------ 보관정책(md_retention): current = 지금 실제 동작, recommended = 권장안(미적용)
@dataclass(frozen=True)
class Retention:
    dataset_key: str
    category: str
    current_local: str
    current_nas: str
    recommended_local: str
    recommended_nas: str
    recollectable: str
    needs_transfer: bool
    current_state: str       # 화면 문구: 현재 적용 중(기존 로직) · 정책 없음
    basis: str
    temp_max_bytes: int | None = None


RETENTION: tuple[Retention, ...] = (
    Retention("realtime.trade", "실시간 체결", "저장 안 함(메모리)", "trade_side_1m(체결 강도 집계)만", "당일", "필요시 선별", "no", False,
              "현재 적용 중(기존 로직)", "체결 원본은 저장하지 않고 분 단위 집계만 둠"),
    Retention("realtime.orderbook", "실시간 호가", "저장 안 함", "저장 안 함", "당일 또는 메모리", "기본 미보관", "no", False, "현재 적용 중(기존 로직)", "호가 수집 없음"),
    Retention("kr.stock.toss_bars_1m.recent", "종목 1분봉(토스)", "최근 30거래일(toss_keep_1m_days)", "전체(archive-nas 이관)", "최근 21~25거래일(추세 기준표 20일+당일)",
              "전체", "partial", True, "현재 적용 중(기존 로직)", "5거래일로 줄이면 추세 기준표(20일)·추세 백테스트가 동작하지 않음(STORAGE-POLICY 3절)"),
    Retention("kr.stock.bars_1m.kiwoom", "종목 1분봉(키움 실시간)", "최근 30거래일(hot_retention_days)", "전체(archive-nas 이관)", "최근 10~20거래일",
              "전체", "partial", True, "현재 적용 중(기존 로직)", "기법 평가 상대 거래량에 직전 5거래일 필요 + 시뮬레이션 기간"),
    Retention("kr.stock.bars_5m", "종목 5분봉", "만들지 않음(toss_compact_5m=False)", "toss_bars_5m(예전 자료)", "필요시 계산", "필요시 계산", "yes", False,
              "현재 적용 중(기존 로직)", "1분봉에서 다시 계산 가능"),
    Retention("kr.stock.daily", "종목 일봉", "toss_deep.db deep_daily(진행 상태)", "toss_bars_1d 전체", "최근 120~250거래일(필요 시 캐시)", "전체", "yes", False,
              "현재 적용 중(기존 로직)", "일봉은 NAS 직접 적재(tossdeep)"),
    Retention("kr.index.minute", "국내지수 분봉", "index_1m 30거래일", "toss_index_1m·index_1m 전체", "최근 5거래일", "전체", "partial", True,
              "현재 적용 중(기존 로직)", "시장 다시보기는 보관 기간 안의 날만 재생"),
    Retention("kr.index.daily", "국내지수 일봉", "없음", "없음(분봉만)", "최근 1년", "전체(md_daily)", "yes", False, "정책 없음", "STOCK-05~06 수집"),
    Retention("global.index.daily", "해외지수 일봉", "없음(버튼 조회만)", "없음", "최근 1년 또는 캐시", "전체(md_daily)", "yes", False, "정책 없음", "STOCK-05~06 수집"),
    Retention("flow.investor", "투자자별 수급", "없음", "없음", "최근 20거래일", "전체(md_flow, STOCK-07 이후)", "partial", False, "정책 없음", "공급처 미확정(U5)"),
    Retention("cmd.yahoo_daily", "원자재", "yahoo.db 전체(2000~, 유일 원본)", "없음", "최근 조회 캐시", "전체(md_daily)", "yes", True, "현재 적용 중(기존 로직)",
              "장기 저장 제한으로 이관 보류. 이관 확인 전 yahoo.db 삭제 금지(D-014)"),
    Retention("fx.daily", "환율", "없음(버튼 조회만)", "없음", "최근 조회 캐시", "전체(md_daily·md_observation)", "yes", False, "정책 없음", ""),
    Retention("rate.daily", "금리", "없음(버튼 조회만)", "없음", "최근 조회 캐시", "전체(md_observation)", "yes", False, "정책 없음", ""),
    Retention("eco.release", "경제통계", "없음", "없음", "필요시 캐시", "전체 + 발표판(md_economic)", "partial", False, "정책 없음", "발표 당시 값은 재수집이 어려울 수 있음"),
    Retention("corp.financial", "재무정보", "없음", "없음", "필요시 캐시", "전체(md_corporate, 향후)", "yes", False, "정책 없음", ""),
    Retention("event.economic", "경제사건", "없음", "없음", "최근 조회 캐시", "전체(md_event, STOCK-12)", "partial", False, "정책 없음", ""),
    Retention("event.schedule", "시장 일정", "mc_schedule(운영 DB, 바뀐 기록 포함)", "없음", "전체(작음)", "공식 출처 일정의 바뀐 기록(md_schedule_revision)", "partial", False, "현재 적용 중(시장 일정)",
              "만기일·휴장은 저장하지 않고 규칙과 휴장일 목록으로 계산. 한투에서 온 일정은 장기 저장 근거를 확인하지 못해 NAS 로 보내지 않음"),
    Retention("drv.expiry", "만기일 비교용 하루 요약", "mc_day(운영 DB, 지수 2개 하루 한 줄)", "없음", "최대 10년(한 해 약 500행)", "두지 않음(NAS 일봉·1분봉에서 재계산)", "yes", False, "현재 적용 중(시장 일정)", "원본이 있으면 재계산"),
    Retention("ai.story", "AI 이야기", "ai_logs(운영 DB)", "없음", "최근 조회 캐시", "전체(md_story, STOCK-12)", "no", False, "현재 적용 중(기존 로직)",
              "AI 생성물은 다시 만들면 내용이 달라짐(재수집 불가)"),
    Retention("drv.features", "파생지표", "quotes.db trend_* 5일", "trend_market·trend_theme·*_hist", "필요 범위 캐시", "전체 또는 재계산", "yes", False,
              "현재 적용 중(기존 로직)", "원본이 있으면 재계산"),
    Retention("api.raw", "API 원본 응답", "저장 안 함", "저장 안 함", "기본 미보관", "필요시 선별", "partial", False, "현재 적용 중(기존 로직)", ""),
    Retention("ops.collect_log", "수집 로그", "job_runs·ops_log(운영 DB)", "archive_log·archive_table_log", "최근 7일 검토", "실행 요약(md_collection)", "no", False,
              "현재 적용 중(기존 로직)", "자동 삭제 없음", temp_max_bytes=None),
)


# ------------------------------------------------------------------ 기존 기능이 로컬에 요구하는 과거 자료(실제 소스 확인, STOCK-04)
LOCAL_DEPENDENCIES: tuple[dict[str, str], ...] = (
    {"feature": "시장 현황 — 전 종목 추세(trend_ref)", "data": "toss.db toss_bars_1m", "need": "직전 20거래일 + 당일(21거래일)",
     "source": "src/stockapp/live/trend.py REF_DAYS=20, RV_MIN_DAYS=5", "if5": "이 화면의 정리 기능으로 줄이면 종목별 일 요약(toss_day_profile)을 남겨 같은 값으로 계산(STOCK-08). 서버 설정으로 직접 줄이면 표본 부족"},
    {"feature": "추세 백테스트(/trend-lab)", "data": "toss.db toss_bars_1m", "need": "시험 기간 + 직전 20거래일(최대 30일 시험)",
     "source": "src/stockapp/trendbt.py MAX_DAYS=30, ref_days(…, 40)", "if5": "정리한 날의 분봉은 실행할 때 NAS 에서 읽음(STOCK-08). NAS 가 꺼지면 그날은 계산하지 않고 알림"},
    {"feature": "시장 현황 — 전일 같은 시각 거래대금 비교", "data": "toss.db toss_bars_1m", "need": "전 거래일 1일", "source": "src/stockapp/wide.py",
     "if5": "영향 없음"},
    {"feature": "기법 평가·관찰·일괄 검증(상대 거래량)", "data": "stockapp.db bars_1m", "need": "직전 5거래일 + 평가일",
     "source": "src/stockapp/engine/indicators.py _hist_vol(n=5), batch.py prev_days(d, 5)", "if5": "당일 평가는 6거래일 필요 → 5거래일 보관이면 판정 보류 발생(stockapp.db 는 별도 설정)"},
    {"feature": "시장 다시보기·종목 실험·일괄 검증 기간", "data": "stockapp.db bars_1m·index_1m", "need": "사용자가 고른 기간(보관 기간 밖은 NAS 에서 읽음, 한 번에 20거래일)",
     "source": "src/stockapp/replay.py·experiment.py·batch.py", "if5": "보관 기간 밖의 날은 NAS 연결이 필요(STOCK-08)"},
    {"feature": "추세 기록 재계산(trendhist)", "data": "NAS toss_bars_1m(또는 로컬 파일)", "need": "그날 + 직전 20거래일", "source": "src/stockapp/trendhist.py",
     "if5": "영향 없음(NAS 원본에서 읽음)"},
    {"feature": "3년 백필(tossdeep)", "data": "toss_deep.db(임시)", "need": "받는 중인 구간(20거래일)", "source": "src/stockapp/live/tossdeep.py",
     "if5": "영향 없음(toss.db 창 바로 앞부터 받으므로 창을 줄이면 그 사이 날짜는 NAS 에 이미 있음 — 확인 필요)"},
)


# ------------------------------------------------------------------ 행 변환(seed 용)
def series_rows(now: int) -> list[dict[str, Any]]:
    rows = []
    for s in SERIES:
        rows.append({"series_id": s.series_id, "name_ko": s.name_ko, "name_en": s.name_en, "description": s.description or None,
                     "category": s.category, "country": s.country, "market": s.market, "currency": s.currency, "unit": s.unit,
                     "unit_multiplier": s.unit_multiplier, "frequency": s.frequency, "tz": s.tz, "calendar_id": s.calendar_id,
                     "price_type": s.price_type, "instrument": s.instrument, "store_kind": s.store_kind,
                     "negative_allowed": int(s.negative_allowed), "active": 1, "purpose": s.purpose or None, "priority": s.priority,
                     "recollectable": s.recollectable, "note": s.note or None, "meta": None, "created_at": now, "updated_at": now})
    return rows


def provider_rows(now: int) -> list[dict[str, Any]]:
    rows = [{"provider_id": p.id, "name_ko": p.name, "kind": {"worker": "증권사(워커 관리)", "web": "공급처(웹 연결 확인)",
                                                               "stored": "저장 결과만"}.get(p.management, p.management),
             "description": p.summary[:500], "active": 1, "terms_ref": "OVH 운영 DB provider_terms(원본), NAS 미복제",
             "created_at": now, "updated_at": now} for p in reg.PROVIDERS]
    rows.append({"provider_id": "calc", "name_ko": "내부 계산", "kind": "파생(계산)", "description": "다른 자료로 계산한 값(예: 분봉→일봉)",
                 "active": 1, "terms_ref": "원천 자료의 이용조건을 따름", "created_at": now, "updated_at": now})
    return rows


def storage_rows(now: int) -> list[dict[str, Any]]:
    return [{"dataset_key": x.dataset_key, "store_kind": x.store_kind, "location": x.location, "category": x.category,
             "description": x.description, "is_origin": int(x.origin), "is_temp": int(x.temp), "is_cache": int(x.cache),
             "first_date": None, "last_date": None, "row_count": None, "count_method": "unknown", "bytes": None, "checked_at": None,
             "holding_state": HOLD_UNKNOWN, "recollectable": x.recollectable, "used_by": x.used_by or None, "purpose": x.purpose or None,
             "note": x.note or None, "updated_at": now} for x in STORAGE]


def retention_rows(now: int) -> list[dict[str, Any]]:
    out = []
    for r in RETENTION:
        base = {"dataset_key": r.dataset_key, "category": r.category, "temp_max_bytes": r.temp_max_bytes, "cache_range": None,
                "needs_nas_transfer": int(r.needs_transfer), "needs_verify": 1, "recollectable": r.recollectable, "auto_delete": 0, "changed_at": now}
        out.append({**base, "policy_kind": "current", "local_rule": r.current_local, "nas_rule": r.current_nas,
                    "apply_state": r.current_state, "basis": "기존 코드 동작(STOCK-04 조사)"})
        out.append({**base, "policy_kind": "recommended", "local_rule": r.recommended_local, "nas_rule": r.recommended_nas,
                    "apply_state": "권장 정책(미적용)", "basis": (r.basis or "STOCK-04 권장안")[:300]})
    return out
