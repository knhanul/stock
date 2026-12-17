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
    ack_never: bool = False             # 구독 승인 응답이 오지 않음
    same_second_trades: bool = False    # 같은 초·같은 가격·같은 수량 체결 2건
    ranking_script: list[list[str]] | None = None  # 폴링 회차별 순위 상위 종목(테스트용)
    marker_price: int | None = None     # 유출 검사용 표식 가격
    rate_multiplier: float = 1.0        # 1A 부하 시험용 체결·호가 발생 배수(기본 1.0이면 0차와 동일)
    burst: tuple[float, float, float] | None = None  # (1B) 순간 폭주: (시작 초, 지속 초, 추가 배수). None이면 기존과 동일


class SyntheticMarket:
    def __init__(self, clock: FakeClock, scenario: Scenario, seed: int = 7) -> None:
        self.clock = clock
        self.sc = scenario
        self.rng = random.Random(seed)
        self.t0 = clock.mono_ns()
        self.base_price = {s: 5_000 + 1_000 * i for i, s in enumerate(SYMBOLS)}
        self.base_value = {s: 50_000 - 3_000 * i for i, s in enumerate(SYMBOLS)}  # 백만원
        self.rest_calls: dict[str, int] = {}

    def rate_at(self, at_mono: int) -> float:
        """발생 배수. burst가 없으면 rate_multiplier 그대로(0차·1A와 동일)."""
        b = self.sc.burst
        if b is None:
            return self.sc.rate_multiplier
        t = (at_mono - self.t0) / 1e9
        return self.sc.rate_multiplier * (b[2] if b[0] <= t < b[0] + b[1] else 1.0)

    # ----- 시세 모형 -----
    def elapsed_s(self) -> float:
        return (self.clock.mono_ns() - self.t0) / 1e9

    def bucket(self) -> int:
        return int(self.elapsed_s() // self.sc.ranking_change_every_s)

    def trade_value(self, s: str) -> int:
        b = self.bucket()
        # 종목별 고정 증가 속도 + 구간별 작은 흔들림 → 순위가 천천히 바뀌고 가끔 교차한다.
        rate = random.Random(_h(s, "growth")).randint(500, 3_500)
        noise = random.Random(_h(s, b)).randint(0, 1_500)
        return self.base_value[s] + b * rate + noise

    def change_rate(self, s: str) -> float:
        r = random.Random(_h(s, self.bucket(), "rate"))
        return round(r.uniform(-3, 9), 2)

    def price(self, s: str) -> int:
        if self.sc.marker_price is not None:
            return self.sc.marker_price + SYMBOLS.index(s)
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
        if self.sc.ranking_script:
            if not page2:
                self.rank_polls = getattr(self, "rank_polls", 0) + 1
            top = self.sc.ranking_script[min(getattr(self, "rank_polls", 1), len(self.sc.ranking_script)) - 1]
            ranked = list(top) + [x for x in ranked if x not in top]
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
        self.script: dict[str, list[tuple[str, float]]] | None = None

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
    """가짜 연결. 각 메시지는 '예정 도착 시각'을 갖고, recv는 Received(도착 시각)로 돌려준다.

    주 스레드가 REST 조회로 시계를 앞당긴 동안 도착했어야 할 메시지는 원래 도착 시각 그대로 전달된다.
    """

    PING_EVERY_S = 60.0

    def __init__(self, server: SyntheticKiwoomWs) -> None:
        self.s = server
        self.m = server.m
        self.clock = server.m.clock
        self.heap: list[tuple[int, int, str, str, str]] = []  # (도착 mono, 순번, 종류, 종목, 미리 만든 메시지)
        self._tb = 0
        self.registered: list[str] = []
        self.trade_count: dict[str, int] = {}
        self.last_trade_time: dict[str, str] = {}
        self.closed = False
        self.next_ping = self.clock.mono_ns() + int(self.PING_EVERY_S * 1e9)
        self.sent_from_client: list[str] = []
        self.script = server.script  # 테스트용: 종목별 고정 도착 일정

    def _push(self, at_mono: int, kind: str, sym: str, msg: str = "") -> None:
        self._tb += 1
        heapq.heappush(self.heap, (at_mono, self._tb, kind, sym, msg))

    def _wall_at(self, mono: int) -> int:
        return self.clock.wall_ns() - (self.clock.mono_ns() - mono)

    def send(self, text: str) -> None:
        if self.closed:
            raise ConnectionLost("closed")
        self.sent_from_client.append(text)
        msg = json.loads(text) if text.strip().startswith("{") else {"trnm": text}
        trnm = str(msg.get("trnm", "")).upper()
        now = self.clock.mono_ns()
        ack_at = now + int(self.m.sc.ws_ack_delay_s * 1e9)
        if trnm == "LOGIN":
            ok = str(msg.get("token", "")).startswith("SYNTHETIC-TOKEN")
            self._push(ack_at, "ctl", "", json.dumps({"trnm": "LOGIN", "return_code": 0 if ok else 1, "return_msg": "" if ok else "토큰 오류"}))
        elif trnm == "REG":
            items = [i.split("_")[0] for d in msg.get("data", []) for i in d.get("item", [])]
            rejected = [i for i in items if i in self.m.sc.reject_symbols]
            if rejected:
                self._push(ack_at, "ctl", "", json.dumps({"trnm": "REG", "return_code": 1, "return_msg": f"합성: 등록 거절 {rejected}"}))
                return
            if self.m.sc.ack_never:
                return  # 승인 응답이 오지 않는 서버
            self._push(ack_at, "ctl", "", json.dumps({"trnm": "REG", "return_code": 0, "return_msg": ""}))
            for sym in items:
                if sym in self.registered:
                    continue
                self.registered.append(sym)
                if sym == self.m.sc.silent_symbol:
                    continue
                if self.script and sym in self.script:
                    for kind, offset_s in self.script[sym]:
                        self._push(ack_at + int(offset_s * 1e9), kind, sym)
                    continue
                rng = random.Random(_h(sym))
                self._push(ack_at + int((0.3 + rng.random() * 2.0) / self.m.sc.rate_multiplier * 1e9), "trade", sym)
                self._push(ack_at + int((0.1 + rng.random() * 0.5) / self.m.sc.rate_multiplier * 1e9), "quote", sym)
            if self.m.sc.stale_prev_day and items:
                self._push(ack_at + 1, "stale", items[0])
        elif trnm == "REMOVE":
            items = [i.split("_")[0] for d in msg.get("data", []) for i in d.get("item", [])]
            self.registered = [r for r in self.registered if r not in items]
            # 해제된 종목의 예약 이벤트는 버린다(재등록 시 이전 회차 이벤트가 섞이지 않도록)
            self.heap = [h for h in self.heap if h[3] not in items]
            heapq.heapify(self.heap)
            self._push(ack_at, "ctl", "", json.dumps({"trnm": "REMOVE", "return_code": 0, "return_msg": ""}))

    def _trade_msg(self, sym: str, hhmmss: str, price: int, qty: int) -> str:
        return json.dumps({"trnm": "REAL", "data": [{"type": "0B", "name": "주식체결", "item": sym,
                                                     "values": {"20": hhmmss, "10": f"+{price}", "15": f"+{qty}", "290": "2", "9081": "1"}}]})

    def _quote_msg(self, sym: str, hhmmss: str, price: int) -> str:
        return json.dumps({"trnm": "REAL", "data": [{"type": "0D", "name": "주식호가잔량", "item": sym,
                                                     "values": {"21": hhmmss, "41": f"+{price + 5}", "51": f"+{price}"}}]})

    def _hhmmss(self, at_mono: int) -> str:
        wall = self._wall_at(at_mono) - 50_000_000  # 공급원 발생은 도착보다 50ms 앞선다고 가정(합성)
        return datetime.fromtimestamp(wall / 1e9, tz=KST).strftime("%H%M%S")

    def recv(self, timeout_s: float):
        from .realtime import Received

        if self.closed:
            raise ConnectionLost("closed")
        now = self.clock.mono_ns()
        deadline = now + int(timeout_s * 1e9)
        nxt = self.heap[0][0] if self.heap else None
        at = min(x for x in (nxt, self.next_ping) if x is not None)
        d = self.m.sc.disconnect_at_s
        if d is not None and not self.s.disconnected_once and self.s.first_open_mono is not None:
            dis_at = self.s.first_open_mono + int(d * 1e9)
            if dis_at <= deadline and dis_at <= at:
                if dis_at > now:
                    self.clock.advance((dis_at - now) / 1e9)
                self.s.disconnected_once = True
                self.closed = True
                raise ConnectionLost("합성: 연결 끊김")
        if at > deadline:
            self.clock.advance(max(0.0, (deadline - now) / 1e9))
            return None
        if at > now:
            self.clock.advance((at - now) / 1e9)
        if at == self.next_ping and (nxt is None or self.next_ping <= nxt):
            self.next_ping += int(self.PING_EVERY_S * 1e9)
            return Received(json.dumps({"trnm": "PING"}), self._wall_at(at), at)
        _, _, kind, sym, pre = heapq.heappop(self.heap)
        rec = lambda text: Received(text, self._wall_at(at), at)  # noqa: E731
        if kind == "ctl":
            return rec(pre)
        if sym not in self.registered:
            return self.recv(max(0.0, (deadline - self.clock.mono_ns()) / 1e9))
        if kind == "stale":
            return rec(self._trade_msg(sym, "153000", 9999, 1))
        if kind == "dup":
            return rec(pre)
        scripted = bool(self.script and sym in self.script)
        rng = random.Random(_h(sym, self.trade_count.get(sym, 0), kind))
        if kind == "quote":
            if not scripted:
                self._push(at + int((0.5 + rng.random()) / self.m.rate_at(at) * 1e9), "quote", sym)
            return rec(self._quote_msg(sym, self._hhmmss(at), self.m.price(sym)))
        n = self.trade_count[sym] = self.trade_count.get(sym, 0) + 1
        if not scripted:
            self._push(at + int((0.4 + rng.random() * 2.5) / self.m.rate_at(at) * 1e9), "trade", sym)
        hhmmss = self._hhmmss(at)
        prev_time = self.last_trade_time.get(sym)
        price, qty = self.m.price(sym), 10 + n
        first = self.registered and sym == self.registered[0]
        if self.m.sc.out_of_order and first and n == 5:
            prev = self.last_trade_time.get(sym, hhmmss)
            hhmmss = (datetime.strptime(prev, "%H%M%S") - timedelta(seconds=2)).strftime("%H%M%S")
        else:
            self.last_trade_time[sym] = hhmmss
        if self.m.sc.same_second_trades and first and n == 2:
            qty = 10 + 1  # 직전 체결과 같은 초·같은 가격·같은 수량(별개 체결일 수 있음)
            hhmmss = prev_time or hhmmss
            self.last_trade_time[sym] = hhmmss
        msg = self._trade_msg(sym, hhmmss, price, qty)
        if self.m.sc.duplicate_trade and first and n == 3:
            self._push(at + 5_000_000, "dup", sym, msg)  # 같은 체결 메시지를 5ms 뒤 한 번 더
        return rec(msg)

    def close(self) -> None:
        self.closed = True
