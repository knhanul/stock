"""실시세(live) 시험용 모의 키움·한투 서버와 모의 WebSocket. 외부 통신 없음.

체결은 종목마다 10초 간격(초 0·10·…·50)으로 발생하고, REST 분봉(ka10080·FHKST03010200)은 같은 체결로 만든 값이라
WebSocket 집계 봉과 정확히 같아야 한다(보정 시험의 기준). 분봉 시각은 '봉 끝' 표기(cntr_tm=시작+1분)로 응답한다.
"""

from __future__ import annotations

import heapq
import json
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

from stockp0.clock import KST, FakeClock
from stockp0.http import FakeTransport, HttpResponse
from stockp0.realtime import ConnectionLost, Received

KOSPI = {"005930": "삼성전자", "000660": "SK하이닉스", "005935": "삼성전자우"}
KOSDAQ = {"123450": "가상바이오", "222220": "가상로봇"}
ALL = {**KOSPI, **KOSDAQ}
THEMES = {"100": ("반도체", ["005930", "000660"]), "200": ("로봇", ["222220", "123450", "999990"])}
TOKEN = "LIVE-FAKE-TOKEN-0001"
KIS_TOKEN = "KIS-FAKE-TOKEN-0001"


def fake_env() -> dict[str, str]:
    return {"KIWOOM_APP_KEY": "fake-kiwoom-key-AAAA", "KIWOOM_SECRET_KEY": "fake-kiwoom-secret-BBBB", "KIWOOM_ENV": "real",
            "KIS_APP_KEY": "fake-kis-key-CCCC", "KIS_APP_SECRET": "fake-kis-secret-DDDD", "KIS_ENV": "real"}


class FakeMarket:
    def __init__(self, clock: FakeClock, date: str) -> None:
        self.clock = clock
        self.date = date
        self.base = int(datetime.strptime(date + " 09:00", "%Y-%m-%d %H:%M").replace(tzinfo=KST).timestamp())
        self.kiwoom_fail: set[str] = set()      # ka10080 실패시킬 종목
        self.kiwoom_missing: dict[str, set[int]] = {}  # ka10080 응답에서 뺄 분
        self.calls: dict[str, int] = {}
        self.ws = FakeWsServer(self)

    # ---- 결정적 체결
    def base_price(self, s: str) -> int:
        return 10_000 + (int(s) % 997) * 10

    def trades(self, s: str, m: int) -> list[tuple[int, int, int]]:
        """(초, 가격, 수량). 15:20~15:29(m 380~388)는 동시호가라 체결 없음."""
        if 380 <= m <= 388 or s not in ALL:
            return []
        p0 = self.base_price(s) + m
        return [(sec, p0 + (sec // 10) % 3 * 5, 10 + (sec // 10)) for sec in range(0, 60, 10)]

    @staticmethod
    def is_sell(sec: int) -> bool:
        return sec in (20, 50)  # 0B FID 15 음수(매도 체결)

    @staticmethod
    def strength(m: int, sec: int) -> float:
        return round(80 + (m % 60) + sec / 100, 2)  # 0B FID 228

    def side(self, s: str, m: int):
        """(매수량, 매도량, 그 분 마지막 체결강도)"""
        t = self.trades(s, m)
        if not t:
            return None
        return (sum(q for sec, _, q in t if not self.is_sell(sec)), sum(q for sec, _, q in t if self.is_sell(sec)), self.strength(m, t[-1][0]))

    def bar(self, s: str, m: int):
        t = self.trades(s, m)
        if not t:
            return None
        ps = [p for _, p, _ in t]
        v = sum(q for _, _, q in t)
        return ps[0], max(ps), min(ps), ps[-1], v, sum(p * q for _, p, q in t)

    def now(self) -> float:
        return self.clock.wall_ns() / 1e9

    def cur_m(self) -> int:
        return int((self.now() - self.base) // 60)

    def label(self, m: int) -> str:
        return datetime.fromtimestamp(self.base + 60 * (m + 1), tz=KST).strftime("%Y%m%d%H%M%S")

    # ---- REST
    def transport(self) -> FakeTransport:
        return FakeTransport(self.handle, on_call=lambda: self.clock.advance(0.01))

    def handle(self, method: str, url: str, headers, body) -> HttpResponse:
        u = urlparse(url)
        api = headers.get("api-id") or headers.get("tr_id") or u.path
        self.calls[api] = self.calls.get(api, 0) + 1
        if u.path == "/oauth2/token":
            return HttpResponse(200, {}, {"token": TOKEN, "expires_dt": "20991231235959", "return_code": 0})
        if u.path == "/oauth2/tokenP":
            return HttpResponse(200, {}, {"access_token": KIS_TOKEN})
        if u.path.startswith("/uapi/"):
            return self._kis_minute(parse_qs(u.query))
        if headers.get("authorization") != f"Bearer {TOKEN}":
            return HttpResponse(200, {}, {"return_code": 3, "return_msg": "토큰 오류[8005]"})
        if api == "ka10099":
            src = KOSPI if body["mrkt_tp"] == "0" else KOSDAQ
            return HttpResponse(200, {}, {"return_code": 0, "list": [
                {"code": s, "name": n, "regDay": "20000101", "lastPrice": f"{self.base_price(s):08d}", "marketCode": body["mrkt_tp"],
                 "marketName": "거래소" if body["mrkt_tp"] == "0" else "코스닥", "state": "정상", "nxtEnable": "Y"} for s, n in src.items()]})
        if api == "ka10032":
            rows = [{"stk_cd": s, "stk_nm": n, "now_rank": str(i + 1), "pred_rank": str(i + 1), "cur_prc": "+1", "flu_rt": "+1.0",
                     "now_trde_qty": "1", "trde_prica": str(1000 - i)} for i, (s, n) in enumerate(ALL.items())]
            return HttpResponse(200, {}, {"return_code": 0, "trde_prica_upper": rows})
        if api == "ka90001":
            return HttpResponse(200, {}, {"return_code": 0, "thema_grp": [
                {"thema_grp_cd": k, "thema_nm": v[0], "stk_num": str(len(v[1]))} for k, v in THEMES.items()]})
        if api == "ka90002":
            return HttpResponse(200, {}, {"return_code": 0, "thema_comp_stk": [{"stk_cd": s} for s in THEMES[body["thema_grp_cd"]][1]]})
        if api == "ka10080":
            s = body["stk_cd"].split("_")[0]
            if s in self.kiwoom_fail:
                return HttpResponse(500, {}, {"return_code": 9, "return_msg": "모의 장애"})
            rows = []
            for m in range(min(self.cur_m(), 390) - 1, -1, -1):
                b = self.bar(s, m)
                if b is None or m in self.kiwoom_missing.get(s, set()):
                    continue
                o, h, l, c, v, _ = b
                rows.append({"cur_prc": f"-{c}", "open_pric": f"+{o}", "high_pric": f"+{h}", "low_pric": f"+{l}", "trde_qty": str(v),
                             "cntr_tm": self.label(m)})
            return HttpResponse(200, {}, {"return_code": 0, "stk_min_pole_chart_qry": rows})
        if api == "ka20005":
            rows = [{"cur_prc": str(250000 + m * 10), "trde_qty": "1", "cntr_tm": self.label(m)}
                    for m in range(min(self.cur_m(), 390) - 1, -1, -1) if not 380 <= m <= 388]
            return HttpResponse(200, {}, {"return_code": 0, "inds_min_pole_qry": rows})
        return HttpResponse(200, {}, {"return_code": 2, "return_msg": f"모의 미지원 {api}"})

    def _kis_minute(self, q: dict[str, list[str]]) -> HttpResponse:
        s = q["FID_INPUT_ISCD"][0]
        hh = q["FID_INPUT_HOUR_1"][0]
        end_m = (int(hh[:2]) - 9) * 60 + int(hh[2:4]) - 1  # 봉 끝 표기 → 그 봉의 분
        rows = []
        for m in range(min(end_m, self.cur_m() - 1), max(-1, end_m - 30), -1):
            b = self.bar(s, m)
            if b is None:
                continue
            o, h, l, c, v, _ = b
            lab = self.label(m)
            rows.append({"stck_bsop_date": lab[:8], "stck_cntg_hour": lab[8:], "stck_oprc": str(o), "stck_hgpr": str(h),
                         "stck_lwpr": str(l), "stck_prpr": str(c), "cntg_vol": str(v)})
        return HttpResponse(200, {}, {"rt_cd": "0", "output2": rows})


class FakeWsServer:
    def __init__(self, market: FakeMarket) -> None:
        self.m = market
        self.connects = 0
        self.fail_connects = 0          # 다음 접속 시도 중 실패시킬 횟수
        self.drop_at: list[float] = []  # 이 벽시계 시각에 연결을 끊는다
        self.fail_on_reconnect = 0      # 끊긴 뒤 재접속 시도 중 실패시킬 횟수
        self.conns: list[FakeWsConn] = []

    def connect(self, url: str) -> "FakeWsConn":
        self.connects += 1
        if self.fail_connects > 0:
            self.fail_connects -= 1
            self.m.clock.advance(0.2)
            raise ConnectionLost("모의: 접속 거부")
        c = FakeWsConn(self)
        self.conns.append(c)
        return c


class FakeWsConn:
    def __init__(self, server: FakeWsServer) -> None:
        self.s = server
        self.m = server.m
        self.clock = server.m.clock
        self.heap: list = []
        self.n = 0
        self.closed = False
        self.registered: set[str] = set()

    def _push(self, wall: float, text: str) -> None:
        self.n += 1
        heapq.heappush(self.heap, (wall, self.n, text))

    def send(self, text: str) -> None:
        if self.closed:
            raise ConnectionLost("closed")
        msg = json.loads(text)
        now = self.m.now()
        if msg["trnm"] == "LOGIN":
            ok = msg.get("token") == TOKEN
            self._push(now + 0.01, json.dumps({"trnm": "LOGIN", "return_code": 0 if ok else 1}))
        elif msg["trnm"] == "REG":
            items = [i.split("_")[0] for d in msg["data"] for i in d["item"]]
            self._push(now + 0.01, json.dumps({"trnm": "REG", "return_code": 0}))
            for s in items:
                if s in self.registered:
                    continue
                self.registered.add(s)
                self._schedule_from(s, now + 0.02)
        elif msg["trnm"] == "REMOVE":
            self._push(now + 0.01, json.dumps({"trnm": "REMOVE", "return_code": 0}))

    def _schedule_from(self, s: str, t: float) -> None:
        # t 이후 첫 체결부터 장 마감까지 예약(분 단위로 펼침)
        m0 = max(0, int((t - self.m.base) // 60))
        for m in range(m0, 390):
            for sec, p, q in self.m.trades(s, m):
                at = self.m.base + 60 * m + sec + 0.05
                if at >= t:
                    hhmmss = datetime.fromtimestamp(self.m.base + 60 * m + sec, tz=KST).strftime("%H%M%S")
                    self._push(at, json.dumps({"trnm": "REAL", "data": [{"type": "0B", "item": s,
                                                                          "values": {"20": hhmmss, "10": f"+{p}", "15": f"{'-' if self.m.is_sell(sec) else '+'}{q}",
                                                                                     "228": f"{self.m.strength(m, sec):.2f}"}}]}))

    def recv(self, timeout_s: float):
        if self.closed:
            raise ConnectionLost("closed")
        now = self.m.now()
        deadline = now + timeout_s
        drop = [d for d in self.s.drop_at if now <= d <= deadline]
        nxt = self.heap[0][0] if self.heap else None
        if drop and (nxt is None or drop[0] <= nxt):
            self.clock.advance(max(0.0, drop[0] - now))
            self.s.drop_at.remove(drop[0])
            self.s.fail_connects = self.s.fail_on_reconnect
            self.closed = True
            raise ConnectionLost("모의: 연결 끊김")
        if nxt is None or nxt > deadline:
            self.clock.advance(max(0.0, deadline - now))
            return None
        if nxt > now:
            self.clock.advance(nxt - now)
        wall, _, text = heapq.heappop(self.heap)
        return Received(text, int(wall * 1e9), self.clock.mono_ns())

    def close(self) -> None:
        self.closed = True


def make_clock(date: str, hhmm: str) -> FakeClock:
    c = FakeClock()
    h, mi = map(int, hhmm.split(":")[:2])
    y, mo, d = map(int, date.split("-"))
    c.set_kst(datetime(y, mo, d, h, mi, tzinfo=KST))
    return c


def make_source(settings, market: FakeMarket):
    from stockp0.config import load_credentials
    from stockp0.providers.kis import KisRest
    from stockp0.providers.kiwoom import KiwoomRest
    from stockp0.ratelimit import RateLimiter

    from stockapp.live.source import LiveSource

    env = fake_env()
    tr = market.transport()
    clk = market.clock
    kw = KiwoomRest(load_credentials("kiwoom", env), tr, clk, base_url="https://kiwoom.fake.invalid",
                    limiter=RateLimiter(clk, 0.0, max_calls=1000, window_s=1.0, max_wait_s=1.0))
    kis = KisRest(load_credentials("kis", env), tr, clk, base_url="https://kis.fake.invalid",
                  limiter=RateLimiter(clk, 0.0, max_calls=1000, window_s=1.0, max_wait_s=1.0))
    return LiveSource(settings, kiwoom=kw, kis=kis, clock=clk, ws_connect=market.ws.connect)
