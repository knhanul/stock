"""키움·KIS 파싱, 토큰 재사용, 연속조회 상한, 미지원 기능, 기능표, 세션 판정, 통계."""

import json
from datetime import datetime

import pytest

from stockp0.capabilities import CAPABILITIES, render_markdown
from stockp0.clock import KST, FakeClock
from stockp0.market_calendar import session_info
from stockp0.metrics import summarize
from stockp0.models import MarketEvent
from stockp0.pipeline import compare_providers
from stockp0.providers.base import to_abs_int, to_float, to_int
from stockp0.providers.kis import KisWsProtocol
from stockp0.providers.kiwoom import KiwoomWsProtocol
from stockp0.runner import SYNTHETIC_SCENARIOS, build_synthetic


def test_number_parsing():
    assert to_int("+1,234") == 1234 and to_int("-5") == -5 and to_int("") is None
    assert to_abs_int("-78800") == 78800
    assert to_float("+1.25") == 1.25 and to_float("-") is None


def test_token_is_reused_until_near_expiry():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    rest.trade_value_ranking()
    rest.trade_value_ranking()
    assert rest.token_issues == 1
    clock.advance(24 * 3600 - 200)  # 만료 5분 전 이내
    rest.trade_value_ranking()
    assert rest.token_issues == 2


def test_pagination_is_bounded_and_completeness_reported():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    one = rest.trade_value_ranking(max_pages=1)
    two = rest.trade_value_ranking(max_pages=5)
    assert one.complete is False and one.pages == 1
    assert two.complete is True and two.pages == 2 and len(two.rows) == 12
    with pytest.raises(ValueError):
        rest.call_tr("trade_value_rank", {}, max_pages=0)


def test_kiwoom_request_headers_follow_spec():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    rest.trade_value_ranking(max_pages=2)
    calls = rest.exec.transport.calls
    rank_calls = [c for c in calls if c["headers"].get("api-id") == "ka10032"]
    assert rank_calls[0]["url"].endswith("/api/dostk/rkinfo")
    assert rank_calls[0]["body"] == {"mrkt_tp": "000", "mang_stk_incls": "0", "stex_tp": "1"}
    assert rank_calls[1]["headers"]["cont-yn"] == "Y" and rank_calls[1]["headers"]["next-key"] == "SYN-P2"


def test_unsupported_features_do_not_fake_success():
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    u = rest.condition_search()
    assert u.to_dict()["supported"] is False and "조건검색" in u.reason
    assert rest.intraday_investor_flow().to_dict()["supported"] is False


def test_kiwoom_ws_packets_and_parsing():
    p = KiwoomWsProtocol(lambda: "T", exchange="NXT")
    reg = json.loads(p.subscribe_packets(["005930"])[0])
    assert reg["trnm"] == "REG" and reg["refresh"] == "1" and reg["data"][0]["item"] == ["005930_NX"]
    assert p.classify('{"trnm":"REG","return_code":1,"return_msg":"x"}')[0] == "sub_fail"
    assert p.classify('{"trnm":"PING"}')[0] == "ping"
    msg = {"trnm": "REAL", "data": [{"type": "0B", "item": "005930_NX", "values": {"20": "093001", "10": "-1000", "15": "-3", "290": "2", "9081": "2"}}]}
    seq = iter(range(1, 10))
    ev = p.parse_data(msg, 1, 1, lambda: next(seq))[0]
    assert (ev.symbol, ev.price, ev.qty, ev.source_time, ev.source_time_precision, ev.provider_seq) == ("005930", 1000, -3, "093001", "s", None)


def test_kis_ws_parsing_multi_record():
    p = KisWsProtocol(lambda: "A")
    rec = ["900001", "093001", "1000"] + ["0"] * 9 + ["7"] + ["0"] * 3
    raw = "0|H0STCNT0|002|" + "^".join(rec + rec)
    seq = iter(range(1, 10))
    evs = p.parse_data(raw, 1, 1, lambda: next(seq))
    assert len(evs) == 2 and evs[0].qty == 7 and evs[0].price == 1000
    assert json.loads(p.subscribe_packets(["900001"])[0])["header"]["tr_type"] == "1"


def test_compare_providers_matches_same_trades_without_claiming_miss_rate():
    def ev(t, q, wall):
        return MarketEvent("x", "KRX", "900001", "trade", t, "s", wall, wall, 1, price=100, qty=q)

    a = [ev("090001", 1, 1_000_000_000), ev("090001", 1, 1_100_000_000), ev("090002", 2, 2_000_000_000), ev("090004", 3, 4_100_000_000)]
    b = [ev("090001", 1, 900_000_000), ev("090001", 1, 1_000_000_000), ev("090003", 5, 3_000_000_000), ev("090004", 3, 4_000_000_000)]
    r = compare_providers(a, b)
    # 같은 초·가격·수량 2건씩은 짝을 확정할 수 없어 모호로 제외, 유일 키만 매칭
    assert r["unique_matches"] == 1 and r["ambiguous_keys"] == 1 and r["ambiguous_events_a"] == 2
    assert r["unmatched_a"] == 1 and r["unmatched_b"] == 1
    assert r["recv_diff_ms_a_minus_b_estimate"]["median"] == 100.0
    assert "누락률" in r["note"] and "추정" in r["note"]


def test_metrics_unmeasured_instead_of_zero():
    s = summarize([], unit="ms", reason_if_empty="표본 없음")
    assert s["status"] == "미측정" and s["n"] == 0 and "median" not in s
    s = summarize([1, 2, 3, 4, 100], unit="ms", reason_if_empty="")
    assert s["median"] == 3 and s["p95"] == 100 and s["max"] == 100


def test_session_info_phases():
    assert session_info(datetime(2026, 12, 17, 9, 5, tzinfo=KST)).phase == "early"
    assert session_info(datetime(2026, 12, 17, 13, 0, tzinfo=KST)).in_regular_session
    assert session_info(datetime(2026, 12, 17, 15, 30, tzinfo=KST)).phase == "closed"
    assert session_info(datetime(2026, 12, 19, 10, 0, tzinfo=KST)).phase == "closed"  # 토요일
    hol = session_info(datetime(2026, 12, 25, 10, 0, tzinfo=KST), {"2026-12-25"})
    assert hol.is_holiday and not hol.in_regular_session
    assert "미확인" in session_info(datetime(2026, 12, 17, 10, 0, tzinfo=KST)).note


def test_capabilities_table_separates_doc_and_measurement():
    assert all({"doc", "measured", "sources", "class"} <= set(c) for c in CAPABILITIES)
    assert not any(c["measured"].startswith("확인") for c in CAPABILITIES)
    md = render_markdown()
    assert "| kiwoom |" in md and "| kis |" in md
