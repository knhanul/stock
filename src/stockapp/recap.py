"""내 기록(D-187): 날짜별로 관찰 변화·가상 실험·한 줄 메모를 모아 보여 준다.

- 이미 저장된 기록만 읽는다: 조건을 다시 계산하지 않고, 새 알림을 만들지 않는다.
- 관찰과 실험은 이 서비스가 함께 쓰는 목록이고, 메모만 회원별로 따로 둔다(owner).
"""

from __future__ import annotations

import json
import time
from datetime import date as _date
from typing import Any

from .repo import Repo
from .timeutil import kst

NOTE_MAX = 200
DAYS_MAX = 60


def _name(repo: Repo, symbol: str) -> str:
    return (repo.symbols().get(symbol) or {}).get("name") or symbol


def view(repo: Repo, owner: str, days: int = 20) -> dict[str, Any]:
    """기록이 있는 날을 최근부터 최대 days 일."""
    days = max(1, min(int(days), DAYS_MAX))
    names = {r["strategy_id"]: r["name"] for r in repo.db.query("SELECT strategy_id, name FROM strategies")}
    out: dict[str, dict[str, Any]] = {}

    def at(d: str) -> dict[str, Any]:
        return out.setdefault(d, {"date": d, "note": None, "watches": [], "alerts": [], "experiments": []})

    for r in repo.db.query("SELECT date, body FROM day_notes WHERE owner=? ORDER BY date DESC LIMIT ?", (owner, days)):
        at(r["date"])["note"] = r["body"]
    for r in repo.db.query("SELECT watch_id, symbol, strategy_id, date, active FROM watchlist ORDER BY watch_id DESC LIMIT 300"):
        at(r["date"])["watches"].append({"watch_id": r["watch_id"], "symbol": r["symbol"], "name": _name(repo, r["symbol"]),
                                         "strategy_name": names.get(r["strategy_id"], r["strategy_id"]), "active": bool(r["active"])})
    for r in repo.db.query("SELECT a.ts, a.state, w.watch_id, w.symbol, w.strategy_id, w.version FROM alerts a JOIN watchlist w ON w.watch_id=a.watch_id "
                           "WHERE a.state IN ('충족','무효') ORDER BY a.ts DESC LIMIT 500"):
        t = kst(r["ts"])
        at(t[:10])["alerts"].append({"t": t[11:16], "state": r["state"], "watch_id": r["watch_id"], "symbol": r["symbol"], "strategy_id": r["strategy_id"], "version": r["version"],
                                     "name": _name(repo, r["symbol"]), "strategy_name": names.get(r["strategy_id"], r["strategy_id"])})
    exps = []
    for r in repo.db.query("SELECT exp_id, created_at, params, result FROM experiments ORDER BY exp_id DESC LIMIT 100"):
        p, res = json.loads(r["params"]), json.loads(r["result"])
        s = res.get("summary") or {}
        x = {"exp_id": r["exp_id"], "symbol": p.get("symbol"), "name": _name(repo, p.get("symbol") or ""),
             "strategy_id": p.get("strategy_id"), "strategy_name": names.get(p.get("strategy_id"), p.get("strategy_id")), "version": p.get("version"),
             "date_from": p.get("date_from"), "date_to": p.get("date_to"), "trades": s.get("trades") or 0, "total_net": s.get("total_net")}
        exps.append(x)
        at(kst(r["created_at"])[:10])["experiments"].append(x)
    return {"days": sorted(out.values(), key=lambda d: d["date"], reverse=True)[:days], "strategies": by_strategy(exps), "note_max": NOTE_MAX,
            "basis": "관찰은 등록한 날, 충족·무효는 그 변화가 일어난 날, 가상 실험은 실행한 날에 모읍니다"}


def by_strategy(exps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """기법별 가상 실험 모음. 같은 조건(종목·기간·버전)을 여러 번 실행했으면 가장 최근 것만 센다. 거래당 금액이 실험마다 다를 수 있어 손익은 더하지 않는다."""
    seen: set[tuple] = set()
    rows: dict[tuple, dict[str, Any]] = {}
    for x in exps:                                    # 최근 것부터
        k = (x["strategy_id"], x["version"], x["symbol"], x["date_from"], x["date_to"])
        if k in seen:
            continue
        seen.add(k)
        r = rows.setdefault((x["strategy_id"], x["version"]), {"strategy_id": x["strategy_id"], "strategy_name": x["strategy_name"], "version": x["version"],
                                                            "experiments": 0, "trades": 0, "plus": 0, "minus": 0, "no_trade": 0})
        r["experiments"] += 1
        r["trades"] += x["trades"]
        r["no_trade" if not x["trades"] or x["total_net"] is None else "plus" if x["total_net"] > 0 else "minus"] += 1
    return sorted(rows.values(), key=lambda r: (-r["trades"], str(r["strategy_name"])))


def save_note(repo: Repo, owner: str, date: str, body: str) -> dict[str, Any]:
    """하루 한 줄. 비우면 그 날의 메모를 지운다."""
    d = _date.fromisoformat(date).isoformat()
    text = " ".join(str(body or "").split())
    if len(text) > NOTE_MAX:
        raise ValueError(f"메모는 {NOTE_MAX}자까지 쓸 수 있습니다")
    if text:
        repo.db.upsert("day_notes", ["owner", "date", "body", "updated_at"], ["owner", "date"], [(owner, d, text, int(time.time()))])
    else:
        repo.db.execute("DELETE FROM day_notes WHERE owner=? AND date=?", (owner, d))
    return {"date": d, "note": text or None}
