"""NAS MySQL(nuni_stock) 이관·대조·OVH 롤링 삭제 시험.

- 항상: 모의 NAS(SQLite, 같은 표·키)로 멱등 UPSERT·이어서 이관·대조 실패 시 삭제 보류를 확인
- 가능하면: 임시 MariaDB 서버로 실제 MySQL 구문(ON DUPLICATE KEY UPDATE·DDL) 실행
- 항상: MySQL 5.6 금지 구문·767바이트 키 정적 검사
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import os

import pytest

from stockapp import archive
from stockapp.archive import NasStore, archive_to_nas, check_mysql56, hot_day_stats
from stockapp.db import Database
from stockapp.live.store import HotStore
from stockapp.repo import Repo

TODAY = "2026-12-17"
MIG = archive.os.path.join(archive.MIG_DIR, "001_init.sql")


def _days(n: int) -> list[str]:
    out, d = [], date(2026, 12, 17)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return sorted(out)


@pytest.fixture()
def hot(tmp_path):
    db = Database("sqlite", path=str(tmp_path / "hot.db"))
    Repo(db, origin="live").init_live()
    st = HotStore(db)
    days = _days(35)
    st.ensure_symbols([{"symbol": "005930", "name": "삼성전자", "kind": "stock", "market": "KOSPI"},
                       {"symbol": "000660", "name": "SK하이닉스", "kind": "stock", "market": "KOSPI"}], days[0])
    db.upsert("themes", ["theme_id", "name"], ["theme_id"], [("100", "반도체")])
    db.upsert("theme_membership", ["theme_id", "symbol", "valid_from", "valid_to", "known_at"], ["theme_id", "symbol", "valid_from"],
              [("100", "005930", days[0], None, 1)])
    for i, d in enumerate(days):
        st.ensure_trading_day(d, days[i - 1] if i else None)
        for s in ("005930", "000660"):
            st.write_bars(s, d, [(m, 100 + m, 110 + m, 90 + m, 105 + m, 10 + i, (105 + m) * (10 + i)) for m in range(10)], src="kiwoom_ws", avail=0)
        st.write_index(d, [(m, 2500.5 + m) for m in range(10)], avail=0)
        st.write_prev_close(d, [("005930", 70000 + i), ("000660", 120000)])
        if i % 7 == 0:
            st.add_gap(d, None, 3, 4, "ws_disconnect", "시험 공백")
    yield db, days
    db.close()


def fake_nas() -> NasStore:
    return NasStore(sqlite3.connect(":memory:"), "sqlite")


def test_mysql56_static_rules():
    sql = open(MIG, encoding="utf-8").read()
    assert check_mysql56(sql) == []
    assert check_mysql56("CREATE TABLE IF NOT EXISTS x (\n a JSON NOT NULL,\n PRIMARY KEY (a)\n)") != []
    assert check_mysql56("SELECT a, ROW_NUMBER() OVER (PARTITION BY b) FROM t") != []
    assert check_mysql56("WITH t AS (SELECT 1) SELECT * FROM t") != []
    assert check_mysql56("CREATE TABLE IF NOT EXISTS x (\n k VARCHAR(200) NOT NULL,\n PRIMARY KEY (k)\n)") != []  # 800바이트 키
    # 앱이 NAS에 보내는 질의에도 금지 구문이 없어야 한다
    import inspect

    assert not any(__import__("re").search(p, inspect.getsource(archive), flags=2) for p in [r"\bOVER\s*\(", r"\bWITH\s+\w+\s+AS\s*\("])


def test_archive_idempotent_purge_and_resume(hot):
    db, days = hot
    nas = fake_nas()
    r = archive_to_nas(db, nas, today=TODAY, retention_days=30)
    assert r["ok"] and len([d for d in r["days"] if d.get("verified")]) == 35
    assert r["purged"] == days[:5] and not r["kept_unverified"]
    # OVH 는 최근 30거래일만, NAS 는 35일 전부
    assert sorted(x[0] for x in db.rows("SELECT DISTINCT date FROM bars_1m")) == days[5:]
    assert nas.query("SELECT COUNT(DISTINCT date) FROM bars_1m")[0][0] == 35
    assert nas.query("SELECT COUNT(*) FROM bars_1m")[0][0] == 35 * 20
    assert nas.query("SELECT COUNT(*) FROM archive_log WHERE status='verified' AND hot_purged_at IS NOT NULL")[0][0] == 5
    # 거래일·종목 표는 OVH 에 남는다(서비스 상태 표)
    assert db.scalar("SELECT COUNT(*) FROM trading_days") == 35
    # 다시 실행해도 같은 결과(멱등): 모두 '이미 일치'
    r2 = archive_to_nas(db, nas, today=TODAY, retention_days=30)
    assert r2["ok"] and all(d["action"].startswith("이미") for d in r2["days"]) and not r2["purged"]
    assert nas.query("SELECT COUNT(*) FROM bars_1m")[0][0] == 35 * 20
    # 이관 뒤 OVH 값이 바뀌면(보정) 그 날만 다시 UPSERT
    db.execute("UPDATE bars_1m SET volume = volume + 1 WHERE date=? AND m=0", (days[-1],))
    r3 = archive_to_nas(db, nas, today=TODAY, retention_days=30)
    changed = [d for d in r3["days"] if d["action"] == "이관"]
    assert [d["date"] for d in changed] == [days[-1]] and changed[0]["verified"]
    assert nas.query("SELECT COUNT(*) FROM bars_1m")[0][0] == 35 * 20  # 행이 늘지 않음(키 충돌 → 갱신)


class FlakyNas(NasStore):
    """n 번째 UPSERT 부터 연결이 끊긴 것처럼 실패."""

    def __init__(self, inner: NasStore, fail_after: int) -> None:
        super().__init__(inner.conn, inner.dialect)
        self.left = fail_after

    def upsert(self, *a, **k):
        if a[0] in archive.DAY_TABLES:
            self.left -= 1
            if self.left < 0:
                raise ConnectionError("VPN 끊김(모의)")
        return super().upsert(*a, **k)


def test_archive_resumes_after_disconnect_and_never_purges_unverified(hot):
    db, days = hot
    base = fake_nas()
    r = archive_to_nas(db, FlakyNas(base, fail_after=4 * 10 + 2), today=TODAY, retention_days=30)
    assert not r["ok"] and r.get("aborted") and not r["purged"]  # 끊기면 삭제하지 않음
    done = [d["date"] for d in r["days"] if d.get("verified")]
    assert 5 < len(done) < 35 and done == days[:len(done)]
    assert db.scalar("SELECT COUNT(DISTINCT date) FROM bars_1m") == 35  # OVH 그대로
    r2 = archive_to_nas(db, base, today=TODAY, retention_days=30)  # 다음 실행이 이어서
    assert r2["ok"] and r2["purged"] == days[:5]
    moved = [d["date"] for d in r2["days"] if d["action"] == "이관"]
    assert moved[0] == days[len(done)] and days[0] not in moved
    assert hot_day_stats(db, days[5:]) == base.day_stats(days[5:])


def test_purge_blocked_when_counts_differ(hot):
    db, days = hot
    nas = fake_nas()
    archive_to_nas(db, nas, today=TODAY, retention_days=35, purge=False)
    nas.execute("DELETE FROM bars_1m WHERE date=%s AND m=0", (days[0],))  # NAS 쪽 손실
    nas.commit()

    class DropNas(NasStore):  # 그 날 UPSERT 가 계속 실패(행 일부 유실)하는 NAS
        def upsert(self, table, cols, keys, rows):
            if table == "bars_1m" and rows and rows[0][1] == days[0]:
                rows = [r for r in rows if r[2] != 0]
            return super().upsert(table, cols, keys, rows)

    r = archive_to_nas(db, DropNas(nas.conn, "sqlite"), today=TODAY, retention_days=30)
    bad = [d for d in r["days"] if d["date"] == days[0]][0]
    assert bad["verified"] is False and not r["ok"]
    assert days[0] not in r["purged"] and any(k["date"] == days[0] for k in r["kept_unverified"])
    assert db.scalar("SELECT COUNT(*) FROM bars_1m WHERE date=?", (days[0],)) == 20  # OVH 에 남김
    assert nas.query("SELECT status FROM archive_log WHERE date=%s", (days[0],))[0][0] == "mismatch"


def test_nas_config_never_exposes_password():
    cfg = archive.nas_config({"NAS_STOCK_DB_HOST": "10.0.0.9", "NAS_STOCK_DB_USER": "u", "NAS_STOCK_DB_PASSWORD": "pw-secret-123",
                              "NAS_STOCK_DB_NAME": "nuni_stock"})
    assert "pw-secret-123" not in repr(cfg) and "pw-secret-123" not in str(cfg.describe())
    assert "10.0.0.9" not in str(cfg.describe())
    with pytest.raises(ConnectionError) as e:
        archive.connect_mysql(archive.NasConfig("127.0.0.1", 1, "u", archive.Secret("pw-secret-123"), "x"), connect_timeout=1)
    assert "pw-secret-123" not in str(e.value)


# ---------------------------------------------------------------- 실제 MySQL 호환 서버(있을 때만)
@pytest.fixture(scope="module")
def mysql():
    from mysqltemp import ExternalMySQL, TempMySQL, find_server

    pytest.importorskip("pymysql")
    if os.environ.get("STOCKAPP_TEST_MYSQL56"):  # 실제 MySQL 5.6 시험 서버(STOCK-04)
        srv = ExternalMySQL(os.environ["STOCKAPP_TEST_MYSQL56"]).start()
        yield srv
        srv.stop()
        return
    if not find_server():
        pytest.skip("mysqld/mariadbd 없음")
    srv = TempMySQL().start()
    yield srv
    srv.stop()


def test_archive_against_real_mysql_server(hot, mysql):
    db, days = hot
    env = mysql.env()
    cfg = archive.nas_config(env)
    nas = NasStore(archive.connect_mysql(cfg), "mysql")
    r = archive_to_nas(db, nas, today=TODAY, retention_days=30)
    assert r["ok"] and r["purged"] == days[:5], r["errors"]
    assert nas.query("SELECT COUNT(*) FROM bars_1m")[0][0] == 700
    r2 = archive_to_nas(db, nas, today=TODAY, retention_days=30)  # 멱등
    assert r2["ok"] and not r2["purged"] and all(d["action"].startswith("이미") for d in r2["days"])
    # 표 정의: 문자셋·엔진·키
    rows = nas.query("SELECT TABLE_NAME, ENGINE, TABLE_COLLATION FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()")
    assert {x[0] for x in rows} >= {"bars_1m", "index_1m", "prev_close", "feed_gaps", "trading_days", "symbols", "themes",
                                    "theme_membership", "archive_log", "schema_migrations"}
    assert all(x[1] == "InnoDB" and x[2].startswith("utf8mb4") for x in rows)
    assert str(nas.query("SELECT date FROM bars_1m ORDER BY date LIMIT 1")[0][0]) == days[0]
    nas.close()
    # 마이그레이션 재적용은 아무것도 하지 않음
    nas2 = NasStore(archive.connect_mysql(cfg), "mysql")
    assert nas2.migrate() == []
    nas2.close()
