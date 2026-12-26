"""시험 운영 중 시장 이야기 조회는 비로그인으로 공개하고, 변경·관리 기능은 계속 막는다."""

import pytest

from stockapp import auth
from stockapp.analysis.service import AnalysisService
from stockapp.marketstory.service import MarketStoryService
from test_auth_nuni_id import env, make, public, rsa_key  # noqa: F401

READS = [
    "/api/market-stories/story",
    "/api/market-stories/archive?month=2026-12",
    "/api/market-stories/events",
    "/api/market-stories/events/E1",
    "/api/market-stories/calendar?start=2026-12-21&end=2026-12-27",
    "/api/market-stories/calendar/detail?sid=NYSE-HOURS-20261224",
    "/api/market-stories/calendar/stats?type=expiry_monthly&index=KOSPI&years=5",
    "/api/market-stories/calendar/tags?dates=2026-12-24",
    "/api/market-analysis/options",
    "/api/market-analysis/latest",
    "/api/market-analysis/result/K1",
]
WRITES = [
    "/api/market-stories/build",
    "/api/market-stories/events/E1/market",
    "/api/market-stories/research",
    "/api/market-analysis/run",
    "/api/market-analysis/state",
    "/api/data/market-calendar/request",
    "/api/data/market-calendar/import",
]


@pytest.mark.parametrize("url", READS)
def test_guest_can_read_market_story(public, monkeypatch, url):
    public.cookies.clear()
    monkeypatch.setattr(MarketStoryService, "event_detail", lambda self, eid: {"event": {"event_id": eid}})
    monkeypatch.setattr(AnalysisService, "result", lambda self, key: {"key": key})
    r = public.get(url)
    assert r.status_code == 200, (url, r.status_code, r.text)
    assert "test-client-secret-not-real" not in r.text


@pytest.mark.parametrize("url", WRITES + ["/api/market-stories/story", "/api/market-analysis/latest"])
def test_guest_cannot_write_market_story(public, url):
    public.cookies.clear()
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        r = public.request(method, url, json={})
        assert r.status_code == 403, (method, url, r.status_code, r.text)


def test_other_private_reads_remain_blocked(public):
    public.cookies.clear()
    for url in (
        "/api/market-analysis/state",
        "/api/market-analysis/brief/K1",
        "/api/market-stories/unknown",
        "/api/market-stories/events/E1/market",
        "/api/data/market-calendar",
        "/api/data/story-readiness",
        "/api/settings",
        "/api/ai/logs",
    ):
        assert public.get(url).status_code == 403, url


def test_market_story_requires_login_when_public_read_disabled(tmp_path_factory):
    c = make(tmp_path_factory, "story-private", env(STOCKAPP_PUBLIC_READ="0"))
    for url in READS:
        assert c.get(url).status_code == 401, url
    for url in WRITES:
        assert c.post(url, json={}).status_code == 401, url


def test_all_story_read_routes_are_listed(public):
    expected = {u.split("?")[0] for u in READS}
    for route in public.app.routes:
        path = getattr(route, "path", "")
        if "GET" in (getattr(route, "methods", None) or set()) and path.startswith("/api/market-stories/"):
            sample = path.replace("{eid}", "E1")
            assert sample in expected, path
            assert auth.GUEST_STORY_READ.fullmatch(sample), path
