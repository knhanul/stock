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
        m = r.get("measurement", {})
        summary[n] = {
            "events": s.get("events"),
            "invalid": s.get("invalid_events"),
            "flags": s.get("flags"),
            "reconnects": len(s.get("reconnects", [])),
            "gave_up": s.get("gave_up"),
            "window": {k: m.get("window", {}).get(k) for k in ("mode", "planned_s", "actual_s", "partial")},
            "rank_polls": m.get("rank_poll", {}).get("requests"),
            "rounds": m.get("round_counts"),
            "error": r.get("error"),
        }
    _print({"origin": "synthetic", "result_dir": d, "summary": summary,
            "recording": res["recording"], "staleness": {k: v for k, v in res["staleness"].items() if k != "suppressed"}})
    return 0


def cmd_preflight(a: argparse.Namespace) -> int:
    from .config import load_credentials
    from .preflight import preflight

    creds = load_credentials(a.provider)
    r = preflight(a.provider, creds, now=Clock().now_kst(), segment=a.segment, window_s=a.window, top_n=a.top_n,
                  auth_only=a.auth_only, assume_trading_day=a.assume_trading_day, allow_off_session=a.allow_off_session,
                  compare_kis=a.compare_kis)
    _print(r)
    return 0 if r["ok"] else 3


def cmd_live(a: argparse.Namespace) -> int:
    from .runner import run_live

    d, res = run_live(a.provider, base=a.out, segment=a.segment, window_s=a.window, rank_interval_s=a.rank_interval,
                      theme_interval_s=a.theme_interval, top_n=a.top_n, auth_only=a.auth_only,
                      allow_off_session=a.allow_off_session, assume_trading_day=a.assume_trading_day,
                      compare_kis=a.compare_kis, flow=a.flow, location=a.location, diagnostics=a.diagnostics)
    out = {"result_dir": d, "status": res["status"], "origin": res["origin"], "error": res.get("error"),
           "blocked": res.get("preflight", {}).get("blocked")}
    if a.diagnostics:
        out["diagnostics_file"] = res.get("diagnostics_file")
    _print(out)
    return 0 if res["status"] in ("completed", "partial") else 2


def cmd_summarize(a: argparse.Namespace) -> int:
    from .runner import summarize_runs

    _print(summarize_runs(a.out))
    return 0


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

    def _common(x: argparse.ArgumentParser) -> None:
        x.add_argument("--provider", choices=["kiwoom", "kis"], default="kiwoom")
        x.add_argument("--segment", choices=["early", "regular", "adhoc"], default="adhoc",
                       help="early=장 초반, regular=정규장 중간, adhoc=임시 점검")
        x.add_argument("--window", type=float, default=600.0, help="공통 관측 창(초). 600 미만은 짧은 시험 모드")
        x.add_argument("--top-n", type=int, default=3, help="후보 수(상한 5)")
        x.add_argument("--auth-only", action="store_true", help="토큰 발급만 확인(장외 가능)")
        x.add_argument("--allow-off-session", action="store_true", help="장외 실행 허용(모의 서버에만 적용)")
        x.add_argument("--assume-trading-day", action="store_true", help="휴장일 목록 없이 오늘을 개장일로 간주(사용자 확인)")
        x.add_argument("--compare-kis", action="store_true", help="같은 창에서 KIS 완성 분봉 비교(실시간은 평문이라 차단)")

    pf = sub.add_parser("preflight", help="실행 전 점검(인증정보 유무·권한·세션·기간·종목 수). 서버 호출 없음")
    _common(pf)
    pf.set_defaults(fn=cmd_preflight)

    l = sub.add_parser("live", help="실서버(모의/운영) 측정. 사전 점검을 통과할 때만 실행")
    _common(l)
    l.add_argument("--rank-interval", type=float, default=10.0, help="거래대금 순위 조회 간격(초, 목표 5~15)")
    l.add_argument("--theme-interval", type=float, default=30.0, help="테마 순위 조회 간격(초, 목표 10~30)")
    l.add_argument("--flow", choices=["parallel", "sequential"], default="parallel",
                   help="parallel=구독 먼저·테마 조회 병행, sequential=테마 확인 후 구독")
    l.add_argument("--location", default="미기재", help="측정 장소 표시(예: 집PC-유선). 개인정보는 넣지 말 것")
    l.add_argument("--out", default="runs")
    l.add_argument("--diagnostics", action="store_true",
                   help="선택: 수신 1초·100ms 구간별 건수, 처리 단계별 지연, 루프 정체를 diagnostics.json에 집계(원문·가격 없음)")
    l.set_defaults(fn=cmd_live)

    sm = sub.add_parser("summarize", help="runs/ 아래 결과를 출처별(synthetic/mock_server/live)로 요약")
    sm.add_argument("--out", default="runs")
    sm.set_defaults(fn=cmd_summarize)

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
