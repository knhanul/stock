"""사건·조사 결과·이야기를 NAS 로 옮기기(운영 DB st_* → NAS md_*). CLI·수집 워커만 부른다(웹은 NAS 에 쓰지 않음).

바뀐 행만 UPSERT 하고 다시 읽어 행 해시가 같을 때만 '옮김'으로 표시한다. 운영 DB 사본은 지우지 않는다(작은 글 자료, 화면이 NAS 없이 읽음).
pull 은 운영 DB 를 잃었을 때 NAS 에서 되살리는 용도: 없는 행만 채우고 있는 행은 덮어쓰지 않는다.
"""

from __future__ import annotations

from typing import Any

from .. import mdnas
from .events import TABLES


def pending(db: Any) -> dict[str, int]:
    return {t: int(db.scalar(f"SELECT COUNT(*) FROM st_{t} WHERE synced_hash IS NULL OR synced_hash<>row_hash")) for t in TABLES}


def _keys(nas: Any, table: str, pk: list[str], keys: list[tuple]) -> dict[tuple, str]:
    out = {}
    for i in range(0, len(keys), 100):
        part = keys[i:i + 100]
        rows = nas.query(f"SELECT {', '.join(pk)}, row_hash FROM md_{table} WHERE " + " OR ".join(["(" + " AND ".join(f"{c}=%s" for c in pk) + ")"] * len(part)), tuple(x for k in part for x in k))
        out.update({tuple(str(mdnas._norm(v)) for v in r[:-1]): str(r[-1]) for r in rows})
    return out


def push(db: Any, nas: Any, *, limit: int = 5000) -> dict[str, Any]:
    mdnas.strict_session(nas)
    done, bad = {}, {}
    for t, (cols, pk) in TABLES.items():
        rows = db.query(f"SELECT {', '.join(cols)} FROM st_{t} WHERE synced_hash IS NULL OR synced_hash<>row_hash ORDER BY updated_at LIMIT ?", (limit,))
        if not rows:
            continue
        mdnas.executemany(nas, mdnas.upsert_sql(nas.dialect, f"md_{t}", cols, pk, [c for c in cols if c not in pk]), [tuple(r[c] for c in cols) for r in rows], 200)
        nas.commit()
        have = _keys(nas, t, pk, [tuple(r[k] for k in pk) for r in rows])
        ok = [r for r in rows if have.get(tuple(str(r[k]) for k in pk)) == r["row_hash"]]
        db.executemany(f"UPDATE st_{t} SET synced_hash=? WHERE row_hash=? AND " + " AND ".join(f"{k}=?" for k in pk), [(r["row_hash"], r["row_hash"], *(r[k] for k in pk)) for r in ok])
        done[t] = len(ok)
        if len(ok) != len(rows):
            bad[t] = len(rows) - len(ok)
    return {"ok": not bad, "pushed": done, "mismatch": bad}


def pull(db: Any, nas: Any, *, dry_run: bool = True) -> dict[str, Any]:
    out = {}
    for t, (cols, pk) in TABLES.items():
        have = {tuple(str(v) for v in r) for r in db.rows(f"SELECT {', '.join(pk)} FROM st_{t}")}
        keys = [k for r in nas.query(f"SELECT {', '.join(pk)} FROM md_{t}") if (k := tuple(str(mdnas._norm(v)) for v in r)) not in have]
        out[t] = len(keys)
        for i in range(0, 0 if dry_run else len(keys), 100):
            part = keys[i:i + 100]
            rows = nas.query(f"SELECT {', '.join(cols)} FROM md_{t} WHERE " + " OR ".join(["(" + " AND ".join(f"{c}=%s" for c in pk) + ")"] * len(part)), tuple(x for k in part for x in k))
            db.upsert(f"st_{t}", [*cols, "synced_hash"], pk, [[*(mdnas._norm(v) for v in r), r[-1]] for r in rows], update=[])
    return {"dry_run": dry_run, "missing_local": out}
