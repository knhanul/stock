"""OVH(Hot) → NAS MySQL(Cold, nuni_stock) 장기 이관.

- 접속 정보는 NAS_STOCK_DB_HOST/PORT/USER/PASSWORD/NAME 환경변수에서만 읽고, 오류 메시지에서도 암호를 가린다.
- 이관은 거래일 단위 멱등 UPSERT(INSERT … ON DUPLICATE KEY UPDATE). 거래일마다 커밋하므로 중간에 VPN·NAS가 끊겨도
  다음 실행이 OVH·NAS 일자별 대조값이 다른 날부터 이어서 옮긴다('미이관 거래일' = 대조값이 다른 날).
- OVH 롤링 삭제는 보관 기간(hot_retention_days 거래일)을 넘긴 날 중 '삭제 직전 다시 잰' 대조값이 NAS와 같은 날만 한다.
  대조값: 분봉 건수·거래량 합·종가 합, 지수 분봉 건수, 수신 공백 건수(중복 제외), 전일종가 건수.
- MySQL 5.6 호환: JSON·WITH·윈도우 함수를 쓰지 않는다(정적 검사 tests/test_archive_nas.py).
"""

from __future__ import annotations

import glob
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping

from stockp0.secrets import REDACTOR, Secret

from .db import Database

log = logging.getLogger("stockapp.archive")
MIG_DIR = os.path.join(os.path.dirname(__file__), "migrations", "mysql")

# 표 정의(열 순서 = NAS 열 순서, archived_at 은 자동 추가). 키는 NAS 기본키.
REF_TABLES: dict[str, tuple[list[str], list[str]]] = {
    "symbols": (["symbol", "name", "kind", "market", "listed_date", "delisted_date", "origin"], ["symbol"]),
    "themes": (["theme_id", "name"], ["theme_id"]),
    "theme_membership": (["theme_id", "symbol", "valid_from", "valid_to", "known_at"], ["theme_id", "symbol", "valid_from"]),
    "trading_days": (["date", "prev_date", "open_ts", "close_ts", "note"], ["date"]),
}
DAY_TABLES: dict[str, tuple[list[str], list[str]]] = {
    "bars_1m": (["symbol", "date", "m", "ts", "o", "h", "l", "c", "volume", "value", "avail", "src"], ["symbol", "date", "m"]),
    "index_1m": (["date", "m", "ts", "value", "avail"], ["date", "m"]),
    "prev_close": (["symbol", "date", "close"], ["symbol", "date"]),
    "feed_gaps": (["date", "symbol", "start_m", "end_m", "kind", "note"], ["date", "symbol", "start_m", "end_m", "kind"]),
}
FORBIDDEN_MYSQL56 = [r"\bJSON\b", r"\bWITH\s+(RECURSIVE\s+)?\w+\s+AS\s*\(", r"\bOVER\s*\(", r"utf8mb4_0900", r"\bCHECK\s*\(",
                     r"\bGENERATED\b", r"\bLATERAL\b"]


# ====================================================================== 접속
@dataclass(frozen=True)
class NasConfig:
    host: str
    port: int
    user: str
    password: Secret
    name: str

    @property
    def configured(self) -> bool:
        return bool(self.host and self.user and self.name)

    def describe(self) -> dict[str, Any]:
        """값 대신 설정 여부만(호스트·계정도 로그·응답에 싣지 않는다)."""
        return {"NAS_STOCK_DB_HOST": "설정됨" if self.host else "(미설정)", "NAS_STOCK_DB_PORT": self.port,
                "NAS_STOCK_DB_USER": "설정됨" if self.user else "(미설정)",
                "NAS_STOCK_DB_PASSWORD": "설정됨" if self.password else "(미설정)", "NAS_STOCK_DB_NAME": "설정됨" if self.name else "(미설정)"}


def nas_config(environ: Mapping[str, str] | None = None) -> NasConfig:
    env = os.environ if environ is None else environ
    cfg = NasConfig(env.get("NAS_STOCK_DB_HOST", "").strip(), int(env.get("NAS_STOCK_DB_PORT", "3306") or 3306),
                    env.get("NAS_STOCK_DB_USER", "").strip(), Secret(env.get("NAS_STOCK_DB_PASSWORD", "")),
                    env.get("NAS_STOCK_DB_NAME", "").strip())
    REDACTOR.register(cfg.password)
    return cfg


def connect_mysql(cfg: NasConfig, *, connect_timeout: int = 10):
    import pymysql

    if not cfg.configured:
        raise RuntimeError("NAS 접속 정보 미설정(NAS_STOCK_DB_HOST·USER·NAME)")
    try:
        return pymysql.connect(host=cfg.host, port=cfg.port, user=cfg.user, password=cfg.password.reveal(), database=cfg.name,
                               charset="utf8mb4", autocommit=False, connect_timeout=connect_timeout, read_timeout=600, write_timeout=600)
    except Exception as e:  # noqa: BLE001
        raise ConnectionError("NAS MySQL 접속 실패: " + REDACTOR.text(str(e)).replace(cfg.host, "<NAS_HOST>")) from None


# ====================================================================== NAS 저장소
class NasStore:
    """MySQL(PyMySQL) 연결 위의 얇은 계층. dialect='sqlite' 는 시험용 모의 NAS(같은 표·키, ON CONFLICT 로 UPSERT)."""

    def __init__(self, conn, dialect: str = "mysql") -> None:
        self.conn = conn
        self.dialect = dialect

    def _q(self, sql: str) -> str:
        return sql.replace("%s", "?") if self.dialect == "sqlite" else sql

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        cur = self.conn.cursor()
        try:
            cur.execute(self._q(sql), tuple(params))
            return cur.rowcount
        finally:
            cur.close()

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[tuple]:
        cur = self.conn.cursor()
        try:
            cur.execute(self._q(sql), tuple(params))
            return [tuple(r) for r in cur.fetchall()]
        finally:
            cur.close()

    def commit(self) -> None:
        self.conn.commit()

    def rollback(self) -> None:
        try:
            self.conn.rollback()
        except Exception:  # noqa: BLE001
            pass

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001
            pass

    # ---- 스키마
    def migrate(self) -> list[str]:
        self.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name VARCHAR(191) NOT NULL, applied_at BIGINT NOT NULL, PRIMARY KEY (name))"
                     + (" ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci" if self.dialect == "mysql" else ""))
        done = {r[0] for r in self.query("SELECT name FROM schema_migrations")}
        applied = []
        for f in sorted(glob.glob(os.path.join(MIG_DIR, "*.sql"))):
            name = os.path.basename(f)
            if name in done:
                continue
            for stmt in split_sql(open(f, encoding="utf-8").read()):
                self.execute(stmt if self.dialect == "mysql" else mysql_to_sqlite(stmt))
            self.execute("INSERT INTO schema_migrations (name, applied_at) VALUES (%s, %s)", (name, int(time.time())))
            self.commit()  # MySQL DDL 은 자동 커밋. 기록만 확정
            applied.append(name)
        return applied

    # ---- 쓰기
    def upsert(self, table: str, cols: list[str], keys: list[str], rows: list[tuple]) -> int:
        if not rows:
            return 0
        allc = cols + ["archived_at"]
        upd = [c for c in allc if c not in keys]
        ph = ", ".join(["%s"] * len(allc))
        qc = ", ".join(_quote(c, self.dialect) for c in allc)
        if self.dialect == "mysql":
            sql = (f"INSERT INTO {table} ({qc}) VALUES ({ph}) ON DUPLICATE KEY UPDATE "
                   + ", ".join(f"{_quote(c, 'mysql')}=VALUES({_quote(c, 'mysql')})" for c in upd))
        else:
            sql = (f"INSERT INTO {table} ({qc}) VALUES ({ph}) ON CONFLICT ({', '.join(keys)}) DO UPDATE SET "
                   + ", ".join(f"{c}=excluded.{c}" for c in upd))
        now = int(time.time())
        cur = self.conn.cursor()
        try:
            cur.executemany(self._q(sql), [tuple(r) + (now,) for r in rows])
        finally:
            cur.close()
        return len(rows)

    # ---- 대조
    def day_stats(self, dates: list[str]) -> dict[str, dict[str, int]]:
        return _day_stats(lambda sql, p: self.query(sql, p), dates, "%s")

    def archive_log(self) -> dict[str, dict[str, Any]]:
        cols = ["date", "status", "bars", "attempts", "finished_at", "hot_purged_at", "message"]
        return {str(r[0]): dict(zip(cols, r)) for r in self.query(f"SELECT {', '.join(_quote(c, self.dialect) for c in cols)} FROM archive_log")}

    def log_day(self, date: str, status: str, stats: dict[str, int], started: int, message: str = "") -> None:
        prev = self.query("SELECT attempts FROM archive_log WHERE date=%s", (date,))
        attempts = (int(prev[0][0]) + 1) if prev else 1
        row = (date, status, stats.get("bars", 0), stats.get("index_rows", 0), stats.get("gaps", 0), stats.get("prev_close", 0),
               stats.get("bars_volume", 0), stats.get("bars_close_sum", 0), attempts, started, int(time.time()), message[:500])
        cols = ["date", "status", "bars", "index_rows", "gaps", "prev_close", "bars_volume", "bars_close_sum", "attempts",
                "started_at", "finished_at", "message"]
        ph = ", ".join(["%s"] * len(cols))
        if self.dialect == "mysql":
            sql = f"INSERT INTO archive_log ({', '.join(cols)}) VALUES ({ph}) ON DUPLICATE KEY UPDATE " + \
                  ", ".join(f"{c}=VALUES({c})" for c in cols if c != "date")
        else:
            sql = f"INSERT INTO archive_log ({', '.join(cols)}) VALUES ({ph}) ON CONFLICT (date) DO UPDATE SET " + \
                  ", ".join(f"{c}=excluded.{c}" for c in cols if c != "date")
        self.execute(sql, row)

    def mark_purged(self, date: str) -> None:
        self.execute("UPDATE archive_log SET hot_purged_at=%s WHERE date=%s", (int(time.time()), date))


def _quote(c: str, dialect: str) -> str:
    return f"`{c}`" if dialect == "mysql" else c


def _day_stats(q: Callable[[str, tuple], list[tuple]], dates: list[str], ph: str) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {d: {"bars": 0, "bars_volume": 0, "bars_close_sum": 0, "index_rows": 0, "gaps": 0, "prev_close": 0}
                                      for d in dates}
    if not dates:
        return out
    inn = ", ".join([ph] * len(dates))
    p = tuple(dates)
    for d, n, v, c in q(f"SELECT date, COUNT(*), COALESCE(SUM(volume),0), COALESCE(SUM(c),0) FROM bars_1m WHERE date IN ({inn}) GROUP BY date", p):
        out[str(d)].update(bars=int(n), bars_volume=int(v), bars_close_sum=int(c))
    for d, n in q(f"SELECT date, COUNT(*) FROM index_1m WHERE date IN ({inn}) GROUP BY date", p):
        out[str(d)]["index_rows"] = int(n)
    for d, n in q(f"SELECT date, COUNT(*) FROM (SELECT DISTINCT date, COALESCE(symbol,''), start_m, end_m, kind FROM feed_gaps "
                  f"WHERE date IN ({inn})) g GROUP BY date", p):
        out[str(d)]["gaps"] = int(n)
    for d, n in q(f"SELECT date, COUNT(*) FROM prev_close WHERE date IN ({inn}) GROUP BY date", p):
        out[str(d)]["prev_close"] = int(n)
    return out


def hot_day_stats(db: Database, dates: list[str]) -> dict[str, dict[str, int]]:
    return _day_stats(lambda sql, p: db.rows(sql, p), dates, "?")


def split_sql(text: str) -> list[str]:
    body = "\n".join(ln for ln in text.splitlines() if not ln.strip().startswith("--"))
    return [s.strip() for s in body.split(";") if s.strip()]


def mysql_to_sqlite(stmt: str) -> str:
    """시험용 모의 NAS: 이 저장소의 MySQL DDL 만 대상으로 하는 단순 변환(엔진·문자셋 절, 보조 KEY 줄 제거)."""
    s = re.sub(r"\)\s*ENGINE=.*$", ")", stmt, flags=re.S)
    s = re.sub(r",\s*KEY\s+\w+\s*\([^)]*\)", "", s)
    return s


def check_mysql56(sql: str) -> list[str]:
    """MySQL 5.6 에서 안 되는 구문과 767바이트를 넘는 키를 찾는다(정적 검사)."""
    code = ";\n".join(split_sql(sql))  # 주석 제외
    bad = [p for p in FORBIDDEN_MYSQL56 if re.search(p, code, flags=re.I)]
    for stmt in split_sql(sql):
        m = re.match(r"CREATE TABLE IF NOT EXISTS (\w+)\s*\((.*)\)", stmt, flags=re.S)
        if not m:
            continue
        cols: dict[str, int] = {}
        for ln in m.group(2).splitlines():
            cm = re.match(r"\s*(\w+)\s+(VARCHAR|CHAR)\((\d+)\)", ln, flags=re.I)
            if cm:
                cols[cm.group(1)] = int(cm.group(3)) * 4
            else:
                tm = re.match(r"\s*(\w+)\s+(DATE|SMALLINT|INT|BIGINT|DOUBLE)\b", ln, flags=re.I)
                if tm:
                    cols[tm.group(1)] = {"DATE": 3, "SMALLINT": 2, "INT": 4, "BIGINT": 8, "DOUBLE": 8}[tm.group(2).upper()]
        for km in re.finditer(r"(?:PRIMARY KEY|KEY \w+)\s*\(([^)]*)\)", m.group(2)):
            total = sum(cols.get(c.strip().strip("`"), 0) for c in km.group(1).split(","))
            for c in km.group(1).split(","):
                if cols.get(c.strip().strip("`"), 0) > 767:
                    bad.append(f"{m.group(1)}.{c.strip()} 키 열 767바이트 초과")
            if total > 3072:
                bad.append(f"{m.group(1)} 키 합계 {total}바이트 > 3072")
    return bad


# ====================================================================== 이관
def _hot_rows(db: Database, table: str, cols: list[str], where: str = "", params: tuple = ()) -> list[tuple]:
    sel = ", ".join("COALESCE(symbol,'')" if (table == "feed_gaps" and c == "symbol") else c for c in cols)
    rows = db.rows(f"SELECT {sel} FROM {table} {where}", params)
    if table == "feed_gaps":  # NAS 키(date,symbol,start_m,end_m,kind) 기준 중복 제거
        seen, out = set(), []
        for r in rows:
            k = (r[0], r[1], r[2], r[3], r[4])
            if k not in seen:
                seen.add(k)
                out.append(r)
        return out
    return rows


def archive_to_nas(db: Database, nas: NasStore, *, today: str, retention_days: int, include_today: bool = True,
                   batch_rows: int = 1000, purge: bool = True, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    t0 = time.time()
    say = progress or (lambda _m: None)
    res: dict[str, Any] = {"migrated": nas.migrate(), "reference": {}, "days": [], "purged": [], "kept_unverified": [], "errors": []}
    # 1) 기준 정보(작은 표)는 매번 전체 UPSERT
    for t, (cols, keys) in REF_TABLES.items():
        rows = _hot_rows(db, t, cols)
        for i in range(0, len(rows), batch_rows):
            nas.upsert(t, cols, keys, rows[i:i + batch_rows])
        nas.commit()
        res["reference"][t] = len(rows)
    # 2) 일자별 대상: OVH에 시세가 남은 거래일(오늘은 include_today 일 때만)
    dates = sorted({r[0] for r in db.rows("SELECT DISTINCT date FROM bars_1m")} | {r[0] for r in db.rows("SELECT DISTINCT date FROM index_1m")}
                   | {r[0] for r in db.rows("SELECT DISTINCT date FROM feed_gaps")})
    dates = [d for d in dates if d < today or (include_today and d == today)]
    hot = hot_day_stats(db, dates)
    cold = nas.day_stats(dates)
    for d in dates:
        st = {"date": d, "hot": hot[d]}
        if hot[d] == cold[d]:
            st["action"] = "이미 일치(건너뜀)"
            res["days"].append(st)
            continue
        started = int(time.time())
        try:
            n = 0
            for t, (cols, keys) in DAY_TABLES.items():
                rows = _hot_rows(db, t, cols, "WHERE date=?", (d,))
                for i in range(0, len(rows), batch_rows):
                    n += nas.upsert(t, cols, keys, rows[i:i + batch_rows])
            nas.commit()
            after = nas.day_stats([d])[d]
            ok = after == hot[d]
            nas.log_day(d, "verified" if ok else "mismatch", after, started,
                        "" if ok else f"대조 불일치 hot={hot[d]} nas={after}")
            nas.commit()
            cold[d] = after
            st.update(action="이관", rows=n, nas=after, verified=ok)
            say(f"{d}: {n}행 이관, 대조 {'일치' if ok else '불일치'}")
        except Exception as e:  # noqa: BLE001 — 한 날 실패는 기록하고 다음 실행에서 이어감
            nas.rollback()
            msg = REDACTOR.text(f"{type(e).__name__}: {e}")[:300]
            st.update(action="실패", error=msg)
            res["errors"].append({"date": d, "error": msg})
            if _is_connection_error(e):
                res["days"].append(st)
                res["aborted"] = "NAS 연결 끊김: 남은 날은 다음 실행에서 이어서 이관"
                break
        res["days"].append(st)
    # 3) OVH 롤링 삭제: 보관 기간 밖 + 삭제 직전 재대조 일치
    hot_dates = [r[0] for r in db.rows("SELECT date FROM trading_days WHERE date <= ? ORDER BY date", (today,))]
    with_data = set(dates) | {r[0] for r in db.rows("SELECT DISTINCT date FROM bars_1m")}
    keep = [d for d in hot_dates if d in with_data][-retention_days:]
    old = sorted(d for d in with_data if d not in keep and d < today)
    if purge and "aborted" not in res:
        fresh_hot = hot_day_stats(db, old)
        fresh_cold = nas.day_stats(old) if old else {}
        for d in old:
            if fresh_hot[d] == fresh_cold.get(d) and fresh_hot[d]["bars"] + fresh_hot[d]["index_rows"] + fresh_hot[d]["gaps"] > 0:
                with db.tx():
                    for t in ("bars_1m", "index_1m", "feed_gaps", "prev_close"):
                        db.execute(f"DELETE FROM {t} WHERE date=?", (d,))
                nas.mark_purged(d)
                nas.commit()
                res["purged"].append(d)
            else:
                res["kept_unverified"].append({"date": d, "hot": fresh_hot[d], "nas": fresh_cold.get(d)})
    res["retention_days"] = retention_days
    res["hot_dates_kept"] = keep
    res["ok"] = not res["errors"] and all(x.get("verified", True) for x in res["days"])
    res["seconds"] = round(time.time() - t0, 2)
    return res


def _is_connection_error(e: Exception) -> bool:
    name = type(e).__name__
    return isinstance(e, (ConnectionError, OSError)) or name in ("OperationalError", "InterfaceError")
