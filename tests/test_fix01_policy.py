"""STOCK-FIX-01 공급처 기본 이용 정책: provider_terms 가 비어 있어도 확인된 공급처는 수집 가능, 제한·미확인은 그 자료만 차단."""

from __future__ import annotations

import time

import pytest

from stockapp import provider_policy as PP
from stockapp import provider_registry as R
from stockapp.extract.sources import registered

from test_stock05_extract import live, make  # noqa: F401
from test_stock06_backfill import allow


def verified(db, *, stored=("yahoo", "kiwoom", "toss")):
    """운영과 같은 조건: 모든 연결이 실제 수신(또는 기존 자료 보유) 확인을 마침. 이용조건 기록은 0건."""
    now = int(time.time())
    for s in registered():
        if s.cap in ("external", "stored"):
            db.execute("INSERT INTO extract_check (job_id, series_id, provider_id, provider_code, mode, status, got_from, got_to, n_rows, checked_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                       ("t", s.series_id, s.provider_id, s.code, "external", "stored_ok" if s.provider_id in stored else "ok", "2026-12-01", "2026-12-18", 14, now))


def rows_of(app, c):
    app.state.extract._hold_cache = None
    return {(r["series_id"], r["provider_id"]): r for r in c.get("/api/data/backfill/overview").json()["data"]["rows"]}


def test_policy_data_is_well_formed():
    assert set(PP.DEFAULTS) == set(R.BY_ID)
    for pid, p in PP.DEFAULTS.items():
        for i in [*p["items"], *(i for e in p.get("exceptions", []) for i in e["items"])]:
            assert i["item"] in R.TERMS_KEYS and i["status"] in R.TERMS_STATUS and i["basis"], (pid, i)
            if i["status"] == "conditional":
                assert i["restriction"], (pid, i["item"])


def test_empty_terms_collectable_by_default_policy_only(live):
    s, db, _ = live
    app, c, w = make(s, db)
    verified(db)
    rows = rows_of(app, c)
    ok = {k for k, r in rows.items() if r["collectable"]}
    assert ok and {p for _, p in ok} == {"ecos", "datago", "fred", "yahoo"} and sum(p == "fred" for _, p in ok) == 18      # FRED(D-139)·야후(D-172) 저장은 사용자 결정
    assert ("RATE.KR.KTB3Y", "ecos") in ok and ("IDX.KR.KOSPI", "datago") in ok
    # 막힌 연결은 저마다 구체적인 이유를 보인다. 한 공급처의 제한이 다른 공급처를 막지 않는다
    for k, r in rows.items():
        assert r["collectable"] or r["blocked"], k
    assert any("제한" in b and "서면 동의" in b for b in rows[("IDX.US.VIX", "fred")]["blocked"])
    assert any("확인 필요" in b for b in rows[("IDX.US.SPX", "kis")]["blocked"])
    assert rows[("CMD.WTI", "yahoo")]["collectable"] and not rows[("RATE.US.HY_OAS", "fred")]["collectable"]
    assert db.scalar("SELECT COUNT(*) FROM provider_terms") == 0 and w.calls == []       # 승인 기록을 만들지 않음


def test_missing_credential_still_blocks(live):
    s, db, _ = live
    app, c, _ = make(s, db, keys=False)
    r = rows_of(app, c)[("RATE.KR.KTB3Y", "ecos")]
    assert not r["collectable"] and r["ready"] == "NEED_CREDENTIAL" and any("인증정보" in b for b in r["blocked"])


def test_auto_collect_toggle_without_terms(live):
    s, db, _ = live
    app, c, _ = make(s, db)
    verified(db)
    app.state.extract._hold_cache = None

    def toggle(sid, pid, on):
        return c.post("/api/data/autocollect/enable", json={"enabled": on, "links": [{"series_id": sid, "provider_id": pid}]}).json()["data"]

    def enabled():
        return {(r["series_id"], r["provider_id"]) for r in c.get("/api/data/autocollect/overview").json()["data"]["rows"] if r["enabled"] and r["provider_id"] != "yahoo"}      # 야후는 기본으로 켜짐(D-172)
    assert enabled() == set()
    assert toggle("RATE.KR.KTB3Y", "ecos", True)["changed"] == 1 and enabled() == {("RATE.KR.KTB3Y", "ecos")}
    assert toggle("RATE.KR.KTB3Y", "ecos", False)["changed"] == 1 and enabled() == set()
    d = toggle("IDX.US.VIX", "fred", True)
    assert d["changed"] == 0 and "제한" in d["refused"][0]["reason"]


def test_external_ai_and_public_stay_blocked(live):
    s, db, _ = live
    app, *_ = make(s, db)
    hub = app.state.hub
    for pid in R.BY_ID:
        assert not any(hub.terms_allow(pid, k) for k in ("external_ai", "public", "redistribute")), pid


def test_existing_records_take_precedence(live):
    s, db, _ = live
    app, c, _ = make(s, db)
    hub = app.state.hub
    allow(c, "ecos", items=("long_term",), status="forbidden")
    assert not hub.terms_allow("ecos", "long_term", "ecos_ktb3y") and hub.terms_allow("datago", "long_term", "dg_kospi")
    allow(c, "fred")                                   # 공급처 기록이 있어도 개별 검토 대상은 지표별 기록이 필요
    assert hub.terms_allow("fred", "long_term", "DGS10") and not hub.terms_allow("fred", "long_term", "VIXCLS")
    allow(c, "fred", items=("auto_collect",), status="forbidden")
    assert not hub.terms_allow("fred", "auto_collect", "VIXCLS")


@pytest.mark.parametrize("detail_table", [True, False])
def test_database_before_007_uses_defaults(live, detail_table):
    s, db, _ = live
    app, *_ = make(s, db)
    if not detail_table:
        db.execute("DROP TABLE provider_terms_detail")
    app.state.hub._detail_ok = None
    assert app.state.hub.terms_allow("ecos", "long_term", "ecos_ktb3y")


def test_provider_detail_and_catalog_show_guide(live):
    s, db, _ = live
    app, c, _ = make(s, db)
    verified(db)
    t = c.get("/api/data/providers/datago").json()["data"]["terms"]
    assert t["overall"] == "저장·수집 가능" and "제4유형" in t["summary"] and {i["item"]: i["use"] for i in t["items"]}["public"] == "차단"
    src = {x["provider_id"]: x for x in c.get("/api/data/catalog/items/RATE.US.UST10Y").json()["data"]["sources"]}
    assert src["fred"]["conditions"] and src["fred"]["collectable"] is True and src["kis"]["to_confirm"]


def test_records_without_evidence_do_not_open_anything(live):
    """운영 상태(2026-12-23): ECOS 9건·FRED 8건이 근거 '확인 전', 주소·확인일 없이 allowed. 외부 AI 전달도 포함."""
    s, db, _ = live
    app, c, _ = make(s, db)
    verified(db)
    for pid, n in (("ecos", 9), ("fred", 8)):
        for k in R.TERMS_KEYS[:n]:
            db.execute("INSERT INTO provider_terms (provider, dataset, item, status, url, checked_on, basis, note, updated_at, updated_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (pid, "", k, "allowed", None, None, "확인 전(D-032: 임의 확정 금지)", None, 1, "admin"))
    hub = app.state.hub
    assert not any(hub.terms_allow(p, k) for p in ("ecos", "fred") for k in ("external_ai", "public", "redistribute"))
    rows = rows_of(app, c)
    assert rows[("RATE.KR.KTB3Y", "ecos")]["collectable"] and rows[("RATE.US.UST10Y", "fred")]["collectable"] and not rows[("IDX.US.VIX", "fred")]["collectable"]
    assert hub.terms("ecos")["ignored_records"] == 9 and db.scalar("SELECT COUNT(*) FROM provider_terms") == 17      # 기록은 그대로
    r = c.put("/api/data/providers/ecos/terms", json={"changes": [{"item": "external_ai", "status": "allowed", "basis": "확인 전(D-032: 임의 확정 금지)"}]})
    assert r.status_code == 400
