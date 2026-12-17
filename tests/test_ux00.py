"""UX-00 회귀 시험: 시간순 체결·보유·청산, 시각 구분, 재생 미래 정보 차단, 관찰·알림 맥락 일치, 계산 규칙 버전."""

import json

import pytest

from stockapp import batch, experiment, lab, monitor, replay
from stockapp.db import Database
from stockapp.repo import Ctx, DayBars, Repo
from stockapp.timeutil import MINUTES, at, day_open_ts

D = "2026-12-17"


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    db = Database("sqlite", path=str(tmp_path_factory.mktemp("ux00") / "t.db"))
    r = Repo(db)
    r.init_synthetic()
    lab.seed_builtins(r)
    return r


class FakeRepo:
    """simulate_day에 필요한 최소 저장소(가짜 분봉). 자료 이용 가능 시각을 직접 정한다."""

    def __init__(self, bars: dict[str, DayBars], latency: int = 2) -> None:
        self._bars = bars
        self.bar_latency_s = latency

    def day(self, d):
        return self._bars


def make_bars(date: str, *, latency: int, drop_at: int | None = None, vol: int = 100) -> DayBars:
    """10,000원 근처에서 움직이는 하루 분봉. drop_at 분봉에서 크게 하락(손절 유발). 분마다 거래량 vol."""
    base = day_open_ts(date)
    o, h, l, c, v, val, av = ([None] * MINUTES for _ in range(7))
    for m in range(60):
        px = 10_000
        o[m], h[m], l[m], c[m] = px, px + 20, px - 20, px
        if drop_at is not None and m == drop_at:
            l[m], c[m] = 9_000, 9_100
        if drop_at is not None and m > drop_at:
            o[m] = h[m] = l[m] = c[m] = 9_100
        v[m] = vol
        val[m] = c[m] * vol
        av[m] = base + 60 * (m + 1) + latency
    return DayBars(o, h, l, c, v, val, av)


# 신호 09:00 봉, 매분 10주씩(거래량 100 × 참여 10%) 3개 봉에서 30주를 채우려는 주문
CAP = 30 * 10_010  # 시가 10,000 + 1틱(10원) 슬리피지 → 30주
FILL = experiment.FillModel(latency_bars=1, max_participation=0.1, fill_bars=3)
COST = experiment.CostModel(commission_bps=0, sell_tax_bps=0, slippage_ticks=1)
SPEC = {"exit": {"stop_pct": -2.0, "target_pct": 50.0, "time_exit_min": 0}}


def test_stop_after_first_fill_cancels_rest_single_and_batch():
    """별도 가정(봉 마감 즉시 자료 도착): 09:01 첫 10주 매수 뒤 즉시 손절 → 이후 20주는 미체결."""
    fr = FakeRepo({"X": make_bars(D, latency=0, drop_at=1)}, latency=0)
    one = experiment.simulate_day(fr, SPEC, "X", D, capital=CAP, cost=COST, fill=FILL, signal_list=[0])
    many = batch.symbol_day_trades(fr, SPEC, "X", D, [0], capital=CAP, cost=COST, fill=FILL)
    assert one == many  # 단일 실험과 일괄 검증이 같은 계산
    t = one[0]
    assert t["status"] == "체결"
    assert t["fill_t"] == "09:01" and t["times"]["fill"] == "09:01:00"
    assert t["qty"] == 10 and t["qty_wanted"] == 30 and t["qty_cancelled"] == 20
    assert [f["t"] for f in t["fills"]] == ["09:01"]
    assert t["exit_t"] == "09:01" and t["exit_reason"] == "손절"
    # 실제 보유 10주 × (청산가 − 평균단가)
    assert t["gross"] == pytest.approx((t["exit_price"] - 10_010) * 10, abs=0.2)
    assert any("잔량" in f for f in t["flags"])


def test_no_stop_fills_all_in_time_order():
    fr = FakeRepo({"X": make_bars(D, latency=0)}, latency=0)
    t = experiment.simulate_day(fr, SPEC, "X", D, capital=CAP, cost=COST, fill=FILL, signal_list=[0])[0]
    assert [(f["t"], f["qty"], f["position_after"]) for f in t["fills"]] == [("09:01", 10, 10), ("09:02", 10, 20), ("09:03", 10, 30)]
    assert t["qty"] == 30 and t["qty_cancelled"] == 0


def test_later_drop_uses_position_at_that_time():
    """09:02에 두 번째 10주 체결 뒤 손절 → 보유 20주, 세 번째 10주는 취소."""
    fr = FakeRepo({"X": make_bars(D, latency=0, drop_at=2)}, latency=0)
    t = experiment.simulate_day(fr, SPEC, "X", D, capital=CAP, cost=COST, fill=FILL, signal_list=[0])[0]
    assert t["qty"] == 20 and t["qty_cancelled"] == 10 and t["exit_t"] == "09:02"


def test_signal_not_filled_before_data_arrives():
    """09:00 봉이 09:01:02에 도착하면 09:01:00 시가에 체결하지 않는다 → 09:02:00 시가."""
    fr = FakeRepo({"X": make_bars(D, latency=2)}, latency=2)
    t = experiment.simulate_day(fr, SPEC, "X", D, capital=CAP, cost=COST, fill=FILL, signal_list=[0])[0]
    assert t["times"]["bar_start"] == "09:00:00" and t["times"]["bar_end"] == "09:01:00"
    assert t["times"]["data_available"] == "09:01:02" and t["times"]["signal_confirmed"] == "09:01:02"
    assert t["times"]["fill"] == "09:02:00" and t["fill_t"] == "09:02"
    assert "다음 봉 시가" in t["fill_rule"]


def test_real_data_fill_after_avail_and_batch_matches_single(repo):
    r = experiment.run(repo, symbol="900402", date_from=D, date_to=D, strategy_id="builtin:orb5", save=False)
    for t in [x for x in r["trades"] if x["status"] == "체결"]:
        b = repo.day(D)["900402"]
        assert day_open_ts(D) + 60 * t["fill_i"] >= b.avail[t["signal_i"]]
    assert r["params"]["calc_version"] == experiment.CALC_VERSION
    # 같은 신호를 일괄 검증 경로로 계산해도 같은 거래
    s = lab.get(repo, "builtin:orb5")
    sigs = [t["signal_i"] for t in r["trades"]]
    via_batch = batch.symbol_day_trades(repo, s["spec"], "900402", D, sigs, capital=10_000_000, cost=experiment.CostModel(),
                                        fill=experiment.FillModel())
    assert [(t["signal_i"], t.get("qty"), t.get("net")) for t in via_batch] == [(t["signal_i"], t.get("qty"), t.get("net")) for t in r["trades"]]


def test_calc_status_old_results_marked():
    assert experiment.calc_status({"calc_version": experiment.CALC_VERSION})["recalc_needed"] is False
    old = experiment.calc_status({"symbol": "x"})
    assert old["recalc_needed"] is True and old["calc_version"] == "exp-1" and "보존" in old["note"]


class FutureMutated(replay.TruncatedRepo):
    """기준 시각 이후 봉의 값만 바꾼 저장소(미래 변경). 과거 화면·응답이 같아야 한다."""

    def day(self, d):
        full = self._base.day(d)
        if d != self._date:
            return full
        if d not in self._day_cache:
            out = {}
            for s, b in full.items():
                mod = [b.avail[m] is not None and b.avail[m] > self._as_of for m in range(MINUTES)]
                f = lambda arr, k: [(x * k if (mod[m] and x is not None) else x) for m, x in enumerate(arr)]  # noqa: E731
                out[s] = DayBars(f(b.o, 1.5), f(b.h, 1.6), f(b.l, 1.4), f(b.c, 1.5), f(b.v, 7), f(b.val, 10), b.avail)
            self._day_cache[d] = out
        return self._day_cache[d]

    def index_day(self, d):
        arr = self._base.index_day(d)
        if d != self._date:
            return arr
        return [(a[0] * 1.3, a[1]) if a is not None and a[1] > self._as_of else a for a in arr]


def _canon(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, default=str)


@pytest.mark.parametrize("hhmm", ["09:21", "10:00"])
def test_replay_same_when_future_changes(repo, hhmm):
    as_of = at(D, hhmm)
    mut = FutureMutated(repo, D, as_of)
    for sid in (None, "builtin:orb5"):
        a = replay.frame(repo, D, as_of, strategy_id=sid)
        b = replay.frame(mut, D, as_of, strategy_id=sid)
        assert _canon(a) == _canon(b)
    ea = replay.events(repo, D, as_of, strategy_id="builtin:orb5")
    eb = replay.events(mut, D, as_of, strategy_id="builtin:orb5")
    assert _canon(ea) == _canon(eb)
    assert all(e["ts"] <= as_of and not e["future"] for e in ea)
    if hhmm == "10:00":
        assert a["candidates"] and any(e["kind"] == "signal" for e in ea)  # 비어 있는 비교가 아님
    # 한 단계 전진도 미래 자료를 읽지 않는다
    assert replay.step(repo, D, as_of) == replay.step(mut, D, as_of)


def test_replay_training_hides_future_review_marks_it(repo):
    as_of = at(D, "09:21")
    tr = replay.events(repo, D, as_of)
    rv = replay.events(repo, D, as_of, reveal="review")
    assert len(rv) > len(tr)
    assert any(e["future"] for e in rv)
    nx = replay.step(repo, D, as_of, unit="event", direction="next")
    assert nx["ok"] is False and "미리 알 수 없" in nx["reason"]
    nb = replay.step(repo, D, as_of, unit="bar", direction="next")
    assert nb["ok"] and nb["ts"] > as_of
    pv = replay.step(repo, D, nb["ts"], unit="bar", direction="prev")
    assert pv["ts"] <= as_of + 60


def test_replay_event_ts_is_actual_availability(repo):
    ev = replay.events(repo, D, at(D, "10:30"), strategy_id="builtin:orb5")
    sig = [e for e in ev if e["kind"] == "signal"]
    for e in sig:
        b = repo.day(D)[e["symbol"]]
        h, m = map(int, e["t"].split(":"))
        assert e["ts"] == b.avail[(h - 9) * 60 + m]
        assert e["version"] == lab.get(repo, "builtin:orb5")["version"]


def test_signal_events_follow_selected_version(repo):
    sid = lab.create(repo, "버전 시험", lab.get(repo, "builtin:orb5")["spec"])["strategy_id"]
    spec2 = lab.get(repo, sid)["spec"]
    spec2 = json.loads(json.dumps(spec2))
    v2 = lab.save_version(repo, sid, {**spec2, "description": "v2"}, base_version=1)["version"]
    as_of = at(D, "11:00")
    e1 = [e for e in replay.events(repo, D, as_of, strategy_id=sid, version=1) if e["kind"] == "signal"]
    e2 = [e for e in replay.events(repo, D, as_of, strategy_id=sid, version=v2) if e["kind"] == "signal"]
    assert all(e["version"] == 1 for e in e1) and all(e["version"] == v2 for e in e2)
    f1 = replay.frame(repo, D, as_of, strategy_id=sid, version=1)
    assert f1["strategy"]["version"] == 1


def test_monitor_alerts_same_date_and_no_alerts_from_past_view(repo):
    w = monitor.add_watch(repo, "900402", "builtin:orb_story", 1, D)
    # 과거(고정) 조회는 알림을 만들지 않는다
    fixed = monitor.monitor(repo, Ctx(D, at(D, "15:00"), mode="fixed"))
    assert fixed["alerts_generated"] is False
    assert repo.db.query("SELECT * FROM alerts WHERE watch_id=?", (w["watch_id"],)) == []
    # 실시간 조회는 목록과 알림을 함께 만들고, 같은 날짜·기준 시각까지만 보인다
    live = monitor.monitor(repo, Ctx(D, at(D, "11:00"), mode="live"))
    assert live["alerts_generated"] is True
    assert all(a["date"] == D and a["ts"] <= at(D, "11:00") for a in live["alerts"])
    earlier = monitor.monitor(repo, Ctx(D, at(D, "09:10"), mode="fixed"))
    assert all(a["ts"] <= at(D, "09:10") for a in earlier["alerts"])
    # 다른 날짜의 알림이 섞이지 않는다
    other = monitor.monitor(repo, Ctx("2026-12-16", at("2026-12-16", "15:00"), mode="fixed"))
    assert all(a["date"] == "2026-12-16" for a in other["alerts"]) and not any(a["watch_id"] == w["watch_id"] for a in other["alerts"])
    for it in live["items"]:
        for tr in it["transitions"][1:]:
            assert tr["ts"] == monitor.bar_avail_ts(repo, D, it["symbol"], tr["i"])


# ------------------------------------------------------------ API 수준
@pytest.fixture(scope="module")
def client(tmp_path_factory):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from stockapp.api import create_app
    from stockapp.settings import load

    s = load(env={}, data_dir=str(tmp_path_factory.mktemp("ux00app")), live_start_hhmm="09:20")
    return TestClient(create_app(s, wall=lambda: 1_000_000.0), raise_server_exceptions=False)


def test_api_replay_events_default_hides_future(client):
    r = client.get(f"/api/replay/events?date={D}&t=09:21&sid=builtin:orb5").json()["data"]
    assert r["reveal"] == "training" and all(not e["future"] for e in r["events"])
    assert all(e["ts"] <= at(D, "09:21") for e in r["events"])
    full = client.get(f"/api/replay/events?date={D}&t=09:21&sid=builtin:orb5&reveal=review").json()["data"]
    assert any(e["future"] for e in full["events"])
    st = client.get(f"/api/replay/step?date={D}&t=09:21&dir=next&unit=event").json()["data"]
    assert st["ok"] is False
    st = client.get(f"/api/replay/step?date={D}&t=09:21:02&dir=next&unit=bar").json()["data"]
    assert st["ok"] and st["t"] == "09:22:02"


def test_api_alerts_follow_context(client):
    assert client.post("/api/watch", json={"sid": "builtin:orb_story", "symbol": "900402"}).status_code == 200
    mon = client.get("/api/monitor").json()
    al = client.get("/api/alerts").json()
    assert mon["context"]["date"] == al["context"]["date"] == al["data"]["date"]
    past = client.get(f"/api/alerts?date={D}&t=09:05").json()["data"]
    assert all(a["ts"] <= at(D, "09:05") for a in past["alerts"])


def test_api_saved_experiment_calc_status(client):
    r = client.post("/api/experiments", json={"sid": "builtin:orb5", "symbol": "900402", "date_from": D, "date_to": D}).json()["data"]
    got = client.get(f"/api/experiments/{r['exp_id']}").json()["data"]
    assert got["calc"]["recalc_needed"] is False and got["params"]["calc_version"] == experiment.CALC_VERSION
