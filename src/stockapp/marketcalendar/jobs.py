"""정해진 시각의 일정·통계 갱신. 수집 워커(md-auto) 한 곳이 맡는다(웹·n8n 은 돌리지 않음).

  06:00  공식 페이지·앞으로의 개장일 확인, 규칙 일정 이력 갱신, NAS 보관
  08:20  장 시작 전 다시 확인(아침에 실패한 곳만)
  15:50  장 마감 뒤 다시 확인(실패한 곳만)
  16:20~ 지수 하루 요약(만기일 비교). 그날 자료가 다 들어올 때까지 40분마다, 다음 날 아침에 한 번 더

처음 켜졌을 때와 관리자가 '다시 확인'을 눌렀을 때도 같은 길로 한 번 돈다. 한 곳이 실패해도 나머지는 계속하고, 실패·빈 결과로 저장된 일정을 지우지 않는다.
상태(meta mc.status)와 요청(meta mc.request)은 운영 DB 에 두어 화면이 NAS 없이 읽는다.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any, Callable

from ..autocollect.markets import KST, Calendar
from ..backfill import store as S
from . import closures, days, rules, sources, store
from .kinds import KINDS
from .service import META_STATUS

log = logging.getLogger("stockapp.marketcalendar")
META_REQUEST = "mc.request"
COLLECT, RETRY, STATS_FROM, STATS_TO = "06:00", ("08:20", "15:50"), "16:20", "23:30"
STATS_EVERY_S, REQUEST_MAX_AGE_S = 2400, 3 * 3600
AHEAD_DAYS, BACK_DAYS = 400, 40
CORP_SYMBOLS = 30


def status(db: Any) -> dict[str, Any]:
    return S.load_meta(db, META_STATUS) or {}


def request(db: Any, kind: str, now: int, by: str | None) -> dict[str, Any]:
    """관리자 요청(웹): 표시만 하고 실제 확인은 수집 워커가 한다."""
    if kind not in ("collect", "preview", "stats"):
        raise ValueError("요청 종류 오류")
    S.save_meta(db, META_REQUEST, {"kind": kind, "at": now, "by": by})
    return {"requested": kind, "note": "수집 워커가 곧 확인합니다. 과거 자료를 길게 받는 중이면 그 구간이 끝난 뒤에 시작합니다."}


class Jobs:
    def __init__(self, *, db: Any, cal: Callable[[], Calendar], now: Callable[[], float], transport: Any | None = None, external_ok: Callable[[], bool] = lambda: False, kis: Callable[[], Any | None] = lambda: None,
                 nas: Callable[[Callable[[Any], Any]], Any] | None = None, on_change: Callable[[], Any] | None = None) -> None:
        self.db, self.cal, self.now_fn, self.tr, self.external_ok, self.kis, self.nas, self.on_change = db, cal, now, transport, external_ok, kis, nas, on_change

    # ------------------------------------------------------------ 언제
    def due(self, now: int) -> str | None:
        """지금 할 일 하나: request 종류 · collect(전체) · retry(실패한 곳만) · stats."""
        r = S.load_meta(self.db, META_REQUEST)
        if r:
            if now - int(r["at"]) <= REQUEST_MAX_AGE_S:
                return f"request:{r['kind']}"
            S.save_meta(self.db, META_REQUEST, {})
        m, k = status(self.db), datetime.fromtimestamp(now, KST)
        day, hm = k.date().isoformat(), k.strftime("%H:%M")
        slots = m.get("slots") if m.get("date") == day else {}
        if not m.get("last_try") or (hm >= COLLECT and "collect" not in (slots or {})):
            return "collect"
        for t in RETRY:
            if hm >= t and t not in (slots or {}):
                return f"retry:{t}"
        st = m.get("stats") or {}
        if not st.get("at") or (not st.get("complete") and now - int(st["at"]) >= 600) or (hm >= COLLECT and st.get("morning") != day):
            return "stats"
        if STATS_FROM <= hm <= STATS_TO and self.cal().status("KRX", k.date()) != "closed" and st.get("full") != day and now - int(st["at"]) >= STATS_EVERY_S:
            return "stats"
        return None

    def tick(self) -> dict[str, Any] | None:
        if not store.has_tables(self.db):
            return None
        now = int(self.now_fn())
        what = self.due(now)
        if what is None:
            return None
        if what.startswith("request:"):
            S.save_meta(self.db, META_REQUEST, {})
            what = what[8:]
            if what == "preview":
                return self.collect(now, dry_run=True)
        if what == "stats":
            return self.stats(now)
        only = None
        if what.startswith("retry:"):
            only = {k for k, v in (status(self.db).get("sources") or {}).items() if v.get("error")}
        r = self.collect(now, only=only)
        self._mark(now, what.removeprefix("retry:"))
        return r

    def _mark(self, now: int, slot: str) -> None:
        m, day = status(self.db), datetime.fromtimestamp(now, KST).date().isoformat()
        slots = m.get("slots") or {} if m.get("date") == day else {}
        S.save_meta(self.db, META_STATUS, {**m, "date": day, "slots": {**slots, slot: now}})

    # ------------------------------------------------------------ 일정
    def collect(self, now: int, *, only: set[str] | None = None, dry_run: bool = False) -> dict[str, Any]:
        m = status(self.db)
        src: dict[str, Any] = dict(m.get("sources") or {})
        today = datetime.fromtimestamp(now, KST).date()
        tot = {"new": 0, "changed": 0, "same": 0}
        conflicts: list[dict[str, Any]] = []
        changes: list[dict[str, Any]] = []

        def put(items: list[dict[str, Any]]) -> dict[str, Any]:
            r = store.upsert(self.db, items, now, dry_run=dry_run)
            for k in tot:
                tot[k] += r[k]
            conflicts.extend(r["conflicts"])
            changes.extend(r["changes"])
            return r

        def one(key: str, name: str, fn: Callable[[], dict[str, Any]]) -> None:
            if only is not None and key not in only:
                return
            old = src.get(key) or {}
            try:
                src[key] = {**fn(), "name": name, "last_try": now, "last_ok": now, "error": None}
            except Exception as e:  # noqa: BLE001 - 한 곳의 실패가 나머지를 막지 않게(저장된 일정은 그대로)
                log.warning("시장 일정 확인 실패(%s): %s", key, type(e).__name__)
                src[key] = {**old, "name": name, "last_try": now, "error": str(e)[:160] if isinstance(e, sources.SourceError) else type(e).__name__}

        put(store.seed_items())
        ext = self.tr is not None and self.external_ok()
        if ext:
            one("kis_open", "국내 개장일(한국투자증권 조회)", lambda: self._open_days(now, today, dry_run))
            for k, (name, types, fn) in sources.PAGES.items():
                def go(fn: sources.Fn = fn, types: tuple[str, ...] = types) -> dict[str, Any]:
                    items = fn(self.tr, now)
                    r = put(items)
                    return {"n": len(items), "new": r["new"], "changed": r["changed"], "missing": self._missing(types, {x["sid"] for x in items}, today, max(x["local_date"] for x in items))}
                one(k, name, go)
            one("kis_div", "관심 종목 배당 기준일(한국투자증권 조회)", lambda: self._dividends(put, now, today))
        put(self._rule_rows(now, today))
        for k, (name, types, why) in sources.FILE_ONLY.items():
            last = self.db.scalar(f"SELECT MAX(local_date) FROM mc_schedule WHERE type IN ({','.join('?' * len(types))})", types)
            src[k] = {"name": name, "blocked": why, "until": last, "error": None}
        res = {"at": now, "new": tot["new"], "changed": tot["changed"], "conflicts": conflicts[:50], "changes": changes[:50], "external": ext}
        if dry_run:
            S.save_meta(self.db, "mc.preview", {**res, "sources": src})
            return {"kind": "preview", **res}
        good = [v for v in src.values() if not v.get("blocked")]
        cal_bad = closures.conflicts({d: r for d, r in ((S.load_meta(self.db, "ac.calendar") or {}).get("markets") or {}).get("KRX", {}).items()}, (S.load_meta(self.db, closures.META_BROKER) or {}).get("days"))
        S.save_meta(self.db, META_STATUS, {**m, "sources": src, "last_try": now, "last_ok": now if good and all(not v.get("error") for v in good) else m.get("last_ok"), "last_result": res, "calendar_conflicts": cal_bad[:30]})
        self._nas_sync(now)
        if tot["new"] or tot["changed"]:
            self._changed()
        return {"kind": "collect", **res, "errors": {k: v["error"] for k, v in src.items() if v.get("error")}}

    def _missing(self, types: tuple[str, ...], got: set[str], today: date, upto: str) -> list[str]:
        """공식 목록에서 보이지 않게 된 앞으로의 일정(취소로 보지 않고 관리자에게만 알림)."""
        return [x["sid"] for x in store.pick(self.db, today.isoformat(), upto, as_of=None) if x["type"] in types and x["sid"] not in got][:20]

    def _open_days(self, now: int, today: date, dry_run: bool) -> dict[str, Any]:
        k = self.kis()
        if k is None:
            raise sources.SourceError("한국투자증권 키 미설정")
        new = sources.kis_open_days(k, today)
        if not dry_run:
            old = (S.load_meta(self.db, closures.META_BROKER) or {}).get("days") or {}
            keep = {d: v for d, v in old.items() if d >= (today - timedelta(days=30)).isoformat()}
            S.save_meta(self.db, closures.META_BROKER, {"days": {**keep, **new}, "at": now})
        return {"n": len(new), "until": max(new)}

    def _dividends(self, put: Callable[[list[dict[str, Any]]], dict[str, Any]], now: int, today: date) -> dict[str, Any]:
        k = self.kis()
        if k is None:
            raise sources.SourceError("한국투자증권 키 미설정")
        sy = {str(r[0]): str(r[1] or r[0]) for r in self.db.rows("SELECT DISTINCT w.symbol, s.name FROM watchlist w LEFT JOIN symbols s ON s.symbol=w.symbol WHERE w.active=1 ORDER BY w.symbol LIMIT ?", (CORP_SYMBOLS,))
              if len(str(r[0])) == 6}
        items = sources.kis_dividends(k, sy, today - timedelta(days=30), today + timedelta(days=120), now) if sy else []
        r = put(items)
        return {"n": len(items), "symbols": len(sy), "new": r["new"], "changed": r["changed"]}

    def _rule_rows(self, now: int, today: date) -> list[dict[str, Any]]:
        """규칙으로 계산한 만기·지수 변경의 이력(달력이 바뀌어 날짜가 옮겨지면 새 개정판이 생긴다). 화면의 날짜는 늘 그 자리에서 계산한다."""
        out = [x for x in rules.generate(self.cal(), today - timedelta(days=BACK_DAYS), today + timedelta(days=AHEAD_DAYS)) if KINDS[x["type"]].group in ("expiry", "index") and not KINDS[x["type"]].minor]
        return [{**x, "fetched_at": now} for x in out]

    def _nas_sync(self, now: int) -> None:
        m = status(self.db)
        try:
            r = self.nas(lambda nas: store.push(self.db, nas)) if self.nas else {"ok": None}
            S.save_meta(self.db, META_STATUS, {**m, "nas": {"at": now, **r}})
        except Exception as e:  # noqa: BLE001 - NAS 가 꺼져 있어도 화면·이야기는 계속. 다음 확인 때 남은 것부터
            S.save_meta(self.db, META_STATUS, {**m, "nas": {**(m.get("nas") or {}), "ok": False, "error": type(e).__name__, "tried_at": now}})

    # ------------------------------------------------------------ 만기일 비교 자료
    def stats(self, now: int) -> dict[str, Any]:
        m = status(self.db)
        k = datetime.fromtimestamp(now, KST)
        st = dict(m.get("stats") or {})
        try:
            if self.nas is None:
                raise sources.SourceError("NAS 미설정")
            r = days.update(self.db, self.nas, self.cal(), now)
            row = self.db.one("SELECT last30, ret FROM mc_day WHERE code='KOSPI' AND date=?", (k.date().isoformat(),))
            st = {"at": now, "ok_at": now, "error": None, "changed": r["changed"], "complete": r["complete"], "coverage": r["coverage"], "full": k.date().isoformat() if row and row["last30"] is not None else st.get("full")}
        except Exception as e:  # noqa: BLE001
            log.warning("지수 하루 요약 실패: %s", type(e).__name__)
            st.update(at=now, error=str(e)[:160] if isinstance(e, sources.SourceError) else type(e).__name__)
            r = {"changed": 0}
        st["morning"] = k.date().isoformat() if k.strftime("%H:%M") >= COLLECT else st.get("morning")
        S.save_meta(self.db, META_STATUS, {**status(self.db), "stats": st})
        if r["changed"]:
            self._changed()
        return {"kind": "stats", **st}

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception as e:  # noqa: BLE001 - 이야기 다시 엮기 실패가 일정 저장을 되돌리지 않게
                log.warning("일정 변경 뒤 이야기 갱신 실패: %s", type(e).__name__)
