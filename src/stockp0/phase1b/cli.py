"""stockp1b: 1B 수집·저장 보강 명령(합성 전용). 0차 stockp0·1A stockp1a 명령은 바꾸지 않는다."""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import os
import platform
import sys
from typing import Any

from ..phase1a.session import DEFAULT_BASE, run_session
from ..phase1a.store import FaultPlan
from ..runner import SYNTHETIC_SCENARIOS
from ..secrets import install_log_redaction
from .settings import load_settings

BASE_1B = os.path.join("runs", "phase1a", "synthetic", "1b")  # 1A 합성 전용 경로 제한을 그대로 따른다


def _print(o) -> None:
    print(json.dumps(o, ensure_ascii=False, indent=2, default=str))


def _rss_mb() -> float | None:
    try:
        import resource

        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except ImportError:  # Windows
        return None


PROFILES = {
    "normal": {"desc": "일반 부하(약 30건/초, 1A 사용자 제출 평균 참고치)", "rate": 6.0},
    "burst": {"desc": "순간 폭주(창의 1/3 지점부터 5초간 20배)", "rate": 6.0, "burst_mult": 20.0},
    "slow_store": {"desc": "느린 저장(묶음당 0.3초 지연)", "rate": 6.0, "slow_s": 0.3},
    "saturation": {"desc": "큐 포화(약 300건/초 입력, 용량 200·대기 0.05초 + 느린 저장 0.5초)", "rate": 60.0, "slow_s": 0.5, "queue": 200, "put_timeout": 0.05},
}


def run_profile(name: str, *, window_s: float, settings, base: str, store=None, pace: bool = True, seed: int = 7) -> dict[str, Any]:
    p = PROFILES[name]
    sc = SYNTHETIC_SCENARIOS["baseline"]
    if p.get("burst_mult"):
        sc = dataclasses.replace(sc, burst=(window_s / 3, 5.0, p["burst_mult"]))
    cfg = settings.ingest_config()
    if p.get("queue"):
        cfg = dataclasses.replace(cfg, queue_capacity=p["queue"], put_timeout_s=p["put_timeout"], batch_size=min(cfg.batch_size, 100))
    faults = FaultPlan(slow_s=p["slow_s"]) if p.get("slow_s") else None
    if store is not None and faults is not None:
        store.faults = faults
    r = run_session("baseline", base=base, window_s=window_s, seed=seed, rate_multiplier=p["rate"], pace=pace,
                    ingest_cfg=cfg, faults=faults, store=store, scenario_obj=sc, db_name=f"bench_{name}.db")
    if store is not None:
        store.faults = None
    ing = r["ingest"]
    tot = ing["stage_ms"]["total"]
    budget = settings.latency_budget_ms
    return {
        "profile": name, "desc": p["desc"], "status": r["status"], "virtual_window_s": window_s, "paced": pace,
        "events_in": r["session"]["events"], "enqueued": ing["counts"]["enqueued"], "stored": ing["counts"]["confirmed_stored"],
        "lost": ing["counts"]["lost_total"], "lost_ranges": ing["lost_ranges"],
        "max_queue_depth": ing["max_queue_depth"], "queue_capacity": ing["queue_capacity"],
        "latency_total_ms": tot, "latency_budget_ms": budget,
        "latency_verdict": ("미측정" if tot.get("status") != "measured" else
                            ("p95 허용 지연 이내(합성)" if tot["p95"] <= budget else "p95 허용 지연 초과(합성)")),
        "verify_match": r["verify"]["match"], "accounting_ok": ing["counts"]["received"] == ing["counts"]["confirmed_stored"] + ing["counts"]["lost_total"],
        "instrument_memory": ing["instrument_memory"], "process_max_rss_mb_so_far": _rss_mb(),
    }


def cmd_bench(a) -> int:
    st = load_settings(a.settings)
    store = None
    tmp = None
    if a.backend == "postgres":
        store, tmp = _pg_store(a)
    try:
        runs = [run_profile(n, window_s=a.window, settings=st, base=a.out, store=store, pace=not a.flood) for n in a.profiles]
    finally:
        if store is not None:
            store.close()
        if tmp is not None:
            tmp.stop()
    _print({"origin": "synthetic", "backend": a.backend, "settings": st.to_dict(), "runs": runs,
            "environment": {"python": platform.python_version(), "platform": platform.platform(), "cpu_count": os.cpu_count()},
            "note": "합성 부하 비교. 배수·지연은 가정이며 합격선이 아니다. 실측 전 설정값(measured=false)"})
    return 0


def _pg_store(a):
    from .pgtemp import TempPostgres
    from .store_pg import PostgresStore

    if a.pg_dsn:
        return PostgresStore(a.pg_dsn), None
    tmp = TempPostgres()
    if not tmp.available:
        raise SystemExit("PostgreSQL 바이너리가 없어 임시 클러스터를 만들 수 없음(--pg-dsn으로 격리 DB 지정 가능)")
    tmp.start()
    return PostgresStore(tmp.dsn), tmp


def pg_verify(dsn: str | None = None, *, window_s: float = 120.0, base: str = BASE_1B) -> dict[str, Any]:
    """격리 PostgreSQL에서 합성 세션 저장·재독출·시점 재조회·테마 as-of를 실행해 대조한다."""
    from .pgtemp import TempPostgres
    from .store_pg import PostgresStore

    tmp = None
    if dsn is None:
        tmp = TempPostgres()
        if not tmp.available:
            return {"status": "미검증", "reason": "PostgreSQL 바이너리 없음"}
        dsn = tmp.start()
    try:
        store = PostgresStore(dsn)
        r = run_session("baseline", base=base, window_s=window_s, rate_multiplier=6.0, store=store)
        rid = r["run_id"]
        evs = list(store.iter_events(rid))
        mid = evs[len(evs) // 2]["first_available_utc_ns"] if evs else 0
        asof = list(store.iter_events(rid, as_of_utc_ns=mid))
        out = {"status": "ok" if r["verify"]["match"] else "불일치", "run_id": rid, "verify": r["verify"],
               "events": len(evs), "as_of_mid_events": len(asof),
               "as_of_all_available": all(e["first_available_utc_ns"] <= mid for e in asof),
               "checkpoint": store.checkpoint(rid), "server": "격리 임시 클러스터" if tmp else "지정 DSN"}
        store.close()
        return out
    finally:
        if tmp:
            tmp.stop()


def cmd_pg_verify(a) -> int:
    r = pg_verify(a.pg_dsn, window_s=a.window, base=a.out)
    _print(r)
    return 0 if r.get("status") == "ok" else 5


def cmd_settings(a) -> int:
    _print(load_settings(a.settings).to_dict())
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="stockp1b", description="1B 수집·저장 보강(합성 전용, 증권사 호출 없음)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bench", help="일반·순간 폭주·느린 저장·큐 포화 비교")
    b.add_argument("--profiles", nargs="+", default=list(PROFILES), choices=list(PROFILES))
    b.add_argument("--window", type=float, default=20.0, help="가상 구간(초). 기본은 실제 시간 속도로 흘려보냄")
    b.add_argument("--flood", action="store_true", help="실제 시간 대신 최대 속도로 밀어넣기")
    b.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    b.add_argument("--pg-dsn", help="격리된 시험 DB DSN. 생략하면 임시 클러스터를 만들고 끝나면 삭제")
    b.add_argument("--settings", help="수집 설정 JSON 경로(STOCK_COLLECT_SETTINGS)")
    b.add_argument("--out", default=BASE_1B)
    b.set_defaults(fn=cmd_bench)
    v = sub.add_parser("pg-verify", help="격리 PostgreSQL에서 저장·재독출 통합 시험")
    v.add_argument("--pg-dsn")
    v.add_argument("--window", type=float, default=120.0)
    v.add_argument("--out", default=BASE_1B)
    v.set_defaults(fn=cmd_pg_verify)
    s = sub.add_parser("settings", help="적용될 수집 설정 출력")
    s.add_argument("--settings")
    s.set_defaults(fn=cmd_settings)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING)
    install_log_redaction()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
