"""금융데이터 공급처 공통 레지스트리(STOCK-03).

공급처 정의(이름·인증 방식·관리 주체·공식 문서·제공 데이터·이용조건 항목)를 이 파일 한 곳에 둔다.
화면(web)은 이 정의를 /api/data/providers 응답으로 받아 그리므로 공급처 목록을 프런트에 다시 적지 않는다.
새 공급처(예: Open DART)는 PROVIDERS 에 한 줄 추가 + (키가 있으면) provider_keys.PROVIDERS 에 항목 추가 + (연결 확인이 있으면) provider_hub 에 확인 함수 추가.

표기 규칙(CLAUDE.md 상태 표기)
- 제공 데이터의 support 는 근거 단계다. 공식 문서로만 확인한 것과 실제 API 로 받은 것을 섞지 않는다.
  실제 수신 여부는 저장된 연결 확인 결과로 화면에서 따로 계산한다(probe 항목만).
- 확인하지 못한 코드·경로·한도는 적지 않고 '제공 여부 확인 필요'로 둔다.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from . import macro

# ------------------------------------------------------------------ 상태 이름(화면 문구와 같음, 색만으로 구분하지 않도록 이름을 함께 보냄)
# 제공 데이터 근거 단계
SUP_RECEIVED = "실제 수신 확인"       # 화면 계산 전용(저장된 연결 확인 결과가 이 항목을 받았을 때)
SUP_EXISTING = "기존 구현 확인"       # 저장소 소스에 호출 코드가 있음
SUP_OFFICIAL = "공식 문서 확인"       # 공식 문서로 존재·코드 확인, 이 저장소에 호출 코드 없음
SUP_PLANNED = "구현 예정"
SUP_UNKNOWN = "제공 여부 확인 필요"
SUP_TERMS = "이용조건 확인 필요"
SUP_NONE = "미지원"

CATEGORIES = ["국내 지수", "해외 지수", "국내 종목", "해외 종목", "투자자 수급", "환율", "금리", "원자재", "경제통계", "역사적 발표판", "거래일 정보"]

# 이용조건 항목과 상태
TERMS_ITEMS: list[tuple[str, str]] = [
    ("personal_view", "개인 내부 조회"), ("auto_collect", "자동 수집"), ("raw_store", "원본 데이터 저장"),
    ("long_term", "장기 데이터 보관"), ("internal_stats", "내부 통계 분석"), ("derived", "파생지표 생성"),
    ("external_ai", "외부 AI 전송"), ("public", "외부 공개"), ("redistribute", "재배포"),
]
TERMS_KEYS = [k for k, _ in TERMS_ITEMS]
TERMS_STATUS = {"allowed": "허용 확인", "conditional": "제한 조건 있음", "forbidden": "금지 확인",
                "policy_block": "운영 정책상 금지", "unknown": "미확인"}
# 신규 자동 수집·외부 AI 전송 등을 켤 수 있는 상태(그 밖은 모두 막음)
TERMS_ENABLING = {"allowed"}


@dataclass(frozen=True)
class Dataset:
    id: str                      # 공급처 안 데이터 항목 ID
    name: str                    # 한글명
    category: str
    code: str | None             # 공급처 코드(확인된 것만)
    std_id: str | None = None    # 표준 데이터 ID(STOCK-04 데이터 사전 mdcatalog.SERIES 에 있는 값만)
    freq: str | None = None      # 일별·분봉·월별 등(확인된 것만)
    unit: str | None = None
    support: str = SUP_UNKNOWN
    extract: str = "미구현"        # 추출 구현 여부: 기존 구현(버튼 조회)·연결 확인용·워커 수집·미구현
    history: str = "확인 필요"      # 과거 조회 범위 확인 여부
    probe: bool = False          # 연결 확인에서 실제로 조회하는 항목
    service: str | None = None   # 공공데이터포털 서비스 ID
    basis: str = ""              # 근거(소스 위치·공식 문서)
    note: str = ""


@dataclass(frozen=True)
class Service:
    """공공데이터포털처럼 한 인증키 아래 서비스별로 활용 신청·결과가 다른 경우."""
    id: str
    name: str
    page: str | None              # 공식 서비스 페이지
    endpoint: str | None          # 확인된 호출 경로(없으면 연결 확인 미구현)
    check: bool                   # 연결 확인 구현 여부
    support: str
    note: str = ""


@dataclass(frozen=True)
class Doc:
    title: str
    url: str
    checked: str                  # 확인일·방법


@dataclass(frozen=True)
class ProviderDef:
    id: str
    name: str
    auth_method: str                       # 화면 표시용 인증 방식
    cred_mode: str                         # keys(provider_keys 저장소) | worker_env(워커 환경변수) | none(키 불필요)
    management: str                        # web(웹 서버가 연결 확인) | worker(워커가 토큰 관리) | stored(저장 결과만)
    summary: str                           # 주요 제공 데이터 한 줄
    check_desc: str                        # 연결 확인 방법 설명
    env_vars: tuple[tuple[str, str], ...]  # (환경변수, 용도)
    worker: str | None = None              # 관리 워커 이름
    docs: tuple[Doc, ...] = ()
    services: tuple[Service, ...] = ()
    terms_note: str = ""
    terms_defaults: dict[str, tuple[str, str]] = field(default_factory=dict)  # item → (status, basis)
    unverified: tuple[str, ...] = ()       # 확인 필요 항목(화면 안내)


# ------------------------------------------------------------------ 제공 데이터: 기존 매크로 카탈로그 재사용(같은 목록을 다시 적지 않음)
_GROUP_CAT = {"미국 증시": "해외 지수", "주요국 증시": "해외 지수", "원자재": "원자재", "환율": "환율", "금리": "금리", "국내 지수": "국내 지수"}
# 표준 데이터 ID(STOCK-04 데이터 사전 mdcatalog.SERIES 와 같은 값이어야 한다 — 시험 test_stock04_md 가 대조).
# ECOS 매매기준율은 시장 환율 종가와 산출 기준이 달라 별도 ID(FX.USDKRW.BOK_BASE, STOCK-04 D-058).
_STD = {"us_dji": "IDX.US.DJI", "us_spx": "IDX.US.SPX", "us_comp": "IDX.US.COMP", "us_sox": "IDX.US.SOX", "us_vix": "IDX.US.VIX",
        "ust_10y": "RATE.US.UST10Y", "ust_2y": "RATE.US.UST2Y", "kw_kospi": "IDX.KR.KOSPI", "dg_kospi": "IDX.KR.KOSPI",
        "kw_kosdaq": "IDX.KR.KOSDAQ", "dg_kosdaq": "IDX.KR.KOSDAQ", "ecos_usdkrw": "FX.USDKRW.BOK_BASE", "fx_usdkrw": "FX.USDKRW",
        "cm_wti": "CMD.WTI", "cm_gold": "CMD.GOLD", "cm_copper": "CMD.COPPER",
        "us_ndx": "IDX.US.NDX", "jp_n225": "IDX.JP.N225", "cn_shcomp": "IDX.CN.SHCOMP", "hk_hsi": "IDX.HK.HSI", "tw_taiex": "IDX.TW.TAIEX",
        "de_dax": "IDX.DE.DAX", "gb_ftse": "IDX.GB.FTSE", "fx_usdjpy": "FX.USDJPY", "fx_usdcny": "FX.USDCNY", "ust_30y": "RATE.US.UST30Y",
        "cm_brent": "CMD.BRENT", "cm_silver": "CMD.SILVER", "cm_natgas": "CMD.NATGAS"}
# 연결 확인(macro.MacroService._check_*)이 실제로 조회하는 항목
_PROBE = {"us_spx", "kw_kospi", "ecos_usdkrw", "dg_kospi"}


def _from_macro(pid: str) -> list[Dataset]:
    out = []
    for i in macro.CATALOG:
        if i.provider != pid:
            continue
        out.append(Dataset(
            id=i.id, name=i.name, category=_GROUP_CAT.get(i.group, i.group), code=i.code, std_id=_STD.get(i.id),
            freq="일별" if i.ready else None, unit=i.unit,
            support=SUP_EXISTING if i.ready else SUP_UNKNOWN,
            extract="기존 구현(버튼 조회·저장 안 함)" if i.ready else "미구현(코드 확인 필요)",
            probe=i.id in _PROBE, service="index" if pid == "datago" else None,
            basis=f"src/stockapp/macro.py CATALOG · {i.basis}" if i.basis else "src/stockapp/macro.py CATALOG", note=i.note))
    return out


YAHOO_SYMBOLS = [("CL=F", "WTI 원유", "CMD.WTI"), ("BZ=F", "브렌트유", "CMD.BRENT"), ("NG=F", "천연가스", "CMD.NATGAS"), ("GC=F", "금", "CMD.GOLD"),
                 ("SI=F", "은", "CMD.SILVER"), ("HG=F", "구리", "CMD.COPPER"), ("ZC=F", "옥수수", "CMD.CORN"), ("ZS=F", "대두", "CMD.SOYBEAN"),
                 ("ZW=F", "밀", "CMD.WHEAT")]

_FRED_API = "https://fred.stlouisfed.org/docs/api/fred/"
_DATAGO_IDX_PAGE = "https://www.data.go.kr/data/15094807/openapi.do"
_DATAGO_STK_PAGE = "https://www.data.go.kr/data/15094808/openapi.do"

DATASETS: dict[str, list[Dataset]] = {
    "kis": _from_macro("kis") + [
        Dataset("kis_minute", "국내 종목 당일 분봉(키움 누락 보완)", "국내 종목", None, None, "분봉", None, SUP_EXISTING, "워커 수집(수집기 보완)",
                basis="src/stockapp/live/source.py(수집기 한투 보완)", note="연결 확인에서는 조회하지 않음"),
    ],
    "kiwoom": _from_macro("kiwoom") + [
        Dataset("kw_realtime", "국내 종목 실시간 체결·분봉", "국내 종목", None, None, "분봉", None, SUP_EXISTING, "워커 수집(story-stock-collector)",
                basis="src/stockapp/live/collector.py", note="수신 여부는 수집기 기록으로 확인"),
    ],
    "ecos": _from_macro("ecos") + [
        Dataset("ecos_ktb3y", "국고채 3년", "금리", None, "RATE.KR.KTB3Y", None, None, SUP_UNKNOWN, basis="미확인 U7",
                note="통계표·항목코드 확인 전(인증키와 별개로 관리)"),
    ],
    "datago": _from_macro("datago") + [
        Dataset("dg_stock_daily", "국내 종목 일별 시세", "국내 종목", None, None, "일별", None, SUP_OFFICIAL, service="stock",
                basis=f"{_DATAGO_STK_PAGE}(analysis/04 7절, 2026-12-19)", note="호출 경로·인자는 이 저장소에서 확인 전 → 연결 확인 미구현"),
        Dataset("dg_etp_daily", "증권상품(ETF·ETN 등) 일별 시세", "국내 종목", None, None, None, None, SUP_UNKNOWN, service="product",
                note="서비스 페이지·경로 미확인"),
    ],
    "fred": [
        Dataset("DGS10", "미국 국채 10년물 금리", "금리", "DGS10", "RATE.US.UST10Y", "일별", "퍼센트", SUP_OFFICIAL, "연결 확인용(최근 관측값 소량)",
                "1962-01-02~(공식, design/03)", probe=True, basis="design/03 · FRED series/observations 공식 문서"),
        Dataset("DGS2", "미국 국채 2년물 금리", "금리", "DGS2", "RATE.US.UST2Y", "일별", "퍼센트", SUP_OFFICIAL, "연결 확인용(최근 관측값 소량)",
                "1976-06-01~(공식, analysis/04)", probe=True, basis="https://fred.stlouisfed.org/series/DGS2(2026-12-19 확인)"),
        Dataset("DFF", "미국 실효 연방기금금리", "금리", "DFF", "RATE.US.EFFR", None, None, SUP_UNKNOWN, "연결 확인용(최근 관측값 소량)",
                probe=True, note="시리즈 페이지를 이 작업에서 직접 확인하지 못함(사용자 제시 후보). 연결 확인으로 받으면 실제 수신 확인으로 표시"),
        Dataset("VIXCLS", "VIX(CBOE 변동성 지수)", "해외 지수", "VIXCLS", "IDX.US.VIX", "일별", None, SUP_OFFICIAL, history="1990-01-02~(공식)",
                basis="https://fred.stlouisfed.org/series/VIXCLS", note="CBOE 저작권 표시 필요"),
        Dataset("DTWEXBGS", "광의 달러지수(Broad)", "환율", "DTWEXBGS", "FX.USD_BROAD", "일별", "2006년1월=100", SUP_OFFICIAL, history="2006-01-02~(공식)",
                basis="https://fred.stlouisfed.org/series/DTWEXBGS", note="ICE 달러인덱스(DXY)와 다른 지표(D-026)"),
        Dataset("alfred_vintage", "ALFRED 과거 발표판(vintage)", "역사적 발표판", None, None, None, None, SUP_OFFICIAL, "미구현(STOCK-10)",
                basis=f"{_FRED_API}alfred.html · realtime_period.html · series_vintagedates.html",
                note="series/observations 의 realtime_start·realtime_end 로 발표 시점 값을 조회. 적재는 후속 단계"),
    ],
    "toss": [
        Dataset("toss_minute", "국내 종목 1분봉", "국내 종목", None, None, "분봉", None, SUP_EXISTING, "워커 수집(토스 워커)",
                basis="src/stockapp/live/toss.py candles", note="수신은 토스 워커 기록으로 확인"),
        Dataset("toss_index_minute", "국내 지수(KOSPI·KOSDAQ) 분봉", "국내 지수", "KOSPI·KOSDAQ", "IDX.KR.KOSPI", "분봉", None, SUP_EXISTING,
                "워커 수집(토스 워커)", basis="src/stockapp/live/toss.py index_candles"),
        Dataset("toss_quotes", "국내 종목 현재가", "국내 종목", None, None, None, None, SUP_EXISTING, "워커 수집(현재가 스레드)",
                basis="src/stockapp/live/quotes.py"),
        Dataset("toss_fx", "환율", "환율", None, None, None, None, SUP_UNKNOWN, note="미확인 U5"),
        Dataset("toss_calendar", "거래일·휴장일", "거래일 정보", None, None, None, None, SUP_UNKNOWN, note="미확인 U5"),
        Dataset("toss_investor", "투자자별 매매", "투자자 수급", None, None, None, None, SUP_UNKNOWN, note="미확인 U5"),
    ],
    "yahoo": [Dataset(sym, name, "원자재", sym, std, "일별", None, SUP_EXISTING, "기존 구현(버튼 조회·yahoo.db 저장)", "2000~ 저장(사용자 확인)",
                      basis="src/stockapp/yahoo.py", note="이용조건 미확인(U15) — 신규 자동 수집 금지") for sym, name, std in YAHOO_SYMBOLS],
}

_T_UNK = ("unknown", "확인 전(D-032: 임의 확정 금지)")
YAHOO_POLICY = "사용자 결정 D-029: 야후 원본 외부 공개·외부 AI 전송 제외"

PROVIDERS: list[ProviderDef] = [
    ProviderDef(
        "toss", "토스증권", "OAuth2 클라이언트(ID·Secret) — 토큰은 토스 워커만 발급", "worker_env", "worker",
        "국내 종목·지수 분봉, 현재가(토스 워커)",
        "웹 서버는 토스에 연결하지 않습니다. 토스 워커(stockapp toss-collect)가 toss.db 에 남긴 상태 기록을 읽어 인증·수신 결과를 판단합니다.",
        (("TOSS_CLIENT_ID", "토스 Open API 클라이언트 ID(토스 워커 컨테이너)"), ("TOSS_CLIENT_SECRET", "토스 Open API 클라이언트 Secret(토스 워커 컨테이너)")),
        worker="토스 워커(story-stock-toss, stockapp toss-collect)",
        docs=(Doc("토스증권 Open API", "https://openapi.tossinvest.com", "호스트만 확인(문서 본문은 작업환경 네트워크 차단, U5)"),),
        unverified=("가입 서비스·사용 가능한 API 범위(U5)", "시세 장기 저장 이용조건(U8a)", "외부 AI 전송 이용조건(U8b)"),
        terms_note="토스증권(증권사 Open API)입니다. 토스 결제·토스페이먼츠 등 다른 토스 서비스와 다릅니다."),
    ProviderDef(
        "kis", "한국투자증권", "App Key·App Secret(OAuth 접근토큰)", "keys", "web",
        "해외 지수·환율·미국 국채(일별), 당일 분봉 보완",
        "조회 전용 해외지수 일별 시세(FHKST03030100, S&P500) 1건. 웹 서버에 유효한 토큰이 있으면 재사용합니다(주문 API 사용 안 함).",
        (("KIS_APP_KEY", "App Key"), ("KIS_APP_SECRET", "App Secret"), ("KIS_ENV", "실전(real)·모의(mock) 서버, 기본 mock")),
        docs=(Doc("KIS Developers", "https://apiportal.koreainvestment.com", "기존 문서(analysis/04)"),
              Doc("공식 예제 GitHub", "https://github.com/koreainvestment/open-trading-api", "기존 소스 근거(f098dc7)")),
        unverified=("모의 서버의 해외지수 조회 지원 여부", "과거 조회 범위(U6)", "시세 장기 저장 이용조건(U8a)")),
    ProviderDef(
        "kiwoom", "키움증권", "App Key·Secret Key(OAuth 접근토큰) — 토큰은 수집기가 관리", "keys", "worker",
        "국내 종목 실시간 체결·분봉, 국내 지수 일봉",
        "웹 서버는 키움 토큰을 새로 발급하지 않습니다. 수집기(stockapp collect)가 Hot DB 에 남긴 상태(하트비트·실시간 연결·읽은 인증정보 개정 번호)로 판단합니다.",
        (("KIWOOM_APP_KEY", "App Key"), ("KIWOOM_SECRET_KEY", "Secret Key"), ("KIWOOM_ENV", "실전(real)·모의(mock) 서버, 기본 mock")),
        worker="수집기(story-stock-collector, stockapp collect)",
        docs=(Doc("키움 REST API", "https://openapi.kiwoom.com", "기존 문서(analysis/04)"),
              Doc("공식 명세 GitHub", "https://github.com/Kiwoom-Securities/Kiwoom-REST-API", "기존 소스 근거(9234fda)")),
        unverified=("웹에서 새 토큰을 발급할 때 수집기 토큰·실시간 세션 영향(문서 없음) → 웹 발급 안 함", "시세 장기 저장 이용조건(U8a)")),
    ProviderDef(
        "ecos", "한국은행 ECOS", "인증키(주소에 포함)", "keys", "web",
        "환율(원/달러 매매기준율) 등 국내 경제통계",
        "StatisticSearch 731Y001/0000001(원/미국달러 매매기준율) 최근 14일 1건 조회.",
        (("BOK_ECOS_API_KEY", "ECOS Open API 인증키"),),
        docs=(Doc("ECOS Open API", "https://ecos.bok.or.kr/api/", "기존 문서(analysis/04)"),),
        unverified=("공식 호출 한도(U7)", "국고채 3년 항목코드(U7)")),
    ProviderDef(
        "datago", "공공데이터포털", "일반 인증키(디코딩 키) — 서비스별 활용 신청 필요", "keys", "web",
        "금융위원회 지수시세(코스피·코스닥), 주식시세·증권상품시세(서비스별)",
        "서비스마다 따로 확인합니다. 지금은 금융위원회_지수시세정보(getStockMarketIndex_V3, 코스피 최근 14일)만 연결 확인이 구현돼 있습니다.",
        (("DATA_GO_KR_SERVICE_KEY", "일반 인증키(디코딩 키 권장, 인코딩 키는 한 번 디코딩해 사용)"),),
        docs=(Doc("금융위원회_지수시세정보", _DATAGO_IDX_PAGE, "2026-12-19 확인(analysis/04)"),
              Doc("금융위원회_주식시세정보", _DATAGO_STK_PAGE, "2026-12-19 확인(analysis/04)")),
        services=(
            Service("index", "금융위원회 지수시세정보", _DATAGO_IDX_PAGE, "GetMarketIndexInfoService_V3/getStockMarketIndex_V3", True, SUP_EXISTING),
            Service("stock", "금융위원회 주식시세정보", _DATAGO_STK_PAGE, None, False, SUP_OFFICIAL,
                    "서비스 페이지 확인. 호출 경로·인자를 이 저장소에서 확인하지 않아 연결 확인 미구현"),
            Service("product", "금융위원회 증권상품시세정보", None, None, False, SUP_UNKNOWN, "서비스 페이지·경로 미확인"),
        ),
        terms_defaults={"personal_view": ("conditional", "공공누리 제1유형(출처표시) — 지수·주식시세 서비스 페이지(analysis/04, 2026-12-19)")},
        unverified=("서비스별 활용 신청 승인 상태(포털 마이페이지)", "일일 트래픽 한도(서비스 페이지에 없음)")),
    ProviderDef(
        "fred", "FRED", "API Key(주소의 api_key, API v1)", "keys", "web",
        "미국 금리·달러지수·VIX, ALFRED 과거 발표판",
        "fred/series/observations(API v1)로 DGS10 → DGS2 → DFF 순서로 최근 관측값 5개를 조회하고 숫자 관측값이 있는지 검사합니다. 결측값('.' 등 숫자가 아닌 값)은 0 으로 바꾸지 않고 결측으로 셉니다.",
        (("FRED_API_KEY", "FRED API Key(32자 영문 소문자·숫자)"),),
        docs=(Doc("FRED API", _FRED_API, "2026-12-20 확인"),
              Doc("series/observations", _FRED_API + "series_observations.html", "2026-12-20 확인: api_key·series_id·file_type·sort_order·limit"),
              Doc("오류 코드·호출 한도", _FRED_API + "errors.html", "2026-12-20 확인: 분당 120회 초과 시 429"),
              Doc("ALFRED", _FRED_API + "alfred.html", "2026-12-20 링크 확인"),
              Doc("API 이용약관", "https://fred.stlouisfed.org/docs/api/terms_of_use.html", "analysis/04(2026-12-19)")),
        terms_defaults={"public": ("conditional", "FRED API 이용약관: 제3자 저작권 시리즈는 개인 용도 외 사용 시 소유자 허락, FRED API 사용 표시 의무(analysis/04)"),
                        "redistribute": ("conditional", "위와 같음(시리즈별 저작권 확인 필요)")},
        unverified=("API 키 보유 여부(U12)", "API v2 인증 방식(이번 단계는 v1 만 사용)", "시리즈별 저작권(DGS·DFF 는 연준 자료로 보이나 확인 필요)")),
    ProviderDef(
        "yahoo", "Yahoo Finance", "인증키 없음(비공식 공개 조회)", "none", "stored",
        "원자재 선물 일별 시세 9종(yahoo.db)",
        "외부에 새로 요청하지 않습니다. yahoo.db 의 저장 결과(마지막 저장 시각·성공 여부·건수)만 읽습니다. 새 조회는 데이터 수집 화면의 기존 버튼으로만 합니다.",
        (),
        docs=(Doc("야후 파이낸스(비공식 경로)", "https://finance.yahoo.com", "공식 API 아님 — 이용조건 미확인(U15)"),),
        terms_defaults={"external_ai": ("policy_block", YAHOO_POLICY), "public": ("policy_block", YAHOO_POLICY),
                        "redistribute": ("policy_block", YAHOO_POLICY),
                        "personal_view": ("unknown", "D-029: 개인 내부 조회·분석용으로 사용 중이나 약관 확인 전")},
        unverified=("자동 수집·원본 저장·장기 보관 허용 범위(U15)",),
        terms_note="인증키가 필요 없다는 것은 연결 성공을 뜻하지 않습니다."),
]
BY_ID: dict[str, ProviderDef] = {p.id: p for p in PROVIDERS}


def terms_default(pid: str, item: str) -> tuple[str, str]:
    return BY_ID[pid].terms_defaults.get(item, _T_UNK)


def definition(pid: str) -> dict[str, Any]:
    p = BY_ID[pid]
    d = asdict(p)
    d.pop("terms_defaults")
    return d


def catalog() -> dict[str, Any]:
    """화면이 쓰는 정적 정의(상태 이름·분류·이용조건 항목)."""
    return {"categories": CATEGORIES, "support_states": [SUP_RECEIVED, SUP_EXISTING, SUP_OFFICIAL, SUP_PLANNED, SUP_UNKNOWN, SUP_TERMS, SUP_NONE],
            "terms_items": [{"key": k, "label": v} for k, v in TERMS_ITEMS],
            "terms_status": [{"key": k, "label": v} for k, v in TERMS_STATUS.items()]}
