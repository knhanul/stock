"""정해진 시각의 시장 이야기 생성(D-176). 웹 서버 안의 스레드 하나가 맡아, 수집 워커·n8n 이 멈춰 있어도 그때 있는 자료로 만든다.

- 거래일의 STOCKAPP_MD_STORY_TIMES(한국 시각)마다 한 번. 빈 값이면 끔. 실시세 모드에서 stockapp serve 만 시작한다(create_app 만으로는 돌지 않음).
- 수집 완료나 종가를 기다리지 않는다. 빠진 자료는 이야기에 그대로 '없음·오래됨'으로 적힌다. 내용이 앞 이야기와 같으면 새 버전을 만들지 않는다(장중은 그때의 지수 등락이 내용에 들어간다, D-198).
- 실패하면(NAS 끊김 등) 같은 구분(장전·장중·장후) 안에서 다음 예정 시각 전까지 간격을 늘리며 다시 시도한다. 지나간 예정은 뒤늦게 만들지 않는다.
- 자료가 새로 들어왔을 때의 갱신은 예전처럼 수집 워커(MarketStoryService.auto)가 한다. 외부 공급처 호출 없음, NAS 는 읽기만.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Any

from ..analysis.service import NotReady
from ..analysis.state import KST
from ..backfill import store as S

log = logging.getLogger("stockapp.marketstory")
META = "ms.schedule"                    # 오늘 예정별 결과(하루치만). 다시 시작해도 같은 예정을 두 번 만들지 않는다
POLL_S = 20
RETRY_S, RETRY_MAX_S = 300, 1800
OPEN_M, CLOSE_M = 540, 930              # 장전·장중·장후 경계(analysis.state.resolve_time 과 같음)


def parse_times(text: str) -> list[str]:
    """'10:30,08:30' → 정렬된 목록. 빈 값이면 []. 형식은 settings.load 가 검사한다."""
    return sorted({x.strip() for x in (text or "").split(",") if x.strip()})


def _min(t: str) -> int:
    return int(t[:2]) * 60 + int(t[3:])


def _phase(m: int) -> int:
    return 0 if m < OPEN_M else 1 if m < CLOSE_M else 2


class StorySchedule:
    def __init__(self, svc: Any, times: list[str], *, live: bool) -> None:
        self.svc, self.times, self.enabled = svc, times, bool(live and times)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _now(self) -> datetime:
        return datetime.fromtimestamp(self.svc.now(), KST)

    def _slots(self, day: str) -> dict[str, dict[str, Any]]:
        m = S.load_meta(self.svc.db, META) or {}
        return dict(m.get("slots") or {}) if m.get("date") == day else {}

    def due(self, now: datetime) -> str | None:
        """지금 맡을 예정: 이미 지난 것 가운데 가장 최근 하나. 구분이 바뀌었으면 없음(지난 장전 이야기를 장중에 만들지 않음)."""
        m = now.hour * 60 + now.minute
        past = [t for t in self.times if _min(t) <= m]
        return past[-1] if past and _phase(_min(past[-1])) == _phase(m) else None

    def tick(self) -> dict[str, Any] | None:
        """할 일이 있으면 한 번 만들고 그 결과를, 없으면 None 을 돌려준다."""
        now = self._now()
        slot = self.due(now) if self.enabled else None
        if slot is None:
            return None
        day, at = now.date().isoformat(), int(now.timestamp())
        slots = self._slots(day)
        old = slots.get(slot) or {}
        if old and (old["state"] != "failed" or at < int(old["retry_at"])):
            return None
        tries = int(old.get("tries") or 0) + 1
        r: dict[str, Any] = {"at": at, "tries": tries}
        if not self.svc.cal().is_session("KRX", now.date()):
            r["state"] = "holiday"
        else:
            try:
                g = self.svc.generate({"date": day, "time": now.strftime("%H:%M")}, by="schedule")
                r.update(state="made" if g["created"] else "same", story_id=g["story_id"])
            except Exception as e:  # noqa: BLE001 - 실패를 남기고 다시 시도한다(스레드가 죽지 않게)
                known = isinstance(e, NotReady)
                r.update(state="failed", code=e.code if known else type(e).__name__, retry_at=at + min(RETRY_S * 2 ** (tries - 1), RETRY_MAX_S))
                if not known:
                    log.exception("정해진 시각 이야기 생성 오류(%s %s)", day, slot)
                if tries == 1:
                    self.svc.an._ops_log("market-story", f"정해진 시각 이야기 생성 실패 {day} {slot}: {r['code']}")
        S.save_meta(self.svc.db, META, {"date": day, "slots": {**slots, slot: r}})
        if r["state"] == "made":
            try:                                                        # 자동 조사가 켜져 있을 때만 대기열에 넣는다(한도·중복은 aistory 가 판단)
                self.svc.request_research(r["story_id"])
            except Exception:  # noqa: BLE001 - 조사 요청 실패가 이미 만든 이야기를 실패로 바꾸지 않게
                log.exception("조사 요청 오류(%s)", r["story_id"])
        return {"slot": slot, **r}

    def next_time(self) -> str | None:
        """오늘 남은 다음 예정(HH:MM). 꺼져 있거나 휴장일이면 없음."""
        now = self._now()
        if not self.running or not self.svc.cal().is_session("KRX", now.date()):
            return None
        return next((t for t in self.times if _min(t) > now.hour * 60 + now.minute), None)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if not self.enabled or self._thread is not None:
            return False
        self._thread = threading.Thread(target=self._run, name="story-schedule", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.wait(POLL_S):
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - 운영 DB 잠김 등은 다음 확인 때 다시
                log.exception("정해진 시각 이야기 확인 오류")

    def report(self) -> tuple[bool | None, str]:
        """관리자 진단용 (정상 여부, 설명). 운영 DB 기록만 읽는다."""
        if not self.times:
            return False, "꺼짐(STOCKAPP_MD_STORY_TIMES 빈 값)"
        head = f"거래일 {', '.join(self.times)}"
        if not self.running:
            return False, f"{head} · 웹 서버에서 돌고 있지 않음"
        now = self._now()
        m, slots, out = now.hour * 60 + now.minute, self._slots(now.date().isoformat()), []
        hm = lambda ts: datetime.fromtimestamp(int(ts), KST).strftime("%H:%M")  # noqa: E731
        cur = self.due(now)
        for t in (t for t in self.times if _min(t) <= m):
            r = slots.get(t)
            if r is None:
                out.append(f"{t} 곧 만듦" if t == cur else f"{t} 건너뜀(서버가 돌지 않았거나 앞 작업이 길었음)")
            elif r["state"] == "failed":
                out.append(f"{t} 실패({r['code']}, {r['tries']}번 시도" + (f", {hm(r['retry_at'])} 다시 시도)" if t == cur else ")"))
            else:
                out.append(f"{t} " + {"made": f"만듦({hm(r['at'])})", "same": "앞 이야기와 내용이 같아 그대로 둠", "holiday": "휴장일"}[r["state"]])
        last = slots.get(cur) if cur else None
        return (None if last is None else last["state"] != "failed"), f"{head} · 오늘: {', '.join(out) or '아직 예정 시각 전'}"
