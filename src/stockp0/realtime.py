"""실시간 WebSocket 세션: 로그인, 구독·해제, 끊김 감지, 재접속·재구독, 정상 종료.

동기식으로 구현한다. recv(timeout)이 None을 주면 시간 초과, ConnectionLost를 던지면 끊김이다.
측정값은 단조 시계로 기록한다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from .clock import Clock
from .models import MarketEvent
from .quality import EventQuality
from .ratelimit import RetryPolicy

log = logging.getLogger("stockp0.realtime")


class ConnectionLost(Exception):
    pass


class WsConnection(Protocol):
    def send(self, text: str) -> None: ...
    def recv(self, timeout_s: float) -> str | None: ...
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
    status: str = "pending"  # pending | ok | rejected | timeout
    reject_reason: str | None = None
    first_trade_mono_ns: int | None = None
    first_quote_mono_ns: int | None = None

    def ms(self, a: int | None, b: int | None) -> float | None:
        return None if a is None or b is None else (b - a) / 1e6

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "already_subscribed": self.already_subscribed,
            "status": self.status,
            "reject_reason": self.reject_reason,
            "request_to_ack_ms": self.ms(self.requested_mono_ns, self.acked_mono_ns),
            # 첫 체결 대기에는 해당 종목의 무거래 시간이 포함된다
            "ack_to_first_trade_ms": self.ms(self.acked_mono_ns, self.first_trade_mono_ns),
            "ack_to_first_quote_ms": self.ms(self.acked_mono_ns, self.first_quote_mono_ns),
        }


@dataclass
class ReconnectRecord:
    disconnected_mono_ns: int
    attempts: int = 0
    reconnected_mono_ns: int | None = None      # 연결+로그인 완료
    resubscribed_mono_ns: int | None = None     # 모든 재구독 승인
    first_valid_data_mono_ns: int | None = None  # 재구독 후 첫 유효 데이터
    unrecoverable_gap: bool = True               # 끊긴 구간의 틱은 WebSocket으로 복구할 수 없다

    def to_dict(self) -> dict[str, Any]:
        d0 = self.disconnected_mono_ns
        f = lambda x: None if x is None else (x - d0) / 1e6  # noqa: E731
        return {
            "attempts": self.attempts,
            "disconnect_to_reconnected_ms": f(self.reconnected_mono_ns),
            "disconnect_to_resubscribed_ms": f(self.resubscribed_mono_ns),
            "disconnect_to_first_valid_data_ms": f(self.first_valid_data_mono_ns),
            "resubscribed_to_first_valid_data_ms": None
            if self.resubscribed_mono_ns is None or self.first_valid_data_mono_ns is None
            else (self.first_valid_data_mono_ns - self.resubscribed_mono_ns) / 1e6,
            "gap_recovered": False,
            "note": "끊긴 동안의 체결·호가는 복구하지 않았다. REST 분봉으로 보완해도 틱 순서·호가 복원으로 보지 않는다.",
        }


@dataclass
class SessionStats:
    messages: int = 0
    pings: int = 0
    events: int = 0
    invalid_events: int = 0
    login_failures: int = 0
    reconnects: list[ReconnectRecord] = field(default_factory=list)
    gave_up: bool = False


class RealtimeSession:
    def __init__(
        self,
        protocol: WsProtocol,
        connect: Callable[[], WsConnection],
        clock: Clock,
        *,
        ack_timeout_s: float = 5.0,
        max_reconnect_attempts: int = 3,
        reconnect_backoff: RetryPolicy | None = None,
        on_event: Callable[[MarketEvent], None] | None = None,
    ) -> None:
        self.p = protocol
        self._connect = connect
        self.clock = clock
        self.ack_timeout_s = ack_timeout_s
        self.max_reconnect_attempts = max_reconnect_attempts
        self.backoff = reconnect_backoff or RetryPolicy(max_attempts=max_reconnect_attempts, base_backoff_s=1.0, max_backoff_s=8.0)
        self.on_event = on_event
        self.conn: WsConnection | None = None
        self.subscribed: dict[str, SubscriptionRecord] = {}
        self.events: list[MarketEvent] = []
        self.stats = SessionStats()
        self.quality = EventQuality(clock)
        self._seq = 0
        self._pending_reconnect: ReconnectRecord | None = None
        self._closed = False

    # ---- 순번 ----
    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    # ---- 연결 ----
    def open(self) -> None:
        self.conn = self._connect()
        pkt = self.p.login_packet()
        if pkt is None:
            return
        self.conn.send(pkt)
        deadline = self.clock.mono_ns() + int(self.ack_timeout_s * 1e9)
        while self.clock.mono_ns() < deadline:
            kind, msg = self._recv_one(deadline)
            if kind == "login_ok":
                return
            if kind == "login_fail":
                self.stats.login_failures += 1
                raise ConnectionError(f"로그인 거절: {msg.get('return_msg') if isinstance(msg, dict) else msg}")
        raise TimeoutError("로그인 응답 시간 초과")

    def _recv_one(self, deadline_mono_ns: int) -> tuple[str, Any]:
        assert self.conn is not None
        remaining = max(0.0, (deadline_mono_ns - self.clock.mono_ns()) / 1e9)
        raw = self.conn.recv(remaining)
        if raw is None:
            return "timeout", None
        self.stats.messages += 1
        recv_wall, recv_mono = self.clock.wall_ns(), self.clock.mono_ns()
        kind, msg = self.p.classify(raw)
        if kind == "ping":
            self.stats.pings += 1
            self.conn.send(raw)  # 키움·KIS 모두 PING을 그대로 돌려준다
        elif kind == "data":
            for ev in self.p.parse_data(msg, recv_wall, recv_mono, self._next_seq):
                self._handle_event(ev)
        return kind, msg

    def _handle_event(self, ev: MarketEvent) -> None:
        self.quality.annotate(ev)
        ev.processed_mono_ns = self.clock.mono_ns()
        ev.available_wall_ns = ev.recv_wall_ns
        self.events.append(ev)  # 동일값·역순 체결도 삭제하지 않는다 (발행 순번 없음)
        self.stats.events += 1
        valid = not self.quality.is_invalid(ev)
        if not valid:
            self.stats.invalid_events += 1
        rec = self.subscribed.get(ev.symbol)
        if rec and valid and rec.acked_mono_ns is not None:
            if ev.event_type == "trade" and rec.first_trade_mono_ns is None:
                rec.first_trade_mono_ns = ev.recv_mono_ns
            if ev.event_type == "quote" and rec.first_quote_mono_ns is None:
                rec.first_quote_mono_ns = ev.recv_mono_ns
        if valid and self._pending_reconnect and self._pending_reconnect.resubscribed_mono_ns is not None:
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
                r = self.subscribed[s]
                out.append(SubscriptionRecord(s, True, r.requested_mono_ns, r.acked_mono_ns, "ok"))
        if not new:
            return out
        now = self.clock.mono_ns()
        recs = {s: SubscriptionRecord(s, False, now) for s in new}
        packets = self.p.subscribe_packets(new)
        # 키움: 패킷 1개에 여러 종목 → 응답 1개. KIS: 종목당 패킷 1개 → 종목별 응답.
        groups = [new] if len(packets) == 1 else [[s] for s in new]
        for pkt, group in zip(packets, groups):
            status, reason = self._send_and_wait_ack(pkt)
            if status == "rejected" and len(group) > 1:
                # 묶음 등록이 거절되면 종목별로 다시 보내 거절 종목을 특정한다
                for s in group:
                    st, rs = self._send_and_wait_ack(self.p.subscribe_packets([s])[0])
                    self._apply(recs[s], st, rs)
                continue
            for s in group:
                self._apply(recs[s], status, reason)
        out.extend(recs.values())
        return out

    def _apply(self, r: SubscriptionRecord, status: str, reason: str | None) -> None:
        r.status, r.reject_reason = status, reason
        if status == "ok":
            r.acked_mono_ns = self.clock.mono_ns()
        self.subscribed[r.symbol] = r

    def _send_and_wait_ack(self, pkt: str) -> tuple[str, str | None]:
        assert self.conn is not None
        self.conn.send(pkt)
        deadline = self.clock.mono_ns() + int(self.ack_timeout_s * 1e9)
        while self.clock.mono_ns() < deadline:
            kind, msg = self._recv_one(deadline)
            if kind == "sub_ok":
                return "ok", None
            if kind == "sub_fail":
                reason = (msg.get("return_msg") or (msg.get("body") or {}).get("msg1")) if isinstance(msg, dict) else str(msg)
                return "rejected", reason
        return "timeout", "승인 응답 없음"

    def unsubscribe_all(self) -> None:
        if not self.conn or not self.subscribed:
            return
        syms = [s for s, r in self.subscribed.items() if r.status == "ok"]
        if syms:
            for pkt in self.p.unsubscribe_packets(syms):
                self.conn.send(pkt)
        self.subscribed.clear()

    # ---- 수신 루프 ----
    def run(self, duration_s: float) -> None:
        end = self.clock.mono_ns() + int(duration_s * 1e9)
        while self.clock.mono_ns() < end and not self.stats.gave_up:
            try:
                self._recv_one(end)
            except ConnectionLost:
                self._reconnect()

    def _reconnect(self) -> None:
        rec = ReconnectRecord(self.clock.mono_ns())
        self.stats.reconnects.append(rec)
        prev = [s for s, r in self.subscribed.items() if r.status == "ok"]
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
                # 재구독: 이전 승인 종목을 다시 등록한다
                for s in prev:
                    self.subscribed.pop(s, None)
                results = self.subscribe(prev) if prev else []
            except (ConnectionLost, ConnectionError, TimeoutError) as e:
                log.warning("재접속 실패 %d/%d: %s", attempt, self.max_reconnect_attempts, e)
                continue
            if all(r.status == "ok" for r in results):
                rec.resubscribed_mono_ns = self.clock.mono_ns()
                self._pending_reconnect = rec
            return
        self.stats.gave_up = True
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


class WebsocketsConnection:
    """실서버용 연결 (websockets 동기 API). 선택 의존성."""

    def __init__(self, url: str, open_timeout_s: float = 10.0) -> None:
        try:
            from websockets.sync.client import connect
        except ImportError as e:  # pragma: no cover - 환경 의존
            raise RuntimeError("실서버 WebSocket에는 websockets 패키지가 필요합니다: pip install -e '.[live]'") from e
        self._ws = connect(url, open_timeout=open_timeout_s, ping_interval=None)

    def send(self, text: str) -> None:
        from websockets.exceptions import ConnectionClosed

        try:
            self._ws.send(text)
        except ConnectionClosed as e:
            raise ConnectionLost(str(e)) from e

    def recv(self, timeout_s: float) -> str | None:
        from websockets.exceptions import ConnectionClosed

        try:
            msg = self._ws.recv(timeout=timeout_s)
        except TimeoutError:
            return None
        except ConnectionClosed as e:
            raise ConnectionLost(str(e)) from e
        return msg.decode("utf-8") if isinstance(msg, bytes) else msg

    def close(self) -> None:
        try:
            self._ws.close()
        except Exception:  # noqa: BLE001
            pass
