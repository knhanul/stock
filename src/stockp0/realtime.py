"""실시간 WebSocket 세션: 로그인, 구독·해제, 끊김 감지, 재접속·재구독, 정상 종료.

- 연결 객체는 수신 시각을 도착 순간에 찍어 Received로 넘길 수 있다(실서버: 수신 스레드).
  그래서 주 스레드가 REST 조회를 하는 동안 도착한 메시지도 실제 도착 시각으로 기록된다.
- 구독 기록(SubscriptionRecord)은 편입 회차마다 새로 만든다. 해제하면 세션에서 빠지고,
  재편입 시 새 기록을 만들기 때문에 이전 회차 이벤트를 새 회차의 첫 체결로 재사용하지 않는다.
- 재접속 시에는 기존 기록 객체를 유지한 채 재구독 승인 시각만 추가한다.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from .clock import Clock
from .models import MarketEvent
from .quality import EventQuality
from .ratelimit import RetryPolicy

log = logging.getLogger("stockp0.realtime")


class ConnectionLost(Exception):
    pass


@dataclass
class Received:
    text: str
    wall_ns: int
    mono_ns: int
    perf_ns: int | None = None  # 진단 모드에서만 기록(time.perf_counter_ns)


class WsConnection(Protocol):
    def send(self, text: str) -> None: ...
    def recv(self, timeout_s: float) -> "str | Received | None": ...
    def close(self) -> None: ...


class WsProtocol(Protocol):
    provider: str
    def login_packet(self) -> str | None: ...
    def subscribe_packets(self, symbols: list[str]) -> list[str]: ...
    def unsubscribe_packets(self, symbols: list[str]) -> list[str]: ...
    def classify(self, raw: str) -> tuple[str, Any]: ...
    def parse_data(self, msg: Any, recv_wall_ns: int, recv_mono_ns: int, next_seq: Callable[[], int]) -> list[MarketEvent]: ...


@dataclass
class SubscriptionRecord:
    symbol: str
    already_subscribed: bool
    requested_mono_ns: int
    acked_mono_ns: int | None = None
    status: str = "pending"  # pending | ok | rejected | timeout | removed
    reject_reason: str | None = None
    first_trade_mono_ns: int | None = None
    first_quote_mono_ns: int | None = None
    removed_mono_ns: int | None = None
    reacked_mono_ns: list[int] = field(default_factory=list)  # 재접속 후 재구독 승인 시각
    trades: int = 0
    quotes: int = 0

    @staticmethod
    def ms(a: int | None, b: int | None) -> float | None:
        return None if a is None or b is None else round((b - a) / 1e6, 3)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "already_subscribed": self.already_subscribed,
            "status": self.status,
            "reject_reason": self.reject_reason,
            "request_to_ack_ms": self.ms(self.requested_mono_ns, self.acked_mono_ns),
            "ack_to_first_trade_ms": self.ms(self.acked_mono_ns, self.first_trade_mono_ns),
            "ack_to_first_quote_ms": self.ms(self.acked_mono_ns, self.first_quote_mono_ns),
            "trades": self.trades,
            "quotes": self.quotes,
            "resubscribed": len(self.reacked_mono_ns),
        }


@dataclass
class ReconnectRecord:
    disconnected_mono_ns: int
    attempts: int = 0
    reconnected_mono_ns: int | None = None
    resubscribed_mono_ns: int | None = None
    first_valid_data_mono_ns: int | None = None

    def to_dict(self) -> dict[str, Any]:
        d0 = self.disconnected_mono_ns
        f = lambda x: None if x is None else round((x - d0) / 1e6, 3)  # noqa: E731
        return {
            "attempts": self.attempts,
            "disconnect_to_reconnected_ms": f(self.reconnected_mono_ns),
            "disconnect_to_resubscribed_ms": f(self.resubscribed_mono_ns),
            "disconnect_to_first_valid_data_ms": f(self.first_valid_data_mono_ns),
            "resubscribed_to_first_valid_data_ms": None
            if self.resubscribed_mono_ns is None or self.first_valid_data_mono_ns is None
            else round((self.first_valid_data_mono_ns - self.resubscribed_mono_ns) / 1e6, 3),
            "gap_recovered": False,
            "note": "끊긴 동안의 체결·호가는 복구하지 않았다. REST 분봉으로 보완해도 틱 순서·호가 복원으로 보지 않는다.",
        }


@dataclass
class SessionStats:
    messages: int = 0
    pings: int = 0
    events: int = 0
    invalid_events: int = 0
    unattributed_events: int = 0  # 해제된 종목 등 현재 구독 기록이 없는 이벤트
    login_failures: int = 0
    reconnects: list[ReconnectRecord] = field(default_factory=list)
    gave_up: bool = False
    last_event_mono_ns: int | None = None


class RealtimeSession:
    def __init__(self, protocol: WsProtocol, connect: Callable[[], WsConnection], clock: Clock, *,
                 ack_timeout_s: float = 5.0, max_reconnect_attempts: int = 3,
                 reconnect_backoff: RetryPolicy | None = None, on_event: Callable[[MarketEvent], None] | None = None) -> None:
        self.p = protocol
        self._connect = connect
        self.clock = clock
        self.ack_timeout_s = ack_timeout_s
        self.max_reconnect_attempts = max_reconnect_attempts
        self.backoff = reconnect_backoff or RetryPolicy(max_attempts=max_reconnect_attempts, base_backoff_s=1.0, max_backoff_s=8.0)
        self.on_event = on_event
        self.conn: WsConnection | None = None
        self.subscribed: dict[str, SubscriptionRecord] = {}
        self.history: list[SubscriptionRecord] = []  # 해제된 회차 기록
        self.events: list[MarketEvent] = []
        self.stats = SessionStats()
        self.quality = EventQuality(clock)
        self._seq = 0
        self._pending_reconnect: ReconnectRecord | None = None
        self._closed = False
        self.connected = False
        self.diag = None  # 선택적 진단 수집기(diagnostics.LiveDiagnostics). None이면 기존 경로 그대로

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    # ---- 연결 ----
    def open(self) -> None:
        self.conn = self._connect()
        self.connected = True
        pkt = self.p.login_packet()
        if pkt is None:
            return
        self.conn.send(pkt)
        deadline = self.clock.mono_ns() + int(self.ack_timeout_s * 1e9)
        while self.clock.mono_ns() < deadline:
            kind, payload = self._recv_one(deadline)
            msg = payload[0] if payload else None
            if kind == "login_ok":
                return
            if kind == "login_fail":
                self.stats.login_failures += 1
                raise ConnectionError(f"로그인 거절: {msg.get('return_msg') if isinstance(msg, dict) else msg}")
        raise TimeoutError("로그인 응답 시간 초과")

    def _recv_one(self, deadline_mono_ns: int) -> tuple[str, Any]:
        assert self.conn is not None
        remaining = max(0.0, (deadline_mono_ns - self.clock.mono_ns()) / 1e9)
        try:
            got = self.conn.recv(remaining)
        except ConnectionLost:
            self.connected = False
            raise
        if got is None:
            return "timeout", None
        if isinstance(got, Received):
            raw, recv_wall, recv_mono = got.text, got.wall_ns, got.mono_ns
        else:
            raw, recv_wall, recv_mono = got, self.clock.wall_ns(), self.clock.mono_ns()
        self.stats.messages += 1
        if self.diag is not None:
            return self._recv_diag(got, raw, recv_wall, recv_mono)
        kind, msg = self.p.classify(raw)
        if kind == "ping":
            self.stats.pings += 1
            self.conn.send(raw)  # 키움·KIS 모두 PING을 그대로 돌려준다
        elif kind == "data":
            for ev in self.p.parse_data(msg, recv_wall, recv_mono, self._next_seq):
                self._handle_event(ev)
        return kind, (msg, recv_mono)

    def _recv_diag(self, got: Any, raw: str, recv_wall: int, recv_mono: int) -> tuple[str, Any]:
        """진단 모드 전용 처리. 동작은 기본 경로와 같고 집계 통계만 추가로 남긴다."""
        assert self.conn is not None
        d = self.diag
        perf_deq = time.perf_counter_ns()
        backlog_fn = getattr(self.conn, "backlog", None)
        d.on_message(recv_mono, self.clock.mono_ns(), getattr(got, "perf_ns", None), perf_deq,
                     backlog_fn() if callable(backlog_fn) else None)
        p0 = time.perf_counter_ns()
        kind, msg = self.p.classify(raw)
        evs = self.p.parse_data(msg, recv_wall, recv_mono, self._next_seq) if kind == "data" else []
        d.on_parsed(recv_mono, len(evs), time.perf_counter_ns() - p0)
        if kind == "ping":
            self.stats.pings += 1
            self.conn.send(raw)
        for ev in evs:
            h0 = time.perf_counter_ns()
            self._handle_event(ev)
            d.on_event(ev.recv_mono_ns, ev.processed_mono_ns or self.clock.mono_ns(), time.perf_counter_ns() - h0)
        return kind, (msg, recv_mono)

    def _handle_event(self, ev: MarketEvent) -> None:
        self.quality.annotate(ev)
        ev.processed_mono_ns = self.clock.mono_ns()
        ev.available_wall_ns = ev.recv_wall_ns
        self.events.append(ev)  # 동일값·역순 체결도 삭제하지 않는다 (발행 순번 없음)
        self.stats.events += 1
        valid = not self.quality.is_invalid(ev)
        if not valid:
            self.stats.invalid_events += 1
        else:
            self.stats.last_event_mono_ns = ev.recv_mono_ns
        rec = self.subscribed.get(ev.symbol)
        if rec is None or rec.acked_mono_ns is None or ev.recv_mono_ns < rec.acked_mono_ns:
            self.stats.unattributed_events += 1
        elif valid:
            if ev.event_type == "trade":
                rec.trades += 1
                if rec.first_trade_mono_ns is None:
                    rec.first_trade_mono_ns = ev.recv_mono_ns
            if ev.event_type == "quote":
                rec.quotes += 1
                if rec.first_quote_mono_ns is None:
                    rec.first_quote_mono_ns = ev.recv_mono_ns
        if valid and self._pending_reconnect and self._pending_reconnect.resubscribed_mono_ns is not None \
                and ev.recv_mono_ns >= self._pending_reconnect.resubscribed_mono_ns:
            self._pending_reconnect.first_valid_data_mono_ns = ev.recv_mono_ns
            self._pending_reconnect = None
        if self.on_event:
            self.on_event(ev)

    # ---- 구독 ----
    def subscribe(self, symbols: list[str]) -> list[SubscriptionRecord]:
        assert self.conn is not None
        out: list[SubscriptionRecord] = []
        new = [s for s in symbols if s not in self.subscribed or self.subscribed[s].status != "ok"]
        for s in symbols:
            if s in self.subscribed and self.subscribed[s].status == "ok":
                out.append(self.subscribed[s])
        if not new:
            return out
        now = self.clock.mono_ns()
        recs = {s: SubscriptionRecord(s, False, now) for s in new}
        for s, r in recs.items():
            self.subscribed[s] = r  # 승인 전에는 acked=None이라 이벤트가 귀속되지 않는다
        self._register(new, recs, resub=False)
        out.extend(recs.values())
        return out

    def _register(self, symbols: list[str], recs: dict[str, SubscriptionRecord], *, resub: bool) -> None:
        packets = self.p.subscribe_packets(symbols)
        groups = [symbols] if len(packets) == 1 else [[s] for s in symbols]
        for pkt, group in zip(packets, groups):
            status, reason, t = self._send_and_wait_ack(pkt)
            if status == "rejected" and len(group) > 1:
                for s in group:  # 묶음 거절 시 종목별로 다시 보내 거절 종목을 특정
                    st, rs, tt = self._send_and_wait_ack(self.p.subscribe_packets([s])[0])
                    self._apply(recs[s], st, rs, tt, resub)
                continue
            for s in group:
                self._apply(recs[s], status, reason, t, resub)

    def _apply(self, r: SubscriptionRecord, status: str, reason: str | None, t: int | None, resub: bool) -> None:
        if resub:
            if status == "ok" and t is not None:
                r.reacked_mono_ns.append(t)
                r.status = "ok"
            else:
                r.status, r.reject_reason = status, reason
            return
        r.status, r.reject_reason = status, reason
        if status == "ok":
            r.acked_mono_ns = t  # 승인 응답 도착 시각. 응답이 없으면 추정하지 않음
        else:
            self.subscribed.pop(r.symbol, None)
            self.history.append(r)

    def _send_and_wait_ack(self, pkt: str) -> tuple[str, str | None, int | None]:
        assert self.conn is not None
        self.conn.send(pkt)
        deadline = self.clock.mono_ns() + int(self.ack_timeout_s * 1e9)
        while self.clock.mono_ns() < deadline:
            kind, payload = self._recv_one(deadline)
            if kind in ("sub_ok", "sub_fail"):
                msg, t = payload
                if kind == "sub_ok":
                    return "ok", None, t
                reason = (msg.get("return_msg") or (msg.get("body") or {}).get("msg1")) if isinstance(msg, dict) else str(msg)
                return "rejected", reason, None
        return "timeout", "승인 응답 없음(추정하지 않음)", None

    def request(self, pkt: str) -> tuple[str, str | None]:
        """종목 구독 목록에 넣지 않는 보조 등록(호가 등). (ok|rejected|timeout, 사유)"""
        st, reason, _ = self._send_and_wait_ack(pkt)
        return st, reason

    def unsubscribe(self, symbols: list[str], reason: str = "후보 이탈") -> list[SubscriptionRecord]:
        recs = [self.subscribed.pop(s) for s in symbols if s in self.subscribed]
        ok = [r.symbol for r in recs if r.status == "ok"]
        if ok and self.conn is not None and self.connected:
            for pkt in self.p.unsubscribe_packets(ok):
                self.conn.send(pkt)
        now = self.clock.mono_ns()
        for r in recs:
            r.status, r.removed_mono_ns = "removed", now
            r.reject_reason = r.reject_reason or reason
            self.history.append(r)
        return recs

    def unsubscribe_all(self) -> None:
        if self.subscribed:
            self.unsubscribe(list(self.subscribed), reason="세션 종료")

    # ---- 수신 루프 ----
    def pump_until(self, deadline_mono_ns: int) -> None:
        while self.clock.mono_ns() < deadline_mono_ns and not self.stats.gave_up:
            try:
                self._recv_one(deadline_mono_ns)
            except ConnectionLost:
                self._reconnect()

    def run(self, duration_s: float) -> None:
        self.pump_until(self.clock.mono_ns() + int(duration_s * 1e9))

    def _reconnect(self) -> None:
        rec = ReconnectRecord(self.clock.mono_ns())
        self.stats.reconnects.append(rec)
        prev = {s: r for s, r in self.subscribed.items() if r.status == "ok"}
        try:
            if self.conn:
                self.conn.close()
        except Exception:  # noqa: BLE001
            pass
        for attempt in range(1, self.max_reconnect_attempts + 1):
            rec.attempts = attempt
            self.clock.sleep(self.backoff.backoff(attempt))
            try:
                self.open()
                rec.reconnected_mono_ns = self.clock.mono_ns()
                if prev:
                    self._register(list(prev), prev, resub=True)
            except (ConnectionLost, ConnectionError, TimeoutError) as e:
                log.warning("재접속 실패 %d/%d: %s", attempt, self.max_reconnect_attempts, e)
                continue
            if all(r.status == "ok" for r in prev.values()):
                rec.resubscribed_mono_ns = self.clock.mono_ns()
                self._pending_reconnect = rec
            return
        self.stats.gave_up = True
        self.connected = False
        log.error("재접속 %d회 실패. 수신을 중단한다.", self.max_reconnect_attempts)

    def close(self) -> None:
        """정상 종료: 구독 해제 후 연결 종료."""
        if self._closed:
            return
        self._closed = True
        try:
            self.unsubscribe_all()
        except ConnectionLost:
            pass
        if self.conn:
            self.conn.close()
        self.connected = False


class WebsocketsConnection:
    """실서버용 연결 (websockets 동기 API, 선택 의존성).

    수신 전용 스레드가 메시지를 받는 즉시 시각을 찍어 큐에 넣는다. 주 스레드가 REST 조회 중이어도
    도착 시각은 실제 도착 순간으로 기록된다. wss:// 가 아닌 주소에는 연결하지 않는다(인증값 평문 전송 방지).
    """

    def __init__(self, url: str, clock: Clock, open_timeout_s: float = 10.0, *, allow_plaintext: bool = False,
                 diag_stamps: bool = False) -> None:
        if not url.startswith("wss://") and not allow_plaintext:
            raise ConnectionError(f"암호화되지 않은 WebSocket 주소는 사용하지 않음: {url.split('//')[0]}//…")
        try:
            from websockets.sync.client import connect
        except ImportError as e:  # pragma: no cover - 환경 의존
            raise RuntimeError("실서버 WebSocket에는 websockets 패키지가 필요합니다: pip install -e '.[live]'") from e
        self.clock = clock
        self._diag_stamps = diag_stamps
        self._ws = connect(url, open_timeout=open_timeout_s, ping_interval=None)
        self._q: queue.Queue = queue.Queue()
        self._t = threading.Thread(target=self._reader, daemon=True)
        self._t.start()

    def _reader(self) -> None:
        try:
            for msg in self._ws:
                text = msg.decode("utf-8") if isinstance(msg, bytes) else msg
                if self._diag_stamps:
                    self._q.put(Received(text, self.clock.wall_ns(), self.clock.mono_ns(), time.perf_counter_ns()))
                else:
                    self._q.put(Received(text, self.clock.wall_ns(), self.clock.mono_ns()))
        except Exception as e:  # noqa: BLE001
            self._q.put(e)
            return
        self._q.put(ConnectionLost("closed"))

    def send(self, text: str) -> None:
        from websockets.exceptions import ConnectionClosed

        try:
            self._ws.send(text)
        except ConnectionClosed as e:
            raise ConnectionLost(str(e)) from e

    def backlog(self) -> int:
        """수신 스레드→주 스레드 전달 큐에 남은 건수(진단용, 근사치)."""
        return self._q.qsize()

    def recv(self, timeout_s: float) -> Received | None:
        try:
            item = self._q.get(timeout=max(0.0, timeout_s))
        except queue.Empty:
            return None
        if isinstance(item, Exception):
            raise ConnectionLost(str(item))
        return item

    def close(self) -> None:
        try:
            self._ws.close()
        except Exception:  # noqa: BLE001
            pass
