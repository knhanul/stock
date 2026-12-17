"""stockp0 명령행 도구."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime

from . import __version__
from .capabilities import render_markdown
from .clock import KST, Clock
from .config import env_status
from .market_calendar import load_holidays, session_info
from .permissions import USE_KO, load_policy
from .recording import read_recording
from .secrets import install_log_redaction


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_env(_: argparse.Namespace) -> int:
    _print(env_status())
    return 0


def cmd_session(_: argparse.Namespace) -> int:
    si = session_info(Clock().now_kst(), load_holidays())
    _print(si.__dict__)
    return 0


def cmd_capabilities(a: argparse.Namespace) -> int:
    if a.format == "json":
        from .capabilities import CAPABILITIES

        _print(CAPABILITIES)
    else:
        print(render_markdown())
    return 0


def cmd_permissions(_: argparse.Namespace) -> int:
    pol = load_policy()
    _print({p: {USE_KO[u]: {"status": e.status.value, "basis": e.basis, "conditions": e.conditions} for u, e in uses.items()} for p, uses in pol.items()})
    return 0


def cmd_synthetic(a: argparse.Namespace) -> int:
    from .runner import run_synthetic_all

    scen = a.scenario.split(",") if a.scenario and a.scenario != "all" else None
    d, res = run_synthetic_all(a.out, scen)
    summary = {}
    for n, r in res["scenarios"].items():
        s = r.get("session", {})
        summary[n] = {
            "events": s.get("events"),
            "invalid": s.get("invalid_events"),
            "flags": s.get("flags"),
            "reconnects": len(s.get("reconnects", [])),
            "gave_up": s.get("gave_up"),
            "error": r.get("error"),
        }
    _print({"origin": "synthetic", "result_dir": d, "summary": summary,
            "recording": res["recording"], "staleness": {k: v for k, v in res["staleness"].items() if k != "suppressed"}})
    return 0


def cmd_live(a: argparse.Namespace) -> int:
    from .runner import run_live

    d, res = run_live(a.provider, base=a.out, top_n=a.top_n, observe_s=a.observe, poll_interval_s=a.poll_interval, poll_s=a.poll_duration,
                      auth_only=a.auth_only, allow_off_session=a.allow_off_session)
    _print({"result_dir": d, "status": res["status"], "origin": res["origin"], "error": res.get("error")})
    return 0 if res["status"] == "completed" else 2


def cmd_compare(a: argparse.Namespace) -> int:
    from .runner import run_compare_live

    d, res = run_compare_live(a.symbol, base=a.out, observe_s=a.observe, allow_off_session=a.allow_off_session)
    _print({"result_dir": d, "status": res["status"], "error": res.get("error")})
    return 0 if res["status"] == "completed" else 2


def cmd_verify_recording(a: argparse.Namespace) -> int:
    header, events, gaps = read_recording(a.path)
    seqs = [e["local_seq"] for e in events]
    _print({"header": header, "events": len(events), "gaps": len(gaps), "local_seq_monotonic": seqs == sorted(seqs)})
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="stockp0", description="이야기가 있는 스톡 0차 데이터 검증 도구")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("env", help="필요한 환경변수 설정 여부(값은 출력하지 않음)").set_defaults(fn=cmd_env)
    sub.add_parser("session", help="현재 KRX 정규장 여부").set_defaults(fn=cmd_session)
    c = sub.add_parser("capabilities", help="공급원별 기능표")
    c.add_argument("--format", choices=["md", "json"], default="md")
    c.set_defaults(fn=cmd_capabilities)
    sub.add_parser("permissions", help="이용 권한 정책(기본: 미확인)").set_defaults(fn=cmd_permissions)

    s = sub.add_parser("synthetic", help="네트워크 없는 합성 전체 흐름·장애 시험")
    s.add_argument("--scenario", default="all", help="쉼표 구분 시나리오 이름 또는 all")
    s.add_argument("--out", default="runs")
    s.set_defaults(fn=cmd_synthetic)

    l = sub.add_parser("live", help="실서버(모의/운영) 측정. 인증정보·권한·장중 조건이 맞을 때만 실행")
    l.add_argument("--provider", choices=["kiwoom", "kis"], required=True)
    l.add_argument("--top-n", type=int, default=3)
    l.add_argument("--observe", type=float, default=600.0, help="실시간 관찰 초 (기본 10분)")
    l.add_argument("--poll-interval", type=float, default=10.0)
    l.add_argument("--poll-duration", type=float, default=120.0)
    l.add_argument("--auth-only", action="store_true", help="토큰 발급만 확인(장외 가능)")
    l.add_argument("--allow-off-session", action="store_true", help="장외에도 실행(모의 서버 점검용)")
    l.add_argument("--out", default="runs")
    l.set_defaults(fn=cmd_live)

    k = sub.add_parser("compare", help="키움·KIS 동일 종목 실시간 체결 비교")
    k.add_argument("--symbol", required=True)
    k.add_argument("--observe", type=float, default=600.0)
    k.add_argument("--allow-off-session", action="store_true")
    k.add_argument("--out", default="runs")
    k.set_defaults(fn=cmd_compare)

    v = sub.add_parser("verify-recording", help="녹화 파일 재독출 점검")
    v.add_argument("path")
    v.set_defaults(fn=cmd_verify_recording)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    install_log_redaction()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
