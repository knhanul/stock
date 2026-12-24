"""키움 REST·WebSocket 최소 클라이언트.

근거: 키움 공식 GitHub(Kiwoom-Securities/Kiwoom-REST-API)의 kiwoom/_data/kiwoom_api_spec.json
(커밋 9234fda, 2026-12-03)과 openapi.kiwoom.com 가이드(au10001). 자세한 출처는 docs/phase0/evidence.md.
명세에서 확인한 TR만 구현하고, 그 밖의 기능은 Unsupported를 반환한다.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime
from typing import Any, Callable

from ..clock import KST, Clock
from ..config import KIWOOM_HOSTS, ProviderCredentials
from ..http import HttpResponse, Transport
from ..models import (
    MarketEvent,
    MinuteBar,
    RankingRow,
    RankingSnapshot,
    ThemeGroup,
    ThemeMembership,
    Unsupported,
)
from ..ratelimit import RateLimiter, RetryPolicy, shared_limiter
from ..secrets import REDACTOR
from .base import (
    AuthError,
    CachedToken,
    CallExecutor,
    ProviderError,
    to_abs_int,
    to_float,
    to_int,
)

log = logging.getLogger("stockp0.kiwoom")

PROVIDER = "kiwoom"

# 명세 확인한 TR (api_id, path)
TR = {
    "token": ("au10001", "/oauth2/token"),
    "trade_value_rank": ("ka10032", "/api/dostk/rkinfo"),
    "theme_groups": ("ka90001", "/api/dostk/thme"),
    "theme_members": ("ka90002", "/api/dostk/thme"),
    "minute_chart": ("ka10080", "/api/dostk/chart"),
    # stockapp 실시세 적재에서 추가로 쓰는 조회 TR(같은 명세 K2에서 확인). 0차 측정 경로는 쓰지 않는다.
    "stock_list": ("ka10099", "/api/dostk/stkinfo"),
    "index_minute_chart": ("ka20005", "/api/dostk/chart"),
    "index_daily_chart": ("ka20006", "/api/dostk/chart"),  # 업종일봉(매크로 진단 페이지, 기본 꺼짐)
}
WS_PATH = "/api/dostk/websocket"

EXCHANGE_CODE = {"KRX": "1", "NXT": "2", "INTEGRATED": "3"}
SYMBOL_SUFFIX = {"KRX": "", "NXT": "_NX", "INTEGRATED": "_AL"}
# 명세 오류코드: 1700 API별 초과, 1701 전체 초과, 1702 그룹 초과
RATE_LIMIT_CODES = {"1700", "1701", "1702"}
TOKEN_INVALID_CODES = {"8005", "8031", "8103"}
TOKEN_REFRESH_MARGIN_S = 300


def _return_code(body: Any) -> str | None:
    if isinstance(body, dict) and "return_code" in body:
        return str(body.get("return_code"))
    return None


def _msg_has_code(body: Any, codes: set[str]) -> bool:
    if not isinstance(body, dict):
        return False
    msg = str(body.get("return_msg", ""))
    rc = str(body.get("return_code", ""))
    return rc in codes or any(c in msg for c in codes)


def is_rate_limited(resp: HttpResponse) -> bool:
    return resp.status == 429 or _msg_has_code(resp.body, RATE_LIMIT_CODES)


def market_symbol(symbol: str, exchange: str) -> str:
    return symbol + SYMBOL_SUFFIX[exchange]


class KiwoomRest:
    def __init__(
        self,
        creds: ProviderCredentials,
        transport: Transport,
        clock: Clock,
        *,
        min_interval_s: float = 0.25,
        retry: RetryPolicy | None = None,
        timeout_s: float = 5.0,
        base_url: str | None = None,
        max_calls_per_s: int = 4,
        max_wait_s: float = 10.0,
        limiter: RateLimiter | None = None,
    ) -> None:
        self.creds = creds
        self.clock = clock
        self.base_url = base_url or KIWOOM_HOSTS[creds.env][0]
        self.exec = CallExecutor(
            PROVIDER, transport, clock, limiter or shared_limiter(
                (PROVIDER, creds.env, self.base_url), clock, min_interval_s=min_interval_s,
                max_calls=max_calls_per_s if creds.env == "real" else 1, window_s=1.0, max_wait_s=max_wait_s),
            retry or RetryPolicy(), timeout_s, is_rate_limited
        )
        self._token: CachedToken | None = None
        self.token_issues = 0

    # ---------- 인증 ----------
    def token(self) -> str:
        if self._token and not self._token_expiring():
            return self._token.value
        if not self.creds.configured:
            raise AuthError(PROVIDER, "인증정보 미설정 (KIWOOM_APP_KEY / KIWOOM_SECRET_KEY)")
        _, path = TR["token"]
        body = {
            "grant_type": "client_credentials",
            "appkey": self.creds.app_key.reveal(),
            "secretkey": self.creds.app_secret.reveal(),
        }
        resp = self.exec.call(
            "POST", self.base_url + path, {"Content-Type": "application/json;charset=UTF-8", "api-id": "au10001"}, body
        )
        b = resp.body if isinstance(resp.body, dict) else {}
        tok = b.get("token")
        if resp.status != 200 or not tok:
            raise AuthError(PROVIDER, f"토큰 발급 실패 status={resp.status} body={REDACTOR.obj(resp.body)}", status=resp.status, code=_return_code(b))
        REDACTOR.register(tok)
        self._token = CachedToken(tok, _parse_expires(b.get("expires_dt")), self.clock.mono_ns())
        self.token_issues += 1
        return tok

    def _token_expiring(self) -> bool:
        assert self._token is not None
        if self._token.expires_wall_ns is None:
            return False
        return self.clock.wall_ns() >= self._token.expires_wall_ns - int(TOKEN_REFRESH_MARGIN_S * 1e9)

    def invalidate_token(self) -> None:
        self._token = None

    # ---------- 공통 호출 ----------
    def call_tr(self, key: str, body: dict[str, Any], *, max_pages: int = 1, stop_when: Callable[[dict[str, Any]], bool] | None = None) -> tuple[list[dict[str, Any]], bool, float]:
        """연속조회(cont-yn/next-key)를 max_pages까지 따른다.

        반환: (페이지 본문 목록, 완전성, 첫 페이지 왕복 ms)
        """
        if max_pages < 1:
            raise ValueError("max_pages는 1 이상 (무제한 순회 금지)")
        api_id, path = TR[key]
        pages: list[dict[str, Any]] = []
        cont_yn, next_key = "N", ""
        first_rtt: float = 0.0
        retried_auth = False
        while len(pages) < max_pages:
            headers = {
                "Content-Type": "application/json;charset=UTF-8",
                "api-id": api_id,
                "authorization": f"Bearer {self.token()}",
            }
            if cont_yn == "Y":
                headers["cont-yn"] = "Y"
                headers["next-key"] = next_key
            resp = self.exec.call("POST", self.base_url + path, headers, body)
            b = resp.body if isinstance(resp.body, dict) else {}
            if _msg_has_code(b, TOKEN_INVALID_CODES) and not retried_auth:
                retried_auth = True
                self.invalidate_token()
                continue
            rc = _return_code(b)
            if resp.status != 200 or (rc not in (None, "0")):
                raise ProviderError(
                    PROVIDER,
                    f"{api_id} 실패 status={resp.status} return_code={rc} msg={b.get('return_msg') if b else resp.body}",
                    status=resp.status,
                    code=rc,
                )
            if not pages:
                first_rtt = resp.elapsed_mono_ns / 1e6
            pages.append(b)
            if stop_when is not None and stop_when(b):
                return pages, True, first_rtt
            cont_yn = (resp.headers.get("cont-yn") or "N").upper()
            next_key = resp.headers.get("next-key") or ""
            if cont_yn != "Y":
                return pages, True, first_rtt
        return pages, cont_yn != "Y", first_rtt

    # ---------- 기능 ----------
    def trade_value_ranking(self, *, market: str = "000", exchange: str = "KRX", include_managed: bool = False, max_pages: int = 1) -> RankingSnapshot:
        pages, complete, rtt = self.call_tr(
            "trade_value_rank",
            {"mrkt_tp": market, "mang_stk_incls": "1" if include_managed else "0", "stex_tp": EXCHANGE_CODE[exchange]},
            max_pages=max_pages,
        )
        rows: list[RankingRow] = []
        for p in pages:
            for r in p.get("trde_prica_upper") or []:
                rows.append(
                    RankingRow(
                        symbol=str(r.get("stk_cd", "")),
                        name=str(r.get("stk_nm", "")),
                        rank=to_int(r.get("now_rank")) or 0,
                        prev_rank=to_int(r.get("pred_rank")),
                        price=to_abs_int(r.get("cur_prc")),
                        change_rate=to_float(r.get("flu_rt")),
                        volume=to_int(r.get("now_trde_qty")),
                        trade_value_million_krw=to_int(r.get("trde_prica")),
                    )
                )
        return RankingSnapshot(PROVIDER, exchange, market, rows, len(pages), complete, self.clock.wall_ns(), rtt)

    def themes_of_symbol(self, symbol: str, *, exchange: str = "KRX", date_tp: str = "1") -> tuple[list[ThemeGroup], bool]:
        """ka90001 qry_tp=2(종목검색): 종목이 속한 테마 그룹."""
        pages, complete, _ = self.call_tr(
            "theme_groups",
            {"qry_tp": "2", "stk_cd": symbol, "date_tp": date_tp, "thema_nm": "", "flu_pl_amt_tp": "1", "stex_tp": EXCHANGE_CODE[exchange]},
        )
        return _theme_groups(pages), complete

    def theme_groups(self, *, exchange: str = "KRX", date_tp: str = "1", max_pages: int = 1) -> tuple[list[ThemeGroup], bool]:
        pages, complete, _ = self.call_tr(
            "theme_groups",
            {"qry_tp": "0", "stk_cd": "", "date_tp": date_tp, "thema_nm": "", "flu_pl_amt_tp": "1", "stex_tp": EXCHANGE_CODE[exchange]},
            max_pages=max_pages,
        )
        return _theme_groups(pages), complete

    def theme_members(self, theme_id: str, *, exchange: str = "KRX", date_tp: str = "1", max_pages: int = 1) -> tuple[list[ThemeMembership], list[dict[str, Any]], bool]:
        pages, complete, _ = self.call_tr(
            "theme_members", {"date_tp": date_tp, "thema_grp_cd": theme_id, "stex_tp": EXCHANGE_CODE[exchange]}, max_pages=max_pages
        )
        rows = [r for p in pages for r in (p.get("thema_comp_stk") or [])]
        now = self.clock.wall_ns()
        version = hashlib.sha256(json.dumps(sorted(str(r.get("stk_cd")) for r in rows)).encode()).hexdigest()[:12]
        members = [
            ThemeMembership(
                provider=PROVIDER,
                theme_id=theme_id,
                symbol=str(r.get("stk_cd")),
                observed_wall_ns=now,
                provider_basis_date=None,  # ka90002 응답에 기준일 필드 없음 → 채우지 않음
                first_available_wall_ns=now,
                composition_version=version,
                query_complete=complete,
            )
            for r in rows
        ]
        return members, rows, complete

    def minute_bars(self, symbol: str, *, exchange: str = "KRX", tic_scope: str = "1", base_dt: str | None = None, adjusted: bool = True, max_pages: int = 1, stop_before_dt: str | None = None) -> tuple[list[MinuteBar], bool]:
        body = {"stk_cd": market_symbol(symbol, exchange), "tic_scope": tic_scope, "upd_stkpc_tp": "1" if adjusted else "0"}
        if base_dt:
            body["base_dt"] = base_dt
        stop_fn = _stop_before("stk_min_pole_chart_qry", stop_before_dt) if stop_before_dt else None
        pages, complete, _ = self.call_tr("minute_chart", body, max_pages=max_pages, stop_when=stop_fn)
        bars = [
            MinuteBar(
                symbol=symbol,
                bar_time=str(r.get("cntr_tm", "")),
                open=to_abs_int(r.get("open_pric")),
                high=to_abs_int(r.get("high_pric")),
                low=to_abs_int(r.get("low_pric")),
                close=to_abs_int(r.get("cur_prc")),
                volume=to_int(r.get("trde_qty")),
            )
            for p in pages
            for r in (p.get("stk_min_pole_chart_qry") or [])
        ]
        return bars, complete

    def stock_list(self, market_tp: str, *, max_pages: int = 20) -> tuple[list[dict[str, Any]], bool]:
        """ka10099 종목정보 리스트(mrkt_tp 0=코스피, 10=코스닥). lastPrice=전일종가."""
        pages, complete, _ = self.call_tr("stock_list", {"mrkt_tp": market_tp}, max_pages=max_pages)
        rows = [
            {
                "symbol": str(r.get("code", "")).strip(),
                "name": str(r.get("name", "")).strip(),
                "listed_date": _yyyymmdd(r.get("regDay")),
                "prev_close": to_abs_int(r.get("lastPrice")),
                "market_name": str(r.get("marketName", "")),
                "market_code": str(r.get("marketCode", "")),
                "state": str(r.get("state", "")),
                "nxt": str(r.get("nxtEnable", "")) == "Y",
            }
            for p in pages
            for r in (p.get("list") or [])
            if str(r.get("code", "")).strip()
        ]
        return rows, complete

    def index_minute_bars(self, inds_cd: str = "001", *, tic_scope: str = "1", base_dt: str | None = None, max_pages: int = 1, stop_before_dt: str | None = None) -> tuple[list[dict[str, Any]], bool]:
        """ka20005 업종분봉. 지수 값은 명세상 소수점 제거 100배 값 → 100으로 나눈다."""
        body = {"inds_cd": inds_cd, "tic_scope": tic_scope}
        if base_dt:
            body["base_dt"] = base_dt
        stop_fn = _stop_before(("inds_min_pole_qry", "inds_dt_pole_qry"), stop_before_dt) if stop_before_dt else None
        pages, complete, _ = self.call_tr("index_minute_chart", body, max_pages=max_pages, stop_when=stop_fn)
        out = []
        for p in pages:
            for r in (p.get("inds_min_pole_qry") or p.get("inds_dt_pole_qry") or []):
                c = to_abs_int(r.get("cur_prc"))
                if c is None:
                    continue
                out.append({"bar_time": str(r.get("cntr_tm", "")), "close": c / 100.0, "volume": to_int(r.get("trde_qty"))})
        return out, complete

    # 명세는 있으나 0차에서 구현하지 않은 기능
    def condition_search(self, *_: Any, **__: Any) -> Unsupported:
        return Unsupported(
            "kiwoom.condition_search",
            "조건검색(ka10171~ka10174)은 WebSocket 경로이며 사용자가 HTS에 저장한 조건식이 필요하다. "
            "0차에서는 명세 존재만 확인하고 호출하지 않았다.",
        )

    def intraday_investor_flow(self, *_: Any, **__: Any) -> Unsupported:
        return Unsupported(
            "kiwoom.intraday_investor_flow",
            "장중 투자자 수급(ka10064/ka10065 등)은 명세는 있으나 잠정·확정 여부와 갱신 간격이 문서에 없다. 0차 미구현.",
        )


def _theme_groups(pages: list[dict[str, Any]]) -> list[ThemeGroup]:
    return [
        ThemeGroup(
            theme_id=str(r.get("thema_grp_cd")),
            name=str(r.get("thema_nm", "")),
            member_count=to_int(r.get("stk_num")),
            main_symbols=r.get("main_stk"),
        )
        for p in pages
        for r in (p.get("thema_grp") or [])
    ]


def _stop_before(keys: str | tuple[str, ...], stop_before_dt: str) -> Callable[[dict[str, Any]], bool]:
    ks = (keys,) if isinstance(keys, str) else keys
    def _fn(page: dict[str, Any]) -> bool:
        rows = []
        for k in ks:
            rows = page.get(k) or []
            if rows:
                break
        if not rows:
            return True
        dts = [str(r.get("cntr_tm", ""))[:8] for r in rows if len(str(r.get("cntr_tm", ""))) >= 8]
        return bool(dts) and min(dts) < stop_before_dt
    return _fn


def _yyyymmdd(v: Any) -> str | None:
    s = str(v or "").strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return None


def _parse_expires(v: Any) -> int | None:
    if not v:
        return None
    try:
        dt = datetime.strptime(str(v), "%Y%m%d%H%M%S").replace(tzinfo=KST)
    except ValueError:
        return None
    return int(dt.timestamp() * 1e9)


# ====================== WebSocket 프로토콜 ======================


def _to_float(v: Any) -> float | None:
    try:
        x = float(str(v).strip().lstrip("+"))
    except (TypeError, ValueError):
        return None
    return x if x == x and x >= 0 else None


# 진단으로 남기는 0B 항목: 20 체결시간, 10 현재가, 15 거래량(+매수/-매도 체결), 228 체결강도, 290 장구분, 9081 거래소구분
RAW_TRADE_FIDS = ("20", "10", "15", "228", "290", "9081")


BOOK_LEVELS = 10


def parse_book(vals: dict[str, Any]) -> dict[str, Any]:
    """0D 주식호가잔량 → 단계별 (매도가, 매도잔량, 매수가, 매수잔량)과 총잔량. FID 21·41~50·51~60·61~70·71~80·121·125
    (키움 Open API+ 개발가이드 1.7 의 8.4, 2026-12-24 확인). 기본 61~80 은 접미사 없는 KRX 등록 기준."""
    n = lambda k: to_abs_int(vals.get(str(k)))  # noqa: E731
    lv = [(n(41 + i), n(61 + i), n(51 + i), n(71 + i)) for i in range(BOOK_LEVELS)]
    return {"time": vals.get("21"), "ask_total": n(121), "bid_total": n(125), "levels": [x for x in lv if x[0] or x[2]]}


class KiwoomWsProtocol:
    """키움 WebSocket 패킷 생성·해석. 연결 관리는 stockp0.realtime.RealtimeSession이 맡는다."""

    provider = PROVIDER

    def __init__(self, token_provider, exchange: str = "KRX", types: tuple[str, ...] = ("0B", "0D"), group: str = "1") -> None:
        self._token_provider = token_provider
        self.exchange = exchange
        self.types = list(types)
        self.group = group
        # 진단용: 0B 원본 값 일부(체결시각·가격·부호 있는 체결량·체결강도 등)를 받는 콜백. None 이면 아무것도 하지 않는다.
        self.on_raw_trade = None
        self.on_book = None      # 0D 호가를 받는 콜백 (종목, parse_book 결과). None 이면 풀지 않는다

    def subscribe_packets(self, symbols: list[str]) -> list[str]:
        # 한 번의 REG에 여러 종목을 싣는다. refresh=1로 기존 등록을 유지한다(기존 구독과 신규 편입 구분).
        return [self.subscribe_packet(symbols, self.types, self.group)]

    def unsubscribe_packets(self, symbols: list[str]) -> list[str]:
        return [self.unsubscribe_packet(symbols, self.types, self.group)]

    def url(self, env: str) -> str:
        return KIWOOM_HOSTS[env][1] + WS_PATH

    def login_packet(self) -> str:
        return json.dumps({"trnm": "LOGIN", "token": self._token_provider()})

    def subscribe_packet(self, symbols: list[str], types: list[str], group: str) -> str:
        items = [market_symbol(s, self.exchange) for s in symbols]
        return json.dumps({"trnm": "REG", "grp_no": group, "refresh": "1", "data": [{"item": items, "type": types}]})

    def unsubscribe_packet(self, symbols: list[str], types: list[str], group: str) -> str:
        items = [market_symbol(s, self.exchange) for s in symbols]
        return json.dumps({"trnm": "REMOVE", "grp_no": group, "data": [{"item": items, "type": types}]})

    def classify(self, raw: str) -> tuple[str, Any]:
        """반환 종류: ping | login_ok | login_fail | sub_ok | sub_fail | unsub_ok | data | other"""
        try:
            msg = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return ("ping", raw) if str(raw).strip().upper() == "PING" else ("other", raw)
        if not isinstance(msg, dict):
            return "other", msg
        trnm = str(msg.get("trnm", "")).upper()
        rc = str(msg.get("return_code", "0"))
        if trnm == "PING":
            return "ping", raw
        if trnm == "LOGIN":
            return ("login_ok" if rc == "0" else "login_fail"), msg
        if trnm == "REG":
            return ("sub_ok" if rc == "0" else "sub_fail"), msg
        if trnm == "REMOVE":
            return "unsub_ok", msg
        if trnm == "REAL":
            return "data", msg
        return "other", msg

    def parse_data(self, msg: dict[str, Any], recv_wall_ns: int, recv_mono_ns: int, next_seq) -> list[MarketEvent]:
        out: list[MarketEvent] = []
        for d in msg.get("data") or []:
            t = d.get("type")
            vals = d.get("values") or {}
            item = str(d.get("item", ""))
            symbol = item.split("_")[0]
            if t == "0B":
                if self.on_raw_trade is not None:
                    try:
                        self.on_raw_trade(symbol, {k: vals.get(k) for k in RAW_TRADE_FIDS if k in vals})
                    except Exception:  # noqa: BLE001 - 진단 실패가 수신을 막지 않게
                        pass
                out.append(
                    MarketEvent(
                        provider=PROVIDER,
                        exchange=str(vals.get("9081") or self.exchange),
                        symbol=symbol,
                        event_type="trade",
                        source_time=vals.get("20"),
                        source_time_precision="s",
                        recv_wall_ns=recv_wall_ns,
                        recv_mono_ns=recv_mono_ns,
                        local_seq=next_seq(),
                        session_code=vals.get("290"),
                        price=to_abs_int(vals.get("10")),
                        qty=to_int(vals.get("15")),  # +매수체결 / -매도체결
                        strength=_to_float(vals.get("228")),  # 체결강도(%)
                    )
                )
            elif t == "0D":
                if self.on_book is not None:
                    try:
                        self.on_book(symbol, parse_book(vals))
                    except Exception:  # noqa: BLE001 - 호가 표시 실패가 수신을 막지 않게
                        pass
                out.append(
                    MarketEvent(
                        provider=PROVIDER,
                        exchange=self.exchange,
                        symbol=symbol,
                        event_type="quote",
                        source_time=vals.get("21"),
                        source_time_precision="s",
                        recv_wall_ns=recv_wall_ns,
                        recv_mono_ns=recv_mono_ns,
                        local_seq=next_seq(),
                        price=to_abs_int(vals.get("41")),  # 매도호가1
                    )
                )
        return out
