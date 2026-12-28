"""UX 검토(2026-12-27) 후속: 숫자와 어긋나던 문구·판정 보정."""

from __future__ import annotations

from types import SimpleNamespace

from stockapp.analysis import state as st
from stockapp.marketstory.build import after_signal
from stockapp import market as mk


def _market(rows):
    return [{"series_id": "IDX.KR.KOSPI", "name": "코스피", "provider_id": "datago", "rows": rows}]


def test_after_signal_needs_lean_and_samples():
    down = {"key": "d5", "valid": 5, "up": 1, "down": 4, "median": -6.0, "base": {"median": 0.4}}
    s = after_signal(_market([down]))
    assert s and s["dir"] == "down" and s["k"] == 4
    assert s["text"] == "닮았던 과거 5번 중 4번은 5거래일 뒤 코스피가 내렸습니다(가운데 값 -6.0%, 보통 날 +0.4%)."
    assert after_signal(_market([{**down, "up": 2, "down": 3}])) is None          # 60%는 기울었다고 보지 않음
    assert after_signal(_market([{**down, "valid": 3, "up": 0, "down": 3}])) is None   # 표본 3개는 너무 적음
    assert after_signal([]) is None



def test_after_signal_strong_only_with_enough_samples():
    """대표 문장·시장 온도 가점은 유효 표본이 AFTER_RULE['strong_valid'](10) 이상일 때만. 그 아래는 참고용 표시."""
    from stockapp.marketstory.build import AFTER_RULE
    assert AFTER_RULE["strong_valid"] == 10
    weak = after_signal(_market([{"key": "d5", "valid": 9, "up": 1, "down": 8, "median": -2.0, "base": {"median": 0.1}}]))
    assert weak and not weak["strong"] and weak["note"] == "표본 9번이라 참고용"
    strong = after_signal(_market([{"key": "d5", "valid": 10, "up": 2, "down": 8, "median": -2.0, "base": {"median": 0.1}}]))
    assert strong and strong["strong"] and strong["note"] is None and strong["strong_valid"] == 10


class _T:
    def __init__(self, r5):
        self.r5 = r5

    def at(self, col, i):
        return self.r5 if col == "r5" else None


def _view(r5, cfg=None):
    return SimpleNamespace(cfg={"rate_jump_bp": 15.0, **(cfg or {})}, get=lambda sid: (_T(r5), 0, None))


def test_rate_jump_lifts_flat_axis():
    flat = {"axis": "rates", "code": "rates:0", "level": 0, "label": "금리 큰 방향 없음", "basis": "미국 10년 5일 +18bp"}
    a = st._rate_jump(_view(18.0), flat)
    assert a["level"] == 1 and a["label"] == "금리 상승 압력" and "급변 기준" in a["basis"]
    assert st._rate_jump(_view(10.0), flat)["level"] == 0                          # 기준 밑이면 그대로
    assert st._rate_jump(_view(-20.0), flat)["level"] == -1
    strong = {**flat, "level": 2, "label": "금리 빠른 상승"}
    assert st._rate_jump(_view(18.0), strong) is strong                             # 이미 같은 방향이면 그대로
    assert st._rate_jump(_view(18.0, {"rate_jump_bp": 0}), flat) is flat           # 끄면 그대로
    unknown = {**flat, "level": None}
    assert st._rate_jump(_view(30.0), unknown) is unknown


def test_concentration_text_matches_breadth():
    mv = mk.MarketView.__new__(mk.MarketView)
    base = {"name": "반도체·생산", "members_observed": 3, "members_priced": 3, "breadth": 1.0, "up": 3, "up2": 3, "leader_name": "SK하이닉스",
            "concentration_10m": 0.8, "single_stock_concentration": True, "state_history": [], "state": "움직임 감지", "rank": 1,
            "avg_change_recent": {5: 0.1}, "value_ratio_prev_day": None, "top3_since": None, "rank_10m_ago": 1}
    m = mv._movement(base, 300)
    assert m["kind"] == "일부 종목 쏠림" and "함께 오르는 것은 아닙니다" not in m["text"] and "3종목이 올랐지만" in m["text"]
    weak = mv._movement({**base, "breadth": 1 / 3, "up": 1}, 300)
    assert "테마 전체가 함께 오르는 것은 아닙니다" in weak["text"]


def test_theme_state_v2_detects_price_move():
    assert mk.THEME_STATE_PARAMS["version"] == "theme-state-v2" and mk.THEME_STATE_PARAMS["detect_avg_change_pct"] == 2.0
