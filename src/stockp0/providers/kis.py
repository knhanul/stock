"""한국투자증권(KIS) 비교용 최소 클라이언트.

근거: 공식 GitHub koreainvestment/open-trading-api (커밋 f098dc7, 2026-11-30)
- examples_llm/kis_auth.py (토큰 /oauth2/tokenP, 웹소켓 접속키 /oauth2/Approval, 헤더 구성)
- examples_llm/domestic_stock/inquire_time_itemchartprice (FHKST03010200, 당일 분봉, 호출당 최대 30건)
- examples_llm/domestic_stock/ccnl_krx (H0STCNT0 실시간 체결, 컬럼 순서)
KIS 포털(apiportal.koreainvestment.com)은 해외 IP 차단으로 이번 세션에서 열람하지 못했다.
0차에서 KIS는 '동일 종목의 체결·분봉 비교'만 구현한다.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from ..clock import Clock
from ..config import KIS_HOSTS, ProviderCredentials
from ..http import HttpResponse, Transport
from ..models import MarketEvent, MinuteBar, Unsupported
from ..ratelimit import RateLimiter, RetryPolicy, shared_limiter
from ..secrets import REDACTOR
from .base import AuthError, CachedToken, CallExecutor, ProviderError, to_abs_int, to_int

log = logging.getLogger("stockp0.kis")
PROVIDER = "kis"

MINUTE_CHART = ("FHKST03010200", "/uapi/domestic-stock/v1/quotations/inquire-time-itemchartprice")
TRADE_TR = "H0STCNT0"
# ccnl_krx.py 컬럼 순서 중 0차에서 쓰는 위치
COL_SYMBOL, COL_TIME, COL_PRICE, COL_QTY = 0, 1, 2, 12
MARKET_DIV = {"KRX": "J", "NXT": "NX", "INTEGRATED": "UN"}


def is_rate_limited(resp: HttpResponse) -> bool:
    b = resp.body if isinstance(resp.body, dict) else {}
    return resp.status == 429 or str(b.get("msg_cd", "")) == "EGW00201"


class KisRest:
    def __init__(self, creds: ProviderCredentials, transport: Transport, clock: Clock, *, min_interval_s: float = 0.5,
                 retry: RetryPolicy | None = None, timeout_s: float = 5.0, base_url: str | None = None, limiter: RateLimiter | None = None) -> None:
        self.creds = creds
        self.clock = clock
        self.base_url = base_url or KIS_HOSTS[creds.env][0]
        self.exec = CallExecutor(PROVIDER, transport, clock, limiter or shared_limiter((PROVIDER, creds.env, self.base_url), clock, min_interval_s=min_interval_s, max_calls=2, window_s=1.0, max_wait_s=10.0), retry or RetryPolicy(), timeout_s, is_rate_limited)
        self._token: CachedToken | None = None
        self._approval: str | None = None
        self.token_issues = 0

    def _require_creds(self) -> None:
        if not self.creds.configured:
            raise AuthError(PROVIDER, "인증정보 미설정 (KIS_APP_KEY / KIS_APP_SECRET)")

    def token(self) -> str:
        # 공식 README: 토큰 재발급은 1분당 1회. 유효시간 1일(kis_auth.py). 프로세스 안에서 재사용한다.
        if self._token:
            return self._token.value
        self._require_creds()
        body = {"grant_type": "client_credentials", "appkey": self.creds.app_key.reveal(), "appsecret": self.creds.app_secret.reveal()}
        resp = self.exec.call("POST", self.base_url + "/oauth2/tokenP", {"Content-Type": "application/json"}, body)
        b = resp.body if isinstance(resp.body, dict) else {}
        tok = b.get("access_token")
        if resp.status != 200 or not tok:
            raise AuthError(PROVIDER, f"토큰 발급 실패 status={resp.status} body={REDACTOR.obj(resp.body)}", status=resp.status)
        REDACTOR.register(tok)
        self._token = CachedToken(tok, None, self.clock.mono_ns())
        self.token_issues += 1
        return tok

    def approval_key(self) -> str:
        if self._approval:
            return self._approval
        self._require_creds()
        body = {"grant_type": "client_credentials", "appkey": self.creds.app_key.reveal(), "secretkey": self.creds.app_secret.reveal()}
        resp = self.exec.call("POST", self.base_url + "/oauth2/Approval", {"Content-Type": "application/json"}, body)
        b = resp.body if isinstance(resp.body, dict) else {}
        key = b.get("approval_key")
        if resp.status != 200 or not key:
            raise AuthError(PROVIDER, f"웹소켓 접속키 발급 실패 status={resp.status}", status=resp.status)
        REDACTOR.register(key)
        self._approval = key
        return key

    def _headers(self, tr_id: str) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "authorization": f"Bearer {self.token()}",
            "appkey": self.creds.app_key.reveal(),
            "appsecret": self.creds.app_secret.reveal(),
            "tr_id": tr_id,
            "custtype": "P",
        }

    def minute_bars(self, symbol: str, *, exchange: str = "KRX", until_hhmmss: str = "153000") -> tuple[list[MinuteBar], float]:
        """당일 분봉(호출당 최대 30건). GET 쿼리에는 비밀값을 넣지 않는다(헤더로만 전달)."""
        tr_id, path = MINUTE_CHART
        from urllib.parse import urlencode

        q = urlencode({
            "FID_ETC_CLS_CODE": "",
            "FID_COND_MRKT_DIV_CODE": MARKET_DIV[exchange],
            "FID_INPUT_ISCD": symbol,
            "FID_INPUT_HOUR_1": until_hhmmss,
            "FID_PW_DATA_INCU_YN": "N",
        })
        resp = self.exec.call("GET", f"{self.base_url}{path}?{q}", self._headers(tr_id), None)
        b = resp.body if isinstance(resp.body, dict) else {}
        if resp.status != 200 or str(b.get("rt_cd", "0")) != "0":
            raise ProviderError(PROVIDER, f"{tr_id} 실패 status={resp.status} msg={b.get('msg1') if b else resp.body}", status=resp.status, code=b.get("msg_cd"))
        bars = [
            MinuteBar(
                symbol=symbol,
                bar_time=f"{r.get('stck_bsop_date', '')}{r.get('stck_cntg_hour', '')}",
                open=to_abs_int(r.get("stck_oprc")),
                high=to_abs_int(r.get("stck_hgpr")),
                low=to_abs_int(r.get("stck_lwpr")),
                close=to_abs_int(r.get("stck_prpr")),
                volume=to_int(r.get("cntg_vol")),
            )
            for r in (b.get("output2") or [])
        ]
        return bars, resp.elapsed_mono_ns / 1e6

    def trade_value_ranking(self, *_: Any, **__: Any) -> Unsupported:
        return Unsupported("kis.trade_value_ranking", "0차에서 KIS는 비교 대상(체결·분봉)만 구현. 순위 TR(FHPST01710000)은 공식 포털 미열람으로 조건 미확인.")

    def theme_members(self, *_: Any, **__: Any) -> Unsupported:
        return Unsupported("kis.theme_members", "KIS 공식 예제 목록에서 테마 구성 조회 API를 확인하지 못함.")


class KisWsProtocol:
    provider = PROVIDER

    def __init__(self, approval_provider, exchange: str = "KRX") -> None:
        self._approval = approval_provider
        self.exchange = exchange

    def url(self, env: str) -> str:
        return KIS_HOSTS[env][1]

    def login_packet(self) -> str | None:
        return None  # KIS는 별도 LOGIN 없이 구독 메시지 헤더에 approval_key를 싣는다

    def _packet(self, symbol: str, tr_type: str) -> str:
        return json.dumps({
            "header": {"approval_key": self._approval(), "custtype": "P", "tr_type": tr_type, "content-type": "utf-8"},
            "body": {"input": {"tr_id": TRADE_TR, "tr_key": symbol}},
        })

    def subscribe_packets(self, symbols: list[str]) -> list[str]:
        return [self._packet(s, "1") for s in symbols]

    def unsubscribe_packets(self, symbols: list[str]) -> list[str]:
        return [self._packet(s, "2") for s in symbols]

    def classify(self, raw: str) -> tuple[str, Any]:
        if raw and raw[0] in "01":
            return "data", raw
        try:
            msg = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return "other", raw
        tr_id = str(msg.get("header", {}).get("tr_id", ""))
        if tr_id == "PINGPONG":
            return "ping", raw
        body = msg.get("body") or {}
        ok = str(body.get("rt_cd", "")) == "0"
        if str(body.get("msg1", "")).startswith("UNSUB"):
            return "unsub_ok", msg
        return ("sub_ok" if ok else "sub_fail"), msg

    def parse_data(self, raw: str, recv_wall_ns: int, recv_mono_ns: int, next_seq) -> list[MarketEvent]:
        # 형식: 암호화여부|TR_ID|건수|필드^필드^... (건수만큼 레코드가 이어짐)
        parts = raw.split("|", 3)
        if len(parts) < 4 or parts[1] != TRADE_TR:
            return []
        if parts[0] == "1":
            return []  # 암호화 자료는 체결통보 계열. 시세 체결에는 해당 없음
        n = to_int(parts[2]) or 1
        fields = parts[3].split("^")
        width = len(fields) // n if n else len(fields)
        out = []
        for i in range(n):
            rec = fields[i * width:(i + 1) * width]
            if len(rec) <= COL_QTY:
                continue
            out.append(MarketEvent(
                provider=PROVIDER, exchange=self.exchange, symbol=rec[COL_SYMBOL], event_type="trade",
                source_time=rec[COL_TIME], source_time_precision="s", recv_wall_ns=recv_wall_ns,
                recv_mono_ns=recv_mono_ns, local_seq=next_seq(), price=to_abs_int(rec[COL_PRICE]), qty=to_int(rec[COL_QTY]),
            ))
        return out
