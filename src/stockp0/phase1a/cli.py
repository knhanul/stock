"""stockp1a 명령행. 0차 stockp0 명령과 분리된 1A 전용 진입점(합성 전용)."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime

from ..clock import KST
from ..secrets import install_log_redaction
from .ingest import IngestConfig
from .session import DEFAULT_BASE, run_session
from .store import SqliteStore, check_db_path

SQL_PATH = os.path.join(os.path.dirname(__file__), "schema_postgres.sql")


def _print(o) -> None:
    print(json.dumps(o, ensure_ascii=False, indent=2, default=str))


def _brief(r: dict) -> dict:
    ing = r["ingest"]
    return {k: r.get(k) for k in ("run_id", "status", "status_reasons", "db_path", "report_path", "scenario", "seed", "rate_multiplier")} | {
        "session_events": r["session"]["events"], "counts": ing["counts"], "max_queue_depth": ing["max_queue_depth"],
        "real_elapsed_s": ing["real_elapsed_s"], "real_throughput_events_per_s": ing["real_throughput_events_per_s"],
        "stage_ms_total": ing["stage_ms"]["total"], "verify": {k: r["verify"][k] for k in ("input_count", "reread_count", "match")},
        "gaps": len(r["gaps"]), "ranking_snapshots": r["ranking_snapshots"], "theme_versions_new": r["theme_versions_new"]}


def cmd_run(a) -> int:
    cfg = IngestConfig(queue_capacity=a.queue_capacity, batch_size=a.batch_size, put_timeout_s=a.put_timeout)
    r = run_session(a.scenario, base=a.out, window_s=a.window, top_n=a.top_n, seed=a.seed, rate_multiplier=a.rate, ingest_cfg=cfg)
    _print(r if a.full else _brief(r))
    return 0 if r["status"] == "completed" else 4


def cmd_bench(a) -> int:
    """약 30건/초(참고치)와 그 배수 입력을 같은 시드로 비교. 가상 시간 기준 입력량이며 실제 600초 부하 시험이 아니다."""
    out = {"note": "flood: 가상 시간 세션을 이 컴퓨터에서 가능한 빠르게 밀어넣은 결과(실제 600초 부하 아님). "
                   "paced: 가상 수신 시각에 맞춰 실제 시간으로 흘려보낸 짧은 구간. 배수는 스트레스 가정. 합격선 없음", "runs": []}
    plans = [(m, "flood", a.window) for m in a.multipliers] + [(m, "paced", a.paced_window) for m in a.multipliers if a.paced_window > 0]
    for mult, mode, win in plans:
        r = run_session("baseline", base=a.out, window_s=win, seed=a.seed, rate_multiplier=mult, pace=(mode == "paced"),
                        ingest_cfg=IngestConfig(queue_capacity=a.queue_capacity, batch_size=a.batch_size))
        b = _brief(r)
        b["mode"] = mode
        b["virtual_window_s"] = win
        b["virtual_input_events_per_s"] = round(r["session"]["events"] / win, 1)
        b["stage_ms"] = r["ingest"]["stage_ms"]
        b["batch_write_ms"] = r["ingest"]["batch_write_ms"]
        try:
            import resource

            b["process_max_rss_mb_so_far"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
        except ImportError:  # Windows
            b["process_max_rss_mb_so_far"] = None
        out["runs"].append(b)
    import platform

    out["environment"] = {"python": platform.python_version(), "platform": platform.platform(), "cpu_count": os.cpu_count(),
                          "sqlite": __import__("sqlite3").sqlite_version, "timing_clock": r["ingest"]["timing_clock"]}
    _print(out)
    return 0


def cmd_reread(a) -> int:
    st = SqliteStore(check_db_path(a.db))
    as_of = None
    if a.as_of:
        as_of = int(datetime.fromisoformat(a.as_of).replace(tzinfo=KST).timestamp() * 1e9) if "+" not in a.as_of \
            else int(datetime.fromisoformat(a.as_of).timestamp() * 1e9)
    n = 0
    first = last = None
    by = {}
    for r in st.iter_events(a.run_id, as_of_utc_ns=as_of, symbol=a.symbol):
        n += 1
        first = first or r["event_id"]
        last = r["event_id"]
        by[r["event_type"]] = by.get(r["event_type"], 0) + 1
    _print({"run": st.run_row(a.run_id), "as_of": a.as_of, "events": n, "by_type": by, "first_event_id": first, "last_event_id": last,
            "checkpoint": st.checkpoint(a.run_id), "gaps": st.rows("gaps", a.run_id, "gap_id"),
            "rounds": st.rows("subscription_rounds", a.run_id, "discovered_utc_ns")})
    return 0


def cmd_schema(_a) -> int:
    print(open(SQL_PATH, encoding="utf-8").read())
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="stockp1a", description="1A 합성 수집·저장·복구 검증 (합성 전용, 증권사 호출 없음)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="합성 세션 1회 수집·저장·재독출 대조")
    r.add_argument("--scenario", default="baseline")
    r.add_argument("--window", type=float, default=600.0, help="가상 시간(초)")
    r.add_argument("--top-n", type=int, default=3)
    r.add_argument("--seed", type=int, default=7)
    r.add_argument("--rate", type=float, default=6.0, help="합성 체결·호가 발생 배수(6 ≈ 3종목 합계 30건/초)")
    r.add_argument("--queue-capacity", type=int, default=20_000)
    r.add_argument("--batch-size", type=int, default=500)
    r.add_argument("--put-timeout", type=float, default=2.0)
    r.add_argument("--out", default=DEFAULT_BASE)
    r.add_argument("--full", action="store_true", help="전체 결과 출력")
    r.set_defaults(fn=cmd_run)
    b = sub.add_parser("bench", help="약 30건/초와 배수 입력 비교")
    b.add_argument("--multipliers", type=float, nargs="+", default=[6.0, 60.0])
    b.add_argument("--window", type=float, default=600.0)
    b.add_argument("--paced-window", type=float, default=0.0, help="실제 시간 속도로 흘려보낼 가상 구간(초). 0이면 생략")
    b.add_argument("--seed", type=int, default=7)
    b.add_argument("--queue-capacity", type=int, default=20_000)
    b.add_argument("--batch-size", type=int, default=500)
    b.add_argument("--out", default=DEFAULT_BASE)
    b.set_defaults(fn=cmd_bench)
    q = sub.add_parser("reread", help="저장된 실행을 시점 기준으로 다시 읽기")
    q.add_argument("--db", default=os.path.join(DEFAULT_BASE, "store.db"))
    q.add_argument("--run-id", required=True)
    q.add_argument("--as-of", help="기준 시각(KST, 예: 2026-12-17T09:05:00)")
    q.add_argument("--symbol")
    q.set_defaults(fn=cmd_reread)
    sub.add_parser("schema", help="PostgreSQL 스키마 SQL 출력(실행 미검증)").set_defaults(fn=cmd_schema)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    install_log_redaction()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
