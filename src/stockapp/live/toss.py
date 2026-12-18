"""토스증권 Open API(openapi.tossinvest.com) 시세 조회 전용 클라이언트.

- 쓰는 API: POST /oauth2/token(client_credentials), GET /api/v1/candles(종목 1분봉, 최신순 최대 200개, nextBefore 로 과거 방향 연속조회).
  주문·계좌 API 는 코드에 없다.
- 호출 한도: 응답 헤더 X-RateLimit-Limit(초당)·Remaining·Reset(재충전까지 초)·Retry-After 를 읽어
  요청 '시작 간격'을 1/limit × rate_margin 초로 맞춘다(기본 초당 20 → 약 13회). 여러 스레드가 같은 문(gate)을 쓴다.
- 토큰: 발급은 한 번에 하나(잠금), 만료 전에 미리 갱신, 401 이면 한 번 다시 발급. 토스는 새 토큰 발급 시 이전 토큰을
  무효화할 수 있으므로 같은 키를 쓰는 프로세스는 하나만 둔다(story-stock-toss).
- 비밀값(client id/secret, 토큰)은 REDACTOR 에 등록해 로그·오류에서 가린다. 오류 메시지에 응답 본문을 싣지 않는다.
"""

from __future__ import annotations

import os
import threading
import time
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping

from stockp0.http import Transport, TransportTimeout, UrllibTransport
from stockp0.secrets import REDACTOR, Secret

TOSS_ORIGIN = "https://openapi.tossinvest.com"
MAX_COUNT = 200


class TossError(Exception):
    def __init__(self, code: str, status: int | None = None) -> None:
        super().__init__(f"{code}" + (f" status={status}" if status is not None else ""))
        self.code = code
        self.status = status

    @property
    def safe_message(self) -> str:
        return str(self)


@dataclass(frozen=True)
class TossCredentials:
    client_id: Secret
    client_secret: Secret

    @property
    def configured(self) -> bool:
        return bool(self.client_id) and bool(self.client_secret)


def load_toss_credentials(environ: Mapping[str, str] | None = None) -> TossCredentials:
    environ = os.environ if environ is None else environ
    c = TossCredentials(Secret(environ.get("TOSS_CLIENT_ID", "").strip()), Secret(environ.get("TOSS_CLIENT_SECRET", "").strip()))
    REDACTOR.register(c.client_id, c.client_secret)
    return c


@dataclass
class Candle:
    ts: int        # 공급원 표기 시각(epoch 초). 봉의 끝인지 시작인지는 설정 toss_bar_label 로 해석
    o: int
    h: int
    l: int
    c: int
    volume: int


def _num(v: Any) -> int | None:
    try:
        return int(Decimal(str(v)))
    except (InvalidOperation, ValueError, TypeError):
        return None


@dataclass(frozen=True)
class Quote:
    symbol: str
    price: int
    ts: int | None   # 마지막 체결 시각(epoch 초). 오늘 체결이 없으면 None 일 수 있음


PRICE_BATCH = 200  # 현재가 한 번에 받을 수 있는 종목 수(2026-12-18 실측: 201 이상은 거부)


def parse_quote(raw: Mapping[str, Any]) -> Quote | None:
    sym, px = raw.get("symbol"), _num(raw.get("lastPrice"))
    if not sym or not px or px <= 0:
        return None
    ts = None
    if raw.get("timestamp"):
        try:
            ts = int(datetime.fromisoformat(str(raw["timestamp"]).replace("Z", "+00:00")).timestamp())
        except ValueError:
            ts = None
    return Quote(str(sym), px, ts)


def parse_candle(raw: Mapping[str, Any]) -> Candle | None:
    try:
        ts = int(datetime.fromisoformat(str(raw["timestamp"]).replace("Z", "+00:00")).timestamp())
    except (KeyError, ValueError, TypeError):
        return None
    vals = [_num(raw.get(k)) for k in ("openPrice", "highPrice", "lowPrice", "closePrice", "volume")]
    if any(v is None for v in vals):
        return None
    o, h, l, c, v = vals  # type: ignore[misc]
    return Candle(ts, o, h, l, c, v)


@dataclass
class IndexCandle:
    """지수 캔들(값이 소수). 시각 해석은 종목 캔들과 같다."""
    ts: int
    o: float
    h: float
    l: float
    c: float
    volume: int | None


def parse_index_candle(raw: Mapping[str, Any]) -> IndexCandle | None:
    try:
        ts = int(datetime.fromisoformat(str(raw["timestamp"]).replace("Z", "+00:00")).timestamp())
        o, h, l, c = (float(Decimal(str(raw[k]))) for k in ("openPrice", "highPrice", "lowPrice", "closePrice"))
    except (KeyError, ValueError, TypeError, InvalidOperation):
        return None
    return IndexCandle(ts, o, h, l, c, _num(raw.get("volume")))


def before_cursor(ts: float) -> str:
    """과거 방향 조회 커서(이 시각보다 이전 봉만). 토스 nextBefore 와 같은 모양: 2026-11-05T15:14:00.000+09:00"""
    dt = datetime.fromtimestamp(int(ts), tz=timezone(timedelta(hours=9)))
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000+09:00")


INDEX_CODES = ("KOSPI", "KOSDAQ")


class TossRateGate:
    """그룹 하나(차트 조회)의 요청 시작 간격을 지킨다. 스레드 안전."""

    def __init__(self, *, margin: float = 1.5, default_limit: float = 20.0,
                 now: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> None:
        self.margin = max(1.0, margin)
        self.limit = default_limit
        self.interval = self.margin / default_limit
        self.next_at = 0.0
        self.calls = 0
        self.n429 = 0
        self._now, self._sleep = now, sleep
        self._lock = threading.Lock()

    def acquire(self) -> None:
        with self._lock:
            wait = self.next_at - self._now()
            if wait > 0:
                self._sleep(wait)
            self.next_at = max(self.next_at, self._now()) + self.interval
            self.calls += 1

    def observe(self, headers: Mapping[str, str]) -> None:
        h = {k.lower(): v for k, v in headers.items()}

        def f(k: str) -> float | None:
            try:
                return float(h[k])
            except (KeyError, ValueError):
                return None

        lim, rem, reset, retry = f("x-ratelimit-limit"), f("x-ratelimit-remaining"), f("x-ratelimit-reset"), f("retry-after")
        with self._lock:
            if lim and 1 <= lim <= 1000:
                self.limit = lim
                self.interval = self.margin / lim
            block = 0.0
            if rem is not None and rem <= 0 and reset and reset > 0:
                block = reset
            if retry and retry > 0:
                block = max(block, retry)
            if block:
                self.next_at = max(self.next_at, self._now() + block)

    def stats(self) -> dict[str, Any]:
        return {"calls": self.calls, "limit_per_s": self.limit, "interval_ms": round(self.interval * 1000), "rate429": self.n429}


class TossClient:
    def __init__(self, creds: TossCredentials, transport: Transport | None = None, *, gate: TossRateGate | None = None,
                 price_gate: TossRateGate | None = None,
                 wall: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep, timeout_s: float = 10.0,
                 max_attempts: int = 3) -> None:
        if not creds.configured:
            raise TossError("TOSS_CREDENTIALS_MISSING")
        self.creds = creds
        REDACTOR.register(creds.client_id, creds.client_secret)  # 로그·오류에서 가림(생성 경로와 무관하게)
        self.tr = transport or UrllibTransport()
        self.gate = gate or TossRateGate()
        self.price_gate = price_gate or TossRateGate(margin=self.gate.margin, default_limit=15.0, now=self.gate._now, sleep=self.gate._sleep)
        self._wall, self._sleep = wall, sleep
        self.timeout_s = timeout_s
        self.max_attempts = max(1, max_attempts)
        self._token: Secret | None = None
        self._refresh_at = 0.0
        self._tok_lock = threading.Lock()
        self.stats = {"token_issued": 0, "candle_calls": 0, "errors": 0, "retries": 0}

    # ---------------------------------------------------------------- 토큰
    def _issue(self) -> None:
        body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": self.creds.client_id.reveal(),
                                       "client_secret": self.creds.client_secret.reveal()})
        self.gate.acquire()
        try:
            r = self.tr.request("POST", f"{TOSS_ORIGIN}/oauth2/token", {"Content-Type": "application/x-www-form-urlencoded",
                                                                       "Accept": "application/json"}, body, self.timeout_s)
        except (TransportTimeout, OSError) as e:
            raise TossError("TOSS_NETWORK_ERROR") from e
        if r.status != 200 or not isinstance(r.body, dict) or not r.body.get("access_token"):
            raise TossError("TOSS_TOKEN_REJECTED", r.status)
        tok = Secret(str(r.body["access_token"]))
        REDACTOR.register(tok)
        try:
            exp = float(r.body.get("expires_in") or 3600)
        except (TypeError, ValueError):
            exp = 3600.0
        self._token = tok
        self._refresh_at = self._wall() + exp - min(60.0, exp / 10)
        self.stats["token_issued"] += 1

    def _bearer(self, *, force: bool = False) -> str:
        with self._tok_lock:
            if force or self._token is None or self._wall() >= self._refresh_at:
                self._issue()
            assert self._token is not None
            return self._token.reveal()

    # ---------------------------------------------------------------- 공통 GET
    def _get(self, path: str, q: dict[str, str], gate: TossRateGate, stat: str) -> Any:
        url = f"{TOSS_ORIGIN}{path}?{urllib.parse.urlencode(q)}"
        need_reauth = reauthed = False
        code, status = "TOSS_UNAVAILABLE", None
        for attempt in range(self.max_attempts):
            tok = self._bearer(force=need_reauth)
            if need_reauth:
                need_reauth, reauthed = False, True
            gate.acquire()
            self.stats[stat] = self.stats.get(stat, 0) + 1
            try:
                r = self.tr.request("GET", url, {"Authorization": f"Bearer {tok}", "Accept": "application/json"}, None, self.timeout_s)
            except (TransportTimeout, OSError):
                code, status = "TOSS_NETWORK_ERROR", None
            else:
                gate.observe(r.headers or {})
                if r.status == 200:
                    return r.body.get("result") if isinstance(r.body, dict) else None
                status = r.status
                if r.status == 401 and not reauthed:  # 토큰 만료·무효화: 한 번만 다시 발급
                    need_reauth = True
                    continue
                if r.status == 429:
                    gate.n429 += 1
                    code = "TOSS_RATE_LIMITED"
                elif r.status >= 500:
                    code = "TOSS_UNAVAILABLE"
                else:
                    self.stats["errors"] += 1
                    raise TossError("TOSS_AUTH_REJECTED" if r.status in (401, 403) else "TOSS_REQUEST_REJECTED", r.status)
            if attempt + 1 < self.max_attempts:
                self.stats["retries"] += 1
                self._sleep(min(8.0, 1.0 * (2 ** attempt)))
        self.stats["errors"] += 1
        raise TossError(code, status)

    # ---------------------------------------------------------------- 캔들
    def candles(self, symbol: str, *, before: str | None = None, count: int = MAX_COUNT, adjusted: bool = False,
                interval: str = "1m") -> tuple[list[Candle], str | None]:
        """최신순 캔들과 다음(더 과거) 페이지 커서. 커서가 None 이면 더 과거 자료 없음."""
        if not (symbol.isalnum() and len(symbol) <= 12) or interval not in ("1m", "1d") or not 1 <= count <= MAX_COUNT:
            raise TossError("TOSS_BAD_INPUT")
        q = {"symbol": symbol, "interval": interval, "count": str(count), "adjusted": "true" if adjusted else "false"}
        if before:
            q["before"] = before
        res = self._get("/api/v1/candles", q, self.gate, "candle_calls")
        if not isinstance(res, dict) or not isinstance(res.get("candles"), list):
            self.stats["errors"] += 1
            raise TossError("TOSS_INVALID_RESPONSE", 200)
        out = [c for c in (parse_candle(x) for x in res["candles"] if isinstance(x, dict)) if c is not None]
        nb = res.get("nextBefore")
        return out, (str(nb) if nb else None)

    def index_candles(self, code: str, *, before: str | None = None, count: int = MAX_COUNT, interval: str = "1m"
                      ) -> tuple[list[IndexCandle], str | None]:
        """지수(KOSPI·KOSDAQ) 캔들, 최신순. 종목 캔들과 같은 한도 그룹."""
        if code not in INDEX_CODES or interval not in ("1m", "1d") or not 1 <= count <= MAX_COUNT:
            raise TossError("TOSS_BAD_INPUT")
        q = {"interval": interval, "count": str(count)}
        if before:
            q["before"] = before
        res = self._get(f"/api/v1/market-indicators/{code}/candles", q, self.gate, "index_calls")
        if not isinstance(res, dict) or not isinstance(res.get("candles"), list):
            self.stats["errors"] += 1
            raise TossError("TOSS_INVALID_RESPONSE", 200)
        out = [c for c in (parse_index_candle(x) for x in res["candles"] if isinstance(x, dict)) if c is not None]
        nb = res.get("nextBefore")
        return out, (str(nb) if nb else None)

    # ---------------------------------------------------------------- 현재가
    def prices(self, symbols: list[str]) -> list[Quote]:
        """현재가(최대 PRICE_BATCH 종목). 토스는 현재가·시각만 준다(등락률·거래량·거래대금 없음). 한도는 캔들과 따로(실측 초당 15)."""
        if not symbols or len(symbols) > PRICE_BATCH or not all(x.isalnum() and len(x) <= 12 for x in symbols):
            raise TossError("TOSS_BAD_INPUT")
        res = self._get("/api/v1/prices", {"symbols": ",".join(symbols)}, self.price_gate, "price_calls")
        if not isinstance(res, list):
            self.stats["errors"] += 1
            raise TossError("TOSS_INVALID_RESPONSE", 200)
        return [q for q in (parse_quote(x) for x in res if isinstance(x, dict)) if q is not None]
