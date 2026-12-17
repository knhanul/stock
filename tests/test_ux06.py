"""UX-06: 실험 결과 보고 순서·표본 부족·자본 배분 조건부 자산 곡선, 일괄 검증 구간별 보고·사례·버전 비교(기준 차이 먼저)."""

import copy
import json

import pytest

from stockapp import batch, experiment, lab
from stockapp.db import Database
from stockapp.repo import Repo


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    r = Repo(Database("sqlite", path=str(tmp_path_factory.mktemp("ux06") / "t.db")))
    r.init_synthetic()
    lab.seed_builtins(r)
    return r


def run(repo, sid="builtin:vwap_cross", a="2026-12-01", b="2026-12-17", **kw):
    return experiment.run(repo, symbol="900402", date_from=a, date_to=b, strategy_id=sid, save=False, **kw)


def test_report_order_and_sample(repo):
    r = run(repo)
    rp = r["report"]
    assert rp["order"] == ["sample", "perf", "loss", "limits"]
    s = rp["sample"]
    assert s["signals"] == len(r["trades"]) and s["filled"] + s["unfilled"] == s["signals"]
    assert rp["perf"]["cost"] == pytest.approx(rp["perf"]["gross"] - rp["perf"]["net"], abs=0.2)
    assert rp["loss"]["allocation"]["defined"] and len(rp["loss"]["equity_curve"]) == s["filled"]
    assert all(t["key"] for t in r["trades"])
    assert rp["limits"][-1].startswith("합성 손익")


def test_report_does_not_change_hash(repo):
    a, b = run(repo), run(repo)
    assert a["result_hash"] == b["result_hash"]
    c = copy.deepcopy(a)
    c.pop("report")
    assert experiment.run(repo, symbol="900402", date_from="2026-12-01", date_to="2026-12-17", strategy_id="builtin:vwap_cross", save=False)["result_hash"] == a["result_hash"]


def test_one_trade_hides_win_rate_and_zero_trades(repo):
    one = run(repo, "builtin:orb5")["report"]
    assert one["sample"]["filled"] == 1 and one["perf"]["win_rate"] is None and "0~1건" in one["perf"]["win_rate_note"]
    zero = run(repo, "builtin:orb5", "2026-12-01", "2026-12-01")["report"]
    assert zero["sample"]["filled"] == 0 and zero["perf"] is None and zero["loss"] is None and "거래가 없어" in zero["sample"]["note"]


def test_allocation_undefined_when_overlap():
    t = lambda d, f, e: {"status": "체결", "date": d, "fill_i": f, "exit_i": e, "fill_t": str(f), "exit_t": str(e)}  # noqa: E731
    assert experiment.allocation_rule([t("D", 1, 10), t("D", 11, 20)])["defined"]
    assert not experiment.allocation_rule([t("D", 1, 10), t("D", 5, 20)])["defined"]
    assert not experiment.allocation_rule([], multi_symbol=True)["defined"]


def test_batch_period_reports_cases_and_compare(repo):
    base = lab.get(repo, "builtin:orb5")["spec"]
    c = lab.create(repo, "비교", base)
    s2 = copy.deepcopy(base)
    s2["root"]["args"][1]["value"] = 1.5
    lab.save_version(repo, c["strategy_id"], s2, base_version=1)
    kw = dict(date_from="2026-12-01", date_to="2026-12-17", split_date="2026-12-11")
    a = batch.run(repo, strategy_id=c["strategy_id"], version=2, **kw)
    b = batch.run(repo, strategy_id=c["strategy_id"], version=1, **kw)
    assert set(a["period_reports"]) == {"개발", "검증"} and a["report"]["loss"] is None or not a["report"]["loss"]["allocation"]["defined"]
    assert set(a["cases"]) == {"best", "worst", "unfilled", "partial"}
    cmp = batch.compare_runs(a, b, lab.get(repo, c["strategy_id"], 2)["spec"], lab.get(repo, c["strategy_id"], 1)["spec"])
    assert cmp["same_basis"] and cmp["basis_diff"] == []
    assert [r["what"] for r in cmp["condition_diff"]] == ["조건 c2"]
    d = batch.run(repo, strategy_id=c["strategy_id"], version=1, date_from="2026-12-05", date_to="2026-12-17", split_date="2026-12-12")
    cmp2 = batch.compare_runs(a, d)
    assert not cmp2["same_basis"] and {x["what"] for x in cmp2["basis_diff"]} >= {"date_from", "split_date"}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from stockapp.api import create_app
    from stockapp.settings import load

    s = load(env={}, data_dir=str(tmp_path_factory.mktemp("ux06app")), live_start_hhmm="09:20")
    return TestClient(create_app(s, wall=lambda: 1_000_000.0), raise_server_exceptions=False), s


def test_api_old_records_get_report_and_compare(client):
    c, s = client
    body = {"sid": "builtin:vwap_cross", "symbol": "900402", "date_from": "2026-12-01", "date_to": "2026-12-05"}
    e = c.post("/api/experiments", json=body).json()["data"]
    import os

    from stockapp.db import Database

    db = Database("sqlite", path=os.path.join(s.data_dir, "stockapp.db"))
    if True:  # 이전 형식 기록(보고 없음)을 흉내 낸다
        row = json.loads(db.one("SELECT result FROM experiments WHERE exp_id=?", (e["exp_id"],))["result"])
        row.pop("report", None)
        db.execute("UPDATE experiments SET result=? WHERE exp_id=?", (json.dumps(row, ensure_ascii=False), e["exp_id"]))
    assert "report" not in json.loads(db.one("SELECT result FROM experiments WHERE exp_id=?", (e["exp_id"],))["result"])
    g = c.get(f"/api/experiments/{e['exp_id']}").json()["data"]
    assert g["report"]["sample"]["signals"] == len(g["trades"]) and g["result_hash"] == e["result_hash"]
    kw = {"sid": "builtin:orb5", "date_from": "2026-12-01", "date_to": "2026-12-17", "split_date": "2026-12-11"}
    r1 = c.post("/api/batch", json=kw).json()["data"]["run_id"]
    r2 = c.post("/api/batch", json=kw | {"date_from": "2026-12-03"}).json()["data"]["run_id"]
    cm = c.post("/api/batch/compare", json={"run_a": r1, "run_b": r2}).json()["data"]
    assert not cm["same_basis"] and cm["basis_diff"][0]["what"] == "date_from" and cm["condition_diff"] == []
