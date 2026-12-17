"""합성 시장과 키움 형식 가짜 서버.

실제 클라이언트 코드(KiwoomRest, KiwoomWsProtocol, RealtimeSession)를 그대로 통과시키기 위해
키움 명세의 요청·응답 '형식'을 흉내 낸다. 종목코드(9000xx)·종목명·테마·가격은 모두 가상이다.
합성 결과는 실측치가 아니며 origin=synthetic으로만 기록한다.
"""

from __future__ import annotations

import heapq
import json
import random
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Mapping
from urllib.parse import urlparse

from .clock import KST, FakeClock
from .http import FakeTransport, HttpResponse
from .realtime import ConnectionLost

SYMBOLS = [f"9000{i:02d}" for i in range(1, 13)]
NAMES = {s: f"합성종목{i:02d}" for i, s in enumerate(SYMBOLS, 1)}
THEMES = {
    "S01": ("합성테마-가", SYMBOLS[0:6]),
    "S02": ("합성테마-나", SYMBOLS[3:9]),   # 900004~900006은 두 테마에 동시 소속
    "S03": ("합성테마-다", SYMBOLS[8:12]),
}


def _h(*parts: object) -> int:
    """프로세스마다 달라지는 내장 해시 대신 쓰는 안정 해시 (결정적 합성)."""
    return zlib.crc32(repr(parts).encode("utf-8"))


@dataclass
class Scenario:
    name: str = "baseline"
    duplicate_trade: bool = False
    out_of_order: bool = False
    stale_prev_day: bool = False
    silent_symbol: str | None = None
    disconnect_at_s: float | None = None
    reconnect_fail_times: int = 0
    outage: bool = False
    reject_symbols: set[str] = field(default_factory=set)
    rate_limit_first_n: int = 0
    ranking_change_every_s: float = 10.0
    rest_rtt_s: float = 0.040
    ws_ack_delay_s: float = 0.020
    theme_member_partial: bool = False  # 테마 구성 조회가 한 페이지만 오고 끊기는 상황


class SyntheticMarket:
    def __init__(self, clock: FakeClock, scenario: Scenario, seed: int = 7) -> None:
        self.clock = clock
        self.sc = scenario
        self.rng = random.Random(seed)
        self.t0 = clock.mono_ns()
        self.base_price = {s: 5_000 + 1_000 * i for i, s in enumerate(SYMBOLS)}
        self.base_value = {s: 50_000 - 3_000 * i for i, s in enumerate(SYMBOLS)}  # 백만원
        self.rest_calls: dict[str, int] = {}

    # ----- 시세 모형 -----
    def elapsed_s(self) -> float:
        return (self.clock.mono_ns() - self.t0) / 1e9

    def bucket(self) -> int:
        return int(self.elapsed_s() // self.sc.ranking_change_every_s)

    def trade_value(self, s: str) -> int:
        b = self.bucket()
        r = random.Random(_h(s, b))
        return self.base_value[s] + b * r.randint(0, 4_000)

    def change_rate(self, s: str) -> float:
        r = random.Random(_h(s, self.bucket(), "rate"))
        return round(r.uniform(-3, 9), 2)

    def price(self, s: str) -> int:
        return int(self.base_price[s] * (1 + self.change_rate(s) / 100))

    def kst_now(self) -> datetime:
        return datetime.fromtimestamp(self.clock.wall_ns() / 1e9, tz=KST)

    # ----- REST -----
    def transport(self) -> FakeTransport:
        return FakeTransport(self.handle, on_call=lambda: self.clock.advance(self.sc.rest_rtt_s))

    def handle(self, method: str, url: str, headers: Mapping[str, str], body: Any) -> HttpResponse:
        path = urlparse(url).path
        api_id = headers.get("api-id", "")
        self.rest_calls[api_id] = self.rest_calls.get(api_id, 0) + 1
        if path == "/oauth2/token":
            exp = (self.kst_now() + timedelta(hours=24)).strftime("%Y%m%d%H%M%S")
            return HttpResponse(200, {}, {"expires_dt": exp, "token_type": "bearer", "token": "SYNTHETIC-TOKEN-0001", "return_code": 0, "return_msg": "정상"})
        if not str(headers.get("authorization", "")).startswith("Bearer SYNTHETIC-TOKEN"):
            return HttpResponse(200, {}, {"return_code": 3, "return_msg": "Token이 유효하지 않습니다[8005]"})
        if api_id == "ka10032":
            if self.rest_calls[api_id] <= self.sc.rate_limit_first_n:
                return HttpResponse(200, {}, {"return_code": 5, "return_msg": "허용된 API 요청 개수를 초과하였습니다[1700]"})
            return self._ranking(headers)
        if api_id == "ka90001":
            return self._theme_groups(body)
        if api_id == "ka90002":
            return self._theme_members(body, headers)
        if api_id == "ka10080":
            return self._minute(body)
        return HttpResponse(200, {}, {"return_code": 2, "return_msg": f"합성 서버 미지원 api-id={api_id}"})

    def _ranking(self, headers: Mapping[str, str]) -> HttpResponse:
        ranked = sorted(SYMBOLS, key=lambda s: -self.trade_value(s))
        page2 = headers.get("cont-yn") == "Y"
        part = ranked[6:] if page2 else ranked[:6]
        offset = 6 if page2 else 0
        rows = [
            {
                "stk_cd": s, "now_rank": str(offset + i + 1), "pred_rank": str(SYMBOLS.index(s) + 1), "stk_nm": NAMES[s],
                "cur_prc": f"+{self.price(s)}", "flu_rt": f"{self.change_rate(s):+.2f}", "now_trde_qty": str(self.trade_value(s) * 10),
                "trde_prica": str(self.trade_value(s)),
            }
            for i, s in enumerate(part)
        ]
        h = {} if page2 else {"cont-yn": "Y", "next-key": "SYN-P2"}
        return HttpResponse(200, h, {"trde_prica_upper": rows, "return_code": 0, "return_msg": "정상"})

    def _theme_groups(self, body: dict[str, Any]) -> HttpResponse:
        items = THEMES.items()
        if body.get("qry_tp") == "2":
            items = [(k, v) for k, v in THEMES.items() if body.get("stk_cd") in v[1]]
        rows = []
        for k, (name, members) in items:
            up = sum(1 for s in members if self.change_rate(s) > 0)
            rows.append({"thema_grp_cd": k, "thema_nm": name, "stk_num": str(len(members)), "rising_stk_num": str(up),
                         "fall_stk_num": str(len(members) - up), "main_stk": NAMES[members[0]]})
        return HttpResponse(200, {}, {"thema_grp": rows, "return_code": 0, "return_msg": "정상"})

    def _theme_members(self, body: dict[str, Any], headers: Mapping[str, str]) -> HttpResponse:
        members = THEMES.get(str(body.get("thema_grp_cd")), ("", []))[1]
        if self.sc.theme_member_partial:
            members = members[:3]
            h = {"cont-yn": "Y", "next-key": "SYN-T2"}  # 다음 페이지가 남았지만 도구가 max_pages에서 멈춤
        else:
            h = {}
        rows = [{"stk_cd": s, "stk_nm": NAMES[s], "cur_prc": f"+{self.price(s)}", "flu_rt": f"{self.change_rate(s):+.2f}",
                 "acc_trde_qty": str(self.trade_value(s) * 10)} for s in members]
        return HttpResponse(200, h, {"thema_comp_stk": rows, "return_code": 0, "return_msg": "정상"})

    def _minute(self, body: dict[str, Any]) -> HttpResponse:
        s = str(body.get("stk_cd", "")).split("_")[0]
        now = self.kst_now().replace(second=0, microsecond=0)
        rows = []
        for i in range(30):
            t = now - timedelta(minutes=i + 1)
            p = self.base_price.get(s, 10_000) + (i % 7) * 10
            rows.append({"cur_prc": f"+{p}", "trde_qty": str(1000 + i), "cntr_tm": t.strftime("%Y%m%d%H%M%S"),
                         "open_pric": f"+{p - 10}", "high_pric": f"+{p + 20}", "low_pric": f"+{p - 20}"})
        return HttpResponse(200, {}, {"stk_cd": s, "stk_min_pole_chart_qry": rows, "return_code": 0, "return_msg": "정상"})

    # ----- WebSocket -----
    def ws_server(self) -> "SyntheticKiwoomWs":
        return SyntheticKiwoomWs(self)


class SyntheticKiwoomWs:
    def __init__(self, market: SyntheticMarket) -> None:
        self.m = market
        self.connects = 0
        self.failures_left = market.sc.reconnect_fail_times
        self.first_open_mono: int | None = None
        self.disconnected_once = False
        self.connections: list[_SynConn] = []

    def connect(self) -> "_SynConn":
        self.connects += 1
        if self.disconnected_once:
            if self.m.sc.outage or self.failures_left > 0:
                self.failures_left -= 1
                self.m.clock.advance(0.5)
                raise ConnectionLost("합성: 재접속 거부")
        if self.first_open_mono is None:
            self.first_open_mono = self.m.clock.mono_ns()
        c = _SynConn(self)
        self.connections.append(c)
        return c


class _SynConn:
    PING_EVERY_S = 60.0

    def __init__(self, server: SyntheticKiwoomWs) -> None:
        self.s = server
        self.m = server.m
        self.clock = server.m.clock
        self.outbox: list[str] = []
        self.registered: list[str] = []
        self.heap: list[tuple[int, int, str, str]] = []  # (mono, tiebreak, kind, symbol)
        self._tb = 0
        self.trade_count: dict[str, int] = {}
        self.last_trade_time: dict[str, str] = {}
        self.closed = False
        self.next_ping = self.clock.mono_ns() + int(self.PING_EVERY_S * 1e9)
        self.sent_from_client: list[str] = []

    def _push(self, at_mono: int, kind: str, sym: str) -> None:
        self._tb += 1
        heapq.heappush(self.heap, (at_mono, self._tb, kind, sym))

    def send(self, text: str) -> None:
        if self.closed:
            raise ConnectionLost("closed")
        self.sent_from_client.append(text)
        msg = json.loads(text) if text.strip().startswith("{") else {"trnm": text}
        trnm = str(msg.get("trnm", "")).upper()
        if trnm == "LOGIN":
            ok = str(msg.get("token", "")).startswith("SYNTHETIC-TOKEN")
            self.outbox.append(json.dumps({"trnm": "LOGIN", "return_code": 0 if ok else 1, "return_msg": "" if ok else "토큰 오류"}))
        elif trnm == "REG":
            items = [i.split("_")[0] for d in msg.get("data", []) for i in d.get("item", [])]
            rejected = [i for i in items if i in self.m.sc.reject_symbols]
            if rejected:
                self.outbox.append(json.dumps({"trnm": "REG", "return_code": 1, "return_msg": f"합성: 등록 거절 {rejected}"}))
                return
            self.outbox.append(json.dumps({"trnm": "REG", "return_code": 0, "return_msg": ""}))
            now = self.clock.mono_ns()
            for i, sym in enumerate(items):
                if sym in self.registered:
                    continue
                self.registered.append(sym)
                if sym == self.m.sc.silent_symbol:
                    continue
                rng = random.Random(_h(sym))
                self._push(now + int((0.3 + rng.random() * 2.0) * 1e9), "trade", sym)
                self._push(now + int((0.1 + rng.random() * 0.5) * 1e9), "quote", sym)
            if self.m.sc.stale_prev_day and items:
                self.outbox.append(self._trade_msg(items[0], "153000", 9999, 1))
        elif trnm == "REMOVE":
            items = [i.split("_")[0] for d in msg.get("data", []) for i in d.get("item", [])]
            self.registered = [r for r in self.registered if r not in items]
            self.outbox.append(json.dumps({"trnm": "REMOVE", "return_code": 0, "return_msg": ""}))
        # PING 응답은 무시

    def _trade_msg(self, sym: str, hhmmss: str, price: int, qty: int) -> str:
        return json.dumps({"trnm": "REAL", "data": [{"type": "0B", "name": "주식체결", "item": sym,
                                                     "values": {"20": hhmmss, "10": f"+{price}", "15": f"+{qty}", "290": "2", "9081": "1"}}]})

    def _quote_msg(self, sym: str, hhmmss: str, price: int) -> str:
        return json.dumps({"trnm": "REAL", "data": [{"type": "0D", "name": "주식호가잔량", "item": sym,
                                                     "values": {"21": hhmmss, "41": f"+{price + 5}", "51": f"+{price}"}}]})

    def _hhmmss(self) -> str:
        wall = self.clock.wall_ns() - 50_000_000  # 공급원 발생은 수신보다 50ms 앞선다고 가정(합성)
        return datetime.fromtimestamp(wall / 1e9, tz=KST).strftime("%H%M%S")

    def _disconnect_due(self, at_mono: int) -> bool:
        d = self.m.sc.disconnect_at_s
        if d is None or self.s.disconnected_once or self.s.first_open_mono is None:
            return False
        return at_mono >= self.s.first_open_mono + int(d * 1e9)

    def recv(self, timeout_s: float) -> str | None:
        if self.closed:
            raise ConnectionLost("closed")
        if self.outbox:
            self.clock.advance(self.m.sc.ws_ack_delay_s)
            return self.outbox.pop(0)
        deadline = self.clock.mono_ns() + int(timeout_s * 1e9)
        nxt = self.heap[0][0] if self.heap else None
        candidates = [x for x in (nxt, self.next_ping) if x is not None]
        at = min(candidates) if candidates else None
        if self.m.sc.disconnect_at_s is not None and not self.s.disconnected_once and self.s.first_open_mono is not None:
            dis_at = self.s.first_open_mono + int(self.m.sc.disconnect_at_s * 1e9)
            if dis_at <= deadline and (at is None or dis_at <= at):
                self.clock.advance(max(0, dis_at - self.clock.mono_ns()) / 1e9)
                self.s.disconnected_once = True
                self.closed = True
                raise ConnectionLost("합성: 연결 끊김")
        if at is None or at > deadline:
            self.clock.advance(max(0.0, (deadline - self.clock.mono_ns()) / 1e9))
            return None
        self.clock.advance((at - self.clock.mono_ns()) / 1e9)
        if at == self.next_ping and (nxt is None or self.next_ping <= nxt):
            self.next_ping += int(self.PING_EVERY_S * 1e9)
            return json.dumps({"trnm": "PING"})
        _, _, kind, sym = heapq.heappop(self.heap)
        if sym not in self.registered:
            return self.recv(max(0.0, (deadline - self.clock.mono_ns()) / 1e9))
        rng = random.Random(_h(sym, self.trade_count.get(sym, 0)))
        if kind == "quote":
            self._push(self.clock.mono_ns() + int((0.5 + rng.random()) * 1e9), "quote", sym)
            return self._quote_msg(sym, self._hhmmss(), self.m.price(sym))
        n = self.trade_count[sym] = self.trade_count.get(sym, 0) + 1
        self._push(self.clock.mono_ns() + int((0.4 + rng.random() * 2.5) * 1e9), "trade", sym)
        hhmmss = self._hhmmss()
        price, qty = self.m.price(sym), 10 + n
        first = self.registered and sym == self.registered[0]
        if self.m.sc.out_of_order and first and n == 5:
            prev = self.last_trade_time.get(sym, hhmmss)
            dt = datetime.strptime(prev, "%H%M%S") - timedelta(seconds=2)
            hhmmss = dt.strftime("%H%M%S")
        else:
            self.last_trade_time[sym] = hhmmss
        msg = self._trade_msg(sym, hhmmss, price, qty)
        if self.m.sc.duplicate_trade and first and n == 3:
            self.outbox.append(msg)  # 완전히 같은 체결 메시지를 한 번 더 보낸다
        return msg

    def close(self) -> None:
        self.closed = True
