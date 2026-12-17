"""7차: 기법 연구소. 조건 편집·조합 검증·저장·새 버전·이전 버전 복원·비교. 충돌·미지원·단위 불일치 전략은 실행을 차단한다.

- 버전은 바꾸지 않는다(불변). 수정하면 새 버전, 복원하면 옛 내용을 복사한 새 버전(parent_version 기록).
- 기본 제공 기법(12개 + ORB 사례)은 builtin:<key> 전략으로 미리 넣는다.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from .engine.conditions import analyze, describe_leaf, leaves, spec_hash
from .engine.library import ORB_STORY, TECHNIQUES
from .repo import Repo

RUNNABLE = {"valid"}


class Blocked(Exception):
    def __init__(self, analysis: dict[str, Any]) -> None:
        super().__init__(analysis["label"])
        self.analysis = analysis


def _clean_spec(spec: dict[str, Any]) -> dict[str, Any]:
    keep = {k: spec[k] for k in ("name", "description", "root", "exit", "experimental", "level", "theme") if k in spec}
    keep.setdefault("experimental", True)
    return keep


def seed_builtins(repo: Repo) -> int:
    n = 0
    for t in TECHNIQUES + [ORB_STORY]:
        sid = f"builtin:{t['key']}"
        if repo.db.one("SELECT 1 AS x FROM strategies WHERE strategy_id=?", (sid,)):
            continue
        create(repo, t["name"], _clean_spec(t), strategy_id=sid, note="기본 제공(실험용 설정)")
        n += 1
    return n


def create(repo: Repo, name: str, spec: dict[str, Any], *, strategy_id: str | None = None, note: str = "") -> dict[str, Any]:
    sid = strategy_id or "user:" + re.sub(r"[^0-9A-Za-z가-힣_-]", "_", name)[:30] + f"-{int(time.time() * 1000) % 10_000_000}"
    with repo.db.tx():
        repo.db.execute("INSERT INTO strategies VALUES (?,?,?)", (sid, name, int(time.time())))
        v = _insert_version(repo, sid, spec, None, note or "새 전략")
    return {"strategy_id": sid, "version": v}


def _insert_version(repo: Repo, sid: str, spec: dict[str, Any], parent: int | None, note: str) -> int:
    spec = _clean_spec(spec)
    an = analyze(spec)
    v = int(repo.db.scalar("SELECT COALESCE(MAX(version),0)+1 FROM strategy_versions WHERE strategy_id=?", (sid,)))
    repo.db.execute("INSERT INTO strategy_versions VALUES (?,?,?,?,?,?,?,?,?)",
                    (sid, v, json.dumps(spec, ensure_ascii=False, sort_keys=True), spec_hash(spec), parent, note,
                     an["status"], json.dumps(an, ensure_ascii=False), int(time.time())))
    return v


def save_version(repo: Repo, sid: str, spec: dict[str, Any], *, base_version: int, note: str = "") -> dict[str, Any]:
    """새 버전 저장. base_version이 최신이 아니면 충돌(다른 창에서 먼저 저장)로 거부한다."""
    with repo.db.tx():
        latest = latest_version(repo, sid)
        if latest != base_version:
            return {"ok": False, "reason": f"동시 편집 충돌: 기준 버전 {base_version}, 최신 버전 {latest}. 새로고침 후 다시 저장"}
        cur = get(repo, sid, latest)
        if spec_hash(_clean_spec(spec)) == cur["spec_hash"]:
            return {"ok": True, "version": latest, "unchanged": True}
        v = _insert_version(repo, sid, spec, base_version, note or "수정")
    return {"ok": True, "version": v, "analysis": get(repo, sid, v)["analysis"]}


def restore(repo: Repo, sid: str, version: int) -> dict[str, Any]:
    old = get(repo, sid, version)
    with repo.db.tx():
        v = _insert_version(repo, sid, old["spec"], version, f"버전 {version} 복원")
    return {"ok": True, "version": v, "restored_from": version}


def latest_version(repo: Repo, sid: str) -> int:
    v = repo.db.scalar("SELECT MAX(version) FROM strategy_versions WHERE strategy_id=?", (sid,))
    if v is None:
        raise KeyError(sid)
    return int(v)


def get(repo: Repo, sid: str, version: int | None = None) -> dict[str, Any]:
    version = version or latest_version(repo, sid)
    r = repo.db.one("SELECT * FROM strategy_versions WHERE strategy_id=? AND version=?", (sid, version))
    if not r:
        raise KeyError(f"{sid} v{version}")
    name = repo.db.scalar("SELECT name FROM strategies WHERE strategy_id=?", (sid,))
    spec = json.loads(r["spec"])
    an = json.loads(r["analysis"])
    return {"strategy_id": sid, "name": name, "version": int(r["version"]), "spec": spec, "spec_hash": r["spec_hash"],
            "parent_version": r["parent_version"], "note": r["note"], "status": r["status"], "analysis": an,
            "runnable": r["status"] in RUNNABLE, "created_at": r["created_at"],
            "conditions": [{"id": lf["id"], "text": describe_leaf(lf)} for lf in leaves(spec["root"])]}


def runnable(repo: Repo, sid: str, version: int | None = None) -> dict[str, Any]:
    s = get(repo, sid, version)
    if not s["runnable"]:
        raise Blocked(s["analysis"])
    return s


def list_all(repo: Repo) -> list[dict[str, Any]]:
    rows = repo.db.query("SELECT s.strategy_id, s.name, MAX(v.version) AS latest FROM strategies s JOIN strategy_versions v "
                         "ON s.strategy_id=v.strategy_id GROUP BY s.strategy_id, s.name ORDER BY s.strategy_id")
    out = []
    for r in rows:
        g = get(repo, r["strategy_id"], int(r["latest"]))
        out.append({"strategy_id": r["strategy_id"], "name": r["name"], "latest": int(r["latest"]), "status": g["status"],
                    "label": g["analysis"]["label"], "builtin": r["strategy_id"].startswith("builtin:"),
                    "description": g["spec"].get("description", "")})
    return out


def versions(repo: Repo, sid: str) -> list[dict[str, Any]]:
    return [{"version": int(r["version"]), "status": r["status"], "note": r["note"], "parent_version": r["parent_version"],
             "spec_hash": r["spec_hash"], "created_at": r["created_at"]}
            for r in repo.db.query("SELECT version, status, note, parent_version, spec_hash, created_at FROM strategy_versions "
                                   "WHERE strategy_id=? ORDER BY version", (sid,))]


def compare(repo: Repo, sid: str, a: int, b: int) -> dict[str, Any]:
    va, vb = get(repo, sid, a), get(repo, sid, b)
    la = {lf["id"]: lf for lf in leaves(va["spec"]["root"])}
    lb = {lf["id"]: lf for lf in leaves(vb["spec"]["root"])}
    diff = []
    for k in sorted(set(la) | set(lb)):
        if k not in lb:
            diff.append({"id": k, "change": "삭제", "a": describe_leaf(la[k]), "b": None})
        elif k not in la:
            diff.append({"id": k, "change": "추가", "a": None, "b": describe_leaf(lb[k])})
        elif json.dumps(la[k], sort_keys=True) != json.dumps(lb[k], sort_keys=True):
            diff.append({"id": k, "change": "변경", "a": describe_leaf(la[k]), "b": describe_leaf(lb[k])})
    exit_diff = {k: (va["spec"].get("exit", {}).get(k), vb["spec"].get("exit", {}).get(k)) for k in
                 set(va["spec"].get("exit", {})) | set(vb["spec"].get("exit", {}))
                 if va["spec"].get("exit", {}).get(k) != vb["spec"].get("exit", {}).get(k)}
    return {"a": {"version": a, "status": va["status"], "label": va["analysis"]["label"]},
            "b": {"version": b, "status": vb["status"], "label": vb["analysis"]["label"]},
            "conditions": diff, "exit": exit_diff, "same": va["spec_hash"] == vb["spec_hash"]}
