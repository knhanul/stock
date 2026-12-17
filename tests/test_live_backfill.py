"""과거 분봉 백필(연속조회·prev_close·avail·과거 거래일 fixed 조회·멱등·내부 API) 및 live 문구 분기 시험."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from live_fakes import ALL, FakeMarket, make_clock, make_source
from stockp0.config import ProviderCredentials
from stockp0.http import HttpResponse
from stockp0.providers.kiwoom import KiwoomRest
from stockp0.ratelimit import RateLimiter
from stockp0.secrets import Secret

from stockapp import jobs
from stockapp.api import create_app
from stockapp.db import Database
from stockapp.live.source import LiveSource
from stockapp.repo import Repo
from stockapp.settings import Settings

TOKEN = "backfill-test-token-1234"


class PagedKiwoomTransport:
    """연속조회(cont-yn/next-key)를 흉내내는 모의 키움 전송 계층."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.day_pages = ["20261217", "20261216", "20261215", "20261214", "20261211"]

    def request(self, method: str, url: str, headers: dict[str, str], body: Any = None, timeout_s: float = 10.0) -> HttpResponse:
        if "/oauth2/token" in url:
            return HttpResponse(200, {}, {"token": "fake-token", "expires_dt": "20991231235959"}, 1_000_000)
        api_id = headers.get("api-id", "")
        next_key = headers.get("next-key", "")
        page_idx = int(next_key) if next_key.isdigit() else 0
        self.calls.append((api_id, str(page_idx)))
        if api_id == "ka10032":
            rows = [
                {"stk_cd": s[0], "stk_nm": s[1], "now_rank": str(i + 1), "cur_prc": str(s[2]), "flu_rt": "1.2", "now_trde_qty": "10000", "trde_prica": str(50000 - i * 1000)}
                for i, s in enumerate(ALL[:3])
            ]
            return HttpResponse(200, {"cont-yn": "N"}, {"return_code": 0, "trde_prica_upper": rows}, 1_000_000)
        if api_id == "ka10080":
            sym = str((body or {}).get("stk_cd", "005930")).split("_")[0]
            base = next((x[2] for x in ALL if x[0] == sym), 50000)
            day = self.day_pages[page_idx]
            day_off = (len(self.day_pages) - page_idx) * 200
            rows = []
            for m in range(59, -1, -1):
                hh, mm = 9 + (m + 1) // 60, (m + 1) % 60
                p = base + day_off + m * 10
                rows.append({
                    "cntr_tm": f"{day}{hh:02d}{mm:02d}00",
                    "open_pric": str(p - 5),
                    "high_pric": str(p + 10),
                    "low_pric": str(p - 10),
                    "cur_prc": str(p),
                    "trde_qty": str(100 + m),
                })
            has_more = page_idx + 1 < len(self.day_pages)
            hdr = {"cont-yn": "Y", "next-key": str(page_idx + 1)} if has_more else {"cont-yn": "N"}
            return HttpResponse(200, hdr, {"return_code": 0, "stk_min_pole_chart_qry": rows}, 1_000_000)
        if api_id == "ka20005":
            day = self.day_pages[page_idx]
            rows = []
            for m in range(59, -1, -1):
                hh, mm = 9 + (m + 1) // 60, (m + 1) % 60
                val = int((2600.0 + (len(self.day_pages) - page_idx) * 5.0 + m * 0.1) * 100)
                rows.append({"cntr_tm": f"{day}{hh:02d}{mm:02d}00", "cur_prc": str(val), "trde_qty": "5000"})
            has_more = page_idx + 1 < len(self.day_pages)
            hdr = {"cont-yn": "Y", "next-key": str(page_idx + 1)} if has_more else {"cont-yn": "N"}
            return HttpResponse(200, hdr, {"return_code": 0, "inds_min_pole_qry": rows}, 1_000_000)
        raise AssertionError(f"unexpected api_id={api_id}")


@pytest.fixture()
def live_env(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path), live_universe_top_n=3, kis_fallback=False)
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    yield s, db
    db.close()


def _make_paged_source(s: Settings, clock) -> tuple[LiveSource, PagedKiwoomTransport]:
    tr = PagedKiwoomTransport()
    creds = ProviderCredentials("kiwoom", "real", Secret("k"), Secret("s"))
    kw = KiwoomRest(creds, tr, clock, base_url="https://kiwoom.fake.invalid", limiter=RateLimiter(clock, 0.0, max_calls=1000, window_s=1.0, max_wait_s=1.0))
    return LiveSource(s, kiwoom=kw, kis=None, clock=clock), tr


def test_backfill_pagination_stops_early_and_populates_fixed_views(live_env, monkeypatch):
    s, db = live_env
    clock = make_clock("2026-12-18", "07:00")
    mk_src = make_source(s, FakeMarket(clock, "2026-12-18"))
    r_sync = jobs.run_job("sync-master", s, db=db, source=mk_src, now=clock.wall_ns() / 1e9, holidays=set())
    assert r_sync["ok"]

    src, tr = _make_paged_source(s, clock)
    r = jobs.run_job("backfill", s, db=db, source=src, now=clock.wall_ns() / 1e9, holidays=set(), days=2, top_n=3)
    assert r["ok"] is True
    assert r["dates"] == ["2026-12-16", "2026-12-17"]
    assert r["anchor_date"] == "2026-12-15"
    assert r["symbols_with_bars"] == 3
    assert r["bars_written"] == 3 * 2 * 60
    assert r["index_rows"] == 2 * 60
    assert r["prev_close_written"] == 3 * 2
    assert all(p != "4" for api_id, p in tr.calls if api_id == "ka10080")

    c_16 = db.scalar("SELECT c FROM bars_1m WHERE symbol='005930' AND date='2026-12-16' ORDER BY m DESC LIMIT 1")
    pc_17 = db.scalar("SELECT close FROM prev_close WHERE symbol='005930' AND date='2026-12-17'")
    assert pc_17 == c_16

    # 멱등 재실행
    r2 = jobs.run_job("backfill", s, db=db, source=src, now=clock.wall_ns() / 1e9, holidays=set(), days=2, top_n=3)
    assert r2["ok"] is True
    assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE date='2026-12-17'") == 3 * 60

    monkeypatch.setenv("STOCKAPP_INTERNAL_TOKEN", TOKEN)
    app = create_app(s)
    client = TestClient(app)

    hm = client.get("/api/market?mode=fixed&date=2026-12-17&t=10:00")
    assert hm.status_code == 200
    body = hm.json()
    assert body["context"]["origin"] == "live"
    assert body["data"]["breadth"]["observed"] == 3
    assert "합성" not in json.dumps(body["data"], ensure_ascii=False)
    assert "코스피 지수" in json.dumps(body["data"]["evidence"], ensure_ascii=False)

    assert len(body["data"]["themes"]) > 0
    th = client.get("/api/themes/100?mode=fixed&date=2026-12-17&t=10:00")
    assert th.status_code == 200
    assert len(th.json()["data"]["members"]) > 0

    disc = client.get("/api/discovery?mode=fixed&date=2026-12-17&t=10:00&min_rel_volume=0&min_rel_strength=-100")
    assert disc.status_code == 200
    assert disc.json()["data"]["data_until"] == "09:59"
    dd = disc.json()["data"]
    assert len(dd.get("candidates", [])) + len(dd.get("not_selected", [])) >= 1

    st_res = client.get("/api/story/005930?mode=fixed&date=2026-12-17&t=10:00&sid=builtin:orb_story")
    assert st_res.status_code == 200
    assert len(st_res.json()["data"]["bars"]) == 60

    app.state.job_overrides["backfill"] = {"source": src, "now": clock.wall_ns() / 1e9, "holidays": set()}
    api_res = client.post(
        "/api/internal/jobs/backfill",
        headers={"X-Internal-Token": TOKEN},
        json={"days": 1, "symbols": ["005930"]},
    )
    assert api_res.status_code == 200
    rj = api_res.json()
    assert rj["ok"] is True
    assert rj["symbols_requested"] == 1
    assert rj["dates"] == ["2026-12-17"]


def test_market_snapshot_handles_closing_auction_index_gap(live_env):
    """장 마감 동시호가(15:20~15:29, m=380..388)에 지수 분봉이 비고 15:30(m=389)만 있어도 500 없이 정상 응답한다."""
    from stockapp.live.store import HotStore
    s, db = live_env
    st = HotStore(db)
    with db.tx():
        st.ensure_trading_day("2026-12-17", "2026-12-16", "backfill")
        st.ensure_symbols([{"symbol": "005930", "name": "삼성전자", "kind": "stock", "market": "KOSPI", "listed_date": "2000-01-01"}], "2026-12-17")
        st.write_prev_close("2026-12-17", [("005930", 174800)])
        st.write_bars("005930", "2026-12-17", [(0, 180000, 180500, 179500, 180200, 1000, 180200000), (379, 180100, 180200, 180000, 180100, 500, 90050000), (389, 180800, 180800, 180800, 180800, 2000, 361600000)], src="kiwoom_rest:backfill", avail=0)
        st.write_index("2026-12-17", [(0, 5105.0), (379, 5170.0), (389, 5174.34)], avail=0)
    c = TestClient(create_app(s))
    r = c.get("/api/market?mode=fixed&date=2026-12-17&t=15:30")
    assert r.status_code == 200
    assert r.json()["data"]["index"]["value"] == 5174.34
