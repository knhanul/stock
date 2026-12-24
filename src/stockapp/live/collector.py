"""장중 상시 수집 워커(`stockapp collect`).

흐름(거래일 하루):
  1) 구독 대상 = 거래대금 상위 N(ka10032) ∪ 관찰 목록 종목(최대 190+관찰, 키움 세션당 200종목 한도 안)
  2) 시작이 장중이면 지금까지의 분봉을 REST(ka10080, 실패 시 한투 FHKST03010200)로 먼저 채운다
  3) WebSocket 0B(체결)를 받아 1분봉으로 모으고, 분이 바뀐 뒤 grace 초가 지나면 직전 분봉을 확정 저장(src=kiwoom_ws)
  4) 매분 지수 분봉(ka20005)을 갱신, live_universe_refresh_s 마다 순위로 구독 대상을 넓힌다
  5) 연결이 끊기면 지수 백오프(1→2→4…최대 live_reconnect_max_s)로 무기한 재접속하고, 끊긴 구간을 feed_gaps 에 남긴 뒤 REST로 보완
  6) 구독 직후·재접속 직후처럼 일부만 받은 분은 WebSocket 봉을 쓰지 않고 REST 봉으로 채운다(부분 봉 저장 금지)
장 마감 후에는 남은 분봉을 모두 저장하고 다음 거래일까지 쉰다. 비밀값은 로그에 남기지 않는다.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import time
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Callable

from stockp0.clock import Clock
from stockp0.market_calendar import load_holidays
from stockp0.models import MarketEvent
from stockp0.providers.base import ProviderError
from stockp0.ratelimit import RetryPolicy
from stockp0.realtime import ConnectionLost, RealtimeSession

from .. import watchlist
from ..db import Database
from ..timeutil import KST, MINUTES, day_open_ts, minute_index
from .source import LiveSource, classify_kind
from .store import HotStore
from .universe import UniversePlanner, read_trend_picks

log = logging.getLogger("stockapp.collect")
VIEW_CHECK_S = 3       # 회원이 열어 둔 종목(임시 구독 요청)을 확인하는 간격(초)
BOOK_CHECK_S = 10.0  # 호가를 받을 관찰 종목을 다시 고르는 간격
BOOK_GROUP = "2"     # 체결(그룹 1)과 따로 등록해 체결 구독을 건드리지 않는다
VIEW_ADD_MAX = 3       # 한 번에 새로 넣는 임시 구독 수(종목마다 분봉을 REST 로 한 번 받으므로)
WATCH_CHECK_S = 15     # 새로 등록한 관찰을 확인하는 간격(초)
WS_SYMBOL_LIMIT = 200  # 키움 이용안내: 세션당 200종목(0차 evidence, 미실측)


class MinuteAggregator:
    """체결 이벤트 → 종목별 1분봉. 거래대금은 체결가×수량 합(정확값). 늦게 온 체결은 '다시 받기' 대상으로 넘긴다."""

    def __init__(self, date: str) -> None:
        self.date = date
        self.base = day_open_ts(date)
        self.bars: dict[tuple[str, int], list[int]] = {}
        self.flushed_upto = 0            # 이 분 미만은 저장 끝
        self.partial: set[tuple[str, int]] = set()
        self.late: set[tuple[str, int]] = set()
        self.events = 0
        self.last_event_wall: float | None = None
        # 매수·매도 구분(0B FID 15 부호)과 체결강도(228): (종목, 분) → [매수량, 매도량, 매수건, 매도건, 매수대금, 매도대금, 228, 228 시각(초)]
        self.side: dict[tuple[str, int], list] = {}
        # 화면용 마지막 체결: 종목 → (가격, 체결 시각, 228). fresh = 아직 표에 쓰지 않은 종목
        self.last: dict[str, tuple[int, int, float | None]] = {}
        self.fresh: set[str] = set()
        self._partial_seen: set[tuple[str, int]] = set()  # 일부만 받은 분(체결 구분 complete=0 표시용)

    def _trade_ts(self, ev: MarketEvent) -> float:
        """체결 시각(공급처 시각, 없으면 받은 시각)."""
        st = ev.source_time
        if st and len(st) >= 6 and st[:6].isdigit():
            hh, mm, ss = int(st[:2]), int(st[2:4]), int(st[4:6])
            return self.base + (hh - 9) * 3600 + mm * 60 + ss
        return ev.recv_wall_ns / 1e9

    def minute_of(self, ev: MarketEvent) -> int | None:
        ts = self._trade_ts(ev)
        if ts < self.base - 600 or ts > self.base + MINUTES * 60 + 600:
            return None
        return max(0, minute_index(ts, self.date))

    def add(self, ev: MarketEvent) -> None:
        if ev.event_type != "trade" or not ev.price or not ev.qty or "stale" in ev.flags:
            return
        m = self.minute_of(ev)
        if m is None:
            return
        self.events += 1
        self.last_event_wall = ev.recv_wall_ns / 1e9
        ts, old = int(self._trade_ts(ev)), self.last.get(ev.symbol)
        if old is None or ts >= old[1]:
            self.last[ev.symbol] = (int(ev.price), ts, ev.strength if ev.strength is not None else old[2] if old else None)
            self.fresh.add(ev.symbol)
        self._add_side(ev, m)  # 늦게 온 체결도 매수·매도 집계에는 더한다(분봉은 REST로 다시 받지만 체결 구분은 REST에 없음)
        if m < self.flushed_upto:
            self.late.add((ev.symbol, m))
            return
        p, q = int(ev.price), abs(int(ev.qty))
        b = self.bars.get((ev.symbol, m))
        if b is None:
            self.bars[(ev.symbol, m)] = [p, p, p, p, q, p * q]
        else:
            b[1], b[2], b[3], b[4], b[5] = max(b[1], p), min(b[2], p), p, b[4] + q, b[5] + p * q

    def _add_side(self, ev: MarketEvent, m: int) -> None:
        q = int(ev.qty)
        p = int(ev.price)
        st = ev.source_time
        sec = int(st[:2]) * 3600 + int(st[2:4]) * 60 + int(st[4:6]) if st and len(st) >= 6 and st[:6].isdigit() else None
        x = self.side.get((ev.symbol, m))
        if x is None:
            x = self.side[(ev.symbol, m)] = [0, 0, 0, 0, 0, 0, None, None]
        if q > 0:
            x[0] += q; x[2] += 1; x[4] += p * q  # noqa: E702
        else:
            x[1] -= q; x[3] += 1; x[5] -= p * q  # noqa: E702
        if ev.strength is not None and (x[7] is None or sec is None or sec >= x[7]):
            x[6], x[7] = ev.strength, sec if sec is not None else x[7]

    def take_quotes(self) -> list[tuple]:
        """지난번 뒤로 체결이 있었던 종목의 마지막 체결: (종목, 가격, 체결 시각, 228)."""
        out = [(s, *self.last[s]) for s in sorted(self.fresh)]
        self.fresh.clear()
        return out

    def flush_side(self, upto: int) -> list[tuple]:
        """upto 미만 분의 매수·매도 집계를 꺼낸다: (종목, 분, 매수량, 매도량, 매수건, 매도건, 매수대금, 매도대금, 228, 228 시각, 완전한 분)."""
        out = []
        for (s, m) in sorted(k for k in self.side if k[1] < upto):
            x = self.side.pop((s, m))
            out.append((s, m, *x, 0 if (s, m) in self._partial_seen else 1))
        self._partial_seen = {k for k in self._partial_seen if k[1] >= upto}
        return out

    def mark_partial(self, symbols, m: int) -> None:
        for s in symbols:
            self.partial.add((s, m))
            self._partial_seen.add((s, m))

    def flush(self, upto: int) -> tuple[dict[str, list[tuple]], dict[str, set[int]]]:
        """upto 미만 분을 꺼낸다. 반환 (종목별 완성 봉, 종목별 REST 로 다시 받을 분)."""
        done: dict[str, list[tuple]] = defaultdict(list)
        refetch: dict[str, set[int]] = defaultdict(set)
        for (s, m) in [k for k in self.bars if k[1] < upto]:
            o, h, l, c, v, val = self.bars.pop((s, m))
            if (s, m) in self.partial:
                refetch[s].add(m)
            else:
                done[s].append((m, o, h, l, c, v, val))
        for (s, m) in [k for k in self.partial if k[1] < upto]:
            self.partial.discard((s, m))
            refetch[s].add(m)
        for (s, m) in list(self.late):
            refetch[s].add(m)
        self.late.clear()
        self.flushed_upto = max(self.flushed_upto, upto)
        return done, refetch


class Collector:
    def __init__(self, settings, db: Database, source: LiveSource, *, clock: Clock | None = None,
                 holidays: set[str] | None = None, stop: Callable[[], bool] | None = None,
                 session_factory: Callable[..., RealtimeSession] | None = None, cred_info: dict[str, Any] | None = None) -> None:
        self.s = settings
        self.cred_info = cred_info or {}  # 시작할 때 읽은 공급처 키 출처·개정 번호(값 없음). 화면이 재시작 필요를 판단한다
        self.db = db
        self.store = HotStore(db)
        self.src = source
        self.clock = clock or source.clock
        self.holidays = holidays if holidays is not None else (
            load_holidays(os.environ.get("STOCKAPP_HOLIDAYS_FILE")) or load_holidays())
        self._stop = stop or (lambda: False)
        self._session_factory = session_factory or RealtimeSession
        self.universe: list[str] = []
        self.refetch: dict[str, set[int]] = defaultdict(set)
        self.reconnects = 0
        self.gaps = 0
        self.ws_state = "idle"
        self.errors: list[str] = []
        self._last_heartbeat = 0.0
        self.started_at = int(time.time())
        self._quotes_at = 0.0
        self._watch_at = 0.0
        self._view_at = 0.0
        self.views: dict[str, float] = {}     # 임시 구독 종목 → 마지막으로 본 시각. 몫 배정(planner)에는 넣지 않는다
        self.books: dict[str, dict[str, Any]] = {}   # 아직 저장하지 않은 마지막 호가
        self.book_syms: list[str] = []
        self._book_on: tuple[int, int] | None = None  # 호가를 등록한 연결(세션, 재접속 횟수)
        self._book_at = 0.0
        self._book_off = False
        self.date: str | None = None
        self.agg: MinuteAggregator | None = None
        self.planner = UniversePlanner(settings, WS_SYMBOL_LIMIT)
        self._dropped: set[str] = set()       # 구독에서 뺀 종목(남은 이벤트는 분봉에 넣지 않음)
        self.uni_info: dict[str, Any] = {"mode": "value"}

    # ---------------------------------------------------------------- 시각
    def now(self) -> float:
        return self.clock.wall_ns() / 1e9

    def now_kst(self) -> datetime:
        return datetime.fromtimestamp(self.now(), tz=KST)

    def is_trading_day(self, date: str) -> bool:
        if self.db.scalar("SELECT COUNT(*) FROM trading_days WHERE date=?", (date,)):
            return True
        d = datetime.strptime(date, "%Y-%m-%d")
        if d.weekday() >= 5:
            return False
        return not (self.holidays and date in self.holidays)

    def _err(self, msg: str) -> None:
        log.warning(msg)
        self.errors = (self.errors + [f"{datetime.now(tz=KST):%H:%M:%S} {msg}"])[-20:]

    def heartbeat(self, state: str, force: bool = False, **extra: Any) -> None:
        if not force and self.now() - self._last_heartbeat < self.s.live_heartbeat_s:
            return
        self._last_heartbeat = self.now()
        agg = self.agg
        self.store.set_status(state=state, pid=os.getpid(), date=self.date, ws=self.ws_state, universe=len(self.universe),
                              reconnects=self.reconnects, gaps=self.gaps, events=agg.events if agg else 0,
                              last_event_ts=int(agg.last_event_wall) if agg and agg.last_event_wall else None,
                              refetch_pending=sum(len(v) for v in self.refetch.values()), source=self.src.status().to_dict(),
                              source_stats=self.src.stats, recent_errors=self.errors[-5:], heartbeat_s=self.s.live_heartbeat_s,
                              universe_detail={**self.uni_info, "composition": self.planner.composition([s for s in self.universe if s not in self.views]), "viewing": len(self.views)},
                              cred=self.cred_info, started_at=self.started_at, **extra)

    # ---------------------------------------------------------------- 상시 실행
    def run(self, *, once: bool = False) -> dict[str, Any]:
        """무기한 실행(컨테이너용). once=True 면 오늘 하루(또는 다음 거래일 하나)만 수집하고 끝낸다."""
        last: dict[str, Any] = {}
        while not self._stop():
            nk = self.now_kst()
            today = nk.date().isoformat()
            open_ts = day_open_ts(today)
            close_ts = open_ts + MINUTES * 60
            if self.is_trading_day(today) and self.now() < close_ts + 120:
                wait = (open_ts - 60) - self.now()
                if wait > 0:
                    self.heartbeat("waiting_open", force=True, next_open=today)
                    self._sleep(min(wait, 60.0))
                    continue
                last = self.run_session(today)
                if once:
                    return last
                continue
            if once and last:
                return last
            nxt = (nk + timedelta(days=1)).replace(hour=8, minute=50, second=0, microsecond=0)
            self.heartbeat("idle", force=True, next_check=nxt.isoformat(timespec="minutes"))
            if once and not self.is_trading_day(today):
                return {"status": "휴장일 또는 주말", "date": today}
            if once:
                return {"status": "장 마감 이후", "date": today}
            self._sleep(min(300.0, max(1.0, nxt.timestamp() - self.now())))
        self.heartbeat("stopped", force=True)
        return last

    def _sleep(self, s: float) -> None:
        end = self.now() + s
        while self.now() < end and not self._stop():
            self.clock.sleep(min(1.0, end - self.now()))

    # ---------------------------------------------------------------- 하루 수집
    def run_session(self, date: str) -> dict[str, Any]:
        self.date = date
        self.views.clear()
        self.books.clear()
        self.book_syms, self._book_on, self._book_off = [], None, False
        self.agg = agg = MinuteAggregator(date)
        base = day_open_ts(date)
        close = base + MINUTES * 60
        if not self.db.scalar("SELECT COUNT(*) FROM trading_days WHERE date=?", (date,)):
            self.store.ensure_trading_day(date, self.store.last_trading_day_before(date), "collect 가 등록(sync-master 전)")
        self.heartbeat("starting", force=True)
        self.universe = self._initial_universe(date)
        self.store.ensure_placeholder_symbols(self.universe, date)
        self.store.drop_live_books()
        self.store.drop_live_quotes()   # 지난 실행의 표시는 끄고, 새 체결이 오면 다시 켠다
        started_m = self._cur_m(date)
        if started_m > 0:
            for s in self.universe:
                self.refetch[s].update(range(0, started_m + 1))
            self._refresh_index(date)
        session = None
        backoff = 1.0
        disc_from: float | None = None
        last_index_m = -1
        last_universe = self.now()
        while not self._stop() and self.now() < close + self.s.live_bar_grace_s + 60:
            # --- 연결
            if session is None or session.stats.gave_up or not session.connected:
                if session is not None:
                    disc_from = disc_from or self.now()
                    try:
                        session.close()
                    except Exception:  # noqa: BLE001
                        pass
                    session = None
                if self.now() < close:
                    try:
                        session = self._open_session()
                        if disc_from is not None:
                            self._record_gap(date, disc_from, self.now(), "ws_disconnect")
                            disc_from = None
                        cm = self._cur_m(date)
                        if 0 <= cm < MINUTES:
                            agg.mark_partial(self.universe, cm)
                        backoff = 1.0
                    except Exception as e:  # noqa: BLE001
                        self.ws_state = "reconnecting"
                        disc_from = disc_from or self.now()
                        self._err(f"WebSocket 연결 실패({type(e).__name__}): {e}. {backoff:.0f}초 뒤 재시도")
                        self.reconnects += 1
                        self.heartbeat("reconnecting", force=True)
                        self._work(date, budget_s=backoff)  # 기다리는 동안 REST 보완은 계속
                        backoff = min(self.s.live_reconnect_max_s, backoff * 2)
                        continue
            # --- 수신
            if session is not None:
                n_before = len(session.stats.reconnects)
                try:
                    session.pump_until(self.clock.mono_ns() + int(1e9))
                except (ConnectionLost, OSError) as e:
                    self._err(f"수신 중 끊김: {e}")
                    session.connected = False
                session.events.clear()  # 이벤트는 집계기로 넘겼으므로 메모리에 쌓지 않는다
                for rec in session.stats.reconnects[n_before:]:
                    self.reconnects += 1
                    now_w, now_m = self.now(), self.clock.mono_ns()
                    t0 = now_w - (now_m - rec.disconnected_mono_ns) / 1e9
                    if rec.reconnected_mono_ns is not None:  # 세션 안에서 재접속 성공
                        self._record_gap(date, t0, now_w, "ws_reconnect")
                    else:  # 세션이 포기함 → 바깥 재접속 루프가 끊김 구간을 기록
                        disc_from = disc_from or t0
                self.ws_state = "connected" if session.connected and not session.stats.gave_up else "reconnecting"
            else:
                self._sleep(1.0)
            self._write_quotes(date)
            # --- 분봉 확정
            upto = min(MINUTES, minute_index(self.now() - self.s.live_bar_grace_s, date)) if self.now() - self.s.live_bar_grace_s >= base else 0
            if self.now() >= close + self.s.live_bar_grace_s:
                upto = MINUTES
            if upto > agg.flushed_upto:
                self._flush(date, upto)
            # --- 지수·구독 대상
            if upto - 1 > last_index_m and upto > 0:
                last_index_m = upto - 1
                self._refresh_index(date)
            every = self.s.live_universe_rebalance_s if self.uni_info.get("mode") == "trend" else self.s.live_universe_refresh_s  # 복귀 상태는 예전 주기
            if self.now() - last_universe >= every and self.now() < close and session is not None:
                last_universe = self.now()
                if self.s.live_universe_mode == "trend":
                    self._rebalance(session, date)
                else:
                    self._grow_universe(session, date)
            if session is not None and session.connected and self.now() < close:
                self._pin_watched(session, date)
                self._follow_views(session, date)
                self._follow_books(session, date)
            self._work(date, budget_s=0.0)
            self.heartbeat("collecting")
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
        self.ws_state = "closed"
        self._write_quotes(date, force=True)
        self._flush(date, MINUTES)
        self._refresh_index(date)
        self._work(date, budget_s=None)  # 남은 보완 모두
        res = {"status": "장 마감 수집 종료", "date": date, "universe": len(self.universe), "events": agg.events,
               "reconnects": self.reconnects, "gaps": self.gaps, "bars": self.db.scalar("SELECT COUNT(*) FROM bars_1m WHERE date=?", (date,)),
               "source_stats": dict(self.src.stats)}
        self.heartbeat("closed", force=True, last_session=res)
        return res

    # ---------------------------------------------------------------- 부품
    def _cur_m(self, date: str) -> int:
        return int((self.now() - day_open_ts(date)) // 60)

    def _excluded_kinds(self) -> set[str]:
        return {k.strip() for k in (self.s.live_universe_exclude_kinds or "").split(",") if k.strip()}

    def _ranked(self, n: int) -> list[str]:
        """거래대금 순위 상위 n종목(실시간 구독 제외 종류는 빼고 다음 순위로 채움). 종류는 종목 마스터, 없으면 이름으로 추정."""
        ex = self._excluded_kinds()
        rows = self.src.ranking(min(300, n + 150) if ex else n)  # 제외분만큼 더 받아 빈자리를 다음 순위로(순위 조회는 최대 300)
        if not ex:
            return [r["symbol"] for r in rows][:n]
        kinds = {r[0]: r[1] for r in self.db.rows("SELECT symbol, kind FROM symbols")}
        out = []
        for r in rows:
            sym = r["symbol"]
            k = kinds.get(sym)
            if k in ex or ((k is None or k == "unclassified") and classify_kind(sym, r.get("name") or "") in ex):
                continue
            out.append(sym)
        return out[:n]

    def _initial_universe(self, date: str) -> list[str]:
        top = max(1, min(self.s.live_universe_top_n, WS_SYMBOL_LIMIT - 10))
        syms: list[str] = []
        try:
            syms = self._ranked(top)
        except ProviderError as e:
            self._err(f"거래대금 순위 조회 실패: {e.safe_message}")
        if len(syms) < top:  # 장 시작 전 순위가 비면 직전 거래일 거래대금 상위로 시작
            prev = self.store.last_trading_day_before(date)
            if prev:
                ex = sorted(self._excluded_kinds())
                q = ",".join("?" for _ in ex)
                sql = ("SELECT b.symbol FROM bars_1m b LEFT JOIN symbols s ON s.symbol=b.symbol WHERE b.date=? "
                       + (f"AND COALESCE(s.kind, '') NOT IN ({q}) " if ex else "")
                       + "GROUP BY b.symbol ORDER BY SUM(b.value) DESC LIMIT ?")
                for (s,) in self.db.rows(sql, (prev, *ex, top)):
                    if s not in syms:
                        syms.append(s)
        watched = self._watched()
        if self.s.live_universe_mode == "trend":
            trend, why = self._trend(date)
            self.uni_info = {"mode": "trend" if trend is not None else "fallback", "why": why}
            if trend is not None:
                return self.planner.initial(watched, syms[:top], trend, self.now())
        out = list(dict.fromkeys(syms[:top] + watched))
        return out[:WS_SYMBOL_LIMIT]

    def _watched(self) -> list[str]:
        """늘 구독할 관찰 종목. 관찰 화면에 보이는 목록과 같은 규칙(watchlist.py)."""
        return watchlist.symbols(self.db, self.date or self.now_kst().date().isoformat(), carry=self.s.watch_carry)

    def _pin_watched(self, session: RealtimeSession, date: str) -> None:
        """새로 등록한 관찰은 10분 주기 교체를 기다리지 않고 빈자리에 바로 구독한다(자리가 없으면 다음 교체 때)."""
        if self.now() - self._watch_at < WATCH_CHECK_S:
            return
        self._watch_at = self.now()
        watched = self._watched()
        self._keep(watched)
        self._make_room(session, date, sum(s not in self.universe for s in watched))
        new = [s for s in watched if s not in self.universe][: max(0, WS_SYMBOL_LIMIT - len(self.universe))]
        if new:
            self._add(session, new, date)

    # ---------------------------------------------------------------- 보고 있는 종목 임시 구독(STOCK-RT-02)
    def _keep(self, syms: list[str]) -> list[str]:
        """임시 구독 중인데 정식 몫(관찰·거래대금·추세)이 된 종목을 임시 목록에서 뺀다(구독은 그대로). 뺀 종목을 돌려준다."""
        moved = [s for s in syms if s in self.views]
        for s in moved:
            self.views.pop(s)
        return moved

    def _make_room(self, session: RealtimeSession, date: str, need: int) -> None:
        """정식 몫이 들어올 자리가 모자라면 오래 안 본 임시 구독부터 뺀다."""
        over = len(self.universe) + need - WS_SYMBOL_LIMIT
        if over > 0 and self.views:
            self._drop_views(session, date, sorted(self.views, key=self.views.get)[:over])

    def _drop_views(self, session: RealtimeSession, date: str, syms: list[str]) -> None:
        for s in syms:
            self.views.pop(s, None)
        if syms:
            self._remove(session, syms, date)

    def _follow_views(self, session: RealtimeSession, date: str) -> None:
        """회원이 열어 둔 구독 밖 종목을 빈자리에서 잠깐 받는다. 관찰·거래대금·추세 종목은 밀어내지 않는다."""
        cap = self.s.live_view_max
        if (cap <= 0 and not self.views) or self.now() - self._view_at < VIEW_CHECK_S:
            return
        self._view_at = self.now()
        seen = {s: float(at) for s, at in self.db.rows(
            "SELECT v.symbol, v.seen_at FROM live_views v JOIN symbols s ON s.symbol=v.symbol WHERE v.seen_at>? AND s.delisted_date IS NULL "
            "ORDER BY v.seen_at DESC, v.symbol", (int(self.now()) - self.s.live_view_ttl_s,))}
        want = [s for s in seen if s in self.views or s not in self.universe][:cap]
        self._drop_views(session, date, [s for s in self.views if s not in want])
        for s in self.views:
            self.views[s] = seen[s]
        new = [s for s in want if s not in self.views][: max(0, min(VIEW_ADD_MAX, WS_SYMBOL_LIMIT - len(self.universe)))]
        if new:
            self._add(session, new, date)
            self.views.update({s: seen[s] for s in new})
            self.refetch = defaultdict(set, {**{s: self.refetch[s] for s in new}, **self.refetch})   # 보고 있는 종목의 분봉을 먼저 받는다

    def _follow_books(self, session: RealtimeSession, date: str) -> None:
        """관찰 종목 몇 개의 호가(0D)를 따로 등록한다. 체결 구독 한도에 같이 세는지 확인되지 않아 합이 한도를 넘지 않게만 받는다."""
        cap, proto = self.s.live_book_max, session.p
        if cap <= 0 or self._book_off or not hasattr(proto, "on_book") or self.now() - self._book_at < BOOK_CHECK_S:
            return
        self._book_at = self.now()
        want = [s for s in self._watched() if s in self.universe][: max(0, min(cap, WS_SYMBOL_LIMIT - len(self.universe)))]
        link = (id(session), len(session.stats.reconnects))
        have = self.book_syms if self._book_on == link else []     # 다시 연결되면 등록이 사라진다
        gone, new = [s for s in have if s not in want], [s for s in want if s not in have]
        proto.on_book = self._on_book
        self.book_syms, self._book_on = want, link
        try:
            if gone:
                session.conn.send(proto.unsubscribe_packet(gone, ["0D"], BOOK_GROUP))
            if new:
                st, why = session.request(proto.subscribe_packet(new, ["0D"], BOOK_GROUP))
                if st != "ok":
                    self.book_syms, self._book_off = [], True     # 체결 수신이 먼저다. 이 날은 호가를 다시 시도하지 않는다
                    self._err(f"호가 등록 실패({st}): {why}")
        except ConnectionLost:
            session.connected = False

    def _on_book(self, symbol: str, b: dict[str, Any]) -> None:
        if symbol in self.book_syms and b["levels"]:
            self.books[symbol] = b

    def _write_books(self, date: str) -> None:
        if not self.books:
            return
        rows, self.books, now = list(self.books.items()), {}, int(self.now())
        out = []
        for s, b in rows:
            t = str(b["time"] or "")
            ts = day_open_ts(date) - 9 * 3600 + int(t[:2]) * 3600 + int(t[2:4]) * 60 + int(t[4:6]) if len(t) >= 6 and t[:6].isdigit() else now
            out.append((s, ts, b["ask_total"], b["bid_total"], json.dumps(b["levels"])))
        try:
            self.store.write_live_books(date, out, at=now)
        except Exception as e:  # noqa: BLE001
            self._err(f"호가 저장 실패: {type(e).__name__}")

    def _write_quotes(self, date: str, force: bool = False) -> None:
        """화면용 마지막 체결가 저장. 표시용이라 실패해도 수집은 계속한다(다음 차례에 다시 쓴다)."""
        every = self.s.live_quote_write_s
        if every <= 0 or self.agg is None or not (force or self.now() - self._quotes_at >= every):
            return
        self._quotes_at = self.now()
        self._write_books(date)
        rows = [r for r in self.agg.take_quotes() if r[0] not in self._dropped]
        try:
            self.store.write_live_quotes(date, rows, at=int(self.now()))
        except Exception as e:  # noqa: BLE001
            self.agg.fresh.update(r[0] for r in rows)
            self._err(f"현재가 저장 실패: {type(e).__name__}")

    def _trend(self, date: str) -> tuple[list[str] | None, str]:
        kinds = {r[0]: r[1] for r in self.db.rows("SELECT symbol, kind FROM symbols")}
        return read_trend_picks(self.s, date, self.now(), exclude_kinds=self._excluded_kinds(), kinds=kinds)

    def _rebalance(self, session: RealtimeSession, date: str) -> None:
        """고정·거래대금·추세 몫으로 구독 교체(최대 swap_max). 추세 표를 못 쓰면 예전 방식(넓히기만)."""
        trend, why = self._trend(date)
        if trend is None:
            if self.uni_info.get("mode") != "fallback":
                self._err(f"구독 선정: 추세 못 씀({why}) → 거래대금 순위 방식으로 복귀")
            self.uni_info = {**self.uni_info, "mode": "fallback", "why": why}
            self._grow_universe(session, date)
            return
        try:
            ranked = self._ranked(self.s.live_universe_top_n)
        except ProviderError as e:
            self._err(f"순위 갱신 실패: {e.safe_message}")
            return
        p = self.planner.plan([s for s in self.universe if s not in self.views], self._watched(), ranked, trend, self.now())
        if p.remove:
            self._remove(session, p.remove, date)
        kept = set(self._keep(p.add))
        fresh = [s for s in p.add if s not in kept]
        if fresh:
            self._make_room(session, date, len(fresh))
            self._add(session, fresh, date)
        last = {"at": int(self.now()), "added": p.add, "removed": p.remove, **p.info}
        hist = (self.uni_info.get("history") or [])[-11:] + [{"at": last["at"], "added": len(p.add), "removed": len(p.remove)}]
        self.uni_info = {"mode": "trend", "why": "ok", "last": last, "history": hist,
                         "swaps_today": int(self.uni_info.get("swaps_today") or 0) + len(p.add)}
        if p.add or p.remove:
            log.info("구독 교체: +%d -%d (목표 %d, 대기 %s)", len(p.add), len(p.remove), p.info["target"], p.info)

    def _remove(self, session: RealtimeSession, syms: list[str], date: str) -> None:
        try:
            session.unsubscribe(syms, reason="구독 교체")
        except ConnectionLost:
            session.connected = False
        gone = set(syms)
        self._dropped |= gone
        self.store.drop_live_quotes(gone)
        self.universe = [s for s in self.universe if s not in gone]
        cm = self._cur_m(date)
        if self.agg is not None and 0 <= cm < MINUTES:
            self.agg.mark_partial(syms, cm)  # 뺀 분의 WebSocket 봉은 쓰지 않고 REST 로
            for s in syms:
                self.refetch[s].add(cm)

    def _add(self, session: RealtimeSession, new: list[str], date: str) -> None:
        self._dropped -= set(new)
        self.store.ensure_placeholder_symbols(new, date)
        try:
            session.subscribe(new)
        except ConnectionLost:
            session.connected = False
        self.universe += [s for s in new if s not in self.universe]
        cm = self._cur_m(date)
        if self.agg is not None and 0 <= cm < MINUTES:
            self.agg.mark_partial(new, cm)
        for s in new:  # 편입 전 분봉은 REST로
            self.refetch[s].update(range(0, max(0, cm) + 1))

    def _on_event(self, ev: MarketEvent) -> None:
        if self.agg is not None and ev.symbol not in self._dropped:
            self.agg.add(ev)

    def _raw_trade_sampler(self):
        """진단: 키움 0B 원본 값 일부를 <data_dir>/diag/kiwoom_0b_<날짜>.jsonl 에 남긴다(체결강도 저장 전 형식 확인용).
        하루 live_diag_0b_max 건까지, 같은 종목은 1분에 1건만. 체결 자료 값만 있고 비밀값은 없다. 0 이면 끔."""
        limit = int(self.s.live_diag_0b_max)
        if limit <= 0:
            return None
        state = {"date": None, "n": 0, "seen": set()}
        d = os.path.join(self.s.data_dir, "diag")

        def sample(symbol: str, vals: dict) -> None:
            now = self.now()
            day = datetime.fromtimestamp(now, tz=KST).date().isoformat()
            if state["date"] != day:
                state.update(date=day, n=0, seen=set())
            if state["n"] >= limit:
                return
            key = (symbol, int(now // 60))
            if key in state["seen"]:
                return
            state["seen"].add(key)
            state["n"] += 1
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, f"kiwoom_0b_{day}.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"recv": int(now), "symbol": symbol, **vals}, ensure_ascii=False) + "\n")

        return sample

    def _open_session(self) -> RealtimeSession:
        self.ws_state = "connecting"
        proto = self.src.ws_protocol()
        if hasattr(proto, "on_raw_trade"):
            proto.on_raw_trade = self._raw_trade_sampler()
        sess = self._session_factory(proto, self.src.ws_connect, self.clock, ack_timeout_s=5.0,
                                     max_reconnect_attempts=3, reconnect_backoff=RetryPolicy(max_attempts=3, base_backoff_s=1.0, max_backoff_s=8.0),
                                     on_event=self._on_event)
        sess.open()
        if self.universe:
            recs = sess.subscribe(self.universe)
            bad = [r.symbol for r in recs if r.status != "ok"]
            if bad:
                self._err(f"구독 거절·무응답 {len(bad)}종목(REST로 보완): {bad[:5]}")
                for s in bad:
                    self.refetch[s].update(range(0, max(0, self._cur_m(self.date or "")) + 1))
        self.ws_state = "connected"
        return sess

    def _grow_universe(self, session: RealtimeSession, date: str) -> None:
        try:
            ranked = self._ranked(self.s.live_universe_top_n)
        except ProviderError as e:
            self._err(f"순위 갱신 실패: {e.safe_message}")
            return
        self._keep(ranked)
        self._make_room(session, date, sum(s not in self.universe for s in ranked))
        new = [s for s in ranked if s not in self.universe][: max(0, WS_SYMBOL_LIMIT - len(self.universe))]
        if not new:
            return
        self._add(session, new, date)

    def _flush(self, date: str, upto: int) -> None:
        assert self.agg is not None
        side = self.agg.flush_side(upto)  # flush 가 partial 을 지우기 전에
        done, refetch = self.agg.flush(upto)
        now = int(self.now())
        with self.db.tx():
            for s, rows in done.items():
                self.store.write_bars(s, date, rows, src="kiwoom_ws", avail=now, overwrite=True)
            if side:
                self.store.write_trade_side(date, side, avail=now)
        for s, ms in refetch.items():
            self.refetch[s].update(ms)

    def _refresh_index(self, date: str) -> None:
        try:
            rows = self.src.index_bars(date)
        except ProviderError as e:
            self._err(f"지수 분봉 조회 실패: {e.safe_message}")
            return
        cut = self._cur_m(date)
        rows = [(m, v) for m, v in rows if m < cut]  # 진행 중인 분은 저장하지 않는다
        self.store.write_index(date, rows, avail=int(self.now()), overwrite=True)

    def _work(self, date: str, budget_s: float | None) -> None:
        """REST 보완 대기열 처리. budget_s=0 이면 이번 회차에 1종목만, None 이면 전부."""
        t_end = None if budget_s is None else self.now() + budget_s
        done_any = False
        cut = self._cur_m(date)
        if self.agg is not None:
            cut = min(cut, self.agg.flushed_upto)  # 확정 저장이 끝난 분만 REST로 덮는다(부분 봉과 경합 방지)
        for s in list(self.refetch):
            if self._stop():
                return
            need = {m for m in self.refetch[s] if m < cut and m < MINUTES}
            if not need:
                if not any(m >= cut for m in self.refetch[s]):
                    self.refetch.pop(s, None)
                continue
            if done_any and t_end is not None and self.now() >= t_end:
                break
            try:
                rows, src = self.src.symbol_bars(s, date, need)
            except Exception as e:  # noqa: BLE001 — 한 종목 실패가 수집 전체를 멈추지 않게
                self._err(f"분봉 보완 실패 {s}: {type(e).__name__}")
                rows, src = [], "none"
            self.store.write_bars(s, date, rows, src=src, avail=int(self.now()), overwrite=True)
            self.refetch[s] -= need
            if not self.refetch[s]:
                self.refetch.pop(s, None)
            done_any = True
            if budget_s == 0.0:
                break
        if budget_s and t_end is not None and self.now() < t_end:
            self._sleep(t_end - self.now())

    def _record_gap(self, date: str, t0: float, t1: float, kind: str) -> None:
        base = day_open_ts(date)
        if t1 <= base or t0 >= base + MINUTES * 60:
            return
        m0 = max(0, int((t0 - base) // 60))
        m1 = min(MINUTES - 1, int((t1 - base) // 60))
        self.gaps += 1
        self.store.add_gap(date, None, m0, m1, kind, f"실시간 수신 끊김 {int(t1 - t0)}초. 해당 분은 REST 분봉으로 보완 시도(틱 순서는 복원 안 함)")
        for m in range(m0, m1 + 1):
            if self.agg is not None:
                self.agg.mark_partial(self.universe, m)  # 끊긴 분의 WebSocket 봉은 쓰지 않음
            for s in self.universe:
                self.refetch[s].add(m)


def install_signal_stop() -> Callable[[], bool]:
    flag = {"stop": False}

    def _h(*_: Any) -> None:
        flag["stop"] = True

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _h)
        except (ValueError, OSError):
            pass
    return lambda: flag["stop"]


def epoch() -> float:
    return time.time()
