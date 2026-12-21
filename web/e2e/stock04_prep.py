"""STOCK-04 화면 시험 준비(시험 전용, 운영 코드 아님).

prep <spec> <data_dir> : 시험용 MySQL 5.6(STOCKAPP_TEST_MYSQL56 형식 host:port:user:pw)에 임시 DB 를 만들고
  기존 NAS 스키마(001~003) → 신규 md_ 스키마 적용 → 기준정보 등록 → 가짜 일별 값 몇 건을 넣는다. 토스 1분봉 가짜 자료도 data_dir/toss.db 에 넣는다.
  출력: 임시 DB 이름(JSON 한 줄).
drop <spec> <db> : 임시 DB 삭제.
모든 값은 합성 값이다.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../tests"))

from mysqltemp import ExternalMySQL  # noqa: E402

from stockapp import archive, mdnas  # noqa: E402
from stockapp.live.tossstore import TossStore  # noqa: E402


def prep(spec: str, data_dir: str) -> None:
    m = ExternalMySQL(spec).start()
    con = archive.connect_mysql(archive.nas_config(m.env()))
    nas = archive.NasStore(con, "mysql")
    nas.migrate()
    mdnas.apply(nas)
    mdnas.seed(nas, dry_run=False)
    rows = []
    for i, d in enumerate(["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]):
        rows.append({"series_id": "CMD.WTI", "provider_id": "fred", "trade_date": d, "c": 70.1 + i, "is_final": 1})
        rows.append({"series_id": "RATE.US.UST10Y", "provider_id": "fred", "trade_date": d, "c": 4.1 + i / 100, "is_final": 1})
    mdnas.upsert_daily(nas, rows)
    nas.close()
    ts = TossStore(os.path.join(data_dir, "toss.db"))
    bars = []
    for d in ["2026-12-16", "2026-12-17", "2026-12-18"]:
        for sym in ("005930", "000660"):
            for k in range(30):
                bars.append((d, sym, 900 + k, 100, 101, 99, 100, 10, 1000, "regular", 0))
    ts.write_1m(bars)
    ts.close()
    print(json.dumps({"db": m.db, **{k: v for k, v in m.env().items() if k != "NAS_STOCK_DB_PASSWORD"}}))


def drop(spec: str, db: str) -> None:
    m = ExternalMySQL(spec)
    m.db = db
    m.stop()


if __name__ == "__main__":
    {"prep": prep, "drop": drop}[sys.argv[1]](*sys.argv[2:])
