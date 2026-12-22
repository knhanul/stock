"""AI 조사 서비스. 웹 요청은 대기열에 넣거나 저장된 결과를 읽기만 한다(AI 응답을 기다리지 않는다)."""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any, Callable

from . import config as C
from . import policy, prompts, schema
from .events import EventStore, put, sha
from .queue import KST, Conflict, Queue
from .schema import BadResult

log = logging.getLogger("stockapp.aistory")
CHECK_STATES = ("opened", "failed", "mismatch")


class AiStoryService:
    def __init__(self, *, db: Any, cfg_path: str | None = None, now: Callable[[], float], permitted: Callable[[str, str], bool] | None = None, agent: str | None = None) -> None:
        self.db, self.now_fn, self.cfg_path = db, now, cfg_path
        self.agent = C.AGENT if agent is None else agent.strip()
        self.agent_error = C.agent_problem(self.agent)          # 있으면 작업을 내주지 않는다(다른 에이전트로 바꾸지 않음)
        self.permitted = permitted or (lambda _s, _p: False)
        self.queue, self.events = Queue(db), EventStore(db)
        self.on_result: list[Callable[[dict[str, Any], str], None]] = []          # (작업, 결과 ID) — 이야기 갱신(STOCK-13)이 붙는다
        self.story_input: Callable[[str], tuple[list[dict[str, Any]], str]] | None = None      # story_id → (근거 문장들, 기준 시각 글)
        C.load(cfg_path)                                                          # 설정 파일 오류는 시작할 때 드러나게

    def now(self) -> int:
        return int(self.now_fn())

    def today(self) -> date:
        return datetime.fromtimestamp(self.now(), KST).date()

    # ------------------------------------------------------------ 설정
    def _meta(self, k: str) -> dict[str, Any]:
        v = self.db.scalar("SELECT v FROM meta WHERE k=?", (k,))
        return json.loads(v) if v else {}

    def _save_meta(self, k: str, v: dict[str, Any]) -> None:
        self.db.upsert("meta", ["k", "v"], ["k"], [(k, json.dumps(v, ensure_ascii=False))])

    def cfg(self) -> dict[str, Any]:
        return C.load(self.cfg_path, self._meta(C.META_SETTINGS))

    def set_cfg(self, change: dict[str, Any]) -> dict[str, Any]:
        cur = {**self._meta(C.META_SETTINGS), **C._check(change)}
        self._save_meta(C.META_SETTINGS, cur)
        return self.cfg()

    # ------------------------------------------------------------ 요청 만들기
    def prepare(self, kind: str, p: dict[str, Any]) -> dict[str, Any]:
        """외부로 나갈 내용 전부(미리보기와 실제 전송이 같은 함수). 저장하지 않는다."""
        if kind not in C.KINDS:
            raise ValueError("알 수 없는 작업 종류")
        held: list[dict[str, Any]] = []
        if kind == "STORY_SUMMARY":
            if self.story_input is None:
                raise ValueError("시장 이야기 기능이 꺼져 있습니다")
            sid = str(p.get("story_id") or "")
            items, when = self.story_input(sid)
            keep, held = policy.filter_sentences(items, self.permitted)
            if not any(x["class"] != "event" for x in keep):
                raise policy.Refused("외부 AI 전송이 허용으로 확인된 자료가 없어 해설을 요청하지 않습니다. 화면에는 프로그램이 만든 문장이 그대로 나옵니다.")
            params: dict[str, Any] = {"kind": kind, "story_id": sid, "sentences": [{"id": x["id"], "text": x["text"]} for x in keep]}
            msg = prompts.narrative(params["sentences"], when)
        elif kind == "EVENT_BACKGROUND":
            e = self.events.get(str(p.get("event_id") or ""))
            d = str(e["occurred_date"])[:10]
            params = {"kind": kind, "event_id": e["event_id"], "date": d, "date_from": d, "date_to": d, "title": e["title"], "countries": sorted(e["countries"].split(",")),
                      "markets": sorted(x[0] for x in self.db.rows("SELECT market FROM st_event_market WHERE event_id=?", (e["event_id"],))), "fields": [e["category"]],
                      "source_types": list(C.SOURCE_TYPES), "max_events": 1}
            msg = prompts.research(params)
        else:
            params = policy.research_params(kind, p, self.cfg(), self.today())
            msg = prompts.research(params)
        policy.guard(msg)
        return {"kind": kind, "name": C.KINDS[kind]["name"], "mode": C.KINDS[kind]["mode"], "params": params, "message": msg, "key": sha([kind, params, C.PROMPT_VER], 40),
                "withheld": [{"text": x["text"], "class": x["class"], "sources": sorted({s[1] for s in x.get("src") or []})} for x in held]}

    def reusable(self, r: dict[str, Any]) -> dict[str, Any] | None:
        """이미 있는 결과: 같은 조건(재사용 기간 안), 또는 이 날짜와 전날을 함께 다룬 과거 조사."""
        kind, p = r["kind"], r["params"]
        h = C.KINDS[kind]["reuse_h"]
        x = self.db.one("SELECT * FROM st_ai_result WHERE dedupe_key=? AND created_at>=? ORDER BY created_at DESC LIMIT 1", (r["key"], 0 if h is None else self.now() - h * 3600))
        if x is None and kind == "HISTORICAL_EVENT":
            x = self._covering(p["date"])
        return x

    def _covering(self, d: str) -> dict[str, Any] | None:
        prev = (date.fromisoformat(d) - timedelta(days=1)).isoformat()
        return self.db.one("SELECT * FROM st_ai_result WHERE kind='HISTORICAL_EVENT' AND date_from<=? AND date_to>=? ORDER BY created_at DESC LIMIT 1", (prev, d))

    def request(self, kind: str, p: dict[str, Any], *, origin: str, by: str | None = None, force: bool = False) -> dict[str, Any]:
        """작업 등록. origin: auto(자동) · member(회원) · admin(관리자). force(관리자 재조사)는 저장된 결과가 있어도 새로 조사하되 이전 결과는 남긴다."""
        cfg, now = self.cfg(), self.now()
        r = self.prepare(kind, p)
        self.queue.sweep(cfg, now)
        old = self.queue.active(r["key"])
        if old is not None:
            return {"created": False, "why": "same_task", "task": self.task_view(old)}
        if not force and (x := self.reusable(r)) is not None:
            return {"created": False, "why": "reused", "result_id": x["result_id"], "state": x["state"]}
        if origin == "auto" and not cfg["auto_enabled"]:
            return {"created": False, "why": "auto_off"}
        lim = {"auto": cfg["auto_daily_max"], "member": cfg["member_daily_max"]}.get(origin)
        if lim is not None and self.queue.made_today(origin, now) >= lim:
            if origin == "auto":
                return {"created": False, "why": "daily_limit"}
            raise Conflict(f"오늘 요청할 수 있는 조사 {lim}건을 모두 썼습니다. 내일 다시 요청해 주세요.")
        if origin != "admin" and not force:                      # 방금 실패한 조건을 자동·회원 요청이 되풀이하지 않게
            f = self.db.one("SELECT * FROM ai_task WHERE dedupe_key=? AND state='failed' AND finished_at>=? LIMIT 1", (r["key"], now - 86400))
            if f is not None:
                return {"created": False, "why": "failed_recently", "task": self.task_view(f)}
        t, made = self.queue.add(kind=kind, key=r["key"], params=r["params"], message=r["message"], origin=origin, by=by, cfg=cfg, now=now)
        return {"created": made, "why": None if made else "same_task", "task": self.task_view(t)}

    # ------------------------------------------------------------ 연동 프로그램(누니맥)
    def poll(self, client: str, version: str | None, allowed: str | None = None) -> dict[str, Any]:
        """allowed: 누니맥이 로컬 설정으로 허용한 에이전트(브리지 2판부터 보냄). 서버 설정과 다르면 작업을 내주지 않고 기록한다."""
        now, cfg = self.now(), self.cfg()
        self._save_meta(C.META_CLIENT, {**self._meta(C.META_CLIENT), "client": client, "version": version, "last_poll": now, "agent": allowed,
                                        "agent_mismatch": allowed is not None and allowed != self.agent})
        if self.agent_error or (allowed is not None and allowed != self.agent):
            return {"task": None, "agent_error": self.agent_error or "서버와 누니맥의 에이전트 설정이 다릅니다"}
        got = self.queue.claim(client, cfg, now)
        if got is None:
            return {"task": None}
        t, token = got
        try:
            policy.guard(t["message"])                            # 등록 뒤 비밀값이 새로 등록됐을 수도 있어 보내기 직전에 한 번 더
        except policy.Refused:
            self.queue._fail_or_retry(t, "rejected", cfg, now, retry=False)
            return {"task": None}
        return {"task": {"task_id": t["task_id"], "claim_token": token, "kind": t["kind"], "attempt": t["attempts"], "lease_until": t["lease_until"], "lease_s": cfg["lease_min"] * 60,
                         "timeout_s": cfg["run_timeout_s"], "agent": self.agent, "session": f"stock-story-{t['task_id']}-{t['attempts']}", "message": t["message"], "followup": prompts.FOLLOWUP}}

    def submit(self, tid: int, body: dict[str, Any]) -> dict[str, Any]:
        """결과 제출: AI 글은 서버가 해석·검증한다. 검증 실패는 재시도(횟수 안에서)로 돌린다."""
        now, cfg = self.now(), self.cfg()
        t = self.queue.owned(tid, str(body.get("claim_token") or ""), now)
        p = json.loads(t["params_json"])
        try:
            o = schema.parse(body.get("output"))
            if t["kind"] == "STORY_SUMMARY":
                res, state, checks = schema.narrative(o, p["sentences"]), "done", {}
            else:
                res = schema.research(o, p, now)
                checks = self._checks(body.get("url_checks"))
                state = ""
        except BadResult as e:
            st = self.queue.fail(tid, str(body["claim_token"]), e.kind, cfg, now)
            log.info("AI 작업 %s 응답 거절(%s): %s", tid, e.kind, e)
            return {"accepted": False, "state": st, "error": e.kind}
        rid = f"r{t['task_id']}-{t['attempts']}"
        ids: list[str] = []
        with self.db.tx():
            if t["kind"] != "STORY_SUMMARY":
                ids = list(dict.fromkeys(self.events.save(e, checks, result_id=rid, ref_date=p["date"], now=now, into=p.get("event_id")) for e in res["events"]))
                lv = [self.events.get(i)["evidence_level"] for i in ids]
                state = "partial" if res["dropped"] or any(x not in C.CONFIRMED for x in lv) and any(x in C.CONFIRMED for x in lv) else (
                    "needs_check" if lv and not any(x in C.CONFIRMED for x in lv) else "done")
            put(self.db, "ai_result", {"result_id": rid, "task_id": t["task_id"], "kind": t["kind"], "dedupe_key": t["dedupe_key"], "date_from": p.get("date_from"), "date_to": p.get("date_to"),
                                       "scope": json.dumps({k: v for k, v in p.items() if k != "sentences"}, ensure_ascii=False), "state": state, "event_ids": ",".join(ids),
                                       "payload": json.dumps(res, ensure_ascii=False), "dropped": len(res.get("dropped") or []), "agent": self.agent, "prompt_ver": t["prompt_ver"], "created_at": now}, now)
            self.queue.finish(t, "done", rid, now)
        self._save_meta(C.META_CLIENT, {**self._meta(C.META_CLIENT), "last_ok": now})
        for fn in self.on_result:
            try:
                fn({**t, "params": p}, rid)
            except Exception as e:  # noqa: BLE001 - 이야기 갱신 실패가 조사 결과 저장을 되돌리지 않게
                log.warning("AI 결과 후속 처리 실패: %s", type(e).__name__)
        return {"accepted": True, "state": state, "events": len(ids), "dropped": len(res.get("dropped") or [])}

    @staticmethod
    def _checks(raw: Any) -> dict[str, str]:
        out = {}
        for x in (raw if isinstance(raw, list) else [])[:100]:
            if isinstance(x, dict) and x.get("state") in CHECK_STATES and (u := schema.clean_url(x.get("url"))):
                out[u] = x["state"]
        return out

    def case_events(self, d: str, as_of: int) -> list[dict[str, Any]]:
        """과거 사례 날짜와 직전 3일의 저장된 사건(확인된 것만, 최대 5개). 결과 기준시각에 알 수 있던 것까지."""
        a = (date.fromisoformat(d) - timedelta(days=3)).isoformat()
        return self.events.between(a, d, as_of=as_of, known_only=True, confirmed_only=True, hind_until=as_of)[:5]

    # ------------------------------------------------------------ 상태
    def online(self) -> bool:
        lp = self._meta(C.META_CLIENT).get("last_poll")
        return lp is not None and self.now() - int(lp) <= self.cfg()["offline_min"] * 60

    def task_view(self, t: dict[str, Any]) -> dict[str, Any]:
        st, now = t["state"], self.now()
        if (st == "queued" and not self.online()) or (st == "running" and int(t["lease_until"] or 0) < now):
            st = "offline"                       # 맥북이 꺼졌거나 처리 중 끊김(다음 조회 때 대기로 되돌아감)
        if t["state"] == "queued" and int(t["expires_at"]) < now:
            st = "failed"
        if st == "done" and t["result_id"]:
            st = self.db.scalar("SELECT state FROM st_ai_result WHERE result_id=?", (t["result_id"],)) or "done"
        return {"task_id": t["task_id"], "kind": t["kind"], "name": C.KINDS[t["kind"]]["name"], "state": st, "label": C.STATE_KO[st], "origin": t["origin"], "attempts": t["attempts"],
                "max_attempts": t["max_attempts"], "created_at": t["created_at"], "finished_at": t["finished_at"], "not_before": t["not_before"], "result_id": t["result_id"],
                "reason": C.ERROR_KO.get(t["error_kind"]) if t["error_kind"] else None, "date": json.loads(t["params_json"]).get("date")}

    def date_state(self, d: str) -> dict[str, Any]:
        """과거 날짜의 조사 상태(화면 표시용)."""
        x = self._covering(d)
        if x is not None:
            return {"state": x["state"], "label": C.STATE_KO[x["state"]], "researched_at": x["created_at"], "no_clear_cause": bool(json.loads(x["payload"]).get("no_clear_cause"))}
        for t in self.db.query("SELECT * FROM ai_task WHERE kind='HISTORICAL_EVENT' AND state<>'cancelled' ORDER BY task_id DESC LIMIT 200"):
            if json.loads(t["params_json"]).get("date") == d:
                return {k: v for k, v in self.task_view(t).items() if k in ("state", "label", "reason")}
        return {"state": "none", "label": C.STATE_KO["none"]}

    def overview(self) -> dict[str, Any]:
        now, cfg = self.now(), self.cfg()
        cl = self._meta(C.META_CLIENT)
        n = {r[0]: int(r[1]) for r in self.db.rows("SELECT state, COUNT(*) FROM ai_task GROUP BY state")}
        return {"online": self.online(), "client": {k: cl.get(k) for k in ("client", "version", "last_poll", "last_ok", "agent", "agent_mismatch")}, "agent": self.agent, "agent_error": self.agent_error,
                "counts": {k: n.get(k, 0) for k in ("queued", "running", "done", "failed", "cancelled")}, "used_today": self.queue.used_today(now),
                "events": int(self.db.scalar("SELECT COUNT(*) FROM st_event")), "unsynced": sum(int(self.db.scalar(f"SELECT COUNT(*) FROM st_{t} WHERE synced_hash IS NULL OR synced_hash<>row_hash"))
                                                                                          for t in ("event", "event_source", "event_date", "event_market", "ai_result", "story")),
                "cfg": cfg, "cfg_spec": [{"key": k, "default": v[0], "min": v[1], "max": v[2], "name": v[3], "bool": isinstance(v[0], bool)} for k, v in C.LIMIT_SPEC.items()],
                "kinds": [{"id": k, "name": v["name"], "mode": v["mode"]} for k, v in C.KINDS.items()],
                "tasks": [self.task_view(t) for t in self.db.query("SELECT * FROM ai_task ORDER BY task_id DESC LIMIT 50")]}

    def result_view(self, rid: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM st_ai_result WHERE result_id=?", (rid,))
        if r is None:
            raise KeyError(rid)
        ids = [x for x in r["event_ids"].split(",") if x]
        return {"result_id": rid, "kind": r["kind"], "state": r["state"], "label": C.STATE_KO[r["state"]], "created_at": r["created_at"], "payload": json.loads(r["payload"]),
                "events": [self.events.view(self.events.get(i)) for i in ids]}


CLIENT_RE = re.compile(r"[A-Za-z0-9._-]{1,40}")
