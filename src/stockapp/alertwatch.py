"""관찰 알림 자동 판정(D-174). 관찰 화면을 열지 않아도 웹 서버 안의 스레드 하나가 새 분봉이 들어올 때마다 판정한다.

- 실시세 모드의 거래일 09:01 ~ 16:00 에만 돈다. 판정·중복 방지·반복 억제는 화면과 같은 monitor.watch_view 하나를 쓴다.
- 기록은 서비스 안(alerts 표)에만 남긴다. 밖으로 보내지 않는다. 외부 호출 없음.
- 완성된 분봉만 쓴다(실시간 현재가로 앞당겨 판정하지 않는다).
- STOCKAPP_ALERT_EVAL_S=0 이면 끈다. 스레드는 stockapp serve 가 시작한다(create_app 만으로는 시작하지 않음).
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from . import monitor, watchlist
from .timeutil import MINUTES, date_of, day_open_ts, kst

log = logging.getLogger("stockapp")
AFTER_CLOSE_S = 1800  # 장 마감 뒤 늦게 채워지는 분봉까지 본다


class AlertWatcher:
    def __init__(self, st) -> None:
        self.st = st
        self.interval = int(st.settings.alert_eval_s)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._done: tuple | None = None
        self.last_run: int | None = None
        self.failed = 0

    @property
    def enabled(self) -> bool:
        return self.st.live and self.interval > 0

    def due(self, now: int) -> bool:
        d = date_of(now)
        o = day_open_ts(d)
        return o + 60 <= now <= o + MINUTES * 60 + AFTER_CLOSE_S

    def tick(self) -> int:
        """한 번 판정하고 새로 만든 알림 수를 돌려준다. 새 자료도 새 분도 없으면 계산하지 않는다."""
        st = self.st
        now = st.clock.now()
        if not self.enabled or not self.due(now):
            return 0
        ctx = st.ctx(None, None, "live")
        if ctx.date != date_of(now):   # 휴장일, 또는 오늘 자료가 아직 없음
            return 0
        key = (ctx.date, st.repo.generation, now // 60)
        if key == self._done:
            return 0
        made = failed = 0
        for w in watchlist.active(st.db, ctx.date, carry=st.repo.watch_carry):
            if self._stop.is_set():
                break
            try:
                with st.lock:          # 관찰 하나씩 잠가 화면 요청이 오래 기다리지 않게 한다
                    made += len(monitor.watch_view(st.repo, ctx, w, st.settings.alert_cooldown_min, make_alerts=True)["new_alerts"])
            except Exception as e:  # noqa: BLE001 - 관찰 하나의 문제로 나머지 판정이 멈추지 않게
                failed += 1
                log.warning("관찰 %s 알림 판정 실패: %r", w["watch_id"], e)
        self._done, self.last_run, self.failed = key, now, failed
        return made

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.tick()
            except Exception as e:  # noqa: BLE001 - 다음 주기에 다시 시도
                log.warning("관찰 알림 판정 오류: %r", e)

    def start(self) -> bool:
        if not self.enabled or self._thread is not None:
            return False
        self._thread = threading.Thread(target=self._run, name="alert-watch", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def info(self) -> dict[str, Any]:
        """화면 표시용: 자동 판정이 켜져 있는지, 마지막 판정 시각, 판정하지 못한 관찰 수."""
        on = self._thread is not None and self._thread.is_alive()
        return {"on": on, "last_run_kst": kst(self.last_run) if self.last_run else None, "failed": self.failed}
