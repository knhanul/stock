"""실측과 합성 결과 분리, 실서버 실패 시 합성 대체 금지, 사전 점검(preflight) 차단 규칙."""

import json
import os
from datetime import datetime

from stockp0.clock import KST
from stockp0.config import load_credentials
from stockp0.models import DataOrigin
from stockp0.preflight import preflight
from stockp0.runner import run_dir, run_live, run_synthetic_all

WEEKDAY_10 = datetime(2026, 12, 17, 10, 0, tzinfo=KST)
SATURDAY = datetime(2026, 12, 19, 10, 0, tzinfo=KST)


def _set_fake_keys(monkeypatch, env="mock"):
    monkeypatch.setenv("KIWOOM_APP_KEY", "k-123456")
    monkeypatch.setenv("KIWOOM_SECRET_KEY", "s-123456")
    monkeypatch.setenv("KIWOOM_ENV", env)


def _pf(creds, **kw):
    base = dict(now=WEEKDAY_10, segment="regular", window_s=600, top_n=3)
    base.update(kw)
    return preflight("kiwoom", creds, **base)


def test_synthetic_results_go_to_synthetic_dir(tmp_path):
    d, res = run_synthetic_all(str(tmp_path), ["duplicate_and_out_of_order"])
    assert os.path.basename(os.path.dirname(d)) == "synthetic"
    data = json.loads(open(os.path.join(d, "result.json"), encoding="utf-8").read())
    assert data["origin"] == "synthetic" and "실측치가 아님" in data["warning"]


def test_live_without_credentials_fails_and_is_not_replaced_by_synthetic(tmp_path):
    d, res = run_live("kiwoom", base=str(tmp_path), _now=WEEKDAY_10)
    assert res["status"] == "failed"
    assert "인증정보" in res["error"]
    assert res["origin"] in (DataOrigin.MOCK_SERVER.value, DataOrigin.LIVE.value)
    assert "measurement" not in res and "session" not in res  # 합성 값으로 채우지 않음
    assert not (tmp_path / "synthetic").exists()


def test_preflight_blocks_off_session_but_allows_auth_only(monkeypatch):
    _set_fake_keys(monkeypatch)
    c = load_credentials("kiwoom")
    r = _pf(c, now=SATURDAY)
    assert not r["ok"] and any(b["item"] == "거래 세션" for b in r["blocked"])
    assert _pf(c, now=SATURDAY, auth_only=True)["ok"]


def test_preflight_blocks_unconfirmed_trading_day_unless_user_assumes(monkeypatch):
    _set_fake_keys(monkeypatch)
    c = load_credentials("kiwoom")
    r = _pf(c)
    assert not r["ok"] and "개장일 미확인" in r["blocked"][0]["detail"]
    assert _pf(c, assume_trading_day=True)["ok"]


def test_preflight_holiday_file_confirms_session(tmp_path, monkeypatch):
    _set_fake_keys(monkeypatch)
    h = tmp_path / "hol.txt"
    h.write_text("2026-12-31\n", encoding="utf-8")
    monkeypatch.setenv("STOCKP0_HOLIDAYS_FILE", str(h))
    assert _pf(load_credentials("kiwoom"))["ok"]
    r = _pf(load_credentials("kiwoom"), now=datetime(2026, 12, 31, 10, 0, tzinfo=KST))
    assert not r["ok"]


def test_preflight_respects_forbidden_permission(tmp_path, monkeypatch):
    p = tmp_path / "perm.json"
    p.write_text(json.dumps({"kiwoom": {"personal_intraday_query": {"status": "forbidden", "basis": "가상"}}}), encoding="utf-8")
    monkeypatch.setenv("STOCKP0_PERMISSIONS_FILE", str(p))
    _set_fake_keys(monkeypatch)
    r = _pf(load_credentials("kiwoom"), auth_only=True)
    assert not r["ok"] and r["blocked"][0]["item"] == "개인 장중 조회 권한"


def test_preflight_symbol_cap_and_off_session_mock_only(monkeypatch):
    _set_fake_keys(monkeypatch, env="real")
    c = load_credentials("kiwoom")
    assert any(b["item"] == "종목 수" for b in _pf(c, top_n=50, assume_trading_day=True)["blocked"])
    # 장외 허용 옵션은 모의 서버에만 적용된다(운영 서버는 장외 실행 불가)
    assert not _pf(c, now=SATURDAY, allow_off_session=True)["ok"]
    _set_fake_keys(monkeypatch, env="mock")
    assert _pf(load_credentials("kiwoom"), now=SATURDAY, allow_off_session=True)["ok"]


def test_preflight_short_window_is_labeled_short_test(monkeypatch):
    _set_fake_keys(monkeypatch)
    r = _pf(load_credentials("kiwoom"), window_s=60, assume_trading_day=True)
    period = next(c for c in r["checks"] if c["item"] == "기간")
    assert "짧은 시험" in period["detail"]


def test_kis_realtime_plaintext_is_blocked_but_does_not_block_run(monkeypatch):
    _set_fake_keys(monkeypatch)
    r = _pf(load_credentials("kiwoom"), assume_trading_day=True, compare_kis=True)
    kis = next(c for c in r["checks"] if c["item"] == "KIS 실시간")
    assert kis["status"] == "blocked" and "평문" in kis["detail"]
    assert r["ok"]


def test_symbol_cap_enforced_in_run_live(tmp_path, monkeypatch):
    _set_fake_keys(monkeypatch)
    d, res = run_live("kiwoom", base=str(tmp_path), top_n=50, _now=WEEKDAY_10, assume_trading_day=True)
    assert res["status"] == "failed" and "상한" in res["error"]


def test_live_result_strips_market_values():
    from stockp0.runner import _strip_values

    out = _strip_values({"rows": [{"symbol": "1", "price": 100, "change_rate": 1.0}], "trade_value_million_krw": 5})
    assert out == {"rows": [{"symbol": "1"}]}


def test_run_dirs_are_separated_by_origin(tmp_path):
    a = run_dir(str(tmp_path), DataOrigin.SYNTHETIC, "t")
    b = run_dir(str(tmp_path), DataOrigin.LIVE, "t")
    c = run_dir(str(tmp_path), DataOrigin.MOCK_SERVER, "t")
    assert len({a, b, c}) == 3
    assert run_dir(str(tmp_path), DataOrigin.SYNTHETIC, "t") != a  # 같은 이름이면 덮어쓰지 않음
