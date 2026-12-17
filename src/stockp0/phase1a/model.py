"""1A 저장 단위와 검증 규칙(SQLite·PostgreSQL 공통)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from ..clock import KST
from ..models import MarketEvent

ORIGIN = "synthetic"
PAYLOAD_VERSION = "stock1a.event.v1"

# 내용 해시에 넣는 필드: 수신 순간에 정해지는 사실만. 실제 실행시간 계측값은 넣지 않는다.
HASH_FIELDS = ("origin", "provider", "exchange", "market", "session", "trading_date", "symbol", "event_type",
               "source_time_raw", "source_time_precision", "source_utc_ns", "recv_utc_ns", "first_available_utc_ns",
               "price", "qty", "provider_seq", "round_id", "flags", "payload_version")


class InvalidEvent(ValueError):
    pass


def kst_date(utc_ns: int) -> str:
    return datetime.fromtimestamp(utc_ns / 1e9, tz=KST).strftime("%Y-%m-%d")


def source_to_utc_ns(trading_date: str, raw: str | None) -> int | None:
    """HHmmss(KST, 날짜 없음)를 거래일과 합쳐 UTC로. 원천 시각이 없거나 형식이 다르면 None."""
    if not raw or len(raw) != 6 or not raw.isdigit():
        return None
    d = datetime.strptime(trading_date + raw, "%Y-%m-%d%H%M%S").replace(tzinfo=KST)
    return int(d.astimezone(timezone.utc).timestamp()) * 1_000_000_000


@dataclass
class StoredEvent:
    event_id: str
    epoch: int
    local_seq: int
    origin: str
    provider: str
    exchange: str
    market: str
    session: str | None
    trading_date: str
    symbol: str
    event_type: str
    source_time_raw: str | None
    source_time_precision: str
    source_utc_ns: int | None
    recv_utc_ns: int
    first_available_utc_ns: int
    price: int | None
    qty: int | None
    provider_seq: str | None
    round_id: str | None
    flags: str
    payload_version: str = PAYLOAD_VERSION
    content_hash: str = ""
    # 실제 실행시간 계측(저장하지 않음). perf_counter_ns 기준
    t_in: int = 0
    t_enq: int = 0
    t_deq: int = 0
    t_commit: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    def hash_payload(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in HASH_FIELDS}

    def compute_hash(self) -> str:
        return hashlib.sha256(json.dumps(self.hash_payload(), sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def row(self, run_id: str) -> dict[str, Any]:
        d = self.hash_payload()
        d.update(run_id=run_id, event_id=self.event_id, epoch=self.epoch, local_seq=self.local_seq, content_hash=self.content_hash)
        return d


def normalize(ev: MarketEvent, *, origin: str, epoch: int, market: str, round_id: str | None) -> StoredEvent:
    """수신 이벤트를 저장 단위로 정규화한다. 이벤트 ID(epoch:local_seq)는 여기서 고정되고 재시도에도 바뀌지 않는다."""
    if ev.available_wall_ns is None:
        raise InvalidEvent("최초 이용 가능 시각 없음")
    td = kst_date(ev.recv_wall_ns)
    se = StoredEvent(
        event_id=f"{epoch}:{ev.local_seq}", epoch=epoch, local_seq=ev.local_seq, origin=origin, provider=ev.provider,
        exchange=ev.exchange, market=market, session=ev.session_code, trading_date=td, symbol=ev.symbol,
        event_type=ev.event_type, source_time_raw=ev.source_time,
        source_time_precision=ev.source_time_precision if ev.source_time else "unknown",
        source_utc_ns=source_to_utc_ns(td, ev.source_time), recv_utc_ns=ev.recv_wall_ns,
        first_available_utc_ns=ev.available_wall_ns, price=ev.price, qty=ev.qty, provider_seq=ev.provider_seq,
        round_id=round_id, flags=",".join(sorted(ev.flags)),
    )
    se.content_hash = se.compute_hash()
    return se


def validate_event(ev: Any, run_id: str) -> None:
    """쓰기 전 검사. 하나라도 어긋나면 묶음 전체를 거부한다(값은 오류 문구에 넣지 않는다)."""
    if not isinstance(ev, StoredEvent):
        raise InvalidEvent("저장 단위가 아님")
    if ev.origin != ORIGIN:
        raise InvalidEvent(f"출처가 합성이 아님: {ev.origin!r}")
    if ev.event_type not in ("trade", "quote"):
        raise InvalidEvent("이벤트 유형 오류")
    if ev.event_id != f"{ev.epoch}:{ev.local_seq}" or ev.local_seq < 1:
        raise InvalidEvent("이벤트 ID 형식 오류")
    if ev.content_hash != ev.compute_hash():
        raise InvalidEvent("내용 해시 불일치")


def utc_to_kst_iso(utc_ns: int | None) -> str | None:
    if utc_ns is None:
        return None
    return (datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=utc_ns // 1000)).astimezone(KST).isoformat(timespec="milliseconds")
