"""stockapp 실행 명령(합성 전용). stockp0·stockp1a 명령과 별개이며 그쪽 호출·출력·경로를 바꾸지 않는다.

  stockapp init       합성 DB 만들기(이미 있으면 그대로)
  stockapp serve      화면+API 서버 시작(기본 127.0.0.1:8765)
  stockapp status     실행 상태·DB 무결성
  stockapp stop       serve 로 띄운 서버 종료(pid 파일)
  stockapp backup     합성 DB 백업(+체크섬 목록)
  stockapp restore    백업을 '새 빈 폴더'로 복원하고 대조
  stockapp quality    데이터 품질 대조
  stockapp soak       장시간 합성 부하(수집기+화면 계산 동시)
  stockapp compare-runs  장 초반 vs 일반 장중 stockp0 live 결과 비교(로컬 요약)
  stockapp settings   현재 설정·차단 기능·임시값 목록
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time

from . import __version__, compare, ops
from .db import open_db
from .repo import Repo
from .settings import load


def _p(o) -> None:
    print(json.dumps(o, ensure_ascii=False, indent=2, default=str))


def _settings(a):
    return load(a.settings, data_dir=getattr(a, "data_dir", None), port=getattr(a, "port", None), host=getattr(a, "host", None))


def cmd_init(a) -> int:
    s = _settings(a)
    db = open_db(s)
    r = Repo(db, live_date=s.live_date, bar_latency_s=s.bar_latency_s, seed=s.seed)
    _p(r.init_synthetic(force=a.force) | {"db": db.path or "postgres", "origin": "synthetic"})
    return 0


def cmd_serve(a) -> int:
    import uvicorn

    from .api import create_app

    s = _settings(a)
    stale = ops.clear_stale_pid(s.data_dir)
    if stale["cleared"]:
        print(f"[알림] {stale['note']}: {stale['previous']}")
    cur = ops.read_pid(s.data_dir)
    if cur and ops.pid_alive(cur.get("pid")):
        print(f"[중단] 이미 실행 중(pid {cur['pid']}, 포트 {cur.get('port')}). 'stockapp stop' 후 다시 시작")
        return 2
    app = create_app(s)
    ops.write_pid(s.data_dir, s.port)
    print(f"이야기가 있는 스톡(합성) {__version__} → http://{s.host}:{s.port}  (합성 자료, 실제 시장 아님, 외부 통신 없음)")
    try:
        uvicorn.run(app, host=s.host, port=s.port, log_level="warning")
    finally:
        info = ops.read_pid(s.data_dir)
        if info and info.get("pid") == os.getpid():
            os.remove(ops.pid_path(s.data_dir))
    return 0


def cmd_status(a) -> int:
    s = _settings(a)
    info = ops.read_pid(s.data_dir)
    dbp = os.path.join(s.data_dir, "stockapp.db")
    _p({"server": ("실행 중" if info and ops.pid_alive(info.get("pid")) else ("비정상 종료 흔적(pid 파일 남음)" if info else "정지")),
        "pid_file": info, "db": dbp, "integrity": ops.integrity(dbp) if s.db_backend == "sqlite" else "PostgreSQL: 별도 점검"})
    return 0


def cmd_stop(a) -> int:
    s = _settings(a)
    info = ops.read_pid(s.data_dir)
    if not info or not ops.pid_alive(info.get("pid")):
        print(json.dumps(ops.clear_stale_pid(s.data_dir) | {"server": "실행 중 아님"}, ensure_ascii=False))
        return 0
    os.kill(info["pid"], signal.SIGTERM if hasattr(signal, "SIGTERM") else signal.SIGINT)
    for _ in range(50):
        if not ops.pid_alive(info["pid"]):
            break
        time.sleep(0.1)
    alive = ops.pid_alive(info["pid"])
    if not alive and os.path.exists(ops.pid_path(s.data_dir)):
        os.remove(ops.pid_path(s.data_dir))
    print("종료됨" if not alive else "종료 신호를 보냈지만 아직 실행 중")
    return 0 if not alive else 1


def cmd_backup(a) -> int:
    s = _settings(a)
    _p(ops.backup(os.path.join(s.data_dir, "stockapp.db"), a.out or os.path.join(s.data_dir, "backups")))
    return 0


def cmd_restore(a) -> int:
    r = ops.restore(a.backup, a.target)
    _p(r)
    return 0 if r["ok"] else 1


def cmd_quality(a) -> int:
    s = _settings(a)
    db = open_db(s)
    r = Repo(db, live_date=s.live_date, bar_latency_s=s.bar_latency_s, seed=s.seed)
    if not r.is_initialized():
        print("합성 DB 없음: 먼저 'stockapp init'")
        return 2
    q = ops.quality(r)
    _p(q)
    return 0 if q["ok"] else 1


def cmd_soak(a) -> int:
    s = _settings(a)
    db = open_db(s)
    r = Repo(db, live_date=s.live_date, bar_latency_s=s.bar_latency_s, seed=s.seed)
    r.init_synthetic()
    rep = ops.soak(r, minutes=a.minutes, out_dir=os.path.join(s.data_dir, "soak"), rate=a.rate)
    _p({k: v for k, v in rep.items() if k != "memory_samples"} | {"memory_samples_n": len(rep["memory_samples"])})
    return 0 if rep["ingest"]["lost"] == 0 and rep["ingest"]["verify_match"] else 1


def cmd_compare(a) -> int:
    c = compare.compare(a.early, a.regular)
    md = compare.to_markdown(c)
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "compare.json"), "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=2, default=str)
        with open(os.path.join(a.out, "compare.md"), "w", encoding="utf-8") as f:
            f.write(md)
    print(md)
    return 0


def cmd_settings(a) -> int:
    s = _settings(a)
    _p({"settings": s.to_dict(), "blocked": s.blocked_features()})
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="stockapp", description="이야기가 있는 스톡 서비스(합성 전용 실행)")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name: str, fn, help_: str):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--settings", help="설정 JSON 파일(없으면 STOCKAPP_SETTINGS 또는 기본값)")
        sp.add_argument("--data-dir", help="자료 폴더(기본 runs/stockapp)")
        sp.set_defaults(fn=fn)
        return sp

    sp = add("init", cmd_init, "합성 DB 만들기")
    sp.add_argument("--force", action="store_true", help="합성 자료를 다시 생성")
    sp = add("serve", cmd_serve, "화면+API 서버 시작")
    sp.add_argument("--host")
    sp.add_argument("--port", type=int)
    add("status", cmd_status, "실행 상태")
    add("stop", cmd_stop, "서버 종료")
    sp = add("backup", cmd_backup, "합성 DB 백업")
    sp.add_argument("--out")
    sp = sub.add_parser("restore", help="백업을 새 빈 폴더로 복원·대조")
    sp.add_argument("backup")
    sp.add_argument("target")
    sp.set_defaults(fn=cmd_restore)
    add("quality", cmd_quality, "데이터 품질 대조")
    sp = add("soak", cmd_soak, "장시간 합성 부하")
    sp.add_argument("--minutes", type=float, default=10.0)
    sp.add_argument("--rate", type=float, default=6.0)
    sp = sub.add_parser("compare-runs", help="장 초반 vs 일반 장중 stockp0 live 결과 비교")
    sp.add_argument("early", help="장 초반 결과 폴더 또는 result.json")
    sp.add_argument("regular", help="일반 장중 결과 폴더 또는 result.json")
    sp.add_argument("--out", help="compare.json·compare.md 저장 폴더")
    sp.set_defaults(fn=cmd_compare)
    add("settings", cmd_settings, "설정·차단 기능")
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
