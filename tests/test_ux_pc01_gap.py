"""STOCK-UX-PC-01: 조건까지 남은 거리 문구."""

import pytest

from stockapp.engine.evaluate import gap_text

UP = {"op": "CROSS", "ref": {"ind": "vwap"}, "dir": "up"}


@pytest.mark.parametrize("leaf,unit,val,ref,ok,want", [
    (UP, "원", 50000, 50500, False, "1.00% 더 올라야 함"),
    (UP, "원", 50600, 50500, False, "이미 기준 위(다시 돌파해야 충족)"),
    (UP | {"dir": "down"}, "원", 50500, 49995, False, "1.00% 더 내려야 함"),
    ({"cmp": ">=", "value": 2.0}, "배", 1.2, None, False, "0.80배 더 올라야 함"),
    ({"cmp": "<", "value": 0}, "%", 1.7, None, False, "1.70%p 더 내려야 함"),
    ({"min": 1, "max": 3}, "%", 4.5, None, False, "1.50%p 더 내려야 함"),
    ({"cmp": ">=", "value": 0.6}, "비율", 0.45, None, False, "15.0%p 더 올라야 함"),
    ({"cmp": ">", "value": 2.0}, "배", 2.0, None, False, "기준에 거의 닿음"),
    ({"cmp": ">=", "value": 2.0}, "배", 2.4, None, True, None),      # 충족
    ({"cmp": ">=", "value": 2.0}, "배", None, None, None, None),     # 자료 없음은 지어내지 않는다
    (UP, "원", 50000, None, False, None),
    ({"cmp": "<=", "value": 5}, "위", 9, None, False, None),
])
def test_gap_text(leaf, unit, val, ref, ok, want):
    assert gap_text(leaf, unit, val, ref, ok) == want
