"""수신 → 정규화·품질 표시 → 용량 제한 큐 → 묶음 쓰기 → 커밋 확인.

- 큐는 용량이 정해져 있다. 가득 차면 put_timeout_s 만큼만 기다리고, 그래도 자리가 없으면 그 이벤트를
  저장하지 않은 범위로 기록한다(조용히 버리지 않는다).
- 쓰기 실패는 같은 이벤트 ID로 정해진 횟수만 재시도한다. 끝내 실패한 묶음은 '저장 실패' 공백으로 남긴다.
- 종료: 새 입력을 막고 잔여 큐를 drain_timeout_s 안에서 처리한다. 다 못 하면 남은 범위를 '종료 미처리'로 기록한다.
- 실제 경과시간은 time.perf_counter_ns(단조·고해상도)로 잰다. 가상 시계의 이벤트 시각과 섞지 않는다.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

from ..diagnostics import BoundedHistogram
from .model import StoredEvent
from .store import CommitAckLost, OriginRejected, SqliteStore, StoreFault

log = logging.getLogger("stockp1a.ingest")


def clock_info() -> dict[str, Any]:
    i = time.get_clock_info("perf_counter")
    return {"clock": "time.perf_counter_ns", "implementation": i.implementation, "monotonic": i.monotonic,
            "resolution_s": i.resolution}


@dataclass
class IngestConfig:
    queue_capacity: int = 20_000
    batch_size: int = 500
    flush_interval_s: float = 0.2       # 실제 시간
    put_timeout_s: float = 2.0          # 큐가 가득 찼을 때 생산자가 기다리는 최대 실제 시간
    write_attempts: int = 3             # 같은 묶음 재시도 상한
    retry_backoff_s: float = 0.05
    drain_timeout_s: float = 30.0       # 종료 시 잔여 큐 처리 상한(실제 시간)
    stage_sample_cap: int = 20_000      # (1B) 단계별 계측 정확 표본 상한. 넘으면 고정 크기 히스토그램(메모리 상한)


@dataclass
class LostRange:
    kind: str           # queue_overflow | storage | shutdown
    first_event_id: str
    last_event_id: str
    count: int
    reason: str
    first_recv_utc_ns: int | None = None
    last_recv_utc_ns: int | None = None

    def extend(self, ev: StoredEvent) -> None:
        self.last_event_id = ev.event_id
        self.last_recv_utc_ns = ev.recv_utc_ns
        self.count += 1


@dataclass
class IngestStats:
    received: int = 0
    rejected_origin: int = 0
    rejected_after_close: int = 0
    enqueued: int = 0
    committed_new: int = 0       # 이번 시도로 새로 들어간 건수
    confirmed_stored: int = 0    # 커밋 확인된 건수(응답 유실 후 재시도에서 '이미 저장됨'으로 확인된 것 포함)
    duplicates_on_retry: int = 0
    conflicts: int = 0
    batches: int = 0
    write_errors: dict[str, int] = field(default_factory=dict)
    ack_lost_retried: int = 0
    max_queue_depth: int = 0
    lost: list[LostRange] = field(default_factory=list)
    stage_ns: dict[str, BoundedHistogram] = field(default_factory=dict)
    batch_write_ns: BoundedHistogram | None = None


class Ingest:
    def __init__(self, store: SqliteStore, run_id: str, cfg: IngestConfig | None = None, *,
                 now_utc_ns: Callable[[], int], rounds_for: Callable[[list[StoredEvent]], list[dict[str, Any]]] | None = None) -> None:
        self.store, self.run_id, self.cfg = store, run_id, cfg or IngestConfig()
        self.now_utc_ns = now_utc_ns
        self.rounds_for = rounds_for or (lambda evs: [])
        self.q: deque[StoredEvent] = deque()
        self.cv = threading.Condition()
        self.closed = False
        self.stop_writer = False
        self.stats = IngestStats()
        cap = self.cfg.stage_sample_cap
        self.stats.stage_ns = {k: BoundedHistogram(cap) for k in ("handler", "queue_wait", "write", "total")}
        self.stats.batch_write_ns = BoundedHistogram(cap)
        self._digest_in = hashlib.sha256()
        self._t_start = time.perf_counter_ns()
        self._t_end: int | None = None
        self.writer = threading.Thread(target=self._run_writer, name="stock1a-writer", daemon=True)
        self.writer.start()

    # ---------------- 생산자 ----------------
    def put(self, ev: StoredEvent) -> bool:
        """큐에 넣는다. 저장 대상이 되면 True. 출처 위반은 예외로 거부(쓰기 전에)."""
        self.stats.received += 1
        if ev.origin != "synthetic":
            self.stats.rejected_origin += 1
            raise OriginRejected("합성이 아닌 이벤트는 큐에 넣지 않음")
        deadline = time.perf_counter() + self.cfg.put_timeout_s
        with self.cv:
            if self.closed:
                self.stats.rejected_after_close += 1
                self._lose("shutdown", ev, "종료 후 도착(신규 입력 중단)")
                return False
            while len(self.q) >= self.cfg.queue_capacity:
                left = deadline - time.perf_counter()
                if left <= 0:
                    self._lose("queue_overflow", ev, f"큐 포화(용량 {self.cfg.queue_capacity}, 대기 {self.cfg.put_timeout_s}s 초과)")
                    return False
                self.cv.wait(left)
            ev.t_enq = time.perf_counter_ns()
            self.q.append(ev)
            self.stats.enqueued += 1
            self._digest_in.update(f"{ev.event_id}|{ev.content_hash}\n".encode())
            if len(self.q) > self.stats.max_queue_depth:
                self.stats.max_queue_depth = len(self.q)
            if len(self.q) >= self.cfg.batch_size:
                self.cv.notify_all()
        return True

    def _lose(self, kind: str, ev: StoredEvent, reason: str) -> None:
        last = self.stats.lost[-1] if self.stats.lost else None
        if last and last.kind == kind and last.reason == reason:
            last.extend(ev)
        else:
            self.stats.lost.append(LostRange(kind, ev.event_id, ev.event_id, 1, reason, ev.recv_utc_ns, ev.recv_utc_ns))

    # ---------------- 쓰기 ----------------
    def _take_batch(self) -> list[StoredEvent]:
        with self.cv:
            if not self.q and not self.stop_writer:
                self.cv.wait(self.cfg.flush_interval_s)
            n = min(len(self.q), self.cfg.batch_size)
            batch = [self.q.popleft() for _ in range(n)]
            if batch:
                self.cv.notify_all()  # 자리가 생겼음을 생산자에게 알림
        t = time.perf_counter_ns()
        for ev in batch:
            ev.t_deq = t
        return batch

    def _write(self, batch: list[StoredEvent]) -> None:
        rounds = self.rounds_for(batch)
        for attempt in range(1, self.cfg.write_attempts + 1):
            t0 = time.perf_counter_ns()
            try:
                r = self.store.write_batch(self.run_id, batch, rounds, committed_utc_ns=self.now_utc_ns())
            except CommitAckLost:
                # 커밋은 됐을 수 있다 → 같은 ID로 다시 보내면 멱등 저장이 중복을 막는다
                self.stats.ack_lost_retried += 1
                self.stats.write_errors["commit_ack_lost"] = self.stats.write_errors.get("commit_ack_lost", 0) + 1
                time.sleep(self.cfg.retry_backoff_s * attempt)
                continue
            except (StoreFault, OSError, RuntimeError) as e:
                k = type(e).__name__
                self.stats.write_errors[k] = self.stats.write_errors.get(k, 0) + 1
                log.warning("저장 실패 %d/%d: %s", attempt, self.cfg.write_attempts, k)
                time.sleep(self.cfg.retry_backoff_s * attempt)
                continue
            t1 = time.perf_counter_ns()
            self.stats.batch_write_ns.add(t1 - t0)
            self.stats.batches += 1
            self.stats.committed_new += r.inserted
            self.stats.confirmed_stored += r.inserted + r.duplicates
            self.stats.duplicates_on_retry += r.duplicates
            self.stats.conflicts += r.conflicts
            st = self.stats.stage_ns
            for ev in batch:
                ev.t_commit = t1
                st["handler"].add(ev.t_enq - ev.t_in)
                st["queue_wait"].add(ev.t_deq - ev.t_enq)
                st["write"].add(ev.t_commit - ev.t_deq)
                st["total"].add(ev.t_commit - ev.t_in)
            return
        lr = LostRange("storage", batch[0].event_id, batch[-1].event_id, len(batch),
                       f"쓰기 {self.cfg.write_attempts}회 실패", batch[0].recv_utc_ns, batch[-1].recv_utc_ns)
        self.stats.lost.append(lr)

    def _run_writer(self) -> None:
        while True:
            batch = self._take_batch()
            if batch:
                self._write(batch)
                continue
            with self.cv:
                if self.stop_writer and not self.q:
                    return

    # ---------------- 종료 ----------------
    def close(self, *, abort: bool = False) -> dict[str, Any]:
        """신규 입력 중단 → (abort가 아니면) 잔여 큐 처리 → 결과 요약. abort면 큐에 남은 것을 미저장으로 기록."""
        with self.cv:
            self.closed = True
            if abort:
                rest = list(self.q)
                self.q.clear()
                for ev in rest:
                    self._lose("shutdown", ev, "강제 종료: 큐에 남아 저장하지 못함")
            self.stop_writer = True
            self.cv.notify_all()
        self.writer.join(self.cfg.drain_timeout_s)
        drained = not self.writer.is_alive()
        if not drained:
            with self.cv:
                rest = list(self.q)
                self.q.clear()
                for ev in rest:
                    self._lose("shutdown", ev, f"종료 처리 시간({self.cfg.drain_timeout_s}s) 초과")
            self.writer.join(5.0)
        self._t_end = time.perf_counter_ns()
        return {"drained": drained}

    def input_digest(self) -> str:
        return self._digest_in.hexdigest()

    def report(self) -> dict[str, Any]:
        s = self.stats
        lost_total = sum(r.count for r in s.lost)
        wall_s = ((self._t_end or time.perf_counter_ns()) - self._t_start) / 1e9
        return {
            "counts": {"received": s.received, "rejected_origin": s.rejected_origin, "rejected_after_close": s.rejected_after_close,
                       "enqueued": s.enqueued, "committed_new": s.committed_new, "confirmed_stored": s.confirmed_stored, "duplicates_on_retry": s.duplicates_on_retry,
                       "conflicts": s.conflicts, "batches": s.batches, "lost_total": lost_total},
            "write_errors": s.write_errors,
            "ack_lost_retried": s.ack_lost_retried,
            "max_queue_depth": s.max_queue_depth,
            "queue_capacity": self.cfg.queue_capacity,
            "lost_ranges": [r.__dict__ for r in s.lost],
            "real_elapsed_s": round(wall_s, 3),
            "real_throughput_events_per_s": round(s.confirmed_stored / wall_s, 1) if wall_s > 0 else None,
            "timing_clock": clock_info(),
            "stage_ms": {k: v.summary_ms("표본 없음") for k, v in s.stage_ns.items()},
            "batch_write_ms": s.batch_write_ns.summary_ms("표본 없음"),
            "instrument_memory": {"sample_cap_per_stage": self.cfg.stage_sample_cap,
                                  "items_held": sum(v.memory_items() for v in s.stage_ns.values()) + s.batch_write_ns.memory_items()},
            "stage_note": "handler=수신 처리 시작→큐 진입(동기 조회 포함), queue_wait=큐 진입→이탈, write=큐 이탈→커밋 확인, total=수신 처리 시작→커밋 확인. 실제 실행시간이며 가상 이벤트 시각과 무관",
        }
