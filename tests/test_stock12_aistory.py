"""STOCK-12 AI 사건 조사: 전송 제한, 중복·재사용, JSON 검증, 근거 수준, 미래 정보 차단, 임대·재시도, 연동 API·프로그램, NAS 보관. 합성 응답만 쓴다(외부 AI·주소 호출 없음)."""

from __future__ import annotations

import importlib.util
import json
import stat
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from stockapp import mdnas
from stockapp.aistory import config, policy, schema, sync
from stockapp.aistory.queue import Conflict
from stockapp.aistory.service import AiStoryService
from stockapp.db import open_db
from stockapp.settings import Settings

from test_stock04_md import env  # noqa: F401

KST = ZoneInfo("Asia/Seoul")


def ts(d, t="12:00"):
    return int(datetime.fromisoformat(f"{d}T{t}:00").replace(tzinfo=KST).timestamp())


class Clock:
    t = ts("2026-12-21")

    def __call__(self):
        return self.t


@pytest.fixture
def svc(tmp_path):
    db = open_db(Settings(data_dir=str(tmp_path)))
    db.migrate()
    c = Clock()
    s = AiStoryService(db=db, now=c)
    s.clock = c
    return s


FED = "https://www.federalreserve.gov/newsevents/pressreleases/monetary20080916a.htm"
NEWS = "https://www.reuters.com/a?utm_source=x"


def ev(**kw):
    return {"title": "리먼브러더스 파산보호 신청", "occurred_date": "2008-09-15", "occurred_time": "01:45", "timezone": "America/New_York", "published_at": "2008-09-15T01:45:00-04:00",
            "countries": ["US"], "markets": ["us_equity"], "category": "crisis", "importance": 5, "facts": "리먼브러더스가 파산보호를 신청했습니다.", "background": "주택담보 부실", "market_link": "신용 경색",
            "interpretation": "불안이 커졌을 수 있습니다.", "uncertain": None, "aftermath": [{"date": "2008-10-03", "text": "구제금융법 통과"}],
            "sources": [{"title": "FRB", "publisher": "Fed", "url": FED, "published_date": "2008-09-16"}, {"title": "기사", "publisher": "Reuters", "url": NEWS, "published_date": None}]} | kw


def answer(*events, **kw):
    return json.dumps({"schema": "event-research-v1", "no_clear_cause": False, "events": list(events)} | kw, ensure_ascii=False)


def run(s, d="2008-09-15", out=None, checks=(), **kw):
    """요청 → 가져가기 → 결과 제출."""
    r = s.request("HISTORICAL_EVENT", {"date": d}, origin="admin", **kw)
    assert r["created"], r
    t = s.poll("nunimac", "1")["task"]
    return s.submit(t["task_id"], {"claim_token": t["claim_token"], "output": out if out is not None else answer(ev()), "url_checks": [{"url": u, "state": x} for u, x in checks]}), t


# ====================================================================== 전송 제한
def test_research_sends_only_listed_fields(svc):
    r = svc.prepare("HISTORICAL_EVENT", {"date": "2008-09-15", "kospi": 1387.75, "note": "내 계좌 12345678-01", "api_key": "abcd"})
    assert set(r["params"]) == {"kind", "date", "date_from", "date_to", "countries", "markets", "fields", "source_types", "max_events"}
    assert "1387" not in r["message"] and "계좌" not in r["message"] and "abcd" not in r["message"]
    for bad in ({"countries": ["비밀"]}, {"fields": ["x"]}, {"date": "2027-01-01"}, {"lookback_days": 30}):
        with pytest.raises(ValueError):
            svc.prepare("HISTORICAL_EVENT", {"date": "2008-09-15"} | bad)


def test_guard_refuses_secrets_and_private_data():
    from stockp0.secrets import REDACTOR

    REDACTOR.register("super-secret-value")
    for t in ("a super-secret-value b", "me@example.com", "010-1234-5678", "12345678-01", "http://192.168.0.10/", "3f2504e0-4f89-41d3-9a0c-0305e82c3301", "A" * 50):
        with pytest.raises(policy.Refused):
            policy.guard(t)
    assert policy.guard("2008년 9월 15일 전후 미국 시장 사건")


def test_narrative_sends_permitted_sentences_only(svc):
    items = [{"id": "s1", "text": "미국 10년 금리가 5일 동안 12bp 올랐습니다.", "class": "calc", "src": [["RATE.US.UST10Y", "fred"]]},
             {"id": "s2", "text": "S&P500 이 2.0% 내렸습니다.", "class": "raw", "src": [["IDX.US.SPX", "yahoo"]]},
             {"id": "s3", "text": "금리와 주식이 함께 움직였습니다.", "class": "derived", "src": [["RATE.US.UST10Y", "fred"], ["IDX.US.SPX", "yahoo"]]}, {"id": "s4", "text": "출처 모름", "class": "derived", "src": []}]
    svc.story_input = lambda sid: (items, "2026-12-21 장전")
    with pytest.raises(policy.Refused):
        svc.prepare("STORY_SUMMARY", {"story_id": "x"})                       # 허용 확인이 하나도 없으면 요청하지 않음
    svc.permitted = lambda s, p: p == "fred"
    r = svc.prepare("STORY_SUMMARY", {"story_id": "x"})
    assert [x["id"] for x in r["params"]["sentences"]] == ["s1"] and "S&P500" not in r["message"] and len(r["withheld"]) == 3


# ====================================================================== JSON 검증
def test_bad_json_and_partial_events(svc):
    for bad in ("", "그냥 글", '{"schema": "event-research-v1", "events": [', '{"schema":"x","events":[]}', '{"schema":"event-research-v1","events":NaN}'):
        with pytest.raises(schema.BadResult):
            schema.research(schema.parse(bad), {"kind": "HISTORICAL_EVENT", "date_from": "2008-09-12", "date_to": "2008-09-15", "max_events": 8}, svc.now())
    good = "설명입니다.\n```json\n" + answer(ev(), ev(title="범위 밖", occurred_date="2009-01-01"), ev(title="권유", facts="지금 매수하세요.")) + "\n```"
    r, _ = run(svc, out=good)
    assert r["accepted"] and r["events"] == 1 and r["dropped"] == 2 and r["state"] == "partial"


def test_urls_are_cleaned_and_dangerous_ones_dropped():
    assert schema.clean_url(NEWS) == "https://www.reuters.com/a"
    for u in ("javascript:alert(1)", "http://127.0.0.1/", "http://user:pw@a.com/", "ftp://a.com/", "http://nas.local/", "https://a.com:8443/", 3):
        assert schema.clean_url(u) is None


def test_ai_text_is_stored_without_tags(svc):
    run(svc, out=answer(ev(facts="<script>x</script>사실<b>입니다</b>")))
    assert svc.events.search()["items"][0]["facts"] == "x사실입니다"


def test_narrative_rejects_new_numbers_causes_and_advice():
    s = [{"id": "s1", "text": "코스피가 1.5% 올랐습니다."}]
    ok = {"schema": "story-summary-v1", "title": "조용한 하루", "lines": ["코스피가 1.5% 올랐습니다.", "큰 변화는 없었습니다.", "환율을 지켜볼 만합니다."], "refs": ["s1", "zz"]}
    assert schema.narrative(ok, s)["refs"] == ["s1"]
    for line in ("코스피가 9.9% 올랐습니다.", "외국인 매수 때문입니다.", "지금 사야 합니다.", "내일 오를 것입니다."):
        with pytest.raises(schema.BadResult):
            schema.narrative({**ok, "lines": [line, *ok["lines"][1:]]}, s)


# ====================================================================== 근거 수준·과거 시점
def test_evidence_counts_only_opened_urls(svc):
    run(svc)                                                                     # AI 가 연준 주소를 적었지만 아무도 열어 보지 않음
    e = svc.events.search()["items"][0]
    assert e["evidence_level"] == "check" and not e["confirmed"]
    r, _ = run(svc, force=True, checks=[(NEWS, "opened"), (FED, "failed")])
    assert svc.events.search()["total"] == 1 and svc.events.search()["items"][0]["evidence_level"] == "single" and r["state"] == "done"
    run(svc, force=True, checks=[(FED, "opened")])
    x = svc.events.view(svc.events.get(e["event_id"]))
    assert x["evidence_level"] == "official" and len(x["sources"]) == 2           # 같은 사건으로 합치고 확인된 출처는 유지
    assert svc.db.scalar("SELECT COUNT(*) FROM st_ai_result") == 3                 # 이전 결과 보존


def test_future_information_is_not_mixed(svc):
    run(svc, checks=[(FED, "opened")])
    s = svc.events
    pre = ts("2008-09-15", "08:30")                                               # 한국 시각 08:30 = 현지 9/14 19:30, 신청 전
    assert s.between("2008-09-12", "2008-09-15", as_of=pre, known_only=True) == []
    assert [e["known_then"] for e in s.between("2008-09-12", "2008-09-15", as_of=pre, known_only=False)] == [False]
    after = ts("2008-09-15", "18:30")
    x = s.between("2008-09-12", "2008-09-15", as_of=after, known_only=True, hind_until=after)
    assert len(x) == 1 and x[0]["aftermath"] == []                                 # 10월 전개는 그때 모르는 일
    assert s.between("2008-09-12", "2008-09-15", as_of=svc.now(), known_only=True, hind_until=svc.now())[0]["aftermath"]
    o = ev(title="공개시각을 모르는 사건", published_at="2008-09-15T10:00:00", occurred_time=None)      # 시간대 없는 공개시각은 믿지 않음 → 그날이 끝난 때
    run(svc, force=True, out=answer(o))
    e = next(e for e in s.between("2008-09-15", "2008-09-15", as_of=ts("2008-09-16", "12:30"), known_only=False) if e["title"].startswith("공개"))
    assert e["known_at"] == ts("2008-09-16", "13:00") and not e["known_then"]


# ====================================================================== 대기열
def test_dedupe_reuse_and_limits(svc):
    a = svc.request("HISTORICAL_EVENT", {"date": "2008-09-15"}, origin="admin")
    assert svc.request("HISTORICAL_EVENT", {"date": "2008-09-15"}, origin="member")["why"] == "same_task"
    assert svc.request("HISTORICAL_EVENT", {"date": "2020-03-12"}, origin="auto")["why"] == "auto_off"
    t = svc.poll("m", None)["task"]
    assert t["task_id"] == a["task"]["task_id"] and svc.poll("m2", None)["task"] is None      # 동시 1개, 같은 작업을 두 번 주지 않음
    svc.submit(t["task_id"], {"claim_token": t["claim_token"], "output": answer(ev())})
    assert svc.request("HISTORICAL_EVENT", {"date": "2008-09-15"}, origin="member")["why"] == "reused"
    assert svc.request("HISTORICAL_EVENT", {"date": "2008-09-14"}, origin="member")["why"] == "reused"      # 인접 날짜(전날까지 이미 조사)
    svc.set_cfg({"auto_enabled": True, "auto_daily_max": 1, "daily_max": 1})
    assert svc.request("HISTORICAL_EVENT", {"date": "2020-03-12"}, origin="auto")["created"]
    assert svc.request("HISTORICAL_EVENT", {"date": "2011-08-08"}, origin="auto")["why"] == "daily_limit"
    assert svc.poll("m", None)["task"] is None                                     # 하루 요청 한도
    svc.clock.t += 86400
    assert svc.poll("m", None)["task"]
    with pytest.raises(ValueError):
        svc.set_cfg({"daily_max": 9999})


def test_retry_lease_and_late_result(svc):
    r, t = run(svc, out="JSON 이 아님")
    assert r == {"accepted": False, "state": "queued", "error": "bad_json"} and svc.poll("m", None)["task"] is None      # 기다렸다가 다시
    svc.clock.t += 16 * 60
    t2 = svc.poll("m", None)["task"]
    assert t2["session"] != t["session"]                                           # 시도마다 새 대화
    svc.clock.t += 21 * 60
    assert svc.task_view(svc.queue.get(t["task_id"]))["label"] == "연결 대기"      # 처리 중 맥북이 꺼짐
    with pytest.raises(Conflict):
        svc.submit(t2["task_id"], {"claim_token": t2["claim_token"], "output": answer(ev())})
    svc.poll("m", None)
    svc.clock.t += 31 * 60
    t3 = svc.poll("m", None)["task"]
    svc.queue.fail(t3["task_id"], t3["claim_token"], "timeout", svc.cfg(), svc.now())
    v = svc.task_view(svc.queue.get(t["task_id"]))
    assert v["state"] == "failed" and v["attempts"] == 3 and v["reason"] == config.ERROR_KO["timeout"]
    assert svc.request("HISTORICAL_EVENT", {"date": "2008-09-15"}, origin="member")["why"] == "failed_recently"
    svc.queue.retry(t["task_id"], svc.cfg(), svc.now())
    svc.queue.cancel(t["task_id"], svc.now())
    assert svc.date_state("2008-09-15")["label"] == "조사 전"


# ====================================================================== API·연동 프로그램·NAS
def test_api_tokens_and_admin(tmp_path):
    from fastapi.testclient import TestClient

    from stockapp.api import create_app

    c = TestClient(create_app(Settings(data_dir=str(tmp_path)), auth_env={"STOCKAPP_AI_CLIENT_TOKEN": "t" * 30, "STOCKAPP_INTERNAL_TOKEN": "i" * 30}))
    u = "/api/internal/ai/tasks/claim"
    assert c.post(u, json={"client_id": "m"}).status_code == 401 and c.post(u, json={"client_id": "m"}, headers={"X-AI-Client-Token": "i" * 30}).status_code == 401
    assert c.post(u, json={"client_id": "?"}, headers={"X-AI-Client-Token": "t" * 30}).status_code == 400
    r = c.post("/api/data/ai/tasks", json={"kind": "HISTORICAL_EVENT", "date": "2008-09-15"}).json()["data"]
    assert r["created"] and r["task"]["label"] == "연결 대기"
    t = c.post(u, json={"client_id": "m"}, headers={"X-AI-Client-Token": "t" * 30}).json()["data"]["task"]
    assert t["agent"] == "stock-research"
    o = c.get("/api/data/ai/overview")
    assert o.json()["data"]["online"] and "t" * 30 not in o.text and t["claim_token"] not in o.text
    off = TestClient(create_app(Settings(data_dir=str(tmp_path / "b")), auth_env={}))
    assert off.post(u, json={"client_id": "m"}, headers={"X-AI-Client-Token": ""}).status_code == 503


def test_bridge_runs_official_cli_shape(svc, tmp_path, monkeypatch):
    """가짜 openclaw 로 연동 프로그램 한 바퀴: 첫 답이 JSON 이 아니면 같은 세션에 한 번만 다시 묻는다."""
    spec = importlib.util.spec_from_file_location("bridge", Path(__file__).parents[1] / "deploy/nunimac/iyagitock_bridge.py")
    br = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(br)
    fake, calls = tmp_path / "openclaw", tmp_path / "calls"
    fake.write_text(f"#!{sys.executable}\nimport json, os, sys\na = sys.argv[1:]\nopen({str(calls)!r}, 'a').write(json.dumps([a, [k for k in os.environ if k.startswith('STOCK_')]]) + '\\n')\n"
                    f"n = len(open({str(calls)!r}).readlines())\nprint(json.dumps({{'status': 'ok', 'result': {{'payloads': [{{'text': '음' if n == 1 else {answer(ev())!r}}}]}}}}))\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("STOCK_AI_TOKEN", "secret")
    monkeypatch.setattr(br, "check_url", lambda u, t: "opened")

    class Local(br.Server):
        def post(self, path, body, timeout=30):
            p = path.split("/")
            return svc.poll(body["client_id"], None, body["agent"]) if p[-1] == "claim" else svc.submit(int(p[-2]), body) if p[-1] == "result" else {}
    svc.request("HISTORICAL_EVENT", {"date": "2008-09-15"}, origin="admin")
    sv = Local("https://x", "secret", "nunimac")
    monkeypatch.setattr(br.time, "time", lambda: float(svc.now()))
    assert br.work(sv, str(fake), "stock-research") and not br.work(sv, str(fake), "stock-research")
    rows = [json.loads(x) for x in calls.read_text().splitlines()]
    a = rows[0][0]
    assert len(rows) == 2 and a[:3] == ["agent", "--agent", "stock-research"] and "--session-key" in a and "--message-file" in a and rows[0][1] == []
    assert rows[1][0][4] == a[4] and svc.events.search()["items"][0]["evidence_level"] == "official"
    assert br.check_url.__name__ == "<lambda>" and br.reply_text({"payloads": [{"text": "a"}]}) == "a"


def test_bridge_never_opens_private_addresses(monkeypatch):
    spec = importlib.util.spec_from_file_location("bridge2", Path(__file__).parents[1] / "deploy/nunimac/iyagitock_bridge.py")
    br = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(br)
    hit = []
    monkeypatch.setattr(br.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("192.168.0.1", 443))])
    monkeypatch.setattr(br.socket, "create_connection", lambda *a, **k: hit.append(a))
    assert br.check_url("https://router.example.com/", "x") == "failed" and hit == []


def test_nas_sync_and_pull(env, svc, tmp_path):  # noqa: F811
    nas, _ = env
    mdnas.apply(nas)
    run(svc, checks=[(FED, "opened")])
    r = sync.push(svc.db, nas)
    assert r["ok"] and r["pushed"]["event"] == 1 and r["pushed"]["ai_result"] == 1 and sum(sync.pending(svc.db).values()) == 0
    eid = svc.events.search()["items"][0]["event_id"]
    svc.events.review(eid, "hidden", svc.now())
    assert sync.push(svc.db, nas)["pushed"] == {"event": 1} and svc.events.search()["total"] == 0
    db2 = open_db(Settings(data_dir=str(tmp_path / "new")))
    db2.migrate()
    assert sync.pull(db2, nas)["missing_local"]["event"] == 1 and db2.scalar("SELECT COUNT(*) FROM st_event") == 0
    sync.pull(db2, nas, dry_run=False)
    q = "SELECT * FROM st_event"
    assert db2.query(q) == svc.db.query(q) and sum(sync.pending(db2).values()) == 0


def test_receipt_time_beats_estimate():
    from stockapp.analysis import asof
    from stockapp.autocollect.markets import Calendar

    cal = Calendar({"NYSE": {"2026-11-27": {"o": 1, "c": "13:00", "v": "official"}}})
    d = ["2026-12-17"]
    close = asof.close_ts(cal, "IDX.US.SPX", d[0])
    k = lambda f, ds=d: asof.known_ts(cal, "IDX.US.SPX", "kis", ds, 0, 30, f, 12)  # noqa: E731
    assert k(close + 3600) == close + 3600 and k(close + 90 * 86400) == close + 1800 == k(None)      # 나중에 한꺼번에 받은 이력은 추정
    assert asof.basis(cal, "IDX.US.SPX", d[0], close + 3600, 30) == "received" and asof.basis(cal, "IDX.US.SPX", d[0], close + 1800, 30) == "estimated"
    assert datetime.fromtimestamp(k(None, ["2026-11-27"]), KST).strftime("%m-%d %H:%M") == "11-28 03:30"      # 조기 폐장


def test_after_collect_needs_first_build(env, tmp_path):  # noqa: F811
    from stockapp.analysis import auto, store
    from test_stock10_analysis import CFG, fill

    nas, _ = env
    db = open_db(Settings(data_dir=str(tmp_path)))
    db.migrate()
    fill(nas, 60, only=["IDX.KR.KOSPI"])

    class Keep:
        def __getattr__(self, k):
            return (lambda: None) if k == "close" else getattr(nas, k)
    con = lambda: Keep()  # noqa: E731
    assert auto.after_collect(db=db, connect_nas=con, cfg=CFG)["state"] == "not_built"
    store.build(nas, margin_min=30, dry_run=False, now=5)
    r = auto.after_collect(db=db, connect_nas=con, cfg=CFG, then=lambda n, o: {"x": 1})
    assert r["ok"] and r["written"] == 0 and r["then"] == {"x": 1}
    assert auto.after_collect(db=db, connect_nas=None, cfg=CFG)["error_kind"] == "not_configured"


def test_percentile_population():
    from stockapp.analysis import similar

    src = Path(similar.__file__).read_text(encoding="utf-8")
    assert src.index('x["percentile"]') < src.index('"cases": dedupe(')            # 묶기 전 전체로 계산

def test_configurable_ai_agent(tmp_path):
    from fastapi.testclient import TestClient

    from stockapp.api import create_app
    from stockapp.settings import load as load_settings

    s = load_settings(env={"STOCKAPP_DATA_DIR": str(tmp_path), "STOCKAPP_MD_AI_AGENT": "stock-research"})
    assert s.md_ai_agent == "stock-research"
    c = TestClient(create_app(s, auth_env={"STOCKAPP_AI_CLIENT_TOKEN": "t" * 30}))
    c.post("/api/data/ai/tasks", json={"kind": "HISTORICAL_EVENT", "date": "2008-09-15"})
    t = c.post("/api/internal/ai/tasks/claim", json={"client_id": "m"}, headers={"X-AI-Client-Token": "t" * 30}).json()["data"]["task"]
    assert t["agent"] == "stock-research"
    assert c.get("/api/data/ai/overview").json()["data"]["agent"] == "stock-research"


def _bridge():
    spec = importlib.util.spec_from_file_location("bridge3", Path(__file__).parents[1] / "deploy/nunimac/iyagitock_bridge.py")
    br = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(br)
    return br


@pytest.mark.parametrize("v", [None, "", "main", "iyagitock", "Stock Research", "--agent"])
def test_bridge_refuses_missing_or_reserved_agent(monkeypatch, v):
    """설정 누락·잘못된 값이면 다른 에이전트로 넘어가지 않고 멈춘다."""
    br = _bridge()
    monkeypatch.delenv("STOCK_AI_AGENT", raising=False)
    if v is not None:
        monkeypatch.setenv("STOCK_AI_AGENT", v)
    with pytest.raises(SystemExit):
        br.allowed_agent()


def test_agent_mismatch_never_runs(svc, monkeypatch):
    br = _bridge()
    ran, sent = [], []
    monkeypatch.setattr(br, "ask", lambda *a: ran.append(a))
    svc.request("HISTORICAL_EVENT", {"date": "2008-09-15"}, origin="admin")
    # 새 서버: 에이전트가 다르면 작업 자체를 내주지 않고(시도 횟수도 안 씀) 화면용 기록을 남긴다
    assert svc.poll("m", "2", "other-agent")["task"] is None and svc.overview()["client"]["agent_mismatch"] is True
    assert svc.overview()["counts"]["queued"] == 1
    # 이전 서버가 다른 이름을 보내도 브리지가 실행하지 않고 실패로 알린다
    t = svc.poll("m", "1")["task"]

    class Old(br.Server):
        def post(self, path, body, timeout=30):
            if path.endswith("claim"):
                return {"task": {**t, "agent": "iyagitock"}}
            sent.append(body)
            return {"state": svc.queue.fail(t["task_id"], body["claim_token"], body["error_kind"], svc.cfg(), svc.now())}
    monkeypatch.setattr(br.time, "time", lambda: float(svc.now()))
    assert br.work(Old("https://x", "s", "m"), "openclaw", "stock-research") is False
    assert ran == [] and sent[0]["error_kind"] == "agent_denied" and svc.overview()["counts"]["failed"] == 1


def test_server_agent_must_be_dedicated(svc, tmp_path):
    from stockapp.aistory.service import AiStoryService
    from stockapp.settings import load as load_settings

    assert load_settings(env={}).md_ai_agent == "stock-research"
    svc.request("HISTORICAL_EVENT", {"date": "2008-09-15"}, origin="admin")
    for bad in ("", "main", "iyagitock"):
        s2 = AiStoryService(db=svc.db, now=svc.now_fn, agent=bad)
        r = s2.poll("m", None)
        assert r["task"] is None and r["agent_error"] and s2.overview()["agent_error"]
