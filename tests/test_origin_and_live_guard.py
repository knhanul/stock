"""실측과 합성 결과 분리, 실서버 실패 시 합성 대체 금지, 실행 조건 확인."""

import json
import os
from datetime import datetime

import pytest

from stockp0.clock import KST
from stockp0.config import load_credentials
from stockp0.models import DataOrigin
from stockp0.runner import LiveGuardError, live_guard, run_dir, run_live, run_synthetic_all


def test_synthetic_results_go_to_synthetic_dir(tmp_path):
    d, res = run_synthetic_all(str(tmp_path), ["baseline"])
    assert os.path.basename(os.path.dirname(d)) == "synthetic"
    data = json.loads(open(os.path.join(d, "result.json"), encoding="utf-8").read())
    assert data["origin"] == "synthetic" and "실측치가 아님" in data["warning"]


def test_live_without_credentials_fails_and_is_not_replaced_by_synthetic(tmp_path):
    d, res = run_live("kiwoom", base=str(tmp_path))
    assert res["status"] == "failed"
    assert "인증정보 미설정" in res["error"]
    assert res["origin"] in (DataOrigin.MOCK_SERVER.value, DataOrigin.LIVE.value)
    assert "discovery" not in res and "session" not in res  # 합성 값으로 채우지 않음
    assert not (tmp_path / "synthetic").exists()


def test_live_guard_refuses_off_session(monkeypatch):
    monkeypatch.setenv("KIWOOM_APP_KEY", "k-123456")
    monkeypatch.setenv("KIWOOM_SECRET_KEY", "s-123456")
    c = load_credentials("kiwoom")
    sat = datetime(2026, 12, 19, 10, 0, tzinfo=KST)  # 토요일
    with pytest.raises(LiveGuardError, match="정규장"):
        live_guard("kiwoom", c, now=sat, allow_off_session=False, auth_only=False)
    # 인증만 확인하는 실행은 장외에도 허용
    assert live_guard("kiwoom", c, now=sat, allow_off_session=False, auth_only=True)["permission"] == "conditional"
    weekday = datetime(2026, 12, 17, 10, 0, tzinfo=KST)
    assert live_guard("kiwoom", c, now=weekday, allow_off_session=False, auth_only=False)["session"]["in_regular_session"]


def test_live_guard_respects_forbidden_permission(tmp_path, monkeypatch):
    p = tmp_path / "perm.json"
    p.write_text(json.dumps({"kiwoom": {"personal_intraday_query": {"status": "forbidden", "basis": "가상"}}}), encoding="utf-8")
    monkeypatch.setenv("STOCKP0_PERMISSIONS_FILE", str(p))
    monkeypatch.setenv("KIWOOM_APP_KEY", "k-123456")
    monkeypatch.setenv("KIWOOM_SECRET_KEY", "s-123456")
    with pytest.raises(LiveGuardError, match="forbidden"):
        live_guard("kiwoom", load_credentials("kiwoom"), now=datetime(2026, 12, 17, 10, 0, tzinfo=KST), allow_off_session=False, auth_only=True)


def test_symbol_cap_enforced(tmp_path):
    with pytest.raises(LiveGuardError):
        run_live("kiwoom", base=str(tmp_path), top_n=50)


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
