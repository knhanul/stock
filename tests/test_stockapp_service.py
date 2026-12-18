"""서비스 통합 시험: API(맥락·오류·차단), 운영(백업·복원·품질·남은 pid), 실측 비교 도구, PostgreSQL 마이그레이션(격리 임시 클러스터)."""

import json
import os

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from stockapp import compare, ops  # noqa: E402
from stockapp.api import AppClock, create_app  # noqa: E402
from stockapp.cli import main as app_main  # noqa: E402
from stockapp.db import Database  # noqa: E402
from stockapp.market import MarketView  # noqa: E402
from stockapp.repo import Ctx, Repo  # noqa: E402
from stockapp.settings import load  # noqa: E402
from stockapp.timeutil import at  # noqa: E402

D = "2026-12-17"


class Wall:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    wall = Wall()
    s = load(env={}, data_dir=str(tmp_path_factory.mktemp("app")), live_start_hhmm="09:20")
    c = TestClient(create_app(s, wall=wall), raise_server_exceptions=False)
    c.wall = wall
    return c


def test_every_response_has_context(client):
    for u in ("/api/market", "/api/discovery", "/api/monitor", "/api/story/900402", "/api/symbols/900402"):
        j = client.get(u).json()
        c = j["context"]
        assert c["origin"] == "synthetic" and c["as_of_kst"].startswith(D) and c["feed"]["state"]
        assert c["scope"] == "full" and "합성" in c["verification"]


def test_live_clock_moves_with_speed_and_pause(client):
    t0 = client.get("/api/context").json()["context"]["as_of"]
    client.wall.t += 60
    assert client.get("/api/context").json()["context"]["as_of"] == t0 + 60
    client.post("/api/clock", json={"action": "pause"})
    client.wall.t += 60
    assert client.get("/api/context").json()["context"]["as_of"] == t0 + 60
    client.post("/api/clock", json={"action": "resume"})
    client.post("/api/clock", json={"action": "set", "t": "09:30"})
    assert client.get("/api/context").json()["context"]["as_of_kst"].endswith("09:30:00")


def test_fixed_and_replay_context_and_errors(client):
    j = client.get("/api/market?mode=fixed&date=2026-12-10&t=10:00").json()
    assert j["context"]["mode"] == "fixed" and j["context"]["as_of_kst"] == "2026-12-10 10:00:00"
    assert client.get("/api/market?mode=fixed&date=2025-01-01").status_code == 404
    assert client.get("/api/market?mode=fixed&date=2026-12-10&t=zz").status_code == 400
    assert client.get("/api/symbols/000000").status_code == 404


def test_feed_scenarios_shown_not_hidden(client):
    client.post("/api/clock", json={"action": "set", "t": "10:00"})
    assert client.post("/api/feed", json={"scenario": "empty"}).status_code == 200
    j = client.get("/api/market").json()
    assert j["context"]["feed"]["state"] == "데이터 없음" and j["data"]["status"] != "ok"
    client.post("/api/feed", json={"scenario": "delayed", "delay_s": 300})
    assert client.get("/api/context").json()["context"]["feed"]["state"] == "지연"
    client.post("/api/feed", json={"scenario": "disconnected"})
    client.wall.t += 180
    assert client.get("/api/context").json()["context"]["feed"]["state"] == "끊김"
    client.post("/api/feed", json={"scenario": "normal"})
    assert client.get("/api/context").json()["context"]["feed"]["state"] == "정상"
    assert client.post("/api/feed", json={"scenario": "bogus"}).status_code == 400


def test_lab_api_conflict_and_blocked(client):
    sp = client.get("/api/strategy?sid=builtin:orb5").json()["data"]["spec"]
    r = client.post("/api/strategy", json={"name": "API 시험", "spec": sp}).json()["data"]
    sid = r["strategy_id"]
    sp2 = json.loads(json.dumps(sp))
    sp2["root"]["args"][1]["value"] = 2.5
    assert client.post("/api/strategy/version", json={"sid": sid, "spec": sp2, "base_version": 1}).status_code == 200
    assert client.post("/api/strategy/version", json={"sid": sid, "spec": sp, "base_version": 1}).status_code == 409
    bad = {"name": "충돌", "root": {"op": "AND", "id": "g", "args": [
        {"op": "CMP", "id": "a", "ind": "rsi", "cmp": ">=", "value": 70}, {"op": "CMP", "id": "b", "ind": "rsi", "cmp": "<=", "value": 30}]}}
    an = client.post("/api/analyze", json={"spec": bad}).json()["data"]
    assert an["status"] == "conflict"
    bid = client.post("/api/strategy", json={"name": "충돌", "spec": bad}).json()["data"]["strategy_id"]
    r = client.post("/api/replay/record", json={"date": D, "sid": bid, "symbols": ["900402"]})
    assert r.status_code == 409 and r.json()["error"] == "실행 차단"
    e = client.post("/api/experiments", json={"sid": bid, "symbol": "900402", "date_from": D, "date_to": D}).json()["data"]
    assert e["status"] == "차단"


def test_full_flow_api(client):
    """시장→테마→종목→관찰→기법 수정·저장→가상 실험→재생→일괄 비교(맥락 유지)."""
    client.post("/api/clock", json={"action": "set", "t": "09:40"})
    m = client.get("/api/market").json()
    tid = m["data"]["themes"][0]["theme_id"]
    th = client.get(f"/api/themes/{tid}").json()["data"]
    sym = "900402"
    assert client.get(f"/api/symbols/{sym}?sid=builtin:orb_story").json()["data"]["evaluation"]["status"] in ("충족", "결과 추적", "형성 중")
    assert client.post("/api/watch", json={"sid": "builtin:orb_story", "symbol": sym}).status_code == 200
    mon = client.get("/api/monitor").json()["data"]
    assert any(i["symbol"] == sym for i in mon["items"])
    sp = client.get("/api/strategy?sid=builtin:orb_story").json()["data"]["spec"]
    sp["root"]["steps"][1]["hold_min"] = 8
    new = client.post("/api/strategy", json={"name": "ORB 8분", "spec": sp}).json()["data"]
    exp = client.post("/api/experiments", json={"sid": new["strategy_id"], "version": 1, "symbol": sym, "date_from": "2026-12-01", "date_to": D}).json()["data"]
    assert exp["status"] == "완료" and exp["params"]["version"] == 1 and exp["exp_id"]
    tr = exp["trades"][0]
    fr = client.get(f"/api/replay/frame?date={tr['date']}&t={tr['signal_t']}&sid={new['strategy_id']}").json()
    assert fr["context"]["mode"] == "replay" and fr["data"]["as_of_kst"].endswith(tr["signal_t"] + ":00")
    b = client.post("/api/batch", json={"sid": new["strategy_id"], "version": 1, "date_from": "2026-12-08", "date_to": D, "split_date": "2026-12-14"}).json()["data"]
    assert b["status"] == "완료" and b["params"]["strategy_id"] == new["strategy_id"] and b["run_id"]
    assert th["theme"]["theme_id"] == tid


def test_settings_blocked_and_ai_off(client):
    s = client.get("/api/settings").json()["data"]
    feats = {b["feature"]: b["state"] for b in s["blocked"]}
    assert feats["실제 증권사 연결"] == "차단" and feats["외부 AI 해설(OpenClaw)"] == "차단"
    assert all(p["state"].startswith("임시값") for p in s["provisional"])
    assert client.get("/api/ai/market").json()["data"]["ai_used"] is False
    assert client.post("/api/ai/mock", json={"mode": "change_number"}).json()["data"]["ai_used"] is False


def test_ops_status_quality_backup(client):
    st = client.get("/api/ops/status").json()["data"]
    assert st["integrity"]["ok"] and st["tables"]["bars_1m"] > 200_000
    assert client.get("/api/ops/quality").json()["data"]["ok"]
    b = client.post("/api/ops/backup").json()["data"]
    assert os.path.exists(b["backup"]) and b["origin"] == "synthetic"


def test_app_clock_caps_after_close():
    w = Wall()
    c = AppClock(D, "15:25", 60, w)
    w.t += 3600
    assert c.now() == at(D, "15:30") + 600


# ------------------------------------------------------------ 운영
def test_backup_restore_new_location_only(tmp_path):
    db = Database("sqlite", path=str(tmp_path / "a" / "stockapp.db"))
    r = Repo(db)
    r.init_synthetic()
    q = ops.quality(r)
    assert q["ok"], [c for c in q["checks"] if not c["ok"]]
    b = ops.backup(db.path, str(tmp_path / "bk"))
    ok = ops.restore(b["backup"], str(tmp_path / "rs"))
    assert ok["ok"] and ok["tables_match"]
    assert ops.restore(b["backup"], str(tmp_path / "rs"))["ok"] is False  # 덮어쓰지 않음
    with open(b["backup"], "ab") as f:
        f.write(b"x")
    assert "체크섬" in ops.restore(b["backup"], str(tmp_path / "rs2"))["reason"]


def test_quality_detects_bad_rows(tmp_path):
    db = Database("sqlite", path=str(tmp_path / "q.db"))
    r = Repo(db)
    r.init_synthetic()
    db.execute("UPDATE bars_1m SET h = l - 1 WHERE symbol='900101' AND date=? AND m=10", (D,))
    db.execute("DELETE FROM bars_1m WHERE symbol='900102' AND date=? AND m=20", (D,))
    q = ops.quality(r)
    bad = {c["check"] for c in q["checks"] if not c["ok"]}
    assert "OHLC 범위(저가 ≤ 시가·종가 ≤ 고가)" in bad and "빠진 분봉은 모두 기록된 공백" in bad


def test_stale_pid_cleared(tmp_path):
    d = str(tmp_path)
    with open(ops.pid_path(d), "w") as f:
        json.dump({"pid": 999_999_9, "port": 1}, f)
    assert ops.clear_stale_pid(d)["cleared"] and not os.path.exists(ops.pid_path(d))
    ops.write_pid(d, 8765)
    assert ops.clear_stale_pid(d)["cleared"] is False  # 살아 있는 자신의 pid



def test_serve_guard_ignores_own_pid_and_non_server_pid(tmp_path):
    """컨테이너를 다시 만들면 예전 pid 파일의 pid(1)가 새 컨테이너 자신의 pid 와 같다 → 실행 중으로 보지 않는다."""
    import subprocess
    import sys

    assert ops.server_alive({"pid": os.getpid()}) is False            # 자기 자신
    assert ops.server_alive({"pid": 999_999_9}) is False               # 없는 pid
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert ops.server_alive({"pid": p.pid}) is (not os.path.exists(f"/proc/{p.pid}/cmdline"))   # 살아 있지만 stockapp serve 가 아님
    finally:
        p.kill()
        p.wait()


def test_cli_init_quality_settings(tmp_path, capsys):
    assert app_main(["init", "--data-dir", str(tmp_path)]) == 0
    assert app_main(["quality", "--data-dir", str(tmp_path)]) == 0
    assert app_main(["settings", "--data-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "실제 증권사 연결" in out and "synthetic" in out


# ------------------------------------------------------------ 실측 비교 도구
def _fake_run(d, origin, segment, diag=True, partial=False, events=1000):
    os.makedirs(d, exist_ok=True)
    r = {"origin": origin, "provider": "kiwoom", "env": "real", "status": "ok", "segment": segment,
         "measurement": {"config": {"exchange": "KRX", "top_n": 30}, "window": {"mode": "partial" if partial else "full", "partial": partial,
                                                                             "actual_s": 600, "start_kst": "x"},
                         "rank_poll": {"successes": 60}},
         "session": {"events": events, "messages": events, "processing_ms": {"median": 1.0, "p95": 3.0, "max": 9.0}, "reconnects": []}}
    if diag:
        r["diagnostics_file"] = "diagnostics.json"
        json.dump({"diag_version": "diag-1", "events_per_bin": {"1s": {"max": 80, "p95": 40}}}, open(os.path.join(d, "diagnostics.json"), "w"))
    json.dump(r, open(os.path.join(d, "result.json"), "w"))
    return d


def test_compare_common_metrics_and_unmeasured(tmp_path):
    a = _fake_run(str(tmp_path / "early"), "live", "early", events=2000)
    b = _fake_run(str(tmp_path / "reg"), "live", "regular", diag=False)
    c = compare.compare(a, b)
    rows = {r["metric"]: r for r in c["rows"]}
    assert rows["이벤트 수"]["early_over_regular"] == 2.0
    assert rows["[진단] 1초 구간 이벤트 최대"]["regular"] == "미측정"
    assert rows["발견→첫 체결 p95(ms)"]["early"] == "미측정"
    assert any("진단 파일 없음" in w for w in c["warnings"])
    assert "자동 확정하지 않음" in c["decision"] and len(c["separate_items"]) == 2
    assert "| 이벤트 수 | 2000 | 1000 |" in compare.to_markdown(c)


def test_compare_flags_non_live_and_partial(tmp_path):
    a = _fake_run(str(tmp_path / "e"), "synthetic", "early", partial=True)
    b = _fake_run(str(tmp_path / "r"), "live", "regular")
    w = " ".join(compare.compare(a, b)["warnings"])
    assert "live" in w and "600초 완전 측정 아님" in w


def test_compare_on_real_stockp0_outputs(tmp_path, monkeypatch):
    """실제 stockp0 live 코드(가짜 시계·합성 서버)로 만든 결과 두 개를 비교 도구에 넣는다."""
    from test_diagnostics import _keys, _run

    _keys(monkeypatch)
    da, _ = _run(tmp_path / "a", True, window=30)
    db_, _ = _run(tmp_path / "b", False, window=30)
    c = compare.compare(da, db_)
    rows = {r["metric"]: r for r in c["rows"]}
    assert rows["[진단] 1초 구간 이벤트 최대"]["early"] != "미측정"
    assert rows["[진단] 1초 구간 이벤트 최대"]["regular"] == "미측정"


# ------------------------------------------------------------ PostgreSQL(격리 임시 클러스터)
def test_postgres_migrations_and_same_results():
    psycopg = pytest.importorskip("psycopg")  # noqa: F841
    from stockp0.phase1b.pgtemp import TempPostgres

    t = TempPostgres()
    if not t.available:
        pytest.skip("PostgreSQL 바이너리 없음 → PostgreSQL 서버 실행 시험 미검증")
    with t:
        dsn = t.dsn
        pg = Database("postgres", dsn=dsn)
        r = Repo(pg)
        info = r.init_synthetic()
        assert info["bars"] > 200_000
        assert r.init_synthetic()["status"] == "이미 초기화됨"
        assert ops.quality(r)["ok"]
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            lite = Repo(Database("sqlite", path=os.path.join(td, "x.db")))
            lite.init_synthetic()
            ctx = Ctx(D, at(D, "09:40:02"))
            a = MarketView(r, ctx).snapshot()
            b = MarketView(lite, ctx).snapshot()
            assert a["breadth"] == b["breadth"] and a["trade_value"] == b["trade_value"]
            assert r.data_hash(D) == lite.data_hash(D)
        from stockapp import lab

        lab.seed_builtins(r)
        sid = lab.create(r, "pg", lab.get(r, "builtin:orb5")["spec"])["strategy_id"]
        assert lab.save_version(r, sid, lab.get(r, "builtin:orb5")["spec"] | {"description": "x"}, base_version=1)["version"] == 2
        pg.close()
