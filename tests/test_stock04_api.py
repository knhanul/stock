"""STOCK-04 저장공간 관리 API(/api/data/storage) 권한·내용·비밀 노출 시험. 실제 NAS 에 연결하지 않는다(시험용 MySQL 은 선택)."""

from __future__ import annotations

import json
import os

import pytest

from stockapp import admin, mdcatalog, mdnas
from test_stock03a_sysdiag import ADMIN, MEMBER, NAS_HOST, NAS_PW, as_user, live, make, nuni_env  # noqa: F401

NAS_ENV = {"NAS_STOCK_DB_HOST": NAS_HOST, "NAS_STOCK_DB_PORT": "3307", "NAS_STOCK_DB_USER": "nuni_stock",
           "NAS_STOCK_DB_PASSWORD": NAS_PW, "NAS_STOCK_DB_NAME": "nuni_stock"}


def test_storage_access(live):
    s, db, _ = live
    _, c = make(s, db)
    assert c.get("/api/data/storage").status_code == 401
    assert c.post("/api/data/storage/nas-check").status_code == 401
    _, m = make(s, db)
    as_user(m, MEMBER)
    assert m.get("/api/data/storage").status_code == 403
    assert m.post("/api/data/storage/nas-check").status_code == 403
    _, nc = make(s, db, admins=None)
    as_user(nc, ADMIN)
    assert nc.get("/api/data/storage").json()["code"] == "admin_not_configured"
    _, off = make(s, db, extra={admin.AREA_ENV: "0"})
    as_user(off, ADMIN)
    assert off.get("/api/data/storage").status_code == 404


def test_storage_report_without_nas(live):
    s, db, _ = live
    _, a = make(s, db)
    as_user(a, ADMIN)
    r = a.get("/api/data/storage")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    d = r.json()["data"]
    assert d["read_only"] is True and d["local"]["auto_delete"] is False
    assert [x["name"] for x in d["stores"]] == ["OVH SQLite", "OVH 메모리 캐시", "NAS MySQL(nuni_stock)"]
    assert d["stores"][2]["conn"] == "미설정"
    assert d["nas"]["last"] is None and d["nas"]["last_ok"] is None
    assert len(d["core15"]) == 15 and d["series_count"] >= 30
    keys = {x["dataset_key"] for x in d["retention"]}
    assert "kr.stock.toss_bars_1m.recent" in keys
    assert any(x["store"].startswith("NAS") for x in d["catalog"])
    assert {h["series_id"] for h in d["holdings"]} >= set(d["core15"])
    assert all(h["state"] == mdcatalog.HOLD_UNKNOWN for h in d["holdings"])   # NAS 확인 전에는 보유로 표시하지 않음
    # 미설정 NAS 확인 → 실패 기록, 비밀 없음
    r = a.post("/api/data/storage/nas-check")
    assert r.status_code == 200 and r.json()["data"]["result"]["error_kind"] == "not_configured"


def test_storage_nas_offline_no_secret_and_cooldown(live):
    s, db, _ = live
    app, a = make(s, db, extra={**NAS_ENV, "NAS_STOCK_DB_HOST": "127.0.0.1", "NAS_STOCK_DB_PORT": "1"})
    as_user(a, ADMIN)
    r1 = a.post("/api/data/storage/nas-check")
    r2 = a.post("/api/data/storage/nas-check")
    r3 = a.post("/api/data/storage/nas-check")
    body = r1.text + r2.text + r3.text
    assert NAS_PW not in body
    assert r1.json()["data"]["result"]["ok"] is False
    assert r3.status_code == 429                          # 연속 실패 후 쉬는 시간
    d = a.get("/api/data/storage").json()["data"]
    assert d["stores"][2]["conn"] == "실패" and NAS_PW not in json.dumps(d)
    # 진단 내려받기에 저장 요약 포함, 비밀 없음
    md = a.get("/api/data/system/export?format=md").text
    assert "저장공간·NAS 금융데이터" in md and NAS_PW not in md
    js = a.get("/api/data/system/export?format=json").json()
    assert "storage" in js and js["storage"]["auto_delete"] is False


MY = os.environ.get("STOCKAPP_TEST_MYSQL56")


@pytest.mark.skipif(not MY, reason="STOCKAPP_TEST_MYSQL56 미지정")
def test_storage_with_real_mysql56(live):
    from mysqltemp import ExternalMySQL

    from stockapp import archive

    m = ExternalMySQL(MY).start()
    try:
        cfg = archive.nas_config(m.env())
        conn = archive.connect_mysql(cfg)
        archive.NasStore(conn, "mysql").migrate()
        mdnas.apply(archive.NasStore(conn, "mysql"))
        mdnas.seed(archive.NasStore(conn, "mysql"), dry_run=False)
        conn.close()
        s, db, _ = live
        _, a = make(s, db, extra=m.env())
        as_user(a, ADMIN)
        r = a.post("/api/data/storage/nas-check").json()["data"]["result"]
        assert r["ok"] and r["schema_version"] == mdnas.SCHEMA_VERSION_LATEST, r
        d = a.get("/api/data/storage").json()["data"]
        assert d["stores"][2]["conn"] == "정상"
        assert {h["state"] for h in d["holdings"]} == {mdcatalog.HOLD_REFERENCE_ONLY}   # 기준정보만 등록, 수집 완료로 보이지 않음
        assert m.password not in json.dumps(d)
    finally:
        m.stop()
