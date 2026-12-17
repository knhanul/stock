"""실행 단위 조립. 출처(origin)별로 결과 폴더를 분리하고, 실서버 실패 시 합성으로 대체하지 않는다."""

from __future__ import annotations

import json
import logging
import os
import platform
import socket
import threading
import zlib
from dataclasses import asdict
from datetime import datetime
from typing import Any

from .clock import KST, Clock, FakeClock, ns_to_kst_iso
from .config import ProviderCredentials, load_credentials
from .http import UrllibTransport
from .market_calendar import load_holidays, session_info
from .models import DataOrigin
from .permissions import Permission, load_policy
from .pipeline import compare_providers, poll_ranking, run_discovery, summarize_session
from .providers.base import ProviderError
from .providers.kis import KisRest, KisWsProtocol
from .providers.kiwoom import KiwoomRest, KiwoomWsProtocol
from .quality import AlertGate, IndicatorSpec, InputValue, classify_silence, evaluate
from .realtime import RealtimeSession, WebsocketsConnection
from .recording import Recorder, RecordingBlocked, RecordingLimits, verify_roundtrip
from .secrets import REDACTOR, Secret
from .synthetic import Scenario, SyntheticMarket

log = logging.getLogger("stockp0.runner")

SYNTHETIC_SCENARIOS: dict[str, Scenario] = {
    "baseline": Scenario(name="baseline"),
    "duplicate_and_out_of_order": Scenario(name="duplicate_and_out_of_order", duplicate_trade=True, out_of_order=True),
    "stale_previous_day": Scenario(name="stale_previous_day", stale_prev_day=True),
    "no_trade_symbol": Scenario(name="no_trade_symbol", silent_symbol="900001"),
    "disconnect_reconnect": Scenario(name="disconnect_reconnect", disconnect_at_s=20.0, reconnect_fail_times=1),
    "subscription_rejected": Scenario(name="subscription_rejected", reject_symbols={"900002"}),
    "rate_limited": Scenario(name="rate_limited", rate_limit_first_n=2),
    "outage": Scenario(name="outage", disconnect_at_s=15.0, outage=True),
    "theme_partial": Scenario(name="theme_partial", theme_member_partial=True),
}


def run_dir(base: str, origin: DataOrigin, stamp: str | None = None) -> str:
    stamp = stamp or datetime.now(tz=KST).strftime("%Y%m%dT%H%M%S")
    d = os.path.join(base, origin.value, stamp)
    n = 1
    while os.path.exists(d):  # 같은 초에 여러 번 실행해도 덮어쓰지 않는다
        n += 1
        d = os.path.join(base, origin.value, f"{stamp}_{n}")
    os.makedirs(d)
    return d


def _write(d: str, name: str, obj: Any) -> str:
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(REDACTOR.obj(obj), f, ensure_ascii=False, indent=2, default=str)
    return p


def _synthetic_creds() -> ProviderCredentials:
    return ProviderCredentials("kiwoom", "mock", Secret("synthetic-app-key"), Secret("synthetic-secret"))


def build_synthetic(scenario: Scenario, *, start_kst: datetime | None = None, seed: int = 7):
    clock = FakeClock()
    clock.set_kst(start_kst or datetime(2026, 12, 17, 9, 0, 5, tzinfo=KST))
    market = SyntheticMarket(clock, scenario, seed=seed)
    rest = KiwoomRest(_synthetic_creds(), market.transport(), clock, min_interval_s=0.25, base_url="https://synthetic.invalid")
    proto = KiwoomWsProtocol(rest.token)
    server = market.ws_server()
    session = RealtimeSession(proto, server.connect, clock, ack_timeout_s=2.0, max_reconnect_attempts=3)
    return clock, market, rest, session, server


def run_synthetic_scenario(name: str, *, observe_s: float = 60.0, poll_s: float = 60.0) -> dict[str, Any]:
    sc = SYNTHETIC_SCENARIOS[name]
    clock, market, rest, session, server = build_synthetic(sc)
    out: dict[str, Any] = {"scenario": name, "origin": DataOrigin.SYNTHETIC.value}
    try:
        session.open()
        out["discovery"] = run_discovery(rest, session, clock, top_n=3, observe_s=observe_s)
    except ProviderError as e:
        out["error"] = e.safe_message
    out["session"] = summarize_session(session)
    out["rest_retry"] = asdict(rest.exec.log)
    out["token_issues"] = rest.token_issues
    if name == "baseline":
        out["ranking_poll"] = poll_ranking(rest, clock, interval_s=5.0, duration_s=poll_s, top_n=10)
        bars, complete = rest.minute_bars("900001")
        out["minute_bars"] = {"count": len(bars), "complete": complete, "first": bars[0].bar_time if bars else None}
        out["unsupported"] = [rest.condition_search().to_dict(), rest.intraday_investor_flow().to_dict()]
    if name == "no_trade_symbol":
        last = {s: max((e.recv_mono_ns for e in session.events if e.symbol == s), default=None) for s in session.subscribed}
        now = clock.mono_ns()
        silent = (now - last["900001"]) / 1e9 if last.get("900001") else observe_s
        others = [now - v for s, v in last.items() if s != "900001" and v]
        out["silence_classification"] = classify_silence(silent, True, (min(others) / 1e9) if others else None)
    session.close()
    out["clean_shutdown"] = {"unsubscribed": not session.subscribed, "closed": True}
    return out


def staleness_demo(clock: Clock) -> dict[str, Any]:
    spec = IndicatorSpec("상대 거래량 ≥ 2배 + 체결강도", {"trade": 5.0, "relative_volume": 30.0, "execution_strength": 5.0})
    now = clock.wall_ns()
    fresh = {"trade": InputValue(1, now - 1_000_000_000), "relative_volume": InputValue(2.4, now - 10_000_000_000),
             "execution_strength": InputValue(130.0, now - 2_000_000_000)}
    stale = dict(fresh, trade=InputValue(1, now - 60_000_000_000))
    missing = dict(fresh, execution_strength=None)
    gate = AlertGate()
    res = {}
    for label, inputs in (("fresh", fresh), ("stale_trade", stale), ("missing_strength", missing), ("fresh_again", fresh)):
        j = evaluate(spec, inputs, now)
        res[label] = {"status": j.status, "alert_allowed": j.alert_allowed, "reasons": j.reasons,
                      "alert_emitted": gate.offer("900001:ORB", "충족", j)}
    res["suppressed"] = gate.suppressed
    return res


def recording_demo(base_dir: str) -> dict[str, Any]:
    """합성 자료로 기록·재독출을 시험하고, 권한 미확인 공급원의 녹화 차단을 확인한다."""
    clock, market, rest, session, server = build_synthetic(SYNTHETIC_SCENARIOS["baseline"])
    session.open()
    session.subscribe(["900001", "900002"])
    session.run(20.0)
    policy = load_policy(None)
    out: dict[str, Any] = {}
    try:
        Recorder(enabled=True, provider="kiwoom", origin=DataOrigin.LIVE.value, policy=policy,
                 limits=RecordingLimits({"900001"}, 60, 1_000_000, 1), out_path=os.path.join(base_dir, "should_not_exist.jsonl"), clock=clock)
        out["kiwoom_blocked"] = False
    except RecordingBlocked as e:
        out["kiwoom_blocked"] = True
        out["kiwoom_block_reason"] = str(e)
        out["kiwoom_file_created"] = os.path.exists(os.path.join(base_dir, "should_not_exist.jsonl"))
    path = os.path.join(base_dir, "synthetic_recording.jsonl")
    rec = Recorder(enabled=True, provider="synthetic", origin=DataOrigin.SYNTHETIC.value, policy=policy,
                   limits=RecordingLimits({"900001", "900002"}, 600, 5_000_000, 1), out_path=path, clock=clock)
    written = [e for e in session.events if rec.record(e)]
    rec.close()
    out["synthetic_roundtrip"] = verify_roundtrip(path, written)
    session.close()
    return out


def run_synthetic_all(base: str = "runs", scenarios: list[str] | None = None) -> tuple[str, dict[str, Any]]:
    d = run_dir(base, DataOrigin.SYNTHETIC)
    names = scenarios or list(SYNTHETIC_SCENARIOS)
    results = {"origin": DataOrigin.SYNTHETIC.value, "warning": "합성 자료 결과. 실측치가 아님", "host": _host(), "scenarios": {}}
    for n in names:
        results["scenarios"][n] = run_synthetic_scenario(n)
    results["staleness"] = staleness_demo(FakeClock())
    results["recording"] = recording_demo(d)
    _write(d, "result.json", results)
    return d, results


def _host() -> dict[str, Any]:
    return {"hostname_crc": zlib.crc32(socket.gethostname().encode()) % 10_000, "python": platform.python_version(), "platform": platform.platform(),
            "clock": Clock.resolution()}


# ------------------------------------------------------------------ 실서버


class LiveGuardError(Exception):
    pass


def live_guard(provider: str, creds: ProviderCredentials, *, now: datetime, allow_off_session: bool, auth_only: bool) -> dict[str, Any]:
    policy = load_policy()
    q = policy[provider]["personal_intraday_query"]
    if q.status not in (Permission.ALLOWED, Permission.CONDITIONAL):
        raise LiveGuardError(f"{provider} 개인 장중 조회 권한이 '{q.status.value}' → 실서버 조회 보류 ({q.basis})")
    if not creds.configured:
        raise LiveGuardError(f"{provider} 인증정보 미설정 → 실서버 조회 불가 (환경변수 이름은 .env.example 참조)")
    si = session_info(now, load_holidays())
    if not auth_only and not si.in_regular_session and not allow_off_session:
        raise LiveGuardError(f"정규장 시간이 아님({si.now_kst}, phase={si.phase}). 장외에는 대기하지 않고 종료한다")
    return {"permission": q.status.value, "session": asdict(si)}


def run_live(provider: str, *, base: str = "runs", top_n: int = 3, observe_s: float = 600.0, poll_interval_s: float = 10.0,
             poll_s: float = 120.0, auth_only: bool = False, allow_off_session: bool = False, max_symbols: int = 5) -> tuple[str, dict[str, Any]]:
    """실서버(모의 또는 운영) 측정. 결과에는 측정 통계만 남기고 가격 등 원천 시세 값은 남기지 않는다."""
    if top_n > max_symbols:
        raise LiveGuardError(f"종목 수 {top_n} > 상한 {max_symbols}")
    creds = load_credentials(provider)
    origin = DataOrigin.LIVE if creds.env == "real" else DataOrigin.MOCK_SERVER
    d = run_dir(base, origin, datetime.now(tz=KST).strftime("%Y%m%dT%H%M%S") + f"_{provider}")
    clock = Clock()
    result: dict[str, Any] = {"origin": origin.value, "provider": provider, "env": creds.env, "host": _host(), "status": "started",
                              "started_kst": ns_to_kst_iso(clock.wall_ns())}
    try:
        result["guard"] = live_guard(provider, creds, now=clock.now_kst(), allow_off_session=allow_off_session, auth_only=auth_only)
        if provider == "kiwoom":
            rest = KiwoomRest(creds, UrllibTransport(), clock)
            t0 = clock.mono_ns()
            rest.token()
            result["auth"] = {"ok": True, "ms": (clock.mono_ns() - t0) / 1e6}
            if not auth_only:
                proto = KiwoomWsProtocol(rest.token)
                session = RealtimeSession(proto, lambda: WebsocketsConnection(proto.url(creds.env)), clock)
                try:
                    session.open()
                    result["discovery"] = _strip_values(run_discovery(rest, session, clock, top_n=top_n, observe_s=observe_s))
                    result["session"] = summarize_session(session)
                finally:
                    session.close()
                result["ranking_poll"] = _strip_values(poll_ranking(rest, clock, interval_s=poll_interval_s, duration_s=poll_s))
            result["rest_retry"] = asdict(rest.exec.log)
        elif provider == "kis":
            rest_k = KisRest(creds, UrllibTransport(), clock)
            t0 = clock.mono_ns()
            rest_k.token()
            result["auth"] = {"ok": True, "ms": (clock.mono_ns() - t0) / 1e6}
            result["rest_retry"] = asdict(rest_k.exec.log)
        else:
            raise LiveGuardError(f"알 수 없는 공급원 {provider}")
        result["status"] = "completed"
    except (LiveGuardError, ProviderError, OSError, TimeoutError, ConnectionError, RuntimeError) as e:
        # 실패 그대로 기록. 합성 결과로 대체하지 않는다.
        result["status"] = "failed"
        result["error"] = REDACTOR.text(str(e))
    result["finished_kst"] = ns_to_kst_iso(clock.wall_ns())
    _write(d, "result.json", result)
    return d, result


def run_compare_live(symbol: str, *, base: str = "runs", observe_s: float = 600.0, allow_off_session: bool = False) -> tuple[str, dict[str, Any]]:
    """키움·KIS 동일 종목 실시간 체결 비교(KRX). 두 세션을 별도 스레드로 동시에 받는다."""
    ck, cs = load_credentials("kiwoom"), load_credentials("kis")
    origin = DataOrigin.LIVE if (ck.env == "real" and cs.env == "real") else DataOrigin.MOCK_SERVER
    d = run_dir(base, origin)
    clock = Clock()
    result: dict[str, Any] = {"origin": origin.value, "symbol": symbol, "status": "started", "host": _host()}
    try:
        live_guard("kiwoom", ck, now=clock.now_kst(), allow_off_session=allow_off_session, auth_only=False)
        live_guard("kis", cs, now=clock.now_kst(), allow_off_session=allow_off_session, auth_only=False)
        kw = KiwoomRest(ck, UrllibTransport(), clock)
        ks = KisRest(cs, UrllibTransport(), clock)
        pk, ps = KiwoomWsProtocol(kw.token, types=("0B",)), KisWsProtocol(ks.approval_key)
        sk = RealtimeSession(pk, lambda: WebsocketsConnection(pk.url(ck.env)), clock)
        ss = RealtimeSession(ps, lambda: WebsocketsConnection(ps.url(cs.env)), clock)
        errors: list[str] = []

        def go(sess: RealtimeSession) -> None:
            try:
                sess.open()
                sess.subscribe([symbol])
                sess.run(observe_s)
            except Exception as e:  # noqa: BLE001
                errors.append(REDACTOR.text(str(e)))
            finally:
                sess.close()

        th = [threading.Thread(target=go, args=(s,)) for s in (sk, ss)]
        for t in th:
            t.start()
        for t in th:
            t.join()
        result["kiwoom_session"] = summarize_session(sk)
        result["kis_session"] = summarize_session(ss)
        result["compare_kiwoom_minus_kis"] = compare_providers(sk.events, ss.events)
        bars_k, _ = kw.minute_bars(symbol)
        bars_s, _ = ks.minute_bars(symbol)
        result["minute_bar_counts"] = {"kiwoom": len(bars_k), "kis": len(bars_s)}
        result["errors"] = errors
        result["status"] = "completed" if not errors else "partial"
    except (LiveGuardError, ProviderError, OSError, RuntimeError) as e:
        result["status"] = "failed"
        result["error"] = REDACTOR.text(str(e))
    _write(d, "result.json", result)
    return d, result


def _strip_values(obj: Any) -> Any:
    """결과 파일에서 가격·거래대금 같은 시세 값을 제거한다(권한 미확인 상태의 원천 자료 저장 방지)."""
    banned = {"price", "trade_value_million_krw", "cur_prc", "flu_rt", "change_rate"}
    if isinstance(obj, dict):
        return {k: _strip_values(v) for k, v in obj.items() if k not in banned}
    if isinstance(obj, list):
        return [_strip_values(v) for v in obj]
    return obj
