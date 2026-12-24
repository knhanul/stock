"""관찰 목록(watchlist) 읽기 규칙 한 곳(D-173). 화면·알림 판정·실시간 구독이 같은 목록을 쓴다.

- 관찰은 등록한 날부터 해제할 때까지 이어진다(carry=True). 등록일보다 앞선 날짜 화면에는 나오지 않는다.
- 같은 종목·기법·버전을 여러 날 등록했으면 가장 최근 등록 하나만 쓴다(행은 지우지 않는다).
- carry=False(STOCKAPP_WATCH_CARRY=0)면 예전처럼 등록한 날짜에만 보이고 구독도 그날 것만 한다.
"""

from __future__ import annotations

from typing import Any


def active(db, date: str, *, carry: bool = True, symbol: str | None = None) -> list[dict[str, Any]]:
    """그 날짜에 보이는 관찰(등록 순)."""
    sql = f"SELECT * FROM watchlist WHERE active=1 AND date{'<=' if carry else '='}?"
    args: list[Any] = [date]
    if symbol is not None:
        sql, args = sql + " AND symbol=?", [*args, symbol]
    last: dict[tuple, dict[str, Any]] = {}
    for w in db.query(sql + " ORDER BY date, watch_id", args):
        last[(w["symbol"], w["strategy_id"], w["version"])] = w
    return sorted(last.values(), key=lambda w: w["watch_id"])


def symbols(db, date: str, *, carry: bool = True) -> list[str]:
    return list(dict.fromkeys(w["symbol"] for w in active(db, date, carry=carry)))
