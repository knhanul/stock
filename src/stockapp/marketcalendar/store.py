"""공식·직접 넣은 일정의 개정판 보관(운영 DB mc_schedule). 규칙으로 계산한 일정은 계산할 때마다 같으므로 기본은 저장하지 않고, 달력이 바뀐 이력만 남긴다.

- 같은 내용은 다시 저장하지 않는다. 날짜·시각·상태가 바뀌면 revision 을 쌓는다(sid 에는 바뀔 수 있는 날짜를 넣지 않는다).
- 공식 목록에서 사라졌다고 취소로 보지 않는다. 취소는 자료에 취소라고 적힌 것만.
- 시점 재현: known_at(없으면 fetched_at)이 기준시각 이하인 마지막 개정판을 먼저 고른 뒤에 날짜 범위로 자른다. 미뤄진 일정이 두 번 보이지 않게.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from .. import mdnas
from ..aistory.events import sha
from ..autocollect.markets import KST
from .kinds import KINDS, TZ

COLS = ["sid", "revision", "type", "title", "components", "note", "symbol", "nominal_date", "local_date", "end_date", "tz", "scheduled_at", "time_precision", "known_at", "fetched_at", "status",
        "confidence", "source", "source_url", "external_uid", "rule_version", "content_hash", "supersedes", "updated_at", "row_hash"]
CONTENT = ("type", "title", "components", "symbol", "local_date", "end_date", "scheduled_at", "status", "confidence")
RANK = {"rule": 0, "seed": 1, "manual": 2}                 # 나머지(공식 페이지 자동 확인)는 3
NAS_BLOCK = ("kis",)                                       # 장기 저장 조건 확인 전: 운영 DB 에만 둔다
SEED = os.path.join(os.path.dirname(__file__), "data", "official.json")


def has_tables(db: Any) -> bool:
    try:
        db.scalar("SELECT COUNT(*) FROM mc_schedule WHERE sid=''")
        return True
    except Exception:  # noqa: BLE001 - 마이그레이션 전
        return False


def item(type_: str, key: str, d: str, *, source: str, fetched_at: int, time: str | None = None, known_at: int | None = None, status: str = "scheduled", title: str | None = None,
         components: Iterable[str] = (), note: str | None = None, symbol: str | None = None, url: str | None = None, uid: str | None = None, confidence: str = "official") -> dict[str, Any]:
    """공식 자료 한 줄 → 저장할 일정. time 이 없으면 종류 표의 확인된 발표 시각, 그것도 없으면 날짜만."""
    k = KINDS[type_]
    dd = date.fromisoformat(d)
    hm = time or k.at
    tz = TZ[k.country]
    at = None
    if hm:
        h, m = map(int, hm.split(":"))
        at = int(datetime(dd.year, dd.month, dd.day, h, m, tzinfo=ZoneInfo(tz)).timestamp())
    return {"sid": f"{type_.upper().replace('_', '-')}-{key}"[:64], "type": type_, "title": title, "components": list(components), "note": note, "symbol": symbol, "nominal_date": None, "local_date": d,
            "end_date": None, "tz": tz, "scheduled_at": at, "time_precision": "minute" if hm else "date", "known_at": known_at, "fetched_at": fetched_at, "status": status, "confidence": confidence,
            "source": source, "source_url": url or k.source_url, "external_uid": uid, "rule_version": None}


def seed_items() -> list[dict[str, Any]]:
    with open(SEED, encoding="utf-8") as f:
        j = json.load(f)

    def ts(d: str) -> int:
        return int(datetime.fromisoformat(d).replace(tzinfo=KST).timestamp())
    chk = ts(j["checked"])
    return [item(x["type"], x["key"], x["date"], source="seed", fetched_at=chk, known_at=ts(x["known"]) if x.get("known") else None if x["date"] < j["checked"] else chk, title=x.get("title"),
                 components=x.get("components", ()), note=x.get("note")) for x in j["items"]]


def content_hash(x: dict[str, Any]) -> str:
    return sha([x.get(k) for k in CONTENT], 40)


def last_revisions(db: Any, sids: list[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for i in range(0, len(sids), 300):
        p = sids[i:i + 300]
        for r in db.query(f"SELECT * FROM mc_schedule WHERE sid IN ({','.join('?' * len(p))}) ORDER BY sid, revision", p):
            out[r["sid"]] = r
    return out


def _brief(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r.get(k) for k in ("local_date", "scheduled_at", "status", "source")}


def upsert(db: Any, items: list[dict[str, Any]], now: int, *, dry_run: bool = False) -> dict[str, Any]:
    """바뀐 것만 새 개정판으로. 더 확실한 근거로 넣은 일정을 덜 확실한 자료가 덮지 못하고 '어긋남'으로 남는다."""
    out: dict[str, Any] = {"new": 0, "changed": 0, "same": 0, "conflicts": [], "changes": []}
    last = last_revisions(db, [x["sid"] for x in items])
    rows = []
    for x in {x["sid"]: x for x in items}.values():
        h, old = content_hash(x), last.get(x["sid"])
        if old is not None:
            if old["content_hash"] == h:
                out["same"] += 1
                continue
            a, b = RANK.get(x["source"], 3), RANK.get(old["source"], 3)
            if (old["local_date"], old["scheduled_at"], old["status"]) != (x["local_date"], x["scheduled_at"], x["status"]) and a != b and "rule" not in (x["source"], old["source"]):
                out["conflicts"].append({"sid": x["sid"], "type": x["type"], "have": _brief(old), "got": _brief(x), "used": "new" if a > b else "old"})
            if a < b:
                out["same"] += 1
                continue
        rev = int(old["revision"]) + 1 if old else 1
        out["changed" if old else "new"] += 1
        if len(out["changes"]) < 50:
            out["changes"].append({"sid": x["sid"], "type": x["type"], "from": _brief(old) if old else None, "to": _brief(x)})
        r = {**x, "revision": rev, "components": json.dumps(x["components"], ensure_ascii=False), "content_hash": h, "supersedes": rev - 1 or None, "updated_at": now,
             "known_at": x["known_at"] if x["known_at"] is not None or old is None else x["fetched_at"], "tz": x.get("tz") or TZ[KINDS[x["type"]].country]}
        r["row_hash"] = sha({k: r.get(k) for k in COLS if k not in ("row_hash", "updated_at")}, 40)
        rows.append([r.get(c) for c in COLS])
    if rows and not dry_run:
        with db.tx():
            db.executemany(f"INSERT INTO mc_schedule ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))})", rows)
    return out


def _view(r: dict[str, Any]) -> dict[str, Any]:
    return {**{k: r[k] for k in COLS if k not in ("row_hash", "content_hash", "updated_at")}, "components": json.loads(r["components"])}


def pick(db: Any, a: str, b: str, *, as_of: int | None, sources_not: tuple[str, ...] = ("rule",)) -> list[dict[str, Any]]:
    """[a, b](현지 날짜)의 일정. as_of 가 있으면 그때 알려져 있던 마지막 개정판만."""
    ph = ",".join("?" * len(sources_not))
    w, p = ("WHERE COALESCE(known_at, fetched_at)<=?", [as_of]) if as_of is not None else ("", [])
    sql = (f"SELECT s.* FROM mc_schedule s JOIN (SELECT sid, MAX(revision) AS rv FROM mc_schedule {w} GROUP BY sid) x ON x.sid=s.sid AND x.rv=s.revision "
           f"WHERE s.local_date<=? AND COALESCE(s.end_date, s.local_date)>=? AND s.source NOT IN ({ph}) ORDER BY s.local_date, s.sid")
    return [_view(r) for r in db.query(sql, [*p, b, a, *sources_not])]


def history(db: Any, sid: str, *, as_of: int | None) -> list[dict[str, Any]]:
    return [_view(r) for r in db.query("SELECT * FROM mc_schedule WHERE sid=? ORDER BY revision", (sid,)) if as_of is None or (r["known_at"] or r["fetched_at"]) <= as_of]


# ------------------------------------------------------------------ NAS 와 맞추기(수집 워커·CLI 만)
def push(db: Any, nas: Any, *, limit: int = 5000) -> dict[str, Any]:
    ph = ",".join("?" * len(NAS_BLOCK))
    rows = db.query(f"SELECT {', '.join(COLS)} FROM mc_schedule WHERE (synced_hash IS NULL OR synced_hash<>row_hash) AND source NOT IN ({ph}) ORDER BY sid, revision LIMIT ?", (*NAS_BLOCK, limit))
    if not rows:
        return {"ok": True, "pushed": 0, "mismatch": 0}
    mdnas.strict_session(nas)
    mdnas.check_lengths("md_schedule_revision", rows)
    mdnas.executemany(nas, mdnas.upsert_sql(nas.dialect, "md_schedule_revision", COLS, ["sid", "revision"], [c for c in COLS if c not in ("sid", "revision")]), [tuple(r[c] for c in COLS) for r in rows], 200)
    nas.commit()
    have: dict[tuple[str, int], str] = {}
    for i in range(0, len(rows), 100):
        part = rows[i:i + 100]
        for s, rv, h in nas.query("SELECT sid, revision, row_hash FROM md_schedule_revision WHERE " + " OR ".join(["(sid=%s AND revision=%s)"] * len(part)), tuple(v for r in part for v in (r["sid"], r["revision"]))):
            have[(str(s), int(rv))] = str(h)
    ok = [r for r in rows if have.get((r["sid"], int(r["revision"]))) == r["row_hash"]]
    db.executemany("UPDATE mc_schedule SET synced_hash=? WHERE sid=? AND revision=? AND row_hash=?", [(r["row_hash"], r["sid"], r["revision"], r["row_hash"]) for r in ok])
    return {"ok": len(ok) == len(rows), "pushed": len(ok), "mismatch": len(rows) - len(ok)}


def pull(db: Any, nas: Any, *, dry_run: bool = True) -> dict[str, Any]:
    """운영 DB 를 잃었을 때 NAS 에서 되살린다. 없는 행만 채운다."""
    have = {(r[0], int(r[1])) for r in db.rows("SELECT sid, revision FROM mc_schedule")}
    rows = [[*(mdnas._norm(v) for v in r), r[-1]] for r in nas.query(f"SELECT {', '.join(COLS)} FROM md_schedule_revision") if (str(r[0]), int(r[1])) not in have]
    if rows and not dry_run:
        db.upsert("mc_schedule", [*COLS, "synced_hash"], ["sid", "revision"], rows, update=[])
    return {"dry_run": dry_run, "missing_local": len(rows)}
