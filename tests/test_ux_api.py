"""UX-01~ 화면이 쓰는 API 시험(합성 전용)."""

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from stockapp.api import create_app  # noqa: E402
from stockapp.settings import load  # noqa: E402

D = "2026-12-17"


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    s = load(env={}, data_dir=str(tmp_path_factory.mktemp("uxapi")), live_start_hhmm="10:30")
    return TestClient(create_app(s, wall=lambda: 1_000_000.0), raise_server_exceptions=False)


def test_meta_names_and_theme_members(client):
    m = client.get(f"/api/meta?date={D}").json()["data"]
    assert m["themes"]["T04"] == "조선" and m["symbols"]["900402"]["name"] == "합성조선B"
    assert "900402" in m["theme_members"]["T04"]
    assert any(s["strategy_id"] == "builtin:orb5" for s in m["strategies"])
    assert "해제" in m["selection_rule"]
