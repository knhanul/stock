"""시장 이야기 생성·보관·조회. 화면 열기(GET)는 운영 DB 만 읽는다: NAS·AI·외부 호출 없음.

- 이야기는 (날짜, 장전·장중·장후)마다 버전을 쌓는다. 내용(input_hash)이 같으면 새 버전을 만들지 않고, 저장한 버전은 고치지 않는다.
- origin 'live' = 기준시각 무렵에 실제로 만든 것, 'rebuilt' = 나중에 그 시점 자료만으로 다시 만든 것.
- 사건은 이야기 기준시각에 알 수 있던 것만 넣는다. 과거 사례의 사건은 그 사례 날짜 기준으로 '그때 알려진 것'과 '나중에 알려진 것'을 나눈다.
"""

from __future__ import annotations

import calendar
import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any, Callable

from ..aistory import policy
from ..aistory.events import STORY, sha
from ..aistory.queue import Conflict
from ..analysis import CALC_VER, calc
from ..analysis.config import digest
from ..analysis.service import AnalysisService, NotReady, compact
from ..analysis.similar import kst_ts
from ..analysis.state import KST, PHASE_KO, name
from ..autocollect.markets import Calendar, market_for
from ..provider_registry import BY_ID
from . import cal as story_cal
from .build import AFTER_RULE, build, slim_event

log = logging.getLogger("stockapp.marketstory")
LIVE_S = 3 * 3600                       # 기준시각 뒤 이 시간 안에 만들면 '그때 실제로 만든 이야기'
PRE_FROM, PRE_FORCE = "06:00", "08:30"  # 자동 생성: 이 전에는 장전 이야기를 만들지 않음 / 이 뒤에는 미국 종가가 없어도 만든다
POST_FORCE = "18:30"                    # 장후 이야기는 이때까지만 코스피 종가를 기다리고, 그 뒤에는 있는 자료로 만든다
EASY = {"not_built": "시장 이야기에 쓸 자료를 준비하고 있습니다. 준비가 끝나면 이 화면에 이야기가 나타납니다.", "schema": "시장 이야기에 쓸 저장 공간을 준비하고 있습니다.",
        "no_data": "이 시점에 쓸 수 있는 최근 자료가 아직 없습니다. 자료가 들어오면 이야기를 만들 수 있습니다."}      # 회원용 쉬운 안내(자세한 이유는 관리자 진단에서)
ORIGIN_KO = {"live": "그때 실제로 만든 이야기", "rebuilt": "나중에 그 시점 자료로 다시 만든 이야기"}
ASIA = {"KR", "JP", "CN", "HK", "TW"}
MARKET_SERIES = {"us_equity": ("IDX.US.SPX", "IDX.US.COMP"), "kr_equity": ("IDX.KR.KOSPI", "IDX.KR.KOSDAQ"), "global_equity": ("IDX.JP.N225", "IDX.DE.DAX"), "semis": ("IDX.US.SOX",),
                 "rates": ("RATE.US.UST10Y", "RATE.KR.KTB3Y"), "fx": ("FX.USDKRW", "FX.USDKRW.BOK_BASE", "FX.DXY"), "energy": ("CMD.WTI",), "metals": ("CMD.COPPER",), "gold": ("CMD.GOLD",)}

# 최신 이야기 고르기(D-190). 장전·장후(그리고 auto·ai 판)는 as_of 가 기준 시각(예: 18:30)으로 고정돼 있어도 나중에 만든 것이 더 새 자료를 담으므로 만든 시각으로 견준다.
# 장중을 사람이 지난 시각으로 다시 만든 것은 기준시각으로 견준다. limit 뒤에 만든 것은 기준시각으로만 견주어, 과거 시점에서 그때 실제로 있던 이야기를 앞세운다.
_MADE = "CASE WHEN phase='intraday' AND COALESCE(created_by,'') NOT IN ('auto','ai') THEN as_of ELSE created_at END"


def newest(limit: int) -> str:
    """st_story 의 ORDER BY 절: 날짜 → 장후·장중·장전 → 위 기준 → 버전."""
    return (f"ORDER BY story_date DESC, CASE phase WHEN 'post' THEN 2 WHEN 'intraday' THEN 1 ELSE 0 END DESC, "
            f"CASE WHEN {_MADE}<={int(limit)} THEN {_MADE} ELSE as_of END DESC, version DESC")


class MarketStoryService:
    def __init__(self, *, db: Any, analysis: AnalysisService, ai: Any | None, cal: Callable[[], Calendar], now: Callable[[], float], schedule: Any | None = None) -> None:
        self.db, self.an, self.ai, self.cal, self.now_fn = db, analysis, ai, cal, now
        self.schedule = schedule                                      # 시장 일정(marketcalendar.CalendarService). 없으면 예전처럼 사건 기록의 예정만
        self.next_auto: Callable[[], str | None] = lambda: None      # 오늘 남은 자동 생성 시각(웹에서 StorySchedule 이 붙임)
        if ai is not None:
            ai.story_input = self.story_input
            ai.on_result.append(self.on_ai_result)

    def now(self) -> int:
        return int(self.now_fn())

    def today(self) -> date:
        return datetime.fromtimestamp(self.now(), KST).date()

    # ------------------------------------------------------------ 만들기
    def _events(self, state: dict[str, Any], sim: dict[str, Any]) -> dict[str, Any]:
        w = state["when"]
        as_of, d = int(w["as_of"]), date.fromisoformat(w["date"])
        out: dict[str, Any] = {"recent": [], "upcoming": [], "cases": {}, **self._calendar(w["date"], as_of, w["phase"])}      # 일정은 AI 를 꺼도 나온다
        if self.ai is None:
            return out
        st = self.ai.events
        a = self.cal().prev_session("KRX", d)                              # 직전 거래일부터(주말·연휴에 일어난 일 포함)
        out["recent"] = st.between(a.isoformat(), d.isoformat(), as_of=as_of, known_only=True, confirmed_only=True, hind_until=as_of)[:8]
        out["upcoming"] = st.between(d.isoformat(), (d + timedelta(days=14)).isoformat(), as_of=as_of, known_only=True, confirmed_only=True, status="scheduled")
        for c in sim["cases"][:3]:
            cd = date.fromisoformat(c["date"])
            ev = st.between((cd - timedelta(days=3)).isoformat(), c["date"], as_of=kst_ts(c["date"], w["time"]), known_only=False, confirmed_only=True, hind_until=as_of)
            out["cases"][c["date"]] = [e for e in ev if e["known_at"] <= as_of][:6]
        return out

    def _calendar(self, d: str, as_of: int, phase: str) -> dict[str, Any]:
        """시장 일정(운영 DB·규칙만). 실패해도 이야기의 다른 장면은 그대로 만든다."""
        if self.schedule is None:
            return {}
        try:
            its = self.schedule.for_story(d, as_of)
            return {"calendar": its, "headline": self.schedule.headline(its, d, as_of), "expiry": self.schedule.expiry_note(d, as_of) if phase == "post" else None}
        except Exception:  # noqa: BLE001 - 일정 때문에 이야기가 멈추지 않게
            log.exception("시장 일정 읽기 실패(%s)", d)
            return {}

    def refresh_schedule(self) -> dict[str, Any]:
        """일정이 바뀐 뒤 지금 구분의 이야기를 저장된 분석으로 다시 엮는다(NAS·새 분석 없음). 내용이 같으면 새 버전을 만들지 않는다."""
        w = self.an.when({})
        s = self.head(w["date"], w["phase"])
        return {"made": self._again(s, by="schedule", ai_result=s["ai_result_id"])} if s is not None else {"made": False}

    def _expect(self, when: dict[str, Any]) -> dict[str, str]:
        d, cal = date.fromisoformat(when["date"]), self.cal()
        return {"us": cal.prev_session("NYSE", d).isoformat(), "kr": when["date"] if when["phase"] == "post" and cal.is_session("KRX", d) else cal.prev_session("KRX", d).isoformat()}

    def _session(self, d: str) -> None:
        if not self.cal().is_session("KRX", date.fromisoformat(d)):
            raise NotReady("holiday", f"{d}은 국내 증시가 쉬는 날입니다. 이전 거래일이나 다음 거래일을 골라 주세요.")

    def generate(self, req: dict[str, Any], *, by: str | None = None) -> dict[str, Any]:
        """분석을 실행해(NAS 읽기) 이야기를 만든다. 내용이 같으면 저장된 이야기를 그대로 돌려준다."""
        q = {k: req.get(k) for k in ("date", "phase", "time")}
        w = self.an.when({})
        if q["phase"] == w["phase"] and not q["time"] and q["date"] in (None, "", w["date"]):
            q = {"date": w["date"], "phase": None, "time": w["time"]}      # 지금 구분이면 고정 시각(예: 18:30)이 아니라 지금까지 들어온 자료로
        self._session(self.an.when(q)["date"])
        try:
            r = self.an.run_story(q)
        except NotReady as e:
            raise NotReady(e.code, EASY.get(e.code, str(e))) from None
        return self.save(r["state"], r["similar"], by=by)

    def save(self, state: dict[str, Any], sim: dict[str, Any], *, by: str | None = None, ai_result: str | None = None) -> dict[str, Any]:
        w, now = state["when"], self.now()
        body = build(state, sim, events=self._events(state, sim), expect=self._expect(w))
        if body["readiness"]["level"] == "NO_DATA":
            raise NotReady("no_data", EASY["no_data"])
        ai = self._ai_text(ai_result) if ai_result else None
        payload = {**body, "ai": ai, "sim_key": sim["cache"]["key"], "warning": sim.get("warning"), "data_checked_kst": sim["data_checked_kst"], "as_of_kst": w["as_of_kst"], "time": w["time"],
                   "calc_ver": sim["calc_ver"], "sim_ver": sim["algorithm"]["version"], "intraday": state.get("intraday"),
                   "session": story_cal.basis(self.cal(), date.fromisoformat(w["date"])), "source_changes": self._source_changes(body, int(w["as_of"]))}
        h = sha([body["base_hash"], ai_result], 40)
        with self.db.tx():
            last = self.db.one("SELECT * FROM st_story WHERE story_date=? AND phase=? ORDER BY version DESC LIMIT 1", (w["date"], w["phase"]))
            head = self.head(w["date"], w["phase"])
            if head is not None and head["input_hash"] == h:
                return {"created": False, "story_id": head["story_id"], "version": head["version"]}
            v = int(last["version"]) + 1 if last else 1
            sid = f"{w['date']}-{w['phase']}-v{v}"
            row = {"story_id": sid, "story_date": w["date"], "phase": w["phase"], "as_of": int(w["as_of"]), "version": v, "origin": "live" if 0 <= now - int(w["as_of"]) <= LIVE_S else "rebuilt",
                   "title": body["title"][:200], "input_hash": h, "data_version": sim["data_version"], "event_ids": ",".join(body["event_ids"]), "ai_result_id": ai_result,
                   "payload": json.dumps(payload, ensure_ascii=False), "created_at": now, "created_by": by}
            self.db.execute(f"INSERT INTO st_story ({', '.join(STORY)}) VALUES ({', '.join('?' * len(STORY))})", [{**row, "updated_at": now, "row_hash": sha(row, 40)}[c] for c in STORY])
        return {"created": True, "story_id": sid, "version": v}

    def _source_changes(self, body: dict[str, Any], as_of: int) -> list[str]:
        """바로 앞 이야기와 국내 지수의 공급처가 달라졌으면 적는다(산출 기준이 달라 값이 조금 다를 수 있음)."""
        prev = self.db.one("SELECT payload FROM st_story WHERE as_of<? ORDER BY as_of DESC, version DESC LIMIT 1", (as_of,))
        old = {x["series_id"]: x for x in (json.loads(prev["payload"]).get("basis") or [])} if prev else {}

        def who(x: dict[str, Any]) -> str:
            return f"{BY_ID[x['provider_id']].name if x['provider_id'] in BY_ID else x['provider_id']} {x['method_ko']}"
        return [f"{x['name']} 자료 출처가 {who(o)}에서 {who(x)}로 바뀌었습니다." for x in body["basis"]
                if x["series_id"].startswith("IDX.KR.") and (o := old.get(x["series_id"])) and o["provider_id"] != x["provider_id"]]

    def auto(self) -> dict[str, Any]:
        """자료가 새로 들어온 뒤 수집 워커가 부른다(정해진 시각의 생성은 schedule.py). 지금 구분(장전·장중·장후)의 이야기를 자료가 바뀐 때만 만든다."""
        w = self.an.when({})
        if not self.cal().is_session("KRX", date.fromisoformat(w["date"])):
            return {"ok": True, "state": "holiday"}
        if w["phase"] == "pre" and w["time"] < PRE_FROM:
            return {"ok": True, "state": "too_early"}
        try:
            b, warn = self.an.ensure()
            if warn is not None:
                return {"ok": False, "state": "nas_unavailable"}
            last = self.head(w["date"], w["phase"])
            if last is not None and last["data_version"] == b.version and w["as_of"] >= last["as_of"]:
                return {"ok": True, "state": "unchanged", "story_id": last["story_id"]}
            want = self._expect(w)
            t = lambda s: next(iter(x.dates[i] for x in b.tracks.get(s, []) if (i := x.upto(w["as_of"])) >= 0 and x.dates[i] >= want["us" if ".US." in s else "kr"]), None)  # noqa: E731
            if w["phase"] == "post" and w["time"] < POST_FORCE and t("IDX.KR.KOSPI") is None:
                return {"ok": True, "state": "waiting", "note": "오늘 코스피 종가 대기"}
            if w["phase"] == "pre" and w["time"] < PRE_FORCE and t("IDX.US.SPX") is None:
                return {"ok": True, "state": "waiting", "note": "간밤 미국 종가 대기"}
            r = self.generate({"phase": w["phase"] if w["phase"] != "intraday" else None}, by="auto")
        except NotReady as e:
            return {"ok": e.code in ("busy", "holiday"), "state": e.code}
        if r["created"]:
            r["requested"] = self.request_research(r["story_id"])
        return {"ok": True, "state": "done", **r}

    # ------------------------------------------------------------ AI 조사 연결
    def request_research(self, story_id: str) -> list[str]:
        """새 이야기에 필요한 조사를 대기열에 넣는다(자동 조사가 켜져 있을 때만, 한도·중복 방지는 aistory 가 판단)."""
        s = self.row(story_id)
        if self.ai is None or s["origin"] != "live" or s["phase"] == "intraday" or not self.ai.cfg()["auto_enabled"]:
            return []
        p = json.loads(s["payload"])
        jobs = [("OVERNIGHT_US", {"date": s["story_date"]}), ("UPCOMING_EVENT", {})] if s["phase"] == "pre" else [("DAILY_BRIEF", {"date": s["story_date"], "slot": "post"})]
        jobs += [("HISTORICAL_EVENT", {"date": c["date"]}) for c in p["scenes"]["similar"]["cases"][:self.ai.cfg()["auto_cases"]]]
        made = []
        for kind, q in jobs:
            try:
                if self.ai.request(kind, q, origin="auto")["created"]:
                    made.append(kind)
            except (ValueError, Conflict, policy.Refused) as e:
                log.info("조사 요청 건너뜀(%s): %s", kind, type(e).__name__)
        if not made:
            self.request_summary(story_id)
        return made

    def request_summary(self, story_id: str) -> bool:
        """문장 다듬기 요청: 이용조건이 허용된 문장만, 날짜·구분마다 한 번. 남은 조사가 있으면 그것이 끝난 뒤."""
        s = self.row(story_id)
        if self.ai is None or s["phase"] == "intraday" or s["origin"] != "live" or self.db.scalar("SELECT COUNT(*) FROM ai_task WHERE kind<>'STORY_SUMMARY' AND state IN ('queued','running')"):
            return False
        if self.db.scalar("SELECT COUNT(*) FROM ai_task WHERE kind='STORY_SUMMARY' AND state<>'cancelled' AND params_json LIKE ?", (f"%{s['story_date']}-{s['phase']}-v%",)):
            return False
        try:
            return bool(self.ai.request("STORY_SUMMARY", {"story_id": story_id}, origin="auto")["created"])
        except (ValueError, Conflict, policy.Refused):
            return False

    def story_input(self, story_id: str) -> tuple[list[dict[str, Any]], str]:
        s = self.row(story_id)
        return json.loads(s["payload"])["sentences"], f"{s['story_date']} {PHASE_KO[s['phase']]}"

    def _ai_text(self, rid: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM st_ai_result WHERE result_id=?", (rid,))
        if r is None:
            return None
        p = json.loads(r["payload"])
        return {"title": p["title"], "lines": p["lines"], "refs": p["refs"], "result_id": rid, "created_at": r["created_at"]}

    def on_ai_result(self, task: dict[str, Any], rid: str) -> None:
        """조사 결과가 들어오면 관련 이야기를 저장된 분석 결과로 다시 엮어 새 버전으로 남긴다(NAS·새 분석 없음)."""
        p = task["params"]
        if task["kind"] == "STORY_SUMMARY":
            s = self.row(p["story_id"])
            last = self.head(s["story_date"], s["phase"])
            if json.loads(last["payload"])["base_hash"] == json.loads(s["payload"])["base_hash"]:      # 그사이 내용이 바뀌었으면 붙이지 않는다
                self._again(last, ai_result=rid)
            return
        for s in sorted(self.heads("", "9999"), key=lambda x: -x["created_at"])[:20]:
            s = self.row(s["story_id"])
            b = json.loads(s["payload"])
            days = {s["story_date"], *(c["date"] for c in b["scenes"]["similar"]["cases"])}
            if any(p["date_from"] <= d <= p["date_to"] for d in days) or p["date"] in days:
                self._again(s)
        new = self.db.one(f"SELECT * FROM st_story {newest(self.now())} LIMIT 1")
        if new is not None and self.ai.cfg()["auto_enabled"]:
            self.request_summary(new["story_id"])

    def _again(self, s: dict[str, Any], *, ai_result: str | None = None, by: str = "ai") -> bool:
        try:
            r = self.an.result(json.loads(s["payload"])["sim_key"])
        except KeyError:
            return False                                               # 캐시에서 밀려난 오래된 분석은 '다시 만들기'로만
        return r["state"] is not None and self.save(r["state"], r["similar"], by=by, ai_result=ai_result)["created"]

    # ------------------------------------------------------------ 읽기
    def row(self, story_id: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM st_story WHERE story_id=?", (story_id,))
        if r is None:
            raise KeyError(story_id)
        return r

    def head(self, d: str, phase: str) -> dict[str, Any] | None:
        """그 날짜·구분의 최신 이야기."""
        return self.db.one(f"SELECT * FROM st_story WHERE story_date=? AND phase=? {newest(self.now())} LIMIT 1", (d, phase))

    def heads(self, a: str, b: str) -> list[dict[str, Any]]:
        """날짜 범위의 (날짜, 구분)별 최신 이야기(최근 날짜·늦은 구분부터). 본문 없이."""
        seen: dict[tuple[str, str], dict[str, Any]] = {}
        for x in self.db.query(f"SELECT story_id, story_date, phase, created_at FROM st_story WHERE story_date BETWEEN ? AND ? {newest(self.now())}", (a, b)):
            seen.setdefault((x["story_date"], x["phase"]), x)
        return list(seen.values())

    def _limit(self, req: dict[str, Any]) -> tuple[int, bool]:
        """(여기까지의 이야기만, 지금을 보는 중인지)."""
        d, t = req.get("date"), req.get("t")
        if not d:
            return self.now(), True
        try:
            day = date.fromisoformat(d)
            hh, mm = map(int, (t or "23:59").split(":")[:2])
            return min(self.now(), int(datetime(day.year, day.month, day.day, hh, mm, tzinfo=KST).timestamp())), False
        except ValueError:
            raise ValueError("날짜는 YYYY-MM-DD, 시각은 HH:MM") from None

    def story(self, req: dict[str, Any]) -> dict[str, Any]:
        """조건에 맞는 이야기 하나. 날짜·시각을 주면 그 시각까지의 이야기만 고른다(시점 고정·재생에서 뒤의 이야기가 보이지 않게)."""
        phase = req.get("phase") or None
        if phase not in (None, *PHASE_KO):
            raise ValueError("구분은 pre·intraday·post")
        if req.get("id"):
            s: dict[str, Any] | None = self.row(str(req["id"]))
            # 특정 버전 링크도 기준 시각 검사를 받는다(시각 고정·재생에서 뒤에 만든 기준의 이야기를 열지 않음)
            limit, live = self._limit(req)[0], False
            if req.get("date") and s["as_of"] > limit:
                return {"empty": True, "code": "later", "reason": "고른 이야기는 지금 보고 있는 기준 시각보다 뒤의 자료로 만든 것입니다. 현재 시점으로 돌아가면 볼 수 있습니다.",
                        "date": req["date"], "phase": phase, "nav": self.nav(date.fromisoformat(req["date"])), "can_build": False, "live": None}
        else:
            limit, live = self._limit(req)
            w, p = ["as_of<=?"], [limit]
            if req.get("date"):
                w.append("story_date=?")
                p.append(req["date"])
            if phase:
                w.append("phase=?")
                p.append(phase)
            s = self.db.one(f"SELECT * FROM st_story WHERE {' AND '.join(w)} {newest(limit)} LIMIT 1", p)
        d = date.fromisoformat(s["story_date"] if s else req.get("date") or self.today().isoformat())
        nav = self.nav(d)
        if s is None:
            r = self._unsaved(phase) if live else None
            if r is not None:
                return {**r, "nav": nav, "live": self._live(live)}
            why = "국내 증시가 쉬는 날입니다. 이전 거래일이나 다음 거래일을 골라 주세요." if not nav["session"] and req.get("date") else "이 날짜와 구분으로 만든 이야기가 아직 없습니다."
            if nav["session"] and d == self.today() and (nx := self.next_auto()):
                why += f" 다음 자동 생성은 오늘 {nx}입니다."
            return {"empty": True, "code": "holiday" if not nav["session"] and req.get("date") else "none", "reason": why, "date": d.isoformat(), "phase": phase, "nav": nav,
                    "can_build": nav["session"] and d <= self.today(), "live": self._live(live)}
        return {**self.view(s, None if live else limit), "nav": nav, "live": self._live(live), "fresh": self._fresh(s) if live else None}

    def _unsaved(self, phase: str | None) -> dict[str, Any] | None:
        """저장된 이야기가 없을 때: 마지막 분석 결과로 그 자리에서 엮는다(저장하지 않음)."""
        r = self.an.latest_similar()
        if r is None or r["state"] is None or (phase and r["state"]["when"]["phase"] != phase) or r["state"]["when"]["as_of"] > self.now():
            return None
        st, sim = r["state"], r["similar"]
        body = build(st, sim, events=self._events(st, sim), expect=self._expect(st["when"]))
        if body["readiness"]["level"] == "NO_DATA":
            return None
        return {**self._public(body), "sim_key": sim["cache"]["key"], "stored": False, "as_of_kst": st["when"]["as_of_kst"], "created_at": sim["cache"]["created_at"], "origin": None, "origin_label": "저장하지 않은 임시 이야기(마지막 분석 결과로 엮음)",
                "versions": [], "research": self._research(body), "warning": sim.get("warning"), "ai": None, "fresh": self._fresh({"story_date": body["date"], "phase": body["phase"]})}

    @staticmethod
    def _public(p: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in p.items() if k not in ("sentences", "base_hash")} | {"provider_names": {x: BY_ID[x].name for x in p["sources"] if x in BY_ID}, "after_rule": AFTER_RULE}

    def view(self, s: dict[str, Any], limit: int | None = None) -> dict[str, Any]:
        p = json.loads(s["payload"])
        vs = self.db.query("SELECT story_id, version, origin, title, created_at, as_of FROM st_story WHERE story_date=? AND phase=? ORDER BY version DESC", (s["story_date"], s["phase"]))
        vs = [v for v in vs if limit is None or v["as_of"] <= limit]
        ph = {x[0]: x[1] for x in self.db.rows("SELECT phase, MAX(version) FROM st_story WHERE story_date=? GROUP BY phase", (s["story_date"],))}
        return {**self._public(p), "stored": True, "story_id": s["story_id"], "version": s["version"], "origin": s["origin"], "origin_label": ORIGIN_KO[s["origin"]], "created_at": s["created_at"],
                "versions": [{**v, "origin_label": ORIGIN_KO[v["origin"]]} for v in vs], "phases": [k for k in PHASE_KO if k in ph], "research": self._research(p)}

    def _research(self, p: dict[str, Any]) -> dict[str, Any]:
        """비슷했던 날의 조사 상태(지금 기준). 화면은 이것으로 '조사 전·대기·완료'를 표시한다."""
        return {} if self.ai is None else {c["date"]: self.ai.date_state(c["date"]) for c in p["scenes"]["similar"]["cases"]}

    def _fresh(self, s: dict[str, Any]) -> dict[str, Any]:
        w = self.an.when({})
        d = date.fromisoformat(w["date"])
        if not self.cal().is_session("KRX", d):
            d, ph = self.cal().prev_session("KRX", d), "post"
        else:
            ph = w["phase"]
        same = s["story_date"] == d.isoformat() and s["phase"] == ph
        return {"current": same, "text": None if same else f"지금은 {w['date']} {w['phase_ko']}이지만, 가장 최근에 만든 이야기는 {s['story_date']} {PHASE_KO[s['phase']]} 기준입니다."}

    def _live(self, live: bool) -> dict[str, Any] | None:
        """장중 숫자(운영 DB 의 실시간 지수만, 확정 전). 이야기 본문은 그대로 두고 이 줄만 바뀐다."""
        w = self.an.when({})
        if not live or w["phase"] != "intraday" or self.an.intraday_fn is None:
            return None
        return self.an.intraday_fn(w["as_of"])

    def nav(self, d: date) -> dict[str, Any]:
        cal = self.cal()
        nxt = cal.add_sessions("KRX", d, 1)
        return {"date": d.isoformat(), "prev": cal.prev_session("KRX", d).isoformat(), "next": nxt.isoformat() if nxt <= self.today() else None, "session": cal.is_session("KRX", d), "today": self.today().isoformat()}

    # ------------------------------------------------------------ 지난 이야기
    def archive(self, month: str | None) -> dict[str, Any]:
        m = month or self.today().strftime("%Y-%m")
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", m):
            raise ValueError("달은 YYYY-MM")
        y, mm = map(int, m.split("-"))
        end = calendar.monthrange(y, mm)[1]
        days: dict[str, list[dict[str, Any]]] = {}
        for h in self.heads(f"{m}-01", f"{m}-{end:02d}"):
            s = self.row(h["story_id"])
            p = json.loads(s["payload"])
            days.setdefault(s["story_date"], []).append({"story_id": s["story_id"], "phase": s["phase"], "phase_ko": PHASE_KO[s["phase"]], "title": (p.get("ai") or p)["title"], "version": s["version"],
                                                         "origin": s["origin"], "origin_label": ORIGIN_KO[s["origin"]], "created_at": s["created_at"], **p["digest"]})
        cal, today = self.cal(), self.today()
        grid = [{"date": (d := date(y, mm, k)).isoformat(), "weekday": d.weekday(), "session": cal.is_session("KRX", d), "future": d > today, "phases": [x["phase"] for x in days.get(d.isoformat(), [])]}
                for k in range(1, end + 1)]
        first = self.db.scalar("SELECT MIN(story_date) FROM st_story")
        return {"month": m, "grid": grid, "days": [{"date": d, "stories": v} for d, v in days.items()], "first": first, "origin_labels": ORIGIN_KO}

    # ------------------------------------------------------------ 시장 사건 기록
    def event_detail(self, eid: str) -> dict[str, Any]:
        e = self.ai.events.get(eid)
        if e["review_state"] == "hidden":
            raise KeyError(eid)
        v = self.ai.events.view(e, hind_until=self.now())
        near: dict[tuple[str, str], dict[str, Any]] = {}
        for s in self.db.query(f"SELECT story_id, story_date, phase, title, version, event_ids FROM st_story WHERE event_ids LIKE ? {newest(self.now())} LIMIT 200", (f"%{eid}%",)):
            if eid in s["event_ids"].split(","):
                near.setdefault((s["story_date"], s["phase"]), {"story_id": s["story_id"], "date": s["story_date"], "phase_ko": PHASE_KO[s["phase"]], "title": s["title"]})
        kin = self.ai.events.search(category=e["category"], size=6)["items"]
        return {"event": {**slim_event(v), "category": e["category"], "status": e["status"]}, "stories": list(near.values())[:10],
                "same_kind": [{k: x[k] for k in ("event_id", "title", "occurred_date", "evidence_label")} for x in kin if x["event_id"] != eid][:5],
                "market": self.an.cache.get(self._mk_key(eid)), "research": self.ai.date_state(str(e["occurred_date"]))}

    @staticmethod
    def _mk_key(eid: str) -> str:
        return digest(["event_market", eid, CALC_VER])

    def event_market(self, eid: str) -> dict[str, Any]:
        """사건 앞뒤 시장 변화(NAS 읽기, 버튼을 눌렀을 때만). 사건이 알려진 뒤 처음 끝난 거래일을 0일로 본다."""
        e = self.ai.events.get(eid)
        v = self.ai.events.view(e, full=False)
        ids = list(dict.fromkeys(["IDX.KR.KOSPI", "IDX.US.SPX", *(s for m in v["markets"] for s in MARKET_SERIES.get(m["id"], ()))]))
        d, asia, now = str(e["occurred_date"])[:10], bool(set(v["countries"]) & ASIA), self.now()

        def go() -> dict[str, Any]:
            b, _ = self.an.ensure()
            rows = []
            for s in ids:
                ts = sorted(b.tracks.get(s) or [], key=lambda t: t.dates[0])
                t = next((t for t in ts if t.dates[0] < d), None)
                if t is None:
                    rows.append({"series_id": s, "name": name(s), "ok": False, "reason": "그 시기 자료 없음"})
                    continue
                last = t.upto(now)
                if e["occurred_at"] is not None:
                    i = next((k for k in range(last + 1) if t.dates[k] >= d and t.avail[k] >= int(e["occurred_at"])), None)
                else:                                                      # 시각을 모르면 같은 날, 한국 자료이고 서구권 사건이면 다음 날부터
                    late = market_for(s) == "KRX" and not asia
                    i = next((k for k in range(last + 1) if (t.dates[k] > d if late else t.dates[k] >= d)), None)
                if i is None or i == 0 or t.ords[i] - date.fromisoformat(d).toordinal() > 10:
                    rows.append({"series_id": s, "name": name(s), "ok": False, "reason": "사건 무렵 자료 없음"})
                    continue
                val = t.f["value"]

                def ch(end: int, n: int) -> float | None:
                    return calc.change(t.kind, val, t.ords, end, n)[0] if 0 <= end <= last and n else None  # noqa: B023
                rows.append({"series_id": s, "name": name(s), "ok": True, "unit": "bp" if t.kind == "rate" else "%", "day0": t.dates[i], "provider_id": t.provider_id, "before5": ch(i - 1, 5), "d0": ch(i, 1),
                             "d5": ch(i + 4, 5), "d20": ch(i + 19, 20)})
            return compact({"rows": rows, "note": "사건이 알려진 뒤 처음 끝난 거래일이 0일입니다. 5일·20일은 직전 종가부터 셉니다. 사건과 시장 변화를 나란히 놓은 것이며 사건 때문이라는 뜻은 아닙니다."})
        out = self.an._locked(go)
        self.an.cache.put(self._mk_key(eid), "event_market", now, "post", {"event_id": eid}, out, now)
        return self.an.cache.get(self._mk_key(eid)) or out

    def research(self, d: str) -> dict[str, Any]:
        """회원이 누른 과거 날짜 조사 요청(하루 한도·중복 방지)."""
        r = self.ai.request("HISTORICAL_EVENT", {"date": d}, origin="member")
        return {"created": r["created"], "why": r.get("why"), **self.ai.date_state(d)}
