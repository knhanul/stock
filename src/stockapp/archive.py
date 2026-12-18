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


def connect_mysql(cfg: NasConfig, *, connect_timeout: int = 10, read_timeout: int = 600):
    import pymysql

    if not cfg.configured:
        raise RuntimeError("NAS 접속 정보 미설정(NAS_STOCK_DB_HOST·USER·NAME)")
    try:
        return pymysql.connect(host=cfg.host, port=cfg.port, user=cfg.user, password=cfg.password.reveal(), database=cfg.name,
                               charset="utf8mb4", autocommit=False, connect_timeout=connect_timeout, read_timeout=read_timeout, write_timeout=600)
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

    # ---- 월 단위 파티션(MySQL 전용, 시험용 sqlite 에서는 하지 않음)
    def partitions(self, table: str) -> list[str]:
        if self.dialect != "mysql":
            return []
        return [r[0] for r in self.query(
            "SELECT partition_name FROM information_schema.partitions WHERE table_schema=DATABASE() AND table_name=%s "
            "AND partition_name IS NOT NULL ORDER BY partition_ordinal_position", (table,))]

    def partition_by_month(self, table: str, first: str, last: str) -> dict[str, Any]:
        """date 열 기준 월 파티션으로 바꾼다(표 전체를 다시 쓰는 ALTER: 큰 표는 오래 걸리고 그동안 쓰기가 막힌다). 이미 나뉘어 있으면 그대로."""
        if self.dialect != "mysql":
            return {"skipped": "sqlite"}
        have = self.partitions(table)
        if have:
            return {"already": len(have)}
        months = month_starts(first, last)
        parts = [f"PARTITION p{m[:4]}{m[5:7]} VALUES LESS THAN ('{nxt}')" for m, nxt in zip(months, months[1:] + [next_month(months[-1])])]
        parts.append("PARTITION pmax VALUES LESS THAN (MAXVALUE)")
        t0 = time.time()
        self.execute(f"ALTER TABLE {table} PARTITION BY RANGE COLUMNS(date) ({', '.join(parts)})")
        return {"partitions": len(parts), "seconds": round(time.time() - t0, 1)}

    def ensure_month_partitions(self, table: str, upto: str) -> list[str]:
        """upto 가 든 달까지 이름 있는 파티션을 만든다(pmax 를 쪼갬, pmax 가 비어 있으면 바로 끝남). 나뉘지 않은 표는 그대로."""
        have = self.partitions(table)
        named = sorted(p for p in have if p != "pmax")
        if not named or "pmax" not in have:
            return []
        last = f"{named[-1][1:5]}-{named[-1][5:7]}-01"
        want = [m for m in month_starts(next_month(last), upto) if m > last]
        if not want:
            return []
        parts = [f"PARTITION p{m[:4]}{m[5:7]} VALUES LESS THAN ('{next_month(m)}')" for m in want]
        parts.append("PARTITION pmax VALUES LESS THAN (MAXVALUE)")
        self.execute(f"ALTER TABLE {table} REORGANIZE PARTITION pmax INTO ({', '.join(parts)})")
        return [f"p{m[:4]}{m[5:7]}" for m in want]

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


def next_month(d: str) -> str:
    y, m = int(d[:4]), int(d[5:7])
    return f"{y + (m == 12)}-{1 if m == 12 else m + 1:02d}-01"


def month_starts(first: str, last: str) -> list[str]:
    """first 가 든 달부터 last 가 든 달까지 각 달 1일(YYYY-MM-01)."""
    out, m = [], f"{first[:7]}-01"
    while m <= f"{last[:7]}-01":
        out.append(m)
        m = next_month(m)
    return out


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
    try:  # 월 파티션을 쓰는 표면 다음 달 파티션을 미리(나뉘지 않았으면 아무것도 안 함)
        res["partitions_added"] = nas.ensure_month_partitions("toss_bars_1m", next_month(today))
    except Exception as e:  # noqa: BLE001
        res["partitions_error"] = REDACTOR.text(f"{type(e).__name__}: {e}")[:200]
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


# ====================================================================== 확장 이관(토스 분봉·체결강도·추세 기록)
@dataclass(frozen=True)
class ExtraTable:
    """날짜 단위로 NAS에 쌓는 표. src: 'hot'(stockapp.db) | 'toss'(toss.db) | 'quotes'(quotes.db).
    대조값: 그날 건수 + 정수 열 두 개의 합(sums). keep: OVH 보관 거래일 수를 고르는 설정 이름(None 이면 OVH에서 지우지 않음)."""
    name: str
    src: str
    cols: tuple[str, ...]
    keys: tuple[str, ...]
    sums: tuple[str, str]
    keep: str | None


EXTRA_TABLES: tuple[ExtraTable, ...] = (
    ExtraTable("toss_bars_1m", "toss", ("date", "symbol", "t", "o", "h", "l", "c", "volume", "value", "session", "avail"),
               ("date", "symbol", "t"), ("volume", "c"), "toss_keep_1m_days"),
    ExtraTable("toss_bars_5m", "toss", ("date", "symbol", "t", "o", "h", "l", "c", "volume", "value", "bars", "session"),
               ("date", "symbol", "t"), ("volume", "c"), "toss_keep_1m_days"),
    ExtraTable("trade_side_1m", "hot", ("date", "symbol", "m", "buy_vol", "sell_vol", "buy_cnt", "sell_cnt", "buy_value", "sell_value",
                                        "strength", "strength_sec", "complete", "avail"),
               ("date", "symbol", "m"), ("buy_vol", "sell_vol"), "hot_retention_days"),
    # 추세 기록: 라운드마다 남는 시장 국면·테마 순위 흐름. OVH는 추세 엔진이 5일만 두고 스스로 지우므로 여기서는 지우지 않는다.
    ExtraTable("trend_market", "quotes", ("date", "at", "state", "raw", "up30", "above_vwap", "near_high", "mkt_ret30", "n_liquid",
                                          "n_symbols", "bars_asof"), ("date", "at"), ("n_liquid", "n_symbols"), None),
    ExtraTable("trend_theme", "quotes", ("date", "at", "theme_id", "n", "ret30", "avg2", "up30", "above_vwap", "value30", "rank"),
               ("date", "at", "theme_id"), ("n", "rank"), None),
)


class SqliteSource:
    """원천 SQLite 파일 읽기(읽기 전용 연결) + 지우기(쓰기 연결, 짧은 트랜잭션 여러 번). 수집기와 같은 파일을 쓰므로 잠금을 짧게."""

    def __init__(self, path: str, *, busy_s: float = 30.0) -> None:
        self.path = path
        self.busy_s = busy_s
        self._ro = None

    def exists(self) -> bool:
        return os.path.exists(self.path)

    def ro(self):
        import sqlite3

        if self._ro is None:
            self._ro = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=self.busy_s, check_same_thread=False)
        return self._ro

    def has_table(self, t: str) -> bool:
        return bool(self.ro().execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone())

    def rows(self, sql: str, params: tuple = ()) -> list[tuple]:
        return self.ro().execute(sql, params).fetchall()

    def iter_rows(self, sql: str, params: tuple, size: int) -> Iterable[list[tuple]]:
        cur = self.ro().execute(sql, params)
        while True:
            chunk = cur.fetchmany(size)
            if not chunk:
                return
            yield chunk

    def delete_day(self, table: str, date: str, *, chunk: int = 20000, pause_s: float = 0.05) -> int:
        """한 날을 rowid 묶음이 아닌 symbol 순서 묶음으로 나눠 지운다(트랜잭션당 최대 chunk 행)."""
        import sqlite3

        con = sqlite3.connect(self.path, timeout=self.busy_s, isolation_level=None)
        n = 0
        try:
            syms = [r[0] for r in con.execute(f"SELECT DISTINCT symbol FROM {table} WHERE date=? ORDER BY symbol", (date,))]
            batch: list[str] = []
            cnt = 0
            per = {s: c for s, c in con.execute(f"SELECT symbol, COUNT(*) FROM {table} WHERE date=? GROUP BY symbol", (date,))}

            def flush(b: list[str]) -> int:
                if not b:
                    return 0
                con.execute("BEGIN IMMEDIATE")
                try:
                    k = con.execute(f"DELETE FROM {table} WHERE date=? AND symbol IN ({','.join('?' * len(b))})", (date, *b)).rowcount
                    con.execute("COMMIT")
                except Exception:
                    con.execute("ROLLBACK")
                    raise
                time.sleep(pause_s)
                return k

            for s in syms:
                batch.append(s)
                cnt += per.get(s, 0)
                if cnt >= chunk or len(batch) >= 500:
                    n += flush(batch)
                    batch, cnt = [], 0
            n += flush(batch)
        finally:
            con.close()
        return n

    def close(self) -> None:
        if self._ro is not None:
            self._ro.close()
            self._ro = None


class HotSource:
    """stockapp.db(Database) 를 같은 모양으로 읽고 지운다."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def exists(self) -> bool:
        return True

    def has_table(self, t: str) -> bool:
        return bool(self.db.rows("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,))) if self.db.backend == "sqlite" else True

    def rows(self, sql: str, params: tuple = ()) -> list[tuple]:
        return self.db.rows(sql, params)

    def iter_rows(self, sql: str, params: tuple, size: int) -> Iterable[list[tuple]]:
        rows = self.db.rows(sql, params)
        for i in range(0, len(rows), size):
            yield rows[i:i + size]

    def delete_day(self, table: str, date: str, **_kw: Any) -> int:
        with self.db.tx():
            return self.db.execute(f"DELETE FROM {table} WHERE date=?", (date,))

    def close(self) -> None:
        pass


def _extra_stats(q: Callable[[str, tuple], list[tuple]], t: ExtraTable, dates: list[str], ph: str) -> dict[str, tuple[int, int, int]]:
    out = {d: (0, 0, 0) for d in dates}
    if not dates:
        return out
    a, b = t.sums
    qa, qb = (f"`{a}`", f"`{b}`") if ph == "%s" else (f'"{a}"', f'"{b}"')
    inn = ", ".join([ph] * len(dates))
    for d, n, sa, sb in q(f"SELECT date, COUNT(*), COALESCE(SUM({qa}),0), COALESCE(SUM({qb}),0) FROM {t.name} WHERE date IN ({inn}) GROUP BY date",
                          tuple(dates)):
        out[str(d)] = (int(n), int(sa), int(sb))
    return out


def archive_extra(sources: Mapping[str, Any], nas: NasStore, *, today: str, include_today: bool, trading_days: list[str],
                  keep_days: Mapping[str, int], batch_rows: int = 4000, purge: bool = True, max_seconds: float | None = None,
                  pause_s: float = 0.0, only: Iterable[str] | None = None, progress: Callable[[str], None] | None = None,
                  max_purge_days: int = 3, date_range: tuple[str, str] | None = None) -> dict[str, Any]:
    """확장 표를 날짜 단위로 NAS에 UPSERT → 대조 → (보관 기간 밖 + 재대조 일치) OVH 삭제.
    max_seconds 를 넘기면 남은 날은 다음 실행으로 넘긴다(초기 적재를 여러 번에 나눠도 같은 결과)."""
    t0 = time.time()
    say = progress or (lambda _m: None)
    res: dict[str, Any] = {"tables": {}, "errors": []}
    want = set(only) if only else None
    # 거래일 달력: 넘겨받은 거래일 ∪ 모든 확장 표에 실제로 있는 날짜(표마다 따로 세면 5분봉처럼 날이 적은 표의 보관 기간이 틀어진다)
    seen: set[str] = set(trading_days)
    for t in EXTRA_TABLES:
        src = sources.get(t.src)
        if src is not None and src.exists() and src.has_table(t.name):
            seen |= {str(r[0]) for r in src.rows(f"SELECT DISTINCT date FROM {t.name}")}
    calendar = sorted(seen)
    for t in EXTRA_TABLES:
        if want is not None and t.name not in want:
            continue
        src = sources.get(t.src)
        tr: dict[str, Any] = {"days": [], "purged": [], "kept_unverified": []}
        res["tables"][t.name] = tr
        if src is None or not src.exists() or not src.has_table(t.name):
            tr["skipped"] = "원천 없음"
            continue
        dates = sorted(str(r[0]) for r in src.rows(f"SELECT DISTINCT date FROM {t.name}"))
        dates = [d for d in dates if d < today or (include_today and d == today)]
        if date_range is not None:  # 3년 백필: 받기가 끝난 구간만(받는 중인 구간은 보내지 않음)
            dates = [d for d in dates if date_range[0] <= d <= date_range[1]]
        hot = _extra_stats(src.rows, t, dates, "?")
        cold = _extra_stats(nas.query, t, dates, "%s")
        cols, keys = list(t.cols), list(t.keys)
        sel = ", ".join(f'"{c}"' for c in cols)
        for d in dates:
            if hot[d] == cold[d]:
                continue
            if max_seconds is not None and time.time() - t0 > max_seconds:
                res["deferred"] = "시간 한도: 남은 날은 다음 실행에서 이어서"
                break
            started = time.time()
            try:
                n = 0
                for chunk in src.iter_rows(f"SELECT {sel} FROM {t.name} WHERE date=?", (d,), batch_rows):
                    n += nas.upsert(t.name, cols, keys, chunk)
                    if pause_s:
                        time.sleep(pause_s)
                nas.commit()
                after = _extra_stats(nas.query, t, [d], "%s")[d]
                fresh = _extra_stats(src.rows, t, [d], "?")[d]  # 보내는 동안 원천이 바뀌었을 수 있다(백필·장후 NXT)
                ok = after == fresh
                _log_table_day(nas, d, t.name, "verified" if ok else "mismatch", after, "" if ok else f"hot={fresh} nas={after}")
                nas.commit()
                cold[d], hot[d] = after, fresh
                tr["days"].append({"date": d, "rows": n, "verified": ok, "seconds": round(time.time() - started, 1)})
                say(f"{t.name} {d}: {n}행, 대조 {'일치' if ok else '불일치'} ({time.time() - started:.1f}초)")
            except Exception as e:  # noqa: BLE001
                nas.rollback()
                msg = REDACTOR.text(f"{type(e).__name__}: {e}")[:300]
                res["errors"].append({"table": t.name, "date": d, "error": msg})
                if _is_connection_error(e):
                    res["aborted"] = "NAS 연결 끊김: 남은 날은 다음 실행에서 이어서"
                    return _finish(res, t0)
        if "deferred" in res:
            break
        # OVH 보관 기간: 최근 keep 거래일(오늘 포함)만 남기고, 그 밖은 '삭제 직전 재대조'가 NAS와 같을 때만 지운다
        if purge and t.keep:
            keep = max(1, int(keep_days.get(t.keep, 30)))
            window = [d for d in calendar if d <= today][-keep:]
            first = window[0] if window else today
            old = [d for d in dates if d < first][:max(0, max_purge_days)]  # 한 번에 지우는 날 수 상한(달력 오류로 한꺼번에 지우지 않게)
            if old:
                fh = _extra_stats(src.rows, t, old, "?")
                fc = _extra_stats(nas.query, t, old, "%s")
                for d in old:
                    if fh[d] == fc[d] and fh[d][0] > 0:
                        k = src.delete_day(t.name, d)
                        nas.execute("UPDATE archive_table_log SET hot_purged_at=%s WHERE date=%s AND tbl=%s", (int(time.time()), d, t.name))
                        nas.commit()
                        tr["purged"].append({"date": d, "rows": k})
                        say(f"{t.name} {d}: OVH에서 {k}행 삭제(NAS 대조 일치)")
                    else:
                        tr["kept_unverified"].append({"date": d, "hot": fh[d], "nas": fc[d]})
            tr["keep_from"] = first
    return _finish(res, t0)


def _finish(res: dict[str, Any], t0: float) -> dict[str, Any]:
    days = [x for tr in res["tables"].values() for x in tr.get("days", [])]
    res["ok"] = not res["errors"] and all(x["verified"] for x in days) and "aborted" not in res
    res["seconds"] = round(time.time() - t0, 1)
    return res


def _log_table_day(nas: NasStore, date: str, tbl: str, status: str, st: tuple[int, int, int], message: str) -> None:
    prev = nas.query("SELECT attempts FROM archive_table_log WHERE date=%s AND tbl=%s", (date, tbl))
    attempts = (int(prev[0][0]) + 1) if prev else 1
    cols = ["date", "tbl", "status", "rows_n", "sum_a", "sum_b", "attempts", "finished_at", "message"]
    row = (date, tbl, status, st[0], st[1], st[2], attempts, int(time.time()), message[:500])
    ph = ", ".join(["%s"] * len(cols))
    if nas.dialect == "mysql":
        sql = f"INSERT INTO archive_table_log ({', '.join(cols)}) VALUES ({ph}) ON DUPLICATE KEY UPDATE " + \
              ", ".join(f"{c}=VALUES({c})" for c in cols if c not in ("date", "tbl"))
    else:
        sql = f"INSERT INTO archive_table_log ({', '.join(cols)}) VALUES ({ph}) ON CONFLICT (date, tbl) DO UPDATE SET " + \
              ", ".join(f"{c}=excluded.{c}" for c in cols if c not in ("date", "tbl"))
    nas.execute(sql, row)
