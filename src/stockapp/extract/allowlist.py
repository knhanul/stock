"""조회 전용 외부 API 허용 목록(STOCK-05, D-046 구현).

웹 서버가 외부 공급처에 보내는 요청은 이 목록에 있는 (공급처, 방식, 호스트, 경로[, TR·api-id])만 허용한다.
- 화면에서 주소를 입력받아 서버가 호출하는 기능은 없다. 경로는 코드에 고정된 것만, 인자는 형식 검사를 통과한 값만.
- 주문·정정·취소·계좌·잔고·자금 이동 경로는 목록에 없고, 경로에 그런 낱말이 있으면 목록과 관계없이 막는다(FORBIDDEN_WORDS).
- 토스: 웹은 토스에 연결하지 않는다(토큰은 토스 워커만 발급). 야후: 추출 검증은 저장 자료만 읽는다. 아래 경로는 자동 수집 워커만 쓴다(기존 수집 버튼은 별도 모듈 그대로).
- 키움: 웹 직접 호출은 기존 설정(STOCKAPP_MACRO_KIWOOM_LIVE)이 켜졌을 때만 기존 매크로 기능이 쓰는 두 경로. 추출 검증은 수집기 저장 자료만 읽는다.

근거(확인일): provider_registry·macro·fred 모듈 머리말과 docs/stock-integration/operations/PROVIDER-COVERAGE.md.
"추정" 표시가 있는 경로는 공식 페이지에서 서비스 주소만 확인하고 오퍼레이션 이름은 확인하지 못한 것이다(운영 첫 호출로 확인).
"""

from __future__ import annotations

import re
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

FORBIDDEN_WORDS = ("order", "ordr", "trading", "acnt", "account", "balance", "withdraw", "transfer", "deposit", "cancel", "modify", "rvsecncl")


class NotAllowed(Exception):
    """허용 목록 밖 요청. 외부로 나가기 전에 막는다."""


@dataclass(frozen=True)
class Rule:
    provider: str
    method: str
    hosts: tuple[str, ...]          # host 또는 host:port
    path: str                       # 정확히 일치(접두 ^ 가 있으면 정규식)
    purpose: str
    data_kinds: tuple[str, ...] = ()
    tr: tuple[str, ...] = ()        # 한투 tr_id·키움 api-id(헤더). 비어 있으면 검사 안 함
    code_format: str = ""           # 화면 표시용 코드 형식 설명
    max_range_days: int | None = None
    max_rows_per_call: int | None = None
    max_pages: int = 1
    min_interval_s: float = 1.0
    max_calls_per_run: int = 40
    basis: str = ""
    confirmed: bool = True          # False: 서비스 주소만 공식 확인, 오퍼레이션 이름은 추정
    enabled_note: str = ""

    def matches_path(self, p: str) -> bool:
        return bool(re.fullmatch(self.path[1:], p)) if self.path.startswith("^") else p == self.path


_KIS = ("openapi.koreainvestment.com:9443", "openapivts.koreainvestment.com:29443")
_KW = ("api.kiwoom.com", "mockapi.kiwoom.com")
_DG = "/1160100/"

RULES: tuple[Rule, ...] = (
    Rule("kis", "POST", _KIS, "/oauth2/tokenP", "접근토큰 발급(기존 매크로 기능과 같은 토큰을 웹 프로세스 안에서 재사용, 1분 1회)", ("인증",),
         basis="공식 GitHub koreainvestment/open-trading-api kis_auth.py", min_interval_s=60, max_calls_per_run=1),
    Rule("kis", "GET", _KIS, "/uapi/overseas-price/v1/quotations/inquire-daily-chartprice", "해외지수·환율·국채 일별 시세(조회 전용)",
         ("해외 지수", "환율", "금리"), ("FHKST03030100",), "한투 해외지수 마스터 frgn_code.mst 코드(영문·숫자·#·@·.)",
         max_range_days=400, max_rows_per_call=None, min_interval_s=0.6, max_calls_per_run=60,
         basis="공식 GitHub examples_llm/overseas_stock/inquire_daily_chartprice(f098dc7)"),
    # STOCK-05A: 국내 업종(지수) 일별 — 공식 GitHub examples_llm/domestic_stock/inquire_daily_indexchartprice(2026-12-21 확인)
    Rule("kis", "GET", _KIS, "/uapi/domestic-stock/v1/quotations/inquire-daily-indexchartprice", "국내 업종(지수) 일별 시세(조회 전용, 코스피 0001 등)",
         ("국내 지수",), ("FHKUP03500100",), "업종코드 4자리 숫자(0001 코스피 종합 — 공식 예제. 그 밖 코드는 업종코드 마스터로 확인)",
         max_range_days=400, min_interval_s=0.6, max_calls_per_run=60,
         basis="공식 GitHub koreainvestment/open-trading-api examples_llm/domestic_stock/inquire_daily_indexchartprice(2026-12-21 확인)"),
    # STOCK-05A: 시장별 투자자매매동향(일별) — 공식 GitHub examples_llm/domestic_stock/inquire_investor_daily_by_market(2026-12-21 확인)
    Rule("kis", "GET", _KIS, "/uapi/domestic-stock/v1/quotations/inquire-investor-daily-by-market", "시장별 투자자 매매동향(일별, 조회 전용)",
         ("투자자 수급",), ("FHPTJ04040000",), "업종코드 4자리 + 시장 KSP(코스피)·KSQ(코스닥)", max_range_days=400, min_interval_s=0.6,
         max_calls_per_run=20, basis="공식 GitHub koreainvestment/open-trading-api examples_llm/domestic_stock/inquire_investor_daily_by_market(2026-12-21 확인)"),
    # EVENT-04: 공식 일정 페이지(인증 없음, 하루 한 번, 수집 워커만). 미국 노동통계국은 자동 접속을 막고(403) 한국은행은 회의표가 화면에서 따로 불려 와 넣지 않는다(확인한 공식 발표 자료로 등록)
    Rule("fed", "GET", ("www.federalreserve.gov",), "/monetarypolicy/fomccalendars.htm", "FOMC 회의·회의록 일정", ("시장 일정",), max_calls_per_run=2, min_interval_s=2, basis="공식 페이지(2026-12-26 확인)"),
    Rule("bea", "GET", ("www.bea.gov",), "^/news/schedule(/next-year)?", "미국 GDP·PCE 발표 일정", ("시장 일정",), max_calls_per_run=4, min_interval_s=2, basis="공식 페이지(2026-12-26 확인)"),
    Rule("boj", "GET", ("www.boj.or.jp",), "/en/mopo/mpmsche_minu/index.htm", "일본은행 금융정책회의 일정", ("시장 일정",), max_calls_per_run=2, min_interval_s=2, basis="공식 페이지(2026-12-26 확인)"),
    Rule("msci", "GET", ("app2.msci.com",), "/eqb/pressreleases/archive/ir_dates.csv", "MSCI 지수 정기 변경 일정", ("시장 일정",), max_calls_per_run=2, min_interval_s=2, basis="MSCI 공개 CSV(2026-12-26 확인)"),
    Rule("kis", "GET", _KIS, "/uapi/domestic-stock/v1/quotations/chk-holiday", "국내 휴장일 조회(앞으로의 개장일 확인, 하루 한 번)", ("거래일 달력",), ("CTCA0903R",), max_pages=5, min_interval_s=0.6,
         max_calls_per_run=6, basis="공식 GitHub koreainvestment/open-trading-api examples_llm/domestic_stock/chk_holiday(2026-12-26 확인)"),
    Rule("kis", "GET", _KIS, "/uapi/domestic-stock/v1/ksdinfo/dividend", "예탁결제원 배당 기준일(관심 종목만)", ("시장 일정",), ("HHKDB669102C0",), max_pages=1, min_interval_s=0.6,
         max_calls_per_run=60, basis="공식 GitHub koreainvestment/open-trading-api examples_llm/domestic_stock/ksdinfo_dividend(2026-12-26 확인)"),
    Rule("kiwoom", "POST", _KW, "/oauth2/token", "접근토큰 발급 — 웹 추출 검증은 쓰지 않음(수집기가 토큰 관리). 기존 매크로 직접 호출이 켜졌을 때만", ("인증",), ("au10001",),
         basis="공식 명세 Kiwoom-REST-API(9234fda)", min_interval_s=60, max_calls_per_run=0, enabled_note="STOCKAPP_MACRO_KIWOOM_LIVE=1 일 때 기존 매크로 화면만"),
    Rule("kiwoom", "POST", _KW, "/api/dostk/chart", "업종 일봉 — 웹 추출 검증은 쓰지 않음(워커 연동 필요). 기존 매크로 직접 호출이 켜졌을 때만", ("국내 지수",), ("ka20006",),
         "업종코드 3자리 숫자(001·101)", basis="공식 명세 Kiwoom-REST-API(9234fda)", max_calls_per_run=0,
         enabled_note="STOCKAPP_MACRO_KIWOOM_LIVE=1 일 때 기존 매크로 화면만"),
    Rule("ecos", "GET", ("ecos.bok.or.kr",), "^/api/StatisticSearch/.+", "통계 조회(통계표·주기·기간·항목)", ("환율", "금리", "경제통계"),
         code_format="통계표 코드 영문·숫자 3~10자, 항목 코드 영문·숫자 1~20자, 주기 D·M·Q·A", max_range_days=366 * 30, max_rows_per_call=1000,
         min_interval_s=1.0, max_calls_per_run=40, basis="ECOS Open API 개발 명세(기존 macro.py, 공개 시험키로 경로 확인)"),
    Rule("ecos", "GET", ("ecos.bok.or.kr",), "^/api/StatisticItemList/.+", "통계표의 항목 목록(코드 확인용)", ("코드 확인",),
         code_format="통계표 코드", max_rows_per_call=1000, min_interval_s=1.0, max_calls_per_run=5, basis="ECOS Open API 서비스 목록(StatisticItemList)"),
    Rule("ecos", "GET", ("ecos.bok.or.kr",), "^/api/StatisticTableList/.+", "통계표 목록(코드 확인용)", ("코드 확인",),
         max_rows_per_call=1000, min_interval_s=1.0, max_calls_per_run=2, basis="ECOS Open API 서비스 목록(StatisticTableList)"),
    Rule("datago", "GET", ("apis.data.go.kr",), _DG + "GetMarketIndexInfoService_V3/getStockMarketIndex_V3", "금융위원회 지수시세(주가지수)",
         ("국내 지수",), code_format="지수명(idxNm, 예: 코스피)", max_range_days=400, max_rows_per_call=1000, min_interval_s=1.0, max_calls_per_run=30,
         basis="포털 Swagger(기존 macro.py, 2026-12-19)"),
    Rule("datago", "GET", ("apis.data.go.kr",), _DG + "GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3", "금융위원회 주식시세(종목 일별)",
         ("국내 종목",), code_format="단축코드 6자리(srtnCd)", max_range_days=400, max_rows_per_call=1000, min_interval_s=1.0, max_calls_per_run=20,
         basis="서비스 주소 공식 페이지 확인 + 운영 실측 수신(STOCK-05 운영 보고서 2026-12-21, 005930 7건 OHLCV)"),
    Rule("datago", "GET", ("apis.data.go.kr",), _DG + "GetSecuritiesProductInfoService_V3/getETFPriceInfo_V3", "금융위원회 증권상품시세(ETF 일별)",
         ("국내 종목",), code_format="단축코드 6자리(srtnCd)", max_range_days=400, max_rows_per_call=1000, min_interval_s=1.0, max_calls_per_run=20,
         basis="운영 실측(STOCK-05 운영 보고서 2026-12-21): 오퍼레이션 응답 SERVICE_KEY_IS_NOT_REGISTERED_ERROR — 이름은 유효, 서비스 활용 신청 필요"),
    Rule("datago", "GET", ("apis.data.go.kr",), _DG + "GetKrxListedInfoService/getItemInfo", "금융위원회 KRX 상장종목정보(기준일 상장 종목 수 표본)",
         ("국내 종목", "상장 이력"), code_format="기준일(basDt)만 — 종목 코드 입력 없음", max_range_days=1, max_rows_per_call=1, min_interval_s=1.0,
         max_calls_per_run=12, basis="서비스 공식 페이지 data.go.kr/data/15094775(2026-12-21 확인: 오퍼레이션 1개, 기준일자·ISIN 조회). "
         "오퍼레이션 이름 getItemInfo 는 페이지 본문에 없어 추정 — 운영 첫 호출로 확인", confirmed=False),
    Rule("fred", "GET", ("api.stlouisfed.org",), "/fred/series/observations", "시리즈 관측값(ALFRED 발표판은 realtime_start·realtime_end)",
         ("금리", "환율", "해외 지수", "경제통계", "역사적 발표판"), code_format="시리즈 ID 영문 대문자·숫자 1~30자", max_range_days=None,
         max_rows_per_call=100000, min_interval_s=0.6, max_calls_per_run=60, basis="FRED API v1 series_observations(2026-12-20 확인), 분당 120회"),
    Rule("fred", "GET", ("api.stlouisfed.org",), "/fred/series", "시리즈 정보(공식 이름·단위·주기·계절조정·관측 시작일)", ("메타데이터",),
         code_format="시리즈 ID", min_interval_s=0.6, max_calls_per_run=30, basis="FRED API v1 fred/series"),
    Rule("fred", "GET", ("api.stlouisfed.org",), "/fred/series/vintagedates", "발표판 날짜 목록(ALFRED)", ("역사적 발표판",),
         code_format="시리즈 ID", min_interval_s=0.6, max_calls_per_run=10, basis="FRED API v1 series_vintagedates"),
    Rule("yahoo", "GET", ("query1.finance.yahoo.com", "query2.finance.yahoo.com"), "^/v8/finance/chart/[A-Z]{2}(?:=|%3D)F",
         "원자재 선물 일별 시세(자동 수집 워커)", ("원자재",), code_format="선물 심볼(CL=F 형식, 등록된 9종)", min_interval_s=1.0, max_calls_per_run=0,
         basis="비공식 공개 조회(공식 API 아님). 사용자 결정 D-172", enabled_note="자동 수집 워커만 사용. 추출 검증은 저장 자료만 읽음"),
)

CODE_RE = {
    "kis": re.compile(r"^[A-Z0-9#@.]{2,16}$"),
    "kiwoom": re.compile(r"^\d{3}$"),
    "ecos_table": re.compile(r"^[0-9A-Z]{3,10}$"),
    # ECOS 항목 코드: 영문 대문자·숫자. 공식 항목 중 맨 앞에 '*' 하나가 붙는 코드가 있다(생산자물가지수 404Y014 총지수 '*AA',
    # 운영 STOCK-05 항목 검색 결과). '*' 는 맨 앞 한 글자만 허용하고 다른 특수문자·경로 구분자는 허용하지 않는다.
    "ecos_item": re.compile(r"^(?:\*[0-9A-Z]{1,19}|[0-9A-Z]{1,20})$"),
    "ecos_cycle": re.compile(r"^(D|M|Q|A|SM)$"),
    "datago_idx": re.compile(r"^[0-9A-Za-z가-힣 ]{1,30}$"),
    "datago_srtn": re.compile(r"^[0-9A-Z]{6}$"),
    "fred": re.compile(r"^[A-Z0-9]{1,30}$"),
    "kis_upjong": re.compile(r"^\d{4}$"),
    "kis_market": re.compile(r"^(KSP|KSQ)$"),
    "kis_investor_field": re.compile(r"^[a-z_]{4,30}$"),
}


def check_code(kind: str, code: str) -> str:
    if not isinstance(code, str) or not CODE_RE[kind].fullmatch(code):
        raise NotAllowed(f"코드 형식 오류({kind}): 허용된 형식이 아닙니다")
    return code


def find_rule(method: str, url: str, headers: Mapping[str, str] | None = None) -> Rule:
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https":
        raise NotAllowed("https 주소만 허용")
    host = u.hostname or ""
    hp = f"{host}:{u.port}" if u.port else host
    path = u.path
    low = path.lower()
    if any(w in low for w in FORBIDDEN_WORDS):
        raise NotAllowed("주문·계좌·자금 이동 관련 경로는 사용하지 않습니다")
    h = {k.lower(): str(v) for k, v in (headers or {}).items()}
    tr = h.get("tr_id") or h.get("api-id") or ""
    for r in RULES:
        if r.method != method.upper() or (hp not in r.hosts and host not in r.hosts):
            continue
        if not r.matches_path(path):
            continue
        if r.tr and tr not in r.tr:
            continue
        return r
    raise NotAllowed(f"허용 목록에 없는 요청: {method.upper()} {host} " + "/".join(path.split("/")[:3]) + "…")


class GuardedTransport:
    """모든 외부 요청을 허용 목록으로 먼저 검사하는 전송 계층(웹 프로세스 전체). 막힌 요청은 외부로 나가지 않는다."""

    def __init__(self, inner: Any, on_block: Callable[[str], None] | None = None) -> None:
        self.inner = inner
        self.on_block = on_block
        self.blocked = 0

    def request(self, method, url, headers, body, timeout_s):  # type: ignore[no-untyped-def]
        try:
            find_rule(method, url, headers)
        except NotAllowed as e:
            self.blocked += 1
            if self.on_block:
                self.on_block(str(e))
            raise
        return self.inner.request(method, url, headers, body, timeout_s)


@dataclass
class Budget:
    """한 번의 추출 검증 실행에서 공급처별 호출 상한·간격·중지. 시험에서는 sleep·clock 을 바꿔 끼운다."""

    max_calls: dict[str, int]
    min_interval: dict[str, float]
    stop: threading.Event = field(default_factory=threading.Event)
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    used: dict[str, int] = field(default_factory=dict)
    _last: dict[str, float] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def spend(self, pid: str) -> None:
        """호출 직전에 부른다. 중지·상한이면 예외, 간격이 모자라면 기다린다(중지 신호를 보면서)."""
        with self._lock:
            if self.stop.is_set():
                raise Stopped()
            n = self.used.get(pid, 0)
            if n >= self.max_calls.get(pid, 0):
                raise CallLimit(pid, self.max_calls.get(pid, 0))
            self.used[pid] = n + 1
            wait = self.min_interval.get(pid, 1.0) - (self.clock() - self._last.get(pid, -1e9))
        while wait > 0:
            if self.stop.is_set():
                raise Stopped()
            step = min(wait, 0.2)
            self.sleep(step)
            wait -= step
        with self._lock:
            self._last[pid] = self.clock()

    def left(self, pid: str) -> int:
        return max(0, self.max_calls.get(pid, 0) - self.used.get(pid, 0))


class Stopped(Exception):
    pass


class CallLimit(Exception):
    def __init__(self, pid: str, n: int) -> None:
        super().__init__(f"{pid} 호출 상한 {n}회에 도달해 나머지를 건너뜁니다")
        self.pid = pid


def table() -> list[dict[str, Any]]:
    """화면·보고서용(비밀값 없음)."""
    return [{"provider": r.provider, "method": r.method, "hosts": list(r.hosts), "path": r.path.lstrip("^").replace(".+", "…"),
             "purpose": r.purpose, "data_kinds": list(r.data_kinds), "tr": list(r.tr), "code_format": r.code_format,
             "max_range_days": r.max_range_days, "max_rows_per_call": r.max_rows_per_call, "max_pages": r.max_pages,
             "min_interval_s": r.min_interval_s, "max_calls_per_run": r.max_calls_per_run, "basis": r.basis,
             "confirmed": r.confirmed, "enabled_note": r.enabled_note} for r in RULES]


def provider_limits() -> tuple[dict[str, int], dict[str, float]]:
    """공급처별 실행 상한(데이터 조회 규칙의 최대값)·최소 간격(가장 엄격한 값)."""
    calls: dict[str, int] = {}
    gap: dict[str, float] = {}
    for r in RULES:
        if "인증" in r.data_kinds:
            continue
        calls[r.provider] = max(calls.get(r.provider, 0), r.max_calls_per_run)
        gap[r.provider] = max(gap.get(r.provider, 0.0), r.min_interval_s)
    return calls, gap
