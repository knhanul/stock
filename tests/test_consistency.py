"""화면 문장과 근거 숫자 정합(UX 과제 2): 같은 조건으로 문장을 만든다."""
from test_stockapp_engine import repo  # noqa: F401  (픽스처 재사용)
from types import SimpleNamespace

from stockapp.engine.evaluate import symbol_data_state
from stockapp.market import THEME_STATE_PARAMS, MarketView
from stockapp.timeutil import day_open_ts


def _theme(**kw):
    c = {"name": "T", "members_observed": 19, "members_total": 20, "breadth": 3 / 19, "up": 3, "up2": 0, "leader_name": "A",
         "concentration_10m": 0.2, "state_history": [], "top3_since": None, "rank": 5, "rank_10m_ago": 5,
         "avg_change_recent": {5: 0.0}, "value_ratio_prev_day": 1.0, "state": "주도", "single_stock_concentration": False}
    c.update(kw)
    return c


def test_spread_sentence_needs_spread_numbers_now():
    mv = MarketView.__new__(MarketView)
    m = mv._movement(_theme(), 100)  # 상태는 '주도'(이전 판정 유지)지만 지금은 3/19 상승, 2% 이상 0
    assert m["kind"] != "상승 확산" and "함께 오릅니다" not in m["text"]
    assert "19종목 중 3종목" in m["text"] or "19종목 중" in m["text"] and "못 미칩니다" in m["text"]
    P = THEME_STATE_PARAMS
    ok = mv._movement(_theme(breadth=0.7, up=14, up2=P["spread_min_up2"]), 100)
    assert ok["kind"] == "상승 확산" and "여러 종목이 함께" in ok["text"]


class _Repo:
    def __init__(self, hint=None):
        self.quote_hint = hint

    def feed_status(self, ctx):
        return {"state": "정상"}

    def cutoff(self, ctx, symbol):
        return 255   # 13:15까지 분봉

    def market_cutoff(self, ctx):
        return 336   # 시장은 14:36까지

    def gaps(self, date):
        return []


def test_stale_bars_with_fresh_quote_is_not_no_trade():
    ctx = SimpleNamespace(date="2026-12-18", as_of=day_open_ts("2026-12-18") + 60 * 336)
    assert symbol_data_state(_Repo(), ctx, "056360")["state"] == "무체결"
    q = {"price": 8650, "change_pct": 22.0, "price_ts": day_open_ts("2026-12-18") + 60 * 335}
    ds = symbol_data_state(_Repo(lambda c, s: q), ctx, "056360")
    assert ds["state"] == "분봉 늦음" and "체결은 있음" in ds["reason"] and "+22.00%" in ds["reason"]
    old = {"price": 8650, "change_pct": 22.0, "price_ts": day_open_ts("2026-12-18") + 60 * 200}  # 마지막 분봉보다 오래된 현재가
    assert symbol_data_state(_Repo(lambda c, s: old), ctx, "056360")["state"] == "무체결"


def test_story_state_why_names_remaining(repo):
    from stockapp import story
    from stockapp.engine.library import ORB_STORY
    from stockapp.repo import Ctx
    from test_stockapp_engine import D, at
    for t in ("09:07", "09:12", "09:20", "09:30"):
        b = story.build_for(repo, Ctx(D, at(D, t)), "900402", ORB_STORY, strategy_id="orb", version=1, name="ORB")
        if b["state_now"] in ("미충족", "대기", "형성 중"):
            assert b["state_why"] and ("남은 조건" in b["state_why"] or "기준선 위지만" in b["state_why"]), (t, b["state_why"])
        elif b["state_now"] == "충족":
            assert b["state_why"] is None


def test_with_wide_one_basis(repo):
    """대표 수치를 전 종목 기준 하나로: 카드·문장·근거 값이 같은 숫자, 실시간 분봉 값은 옆에 따로."""
    from stockapp.market import market_snapshot, with_wide
    from stockapp.repo import Ctx
    from test_stockapp_engine import D, at
    ctx = Ctx(D, at(D, "10:30"))
    snap = market_snapshot(repo, ctx)
    before = snap["breadth"]["ratio"]
    w = {"status": "ok", "breadth": {"up": 1239, "down": 1364, "flat": 116, "observed": 2719, "ratio": 0.456},
         "total_value": 21_714_100_303_159, "value_basis": "토스 추정", "value_asof_kst": "2026-12-17 10:20:00"}
    s = with_wide(repo, ctx, snap, w)
    assert snap["breadth"]["ratio"] == before  # 공유 캐시는 그대로
    assert s["breadth"]["ratio"] == 0.456 and s["breadth_realtime"]["ratio"] == before
    assert s["evidence"]["E-adv"]["value"] == 0.456 and s["evidence"]["E-up"]["value"] == 1239
    assert "오른 종목 1239개" in s["story"]["reasons"][0]["text"] and "2719종목" in s["story"]["reasons"][0]["text"]
    assert "1239개" in s["commentary"][0]["text"]
    assert s["trade_value"]["cum"] == 21_714_100_303_159 and s["trade_value_realtime"]["cum"] == snap["trade_value"]["cum"]
    assert s["counts"]["quoted"] == 2719 and "2,719" in s["scope"]["label"]
    assert with_wide(repo, ctx, snap, None) is snap and with_wide(repo, ctx, snap, {"status": "error"}) is snap


def test_theme_label_readable():
    from stockapp.repo import theme_label
    assert theme_label("그린카_하이브리드카/전기차") == "그린카 · 하이브리드카/전기차"
    assert theme_label("반도체") == "반도체" and theme_label("_") == "_"


def test_index_gap_blanks_recent_change(repo, monkeypatch):
    """장 마감 동시호가(15:20~15:30)처럼 지수 분봉이 빈 구간에 걸리는 1·3·5분 변화는 비우고 '15:19 대비 마감'을 따로 준다."""
    from stockapp.repo import Ctx
    from stockapp.timeutil import MINUTES, minute_label
    from test_stockapp_engine import D, at
    mv = MarketView(repo, Ctx(D, at(D, "15:31")))
    i = mv.i
    assert i == MINUTES - 1 and minute_label(i - 10) == "15:19"   # 실시세와 같은 모양: m=380~388 비고 389(마감)에 값
    arr = list(repo.index_day(D))
    for k in range(i - 9, i):
        arr[k] = None
    monkeypatch.setattr(repo, "index_day", lambda d: arr)
    s = mv.snapshot()
    g = s["index"]["gap"]
    assert g and g["since"] == "15:19" and g["text"].startswith("15:20~15:30 동시호가: 15:19 대비 마감")
    assert s["index"]["change_recent"] == {1: None, 3: None, 5: None}
    assert abs(g["pct"] - (arr[i][0] / arr[i - 10][0] - 1) * 100) < 0.01


def test_with_wide_prev_compare_and_kosdaq(repo):
    from stockapp.market import market_snapshot, with_wide
    from stockapp.repo import Ctx
    from test_stockapp_engine import D, at
    ctx = Ctx(D, at(D, "10:30"))
    snap = market_snapshot(repo, ctx)
    base = {"status": "ok", "breadth": {"up": 1, "down": 1, "flat": 0, "observed": 2, "ratio": 0.5}, "total_value": 1000,
            "value_basis": "토스", "value_asof_kst": "x"}
    ok = {"status": "비교 가능", "ratio": 1.25, "prev": 800, "today_same": 1000, "symbols": 2700, "symbols_today": 2722,
          "prev_date": "2026-12-17", "until": "15:31", "cover": 0.99}
    s = with_wide(repo, ctx, snap, {**base, "total_value_stock": 900, "prev_compare": ok, "indices": {"KOSDAQ": {"change_pct": 0.465}}})
    assert s["trade_value"]["cum"] == 900 and s["trade_value"]["with_preferred"] == 1000 and s["evidence"]["E-val"]["value"] == 900
    assert s["trade_value"]["ratio"] == 1.25 and s["evidence"]["E-valratio"]["value"] == 1.25
    assert "2,700개끼리" in s["trade_value"]["ratio_basis"] and s["indices"]["KOSDAQ"]["change_pct"] == 0.465
    hold = {"status": "판단 보류(전일 자료가 있는 종목 9/266개뿐)", "ratio": None}
    s = with_wide(repo, ctx, snap, {**base, "prev_compare": hold})
    assert s["trade_value"]["ratio"] is None and s["trade_value"]["status"].startswith("판단 보류")
    assert s["evidence"]["E-valratio"]["value"] is None and "indices" not in s
