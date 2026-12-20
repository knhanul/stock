"""운영·설정 > DB 보기: 읽기 전용·권한·비밀값 가림·시간 제한·입력 검증."""

from __future__ import annotations

import json
import sqlite3

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from stockapp import auth, dbview, provider_keys
from stockapp.api import create_app
from stockapp.db import Database
from stockapp.repo import Repo
from stockapp.settings import Settings

SKEY = Fernet.generate_key().decode()
SECRET = "SCR-ECOS-KEY-DBVIEW-9999"
SUB = "0190f5a2-7c1e-7d3a-9b2f-1234567890ab"
OTHER = "0190f5a2-7c1e-7d3a-9b2f-0000000000aa"


def nuni_env(**kw):
    e = {"STOCKAPP_AUTH_MODE": "nuni_id", "NUNI_ID_ISSUER": "https://id.example.test", "NUNI_ID_CLIENT_ID": "nuni-stock-web",
         "NUNI_ID_CLIENT_SECRET": "test-client-secret-not-real", "STOCKAPP_ALLOWED_NUNI_SUBS": f"{SUB},{OTHER}", "STOCKAPP_COOKIE_SECURE": "0"}
    e.update(kw)
    return e


@pytest.fixture()
def live(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path))
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    # 토스 분봉 파일 흉내: WITHOUT ROWID 큰 표 + 일반 표
    con = sqlite3.connect(tmp_path / "toss.db")
    con.execute("CREATE TABLE toss_bars_1m (date TEXT, symbol TEXT, t INTEGER, c REAL, session TEXT, PRIMARY KEY (date, symbol, t)) WITHOUT ROWID")
    con.executemany("INSERT INTO toss_bars_1m VALUES (?,?,?,?,?)",
                    [(f"2026-12-{d:02d}", f"{s:06d}", t, 100.0 + t, "regular") for d in (17, 18) for s in range(1, 51) for t in range(0, 600, 1)])
    con.execute("CREATE TABLE toss_meta (k TEXT PRIMARY KEY, v TEXT)")
    con.execute("INSERT INTO toss_meta VALUES ('toss_status', '{\"ok\": true}')")
    con.commit(); con.close()
    yield s, db, tmp_path
    db.close()


def client(s, db, *, auth_env=None, env=None):
    env = {provider_keys.KEY_ENV: SKEY, provider_keys.NO_AUTH_ENV: "1", **(env or {})}
    app = create_app(s, db=db, wall=lambda: 1_000_000.0, auth_env=auth_env if auth_env is not None else {}, provider_env=env)
    return TestClient(app, raise_server_exceptions=False), app


def logged_in(s, db, sub=SUB, **kw):
    ae = nuni_env()
    c, app = client(s, db, auth_env=ae, **kw)
    c.cookies.set(auth.SESSION_COOKIE, auth.new_session(sub, "운영자", auth.config(ae)))
    return c, app


def rows(c, sid, table, **kw):
    return c.post(f"/api/ops/db/{sid}/rows", json={"table": table, **kw})


# ---------------------------------------------------------------- 권한
def test_access_control(live):
    s, db, _ = live
    c, _ = client(s, db)   # 실시세 + 로그인 없는 서버: 막음
    assert c.get("/api/ops/db").status_code == 403
    assert rows(c, "stockapp", "meta").status_code == 403
    c, _ = client(s, db, auth_env=nuni_env())   # 미로그인
    assert c.get("/api/ops/db").status_code == 401
    assert c.get("/api/ops/db/stockapp/tables").status_code == 401
    assert rows(c, "stockapp", "meta").status_code == 401
    c, _ = client(s, db, auth_env=nuni_env(STOCKAPP_PUBLIC_READ="1"))   # 손님(로그인 없이 보기)
    assert c.get("/api/ops/db").status_code == 403
    assert c.get("/api/ops/db/stockapp/tables").status_code == 403
    assert rows(c, "stockapp", "meta").status_code == 403
    c, _ = logged_in(s, db)
    assert c.get("/api/ops/db").status_code == 200
    assert rows(c, "stockapp", "meta").status_code == 200
    c, _ = logged_in(s, db, sub=OTHER, env={provider_keys.ADMIN_ENV: SUB})   # 운영 관리자 목록 밖
    assert c.get("/api/ops/db").status_code == 403
    assert rows(c, "stockapp", "meta").status_code == 403


def test_synthetic_without_login_is_open(tmp_path):
    s = Settings(mode="synthetic", data_dir=str(tmp_path))
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="synthetic").init_live() if hasattr(Repo, "init_live") else None
    c, _ = client(s, db)
    assert c.get("/api/ops/db").status_code == 200
    db.close()


# ---------------------------------------------------------------- 목록·구조
def test_sources_and_tables(live):
    s, db, _ = live
    c, _ = logged_in(s, db)
    d = c.get("/api/ops/db").json()["data"]
    ids = [x["id"] for x in d["sources"]]
    assert ids[0] == "stockapp" and "toss" in ids
    assert d["limits"]["max_limit"] == dbview.MAX_LIMIT
    t = c.get("/api/ops/db/stockapp/tables").json()["data"]
    names = {x["name"]: x for x in t["tables"]}
    assert "provider_credentials" in names and "symbols" in names
    assert names["provider_credentials"]["masked"] == ["value"]
    assert names["meta"]["rows_how"] == "정확"
    tt = {x["name"]: x for x in c.get("/api/ops/db/toss/tables").json()["data"]["tables"]}
    bars = tt["toss_bars_1m"]
    assert bars["without_rowid"] is True and bars["indexed"] == ["date"] and bars["rows"] == 60_000
    assert bars["masked"] == []   # 'session'(장 구분) 컬럼은 비밀값이 아님
    assert c.get("/api/ops/db/nope/tables").status_code == 400


def test_big_file_does_not_count_without_rowid(live, monkeypatch):
    s, db, _ = live
    monkeypatch.setattr(dbview, "BIG_FILE", 0)
    c, _ = logged_in(s, db)
    tt = {x["name"]: x for x in c.get("/api/ops/db/toss/tables").json()["data"]["tables"]}
    assert tt["toss_bars_1m"]["rows"] is None and tt["toss_bars_1m"]["rows_how"] == "세지 않음"
    assert tt["toss_meta"]["rows_how"] == "어림(max rowid)"


# ---------------------------------------------------------------- 행 보기
def test_rows_paging_order_filters(live):
    s, db, _ = live
    c, _ = logged_in(s, db)
    r = rows(c, "toss", "toss_bars_1m", limit=10).json()["data"]
    assert len(r["rows"]) == 10 and r["more"] is True and r["order"] == "date" and r["desc"] is True
    assert r["rows"][0][0] == "2026-12-18"
    r2 = rows(c, "toss", "toss_bars_1m", limit=10, offset=10).json()["data"]
    assert r2["offset"] == 10 and r2["rows"] != r["rows"]
    f = rows(c, "toss", "toss_bars_1m", limit=200, order="t", desc=False,
             filters=[{"col": "date", "op": "=", "value": "2026-12-17"}, {"col": "symbol", "op": "=", "value": "000007"}]).json()["data"]
    assert len(f["rows"]) == 200 and f["more"] is True and all(x[0] == "2026-12-17" and x[1] == "000007" for x in f["rows"])
    assert [x[2] for x in f["rows"][:3]] == [0, 1, 2]
    g = rows(c, "toss", "toss_bars_1m", filters=[{"col": "date", "op": "=", "value": "2026-12-18"}, {"col": "symbol", "op": "prefix", "value": "00005"},
                                                {"col": "t", "op": ">=", "value": "598"}]).json()["data"]
    assert sorted({x[1] for x in g["rows"]}) == ["000050"] and len(g["rows"]) == 2
    h = rows(c, "toss", "toss_meta", filters=[{"col": "v", "op": "contains", "value": "ok"}]).json()["data"]
    assert h["rows"] == [["toss_status", '{"ok": true}']]
    n = rows(c, "stockapp", "symbols", filters=[{"col": "delisted_date", "op": "not_null"}]).json()["data"]
    assert n["rows"] == []


def test_input_validation(live):
    s, db, _ = live
    c, _ = logged_in(s, db)
    assert rows(c, "stockapp", "nope").status_code == 400
    assert rows(c, "stockapp", 'meta"; DROP TABLE meta; --').status_code == 400
    assert rows(c, "stockapp", "meta", order="k; DROP TABLE meta").status_code == 400
    assert rows(c, "stockapp", "meta", filters=[{"col": "nope", "op": "=", "value": 1}]).status_code == 400
    assert rows(c, "stockapp", "meta", filters=[{"col": "k", "op": "LIKE", "value": "%"}]).status_code == 400
    assert rows(c, "stockapp", "meta", filters=[{"col": "k", "op": "="}] * 4).status_code == 400
    assert rows(c, "stockapp", "meta", offset=dbview.MAX_OFFSET + 1).status_code == 400
    assert rows(c, "stockapp", "meta", limit="x").status_code == 400
    r = rows(c, "stockapp", "meta", limit=10_000).json()["data"]
    assert r["limit"] == dbview.MAX_LIMIT
    assert db.scalar("SELECT COUNT(*) FROM meta") > 0   # 그대로


def test_secrets_masked(live):
    s, db, _ = live
    c, _ = logged_in(s, db, env={provider_keys.ADMIN_ENV: SUB})   # STOCK-03: 공급처 키 등록은 관리자 설정이 있어야 함(시험 준비 단계)
    assert c.post("/api/ops/providers/ecos", json={"values": {"api_key": SECRET}}).status_code == 200
    r = rows(c, "stockapp", "provider_credentials")
    body = r.text
    d = r.json()["data"]
    assert d["masked"] == ["value"] and d["rows"] and all(x[[c_["name"] for c_ in d["columns"]].index("value")] == dbview.MASK for x in d["rows"])
    assert SECRET not in body
    enc = db.scalar("SELECT value FROM provider_credentials WHERE provider='ecos'")
    assert enc not in body   # 암호문도 내보내지 않음
    # 가린 컬럼으로는 값 비교 불가(한 글자씩 맞춰 보는 우회 차단)
    assert rows(c, "stockapp", "provider_credentials", filters=[{"col": "value", "op": "prefix", "value": "g"}]).status_code == 400
    assert rows(c, "stockapp", "provider_credentials", filters=[{"col": "value", "op": "not_null"}]).status_code == 200
    # 이름이 비밀값처럼 보이는 컬럼
    assert dbview.DbViewer._masked("x", "access_token") and dbview.DbViewer._masked("x", "app_secret") and dbview.DbViewer._masked("x", "password_hash")
    assert not dbview.DbViewer._masked("toss_bars_1m", "session") and not dbview.DbViewer._masked("meta", "k")


def test_cells_blob_and_long_text(live):
    s, db, tmp = live
    con = sqlite3.connect(tmp / "extra.db")
    con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, b BLOB, s TEXT)")
    con.execute("INSERT INTO t VALUES (1, ?, ?)", (b"\x00" * 1234, "가" * 5000))
    con.commit(); con.close()
    c, _ = logged_in(s, db)
    assert "extra" in [x["id"] for x in c.get("/api/ops/db").json()["data"]["sources"]]
    r = rows(c, "extra", "t").json()["data"]["rows"][0]
    assert r[1] == "<BLOB 1,234바이트>" and r[2].startswith("가" * dbview.CELL_MAX) and "전체 5,000자" in r[2]


# ---------------------------------------------------------------- 읽기 전용·시간 제한·동시 실행
def test_read_only_connection(live):
    s, db, tmp = live
    v = dbview.DbViewer(s, str(tmp / "stockapp.db"))
    con, _ = v._open(str(tmp / "toss.db"))
    with pytest.raises(sqlite3.OperationalError):
        con.execute("DELETE FROM toss_meta")
    con.close()
    assert sqlite3.connect(tmp / "toss.db").execute("SELECT COUNT(*) FROM toss_meta").fetchone()[0] == 1


def test_time_limit_and_busy(live):
    s, db, _ = live
    c, app = logged_in(s, db)
    app.state.dbview.time_limit_s = 0.0
    r = rows(c, "toss", "toss_bars_1m", filters=[{"col": "c", "op": "contains", "value": "nope"}])
    assert r.status_code == 408 and "시간 제한" in r.json()["detail"]
    app.state.dbview.time_limit_s = 3.0
    app.state.dbview._lock.acquire()
    try:
        assert rows(c, "stockapp", "meta").status_code == 429
    finally:
        app.state.dbview._lock.release()
    assert rows(c, "stockapp", "meta").status_code == 200


def test_no_secret_in_responses(live):
    s, db, _ = live
    c, _ = logged_in(s, db)
    c.post("/api/ops/providers/ecos", json={"values": {"api_key": SECRET}})
    out = [c.get("/api/ops/db").text, c.get("/api/ops/db/stockapp/tables").text]
    for t in json.loads(out[1])["data"]["tables"]:
        out.append(rows(c, "stockapp", t["name"], limit=200).text)
    assert all(SECRET not in x for x in out)


# ---------------------------------------------------------------- NAS MySQL
TROWS = [("toss_bars_1m", "BASE TABLE", 146_674_485, 12_000 << 20, 900 << 20, "partitioned"), ("symbols", "BASE TABLE", 3614, 1 << 20, 0, ""),
         ("v1", "VIEW", None, 0, 0, "")]
CROWS = [("toss_bars_1m", n, ty, nl) for n, ty, nl in [("date", "date", "NO"), ("symbol", "varchar(12)", "NO"), ("t", "smallint(6)", "NO"),
                                                       ("c", "decimal(12,2)", "YES"), ("session", "varchar(8)", "YES")]] \
    + [("symbols", "symbol", "varchar(12)", "NO"), ("symbols", "name", "varchar(64)", "YES"), ("symbols", "api_token", "varchar(64)", "YES")]
IROWS = [("toss_bars_1m", "PRIMARY", 0, 1, "date"), ("toss_bars_1m", "PRIMARY", 0, 3, "t"), ("toss_bars_1m", "PRIMARY", 0, 2, "symbol"),
         ("toss_bars_1m", "idx_toss1m_symbol", 1, 1, "symbol"), ("toss_bars_1m", "idx_toss1m_symbol", 1, 2, "date"), ("symbols", "PRIMARY", 0, 1, "symbol")]


def test_nas_schema_and_sql_rules():
    sch = dbview.nas_schema(TROWS, CROWS, IROWS)
    big, small = sch["toss_bars_1m"], sch["symbols"]
    assert big["big"] and big["partitioned"] and big["rows_how"].startswith("어림") and big["indexed"] == ["date", "symbol"]
    assert [c["pk"] for c in big["columns"]] == [1, 2, 3, 0, 0] and sch["v1"]["kind"] == "view" and not small["big"]
    # 기본: 기본키 전체 내림차순, LIMIT+1
    sql, args, od = dbview.nas_rows_sql(big, limit=50, offset=0, order=None, desc=True, filters=[])
    assert sql.startswith("SELECT `date`, `symbol`") and "ORDER BY `date` DESC, `symbol` DESC, `t` DESC LIMIT 51 OFFSET 0" in sql and od == "date"
    # 큰 표: 인덱스 없는 컬럼 정렬·인덱스 조건 없는 필터·먼 건너뛰기 거절
    with pytest.raises(dbview.BadRequest, match="정렬"):
        dbview.nas_rows_sql(big, limit=50, offset=0, order="c", desc=True, filters=[])
    with pytest.raises(dbview.BadRequest, match="파티션"):
        dbview.nas_rows_sql(big, limit=50, offset=0, order=None, desc=True, filters=[{"col": "c", "op": "=", "value": "1"}])
    with pytest.raises(dbview.BadRequest, match="파티션"):     # 종목만으로는 모든 파티션을 읽어 느림(실측 5초 넘김)
        dbview.nas_rows_sql(big, limit=50, offset=0, order=None, desc=True, filters=[{"col": "symbol", "op": "=", "value": "005930"}])
    nonpart = {**big, "partitioned": False}
    with pytest.raises(dbview.BadRequest, match="인덱스 컬럼"):
        dbview.nas_rows_sql(nonpart, limit=50, offset=0, order=None, desc=True, filters=[{"col": "symbol", "op": "contains", "value": "59"}])
    # 정렬: '=' 조건 뒤 다음 인덱스 컬럼까지 허용(날짜·종목 고정이면 t 정렬 가능)
    assert dbview.sortable(big, []) == ["date", "symbol"]
    eqs = [{"col": "date", "op": "=", "value": "2026-12-18"}, {"col": "symbol", "op": "=", "value": "005930"}]
    assert "t" in dbview.sortable(big, eqs)
    sql, _, _ = dbview.nas_rows_sql(big, limit=50, offset=0, order="t", desc=False, filters=eqs)
    assert sql.endswith("ORDER BY `t` ASC LIMIT 51 OFFSET 0")
    with pytest.raises(dbview.BadRequest, match="정렬"):
        dbview.nas_rows_sql(big, limit=50, offset=0, order="t", desc=False, filters=eqs[:1])
    with pytest.raises(dbview.BadRequest, match="1,000"):
        dbview.nas_rows_sql(big, limit=50, offset=1001, order=None, desc=True, filters=[])
    sql, args, _ = dbview.nas_rows_sql(big, limit=10, offset=0, order="symbol", desc=False,
                                       filters=[{"col": "date", "op": "=", "value": "2026-12-18"}, {"col": "c", "op": ">=", "value": "100.5"},
                                                {"col": "symbol", "op": "prefix", "value": "00_5%"}])
    assert "WHERE `date` = %s AND `c` >= %s AND `symbol` LIKE %s ORDER BY `symbol` ASC LIMIT 11" in sql
    assert args == ["2026-12-18", 100.5, "00\\_5\\%%"]
    # 작은 표는 아무 컬럼이나, 가린 컬럼은 값 비교 불가, 이름 검증
    dbview.nas_rows_sql(small, limit=10, offset=5000, order="name", desc=True, filters=[{"col": "name", "op": "contains", "value": "삼성"}])
    with pytest.raises(dbview.BadRequest, match="가린"):
        dbview.nas_rows_sql(small, limit=10, offset=0, order=None, desc=True, filters=[{"col": "api_token", "op": "prefix", "value": "a"}])
    with pytest.raises(dbview.BadRequest, match="없는 컬럼"):
        dbview.nas_rows_sql(small, limit=10, offset=0, order="name`; DROP TABLE symbols; --", desc=True, filters=[])


class FakeMy:
    """PyMySQL 흉내: 실행 문장 기록, 'SLOW' 가 든 조회는 KILL QUERY 가 올 때까지 멈춘다."""

    def __init__(self):
        import threading
        self.log: list[str] = []
        self.killed = threading.Event()
        self.conns = 0

    def connect(self):
        self.conns += 1
        fm = self

        class Cur:
            def __init__(self):
                self.res = []

            def execute(self, sql, args=None):
                fm.log.append(sql)
                if sql.startswith("KILL QUERY"):
                    fm.killed.set(); return
                if "SLOW" in sql:
                    if fm.killed.wait(5):
                        raise RuntimeError("(1317, 'Query execution was interrupted')")
                if sql == "SELECT CONNECTION_ID()":
                    self.res = [(42,)]
                elif "information_schema.TABLES" in sql:
                    self.res = [r for r in TROWS if not args or r[0] == args[0]]
                elif "information_schema.COLUMNS" in sql:
                    self.res = [r for r in CROWS if not args or r[0] == args[0]]
                elif "information_schema.STATISTICS" in sql:
                    self.res = [r for r in IROWS if not args or r[0] == args[0]]
                elif sql.startswith("SELECT `symbol`"):
                    from decimal import Decimal
                    self.res = [("005930", "삼성전자", "tok-secret-1")]
                else:
                    self.res = [(__import__("datetime").date(2026, 12, 18), "005930", 1200, __import__("decimal").Decimal("177700.00"), "nxt")]

            def fetchone(self):
                return self.res[0]

            def fetchall(self):
                return self.res

        class Con:
            def cursor(self):
                return Cur()

            def rollback(self):
                fm.log.append("ROLLBACK")

            def close(self):
                pass

        return Con()


def test_nas_viewer_read_only_and_kill(live):
    s, db, tmp = live
    fm = FakeMy()
    v = dbview.DbViewer(s, str(tmp / "stockapp.db"), nas_configured=True, nas_connect=fm.connect, nas_time_limit_s=0.2)
    src = [x for x in v.sources() if x["id"] == "nas"][0]
    assert src["kind"] == "mysql" and src["size"] is None and fm.conns == 0      # 목록만 볼 때는 접속하지 않음
    t = {x["name"]: x for x in v.tables("nas")["tables"]}
    assert t["toss_bars_1m"]["rows"] == 146_674_485 and t["symbols"]["masked"] == ["api_token"]
    assert fm.log[:2] == ["SET SESSION TRANSACTION READ ONLY", "START TRANSACTION READ ONLY"] and "ROLLBACK" in fm.log
    r = v.rows("nas", "toss_bars_1m", limit=5)
    assert r["rows"][0] == ["2026-12-18", "005930", 1200, 177700, "nxt"] and r["max_offset"] == dbview.NAS_BIG_MAX_OFFSET and r["big"]
    assert v.rows("nas", "symbols")["rows"][0] == ["005930", "삼성전자", dbview.MASK]
    with pytest.raises(dbview.BadRequest):
        v.rows("nas", "toss_bars_1m", order="c")
    writes = [q for q in fm.log if not q.startswith(("SELECT", "SET SESSION TRANSACTION READ ONLY", "START TRANSACTION READ ONLY", "ROLLBACK", "KILL QUERY"))]
    assert writes == []
    # 시간 제한: 두 번째 연결로 KILL QUERY <자기 연결 ID>
    with pytest.raises(dbview.TooSlow):
        dbview._nas_exec(v, [("SELECT 1 /* SLOW */", [])])
    assert "KILL QUERY 42" in fm.log
    with pytest.raises(AssertionError):
        dbview._nas_exec(v, [("DELETE FROM symbols", [])])


def test_nas_unconfigured_and_access(live):
    s, db, _ = live
    c, _ = logged_in(s, db)
    src = [x for x in c.get("/api/ops/db").json()["data"]["sources"] if x["id"] == "nas"][0]
    assert src["configured"] is False
    r = c.get("/api/ops/db/nas/tables")
    assert r.status_code == 400 and "NAS_STOCK_DB" in r.json()["detail"]
    c2, _ = client(s, db, auth_env=nuni_env(STOCKAPP_PUBLIC_READ="1"))
    assert c2.get("/api/ops/db/nas/tables").status_code == 403
    assert rows(c2, "nas", "toss_bars_1m").status_code == 403
