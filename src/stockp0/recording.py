"""제한 녹화. 기본 OFF.

녹화가 허용되는 조건(모두 충족):
 1) 실행자가 명시적으로 녹화 모드를 선택했다 (enabled=True)
 2) 해당 공급원의 short_term_recording 과 replay 권한이 allowed 또는 conditional
 3) 허용 종목·시간·용량·보존기한 한도 안
조건이 하나라도 빠지면 RecordingBlocked를 던지고 파일을 만들지 않는다.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Iterator

from .clock import Clock
from .models import MarketEvent
from .permissions import Permission, PermissionEntry

FORMAT_VERSION = "stockp0.recording.v1"


class RecordingBlocked(Exception):
    pass


@dataclass
class RecordingLimits:
    allowed_symbols: set[str]
    max_duration_s: float
    max_bytes: int
    retention_days: int


class Recorder:
    def __init__(
        self,
        *,
        enabled: bool,
        provider: str,
        origin: str,
        policy: dict[str, dict[str, PermissionEntry]],
        limits: RecordingLimits,
        out_path: str,
        clock: Clock,
    ) -> None:
        self.provider = provider
        self.origin = origin
        self.limits = limits
        self.out_path = out_path
        self.clock = clock
        self.count = 0
        self.bytes = 0
        self.dropped_not_allowed = 0
        self.stopped_reason: str | None = None
        self._fh = None
        self._start_mono = clock.mono_ns()
        self._check(enabled, policy)

    def _check(self, enabled: bool, policy: dict[str, dict[str, PermissionEntry]]) -> None:
        if not enabled:
            raise RecordingBlocked("녹화 모드가 선택되지 않았다 (기본 OFF)")
        prov = policy.get(self.provider)
        if prov is None:
            raise RecordingBlocked(f"{self.provider}: 권한 정책 없음")
        for use in ("short_term_recording", "replay"):
            e = prov.get(use)
            if e is None or e.status not in (Permission.ALLOWED, Permission.CONDITIONAL):
                st = e.status.value if e else "없음"
                raise RecordingBlocked(f"{self.provider}.{use} 권한이 '{st}' → 녹화 차단")
        rd = prov["short_term_recording"].retention_days
        if rd is not None and self.limits.retention_days > rd:
            raise RecordingBlocked(f"요청 보존기한 {self.limits.retention_days}일 > 허용 {rd}일")
        if not self.limits.allowed_symbols:
            raise RecordingBlocked("허용 종목 목록이 비어 있음")

    def _open(self) -> None:
        os.makedirs(os.path.dirname(self.out_path) or ".", exist_ok=True)
        self._fh = open(self.out_path, "w", encoding="utf-8")
        header = {
            "_header": FORMAT_VERSION,
            "provider": self.provider,
            "origin": self.origin,
            "retention_days": self.limits.retention_days,
            "created_wall_ns": self.clock.wall_ns(),
            "allowed_symbols": sorted(self.limits.allowed_symbols),
        }
        self._write(header)

    def _write(self, obj: dict[str, Any]) -> None:
        line = json.dumps(obj, ensure_ascii=False) + "\n"
        assert self._fh is not None
        self._fh.write(line)
        self.bytes += len(line.encode("utf-8"))

    def record(self, ev: MarketEvent, gap_note: str | None = None) -> bool:
        if self.stopped_reason:
            return False
        if ev.symbol not in self.limits.allowed_symbols:
            self.dropped_not_allowed += 1
            return False
        if (self.clock.mono_ns() - self._start_mono) / 1e9 > self.limits.max_duration_s:
            self.stopped_reason = "시간 한도 도달"
            return False
        if self._fh is None:
            self._open()
        d = ev.to_dict()
        d["gap_note"] = gap_note
        line_len = len((json.dumps(d, ensure_ascii=False) + "\n").encode("utf-8"))
        if self.bytes + line_len > self.limits.max_bytes:
            self.stopped_reason = "용량 한도 도달"
            return False
        self._write(d)
        self.count += 1
        return True

    def note_gap(self, start_mono_ns: int, end_mono_ns: int | None, reason: str) -> None:
        if self._fh is None:
            self._open()
        self._write({"_gap": True, "start_mono_ns": start_mono_ns, "end_mono_ns": end_mono_ns, "reason": reason})

    def close(self) -> None:
        if self._fh:
            self._fh.close()
            self._fh = None


def read_recording(path: str) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    header: dict[str, Any] = {}
    events: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            if "_header" in obj:
                header = obj
            elif obj.get("_gap"):
                gaps.append(obj)
            else:
                events.append(obj)
    return header, events, gaps


def verify_roundtrip(path: str, written: list[MarketEvent]) -> dict[str, Any]:
    _, events, gaps = read_recording(path)
    order_ok = [e["local_seq"] for e in events] == [w.local_seq for w in written]
    return {"written": len(written), "read": len(events), "count_match": len(events) == len(written), "order_match": order_ok, "gaps": len(gaps)}


def iter_events(path: str) -> Iterator[dict[str, Any]]:
    _, events, _ = read_recording(path)
    yield from events
