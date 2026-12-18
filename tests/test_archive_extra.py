"""NAS 원본 저장소(확장): 토스 분봉·체결강도·추세 기록을 날짜 단위로 이관·대조하고, OVH는 보관 기간 밖 + 대조 일치 날만 지운다."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import pytest

from stockapp import archive
from stockapp.archive import EXTRA_TABLES, HotSource, NasStore, SqliteSource, archive_extra, check_mysql56
from stockapp.db import Database
from stockapp.live.tossstore import SCHEMA as TOSS_SCHEMA
from stockapp.live.trend import SCHEMA as TREND_SCHEMA
from stockapp.repo import Repo

TODAY = "2026-12-18"


def _days(n: int) -> list[str]:
    out, d = [], date(2026, 12, 18)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return sorted(out)


@pytest.fixture()
def env(tmp_path):
    days = _days(8)
    tp = str(tmp_path / "toss.db")
    t = sqlite3.connect(tp)
    t.executescript(TOSS_SCHEMA)
    for i, d in enumerate(days):
        for s in ("005930", "000660", "035720"):
            t.executemany("INSERT INTO toss_bars_1m VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          [(d, s, m, 100, 110, 90, 100 + m + i, 10 + i, 1000, "krx", 0) for m in range(541, 561)])
    t.executemany("INSERT INTO toss_bars_5m VALUES (?,?,?,?,?,?,?,?,?,?,?)", [("2026-12-01", "005930", 545, 1, 2, 1, 2, 5, 10, 5, "krx")])
    t.commit()
    t.close()
    qp = str(tmp_path / "quotes.db")
    q = sqlite3.connect(qp)
    q.executescript(TREND_SCHEMA)
    for d in days[-3:]:
        q.execute("INSERT INTO trend_market VALUES (?,?,?,?,?,?,?,?,?,?,?)", (d, 1, "허용", "허용", 0.6, 0.5, 0.1, 0.2, 50, 300, 900))
        q.execute("INSERT INTO trend_theme VALUES (?,?,?,?,?,?,?,?,?,?)", (d, 1, "100", 7, 0.3, 0.2, 0.6, 0.5, 1000, 1))
    q.commit()
    q.close()
    db = Database("sqlite", path=str(tmp_path / "hot.db"))
    Repo(db, origin="live").init_live()
    db.executemany("INSERT INTO trade_side_1m (date, symbol, m, buy_vol, sell_vol, buy_cnt, sell_cnt, buy_value, sell_value, strength, "
                   "strength_sec, complete, avail) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   [(d, "005930", m, 5, 3, 1, 1, 500, 300, 120.5, 10, 1, 0) for d in days for m in range(5)])
    srcs = {"hot": HotSource(db), "toss": SqliteSource(tp), "quotes": SqliteSource(qp)}
    yield srcs, days, tp
    for s in srcs.values():
        s.close()
    db.close()


def nas() -> NasStore:
    n = NasStore(sqlite3.connect(":memory:"), "sqlite")
    n.migrate()
    return n


def run(srcs, n, days, **kw):
    return archive_extra(srcs, n, today=TODAY, include_today=True, trading_days=days[-2:],  # trading_days 표가 짧아도(최근 2일) 안전해야 함
                         keep_days={"toss_keep_1m_days": 5, "hot_retention_days": 6}, batch_rows=7, **kw)


def test_migration_mysql56_ok():
    sql = open(archive.os.path.join(archive.MIG_DIR, "002_nas_hub.sql"), encoding="utf-8").read()
    assert check_mysql56(sql) == []


def test_extra_archive_verify_purge_within_limits(env):
    srcs, days, tp = env
    n = nas()
    r = run(srcs, n, days, max_purge_days=2)
    assert r["ok"], r
    T = r["tables"]
    assert len(T["toss_bars_1m"]["days"]) == 8 and all(x["verified"] for x in T["toss_bars_1m"]["days"])
    assert n.query("SELECT COUNT(*) FROM toss_bars_1m")[0][0] == 8 * 3 * 20          # 지운 날도 NAS에는 남는다
    # 보관 5거래일: 8일 중 앞 3일이 대상이지만 한 번에 2일만 지운다(상한)
    assert [x["date"] for x in T["toss_bars_1m"]["purged"]] == days[:2]
    left = [r_[0] for r_ in sqlite3.connect(tp).execute("SELECT DISTINCT date FROM toss_bars_1m ORDER BY 1")]
    assert left == days[2:]
    assert [x["date"] for x in T["toss_bars_5m"]["purged"]] == ["2026-12-01"]         # 옛 5분봉도 NAS 대조 뒤 정리
    assert [x["date"] for x in T["trade_side_1m"]["purged"]] == days[:2]              # 보관 6일 → 앞 2일
    assert T["trend_market"]["purged"] == [] and n.query("SELECT COUNT(*) FROM trend_theme")[0][0] == 3   # 추세 기록은 지우지 않음
    assert n.query("SELECT COUNT(*) FROM archive_table_log WHERE hot_purged_at IS NOT NULL")[0][0] == 5
    # 다시 돌리면: 이미 일치한 날은 건너뛰고, 남은 1일을 마저 지운다
    r2 = run(srcs, n, days, max_purge_days=2)
    assert r2["tables"]["toss_bars_1m"]["days"] == [] and [x["date"] for x in r2["tables"]["toss_bars_1m"]["purged"]] == [days[2]]
    left = [r_[0] for r_ in sqlite3.connect(tp).execute("SELECT DISTINCT date FROM toss_bars_1m ORDER BY 1")]
    assert left == days[3:] and len(left) == 5


def test_never_purge_when_nas_differs(env):
    srcs, days, tp = env
    n = nas()
    run(srcs, n, days, purge=False)
    n.execute("DELETE FROM toss_bars_1m WHERE date=? AND symbol='035720'", (days[0],))   # NAS 쪽이 모자람
    n.commit()
    c = sqlite3.connect(tp)
    c.execute("UPDATE toss_bars_1m SET volume=volume+1 WHERE date=? AND symbol='005930' AND t=541", (days[1],))  # OVH 쪽이 바뀜(백필)
    c.commit()
    r = run(srcs, n, days, purge=True, only=["toss_bars_1m"], max_purge_days=5)
    # 다른 날은 다시 보내 맞춘 뒤에만 지운다(같은 실행에서 재전송 → 재대조 일치)
    T = r["tables"]["toss_bars_1m"]
    assert {x["date"] for x in T["days"]} == {days[0], days[1]} and all(x["verified"] for x in T["days"])
    assert [x["date"] for x in T["purged"]] == days[:3]


def test_resume_with_time_limit(env):
    srcs, days, _ = env
    n = nas()
    r = run(srcs, n, days, purge=False, max_seconds=0, only=["toss_bars_1m"])
    assert r["deferred"] and len(r["tables"]["toss_bars_1m"]["days"]) <= 1
    r = run(srcs, n, days, purge=False, only=["toss_bars_1m"])
    assert r["ok"] and n.query("SELECT COUNT(DISTINCT date) FROM toss_bars_1m")[0][0] == 8


def test_tables_cover_targets():
    assert {t.name for t in EXTRA_TABLES} == {"toss_bars_1m", "toss_bars_5m", "trade_side_1m", "trend_market", "trend_theme"}
