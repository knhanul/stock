"""실행 단위 조립. 출처(origin)별로 결과 폴더를 분리하고, 실서버 실패 시 합성으로 대체하지 않는다."""

from __future__ import annotations

import json
import logging
import os
import platform
import socket
import zlib
from dataclasses import asdict
from datetime import datetime
from typing import Any, Callable

from .clock import KST, Clock, FakeClock, ns_to_kst_iso
from .config import ProviderCredentials, load_credentials
from .http import UrllibTransport
from .measurement import MeasurementRun, RunConfig
from .models import DataOrigin
from .permissions import load_policy
from .pipeline import compare_bars, summarize_session
from .preflight import MAX_SYMBOLS, preflight
from .providers.base import ProviderError
from .providers.kis import KisRest
from .providers.kiwoom import KiwoomRest, KiwoomWsProtocol
from .quality import AlertGate, IndicatorSpec, InputValue, evaluate
from .ratelimit import RateBudgetExceeded, RateLimiter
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
    # R1 추가
    "candidate_reentry": Scenario(name="candidate_reentry", ranking_script=[
        ["900001", "900002", "900004"], ["900002", "900003", "900004"], ["900001", "900002", "900004"]]),
    "ack_never": Scenario(name="ack_never", ack_never=True),
    "same_second_trades": Scenario(name="same_second_trades", same_second_trades=True),
}
SCENARIO_WINDOW_S = {"baseline": 600.0, "candidate_reentry": 30.0}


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
    # 합성은 운영 기준 예산(1초당 4회, 최소 간격 0.25초)을 흉내 낸다
    limiter = RateLimiter(clock, 0.25, max_calls=4, window_s=1.0, max_wait_s=10.0)
    rest = KiwoomRest(_synthetic_creds(), market.transport(), clock, base_url="https://synthetic.invalid", limiter=limiter)
    proto = KiwoomWsProtocol(rest.token)
    server = market.ws_server()
    session = RealtimeSession(proto, server.connect, clock, ack_timeout_s=2.0, max_reconnect_attempts=3)
    return clock, market, rest, session, server


def run_synthetic_scenario(name: str, *, window_s: float | None = None, rank_interval_s: float = 10.0,
                           theme_interval_s: float = 30.0, top_n: int = 3, flow: str = "parallel") -> dict[str, Any]:
    sc = SYNTHETIC_SCENARIOS[name]
    clock, market, rest, session, server = build_synthetic(sc)
    w = window_s if window_s is not None else SCENARIO_WINDOW_S.get(name, 60.0)
    cfg = RunConfig(window_s=w, rank_interval_s=rank_interval_s, theme_interval_s=theme_interval_s, top_n=top_n, flow=flow)
    out: dict[str, Any] = {"scenario": name, "origin": DataOrigin.SYNTHETIC.value}
    try:
        session.open()
        out["measurement"] = MeasurementRun(rest, session, clock, cfg).run()
    except ProviderError as e:
        out["error"] = e.safe_message
    out["session"] = summarize_session(session)
    out["rest_retry"] = asdict(rest.exec.log)
    out["rest_calls"] = rest.exec.limiter.calls
    out["token_issues"] = rest.token_issues
    if name == "baseline":
        bars, complete = rest.minute_bars("900001")
        out["minute_bars"] = {"count": len(bars), "complete": complete}
        out["unsupported"] = [rest.condition_search().to_dict(), rest.intraday_investor_flow().to_dict()]
    session.close()
    out["clean_shutdown"] = {"unsubscribed": not session.subscribed}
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
    blocked_path = os.path.join(base_dir, "should_not_exist.jsonl")
    try:
        Recorder(enabled=True, provider="kiwoom", origin=DataOrigin.LIVE.value, policy=policy,
                 limits=RecordingLimits({"900001"}, 60, 1_000_000, 1), out_path=blocked_path, clock=clock)
        out["kiwoom_blocked"] = False
    except RecordingBlocked as e:
        out["kiwoom_blocked"] = True
        out["kiwoom_block_reason"] = str(e)
        out["kiwoom_file_created"] = os.path.exists(blocked_path)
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
    return {"hostname_crc": zlib.crc32(socket.gethostname().encode()) % 10_000, "python": platform.python_version(),
            "platform": platform.platform(), "clock": Clock.resolution()}


# ------------------------------------------------------------------ 실서버


class LiveGuardError(Exception):
    pass


STRIP_KEYS = {"price", "trade_value_million_krw", "cur_prc", "flu_rt", "change_rate", "name", "main_symbols", "stk_nm"}


def _strip_values(obj: Any) -> Any:
    """결과 파일에서 가격·등락률·거래대금·종목명 같은 시세 값을 제거한다(권한 미확인 상태의 원천 자료 저장 방지)."""
    if isinstance(obj, dict):
        return {k: _strip_values(v) for k, v in obj.items() if k not in STRIP_KEYS}
    if isinstance(obj, list):
        return [_strip_values(v) for v in obj]
    return obj


def _origin_for(env: str) -> DataOrigin:
    # 모의 서버 결과는 어떤 경우에도 실측(live)으로 표시하지 않는다
    return DataOrigin.LIVE if env == "real" else DataOrigin.MOCK_SERVER


def run_live(provider: str = "kiwoom", *, base: str = "runs", segment: str = "adhoc", window_s: float = 600.0,
             rank_interval_s: float = 10.0, theme_interval_s: float = 30.0, top_n: int = 3, auth_only: bool = False,
             allow_off_session: bool = False, assume_trading_day: bool = False, compare_kis: bool = False,
             flow: str = "parallel", location: str = "미기재", diagnostics: bool = False, _build: Callable[[ProviderCredentials, Clock], tuple] | None = None,
             _clock: Clock | None = None, _now: datetime | None = None) -> tuple[str, dict[str, Any]]:
    """실서버(모의 또는 운영) 측정. 결과에는 측정 통계만 남기고 시세 값은 남기지 않는다.

    _build/_clock/_now는 테스트용 주입점(가짜 서버). 주입해도 출처 표시는 자격증명의 환경(real/mock)으로만 정해진다.
    """
    creds = load_credentials(provider)
    origin = _origin_for(creds.env)
    d = run_dir(base, origin, datetime.now(tz=KST).strftime("%Y%m%dT%H%M%S") + f"_{provider}_{segment}")
    clock = _clock or Clock()
    result: dict[str, Any] = {"origin": origin.value, "provider": provider, "env": creds.env, "host": _host(),
                              "location": location[:40], "segment": segment,
                              "status": "started", "started_kst": ns_to_kst_iso(clock.wall_ns()),
                              "data_kind": "실서버 측정 통계(시세 값 제외)" if origin == DataOrigin.LIVE else "모의 서버 측정(실제 시장 실측 아님)"}
    session = None
    diag = None
    if diagnostics:
        from .diagnostics import LiveDiagnostics

        diag = LiveDiagnostics()
        result["diagnostics_file"] = "diagnostics.json"
    try:
        if top_n > MAX_SYMBOLS:
            raise LiveGuardError(f"종목 수 {top_n} > 상한 {MAX_SYMBOLS}")
        pf = preflight(provider, creds, now=_now or clock.now_kst(), segment=segment, window_s=window_s, top_n=top_n,
                       auth_only=auth_only, assume_trading_day=assume_trading_day, allow_off_session=allow_off_session,
                       compare_kis=compare_kis)
        result["preflight"] = pf
        if not pf["ok"]:
            raise LiveGuardError("사전 점검 차단: " + "; ".join(f"{c['item']}={c['detail']}" for c in pf["blocked"]))
        if provider == "kis":
            rest_k = KisRest(creds, UrllibTransport(), clock)
            t0 = clock.mono_ns()
            rest_k.token()
            result["auth"] = {"ok": True, "ms": round((clock.mono_ns() - t0) / 1e6, 3)}
            result["status"] = "completed"
            return d, result
        if _build:
            rest, session = _build(creds, clock)
        else:
            rest = KiwoomRest(creds, UrllibTransport(), clock)
            proto = KiwoomWsProtocol(rest.token)
            session = RealtimeSession(proto, lambda: WebsocketsConnection(proto.url(creds.env), clock, diag_stamps=diagnostics), clock)
        if diag is not None:
            session.diag = diag
        t0 = clock.mono_ns()
        rest.token()
        result["auth"] = {"ok": True, "ms": round((clock.mono_ns() - t0) / 1e6, 3)}
        if not auth_only:
            session.open()
            cfg = RunConfig(window_s=window_s, rank_interval_s=rank_interval_s, theme_interval_s=theme_interval_s,
                            top_n=top_n, segment=segment, flow=flow)
            result["measurement"] = _strip_values(MeasurementRun(rest, session, clock, cfg).run())
            result["session"] = summarize_session(session)
            if compare_kis:
                result["kis_compare"] = _compare_kis(rest, clock, result["measurement"])
        result["rest_retry"] = asdict(rest.exec.log)
        result["rest_calls"] = rest.exec.limiter.calls
        result["status"] = "completed"
    except (LiveGuardError, ProviderError, RateBudgetExceeded, OSError, TimeoutError, ConnectionError, RuntimeError) as e:
        # 실패 그대로 기록. 합성 결과로 대체하지 않는다. 오류 문구는 비밀값을 가리고 길이를 제한한다.
        result["status"] = "failed"
        result["error"] = REDACTOR.text(str(e))[:300]
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
        result["finished_kst"] = ns_to_kst_iso(clock.wall_ns())
        _write(d, "result.json", result)
        if diag is not None:
            rep = diag.report()
            rep.update({"origin": origin.value, "provider": provider, "segment": segment, "status": result["status"],
                        "window_planned_s": window_s})
            _write(d, "diagnostics.json", rep)
    return d, result


def _compare_kis(kiwoom_rest, clock: Clock, measurement: dict[str, Any]) -> dict[str, Any]:
    """같은 구간의 키움·KIS 완성 1분봉 비교. KIS 실시간은 평문 주소라 사용하지 않는다."""
    out: dict[str, Any] = {"realtime": {"status": "비교 불가", "reason": "KIS 공식 실시간 주소가 ws://(평문). 인증값을 평문 전송하지 않음"}}
    syms = [r["symbol"] for r in measurement.get("rounds", [])][:1]
    if not syms:
        out["bars"] = {"status": "비교 불가", "reason": "후보 없음"}
        return out
    try:
        kis = KisRest(load_credentials("kis"), UrllibTransport(), clock)
        now = clock.now_kst()
        kb, _ = kiwoom_rest.minute_bars(syms[0])
        sb, _ = kis.minute_bars(syms[0], until_hhmmss=now.strftime("%H%M%S"))
        cut = now.strftime("%Y%m%d%H%M")
        out["bars"] = {"symbol": syms[0]} | compare_bars(kb, sb, completed_before=cut)
    except (ProviderError, RateBudgetExceeded, OSError) as e:
        out["bars"] = {"status": "실패", "reason": REDACTOR.text(str(e))[:200]}
    return out


def summarize_runs(base: str = "runs") -> dict[str, Any]:
    """runs/ 아래 결과를 출처별로 나눠 구간 표를 만든다. 모의·합성은 실측 표에 들어가지 않는다."""
    table: dict[str, list[dict[str, Any]]] = {"live": [], "mock_server": [], "synthetic": []}
    for origin in table:
        root = os.path.join(base, origin)
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            p = os.path.join(root, name, "result.json")
            if not os.path.exists(p):
                continue
            r = json.load(open(p, encoding="utf-8"))
            if r.get("origin") != origin:
                continue  # 폴더와 출처 표기가 다르면 제외(승격 방지)
            m = r.get("measurement") or {}
            w = m.get("window") or {}
            rp, tp = m.get("rank_poll") or {}, m.get("theme_poll") or {}
            se = r.get("session") or {}
            table[origin].append({
                "run": name, "origin": origin, "status": r.get("status"), "location": r.get("location"), "platform": (r.get("host") or {}).get("platform"),
                "segment": w.get("segment"), "mode": w.get("mode"), "market_session": "KRX 정규장",
                "start_kst": w.get("start_kst"), "end_kst": w.get("end_kst"), "actual_s": w.get("actual_s"),
                "partial": w.get("partial"), "partial_reasons": w.get("partial_reasons"),
                "symbols": se.get("symbols_observed"), "events": se.get("events"),
                "rank": {k: rp.get(k) for k in ("requests", "successes", "first_success_kst", "last_success_kst",
                                                "max_gap_between_successes_s", "failures")},
                "theme": {k: tp.get(k) for k in ("requests", "successes", "first_success_kst", "last_success_kst",
                                                 "max_gap_between_successes_s", "failures")},
                "error": r.get("error"),
            })
    full_live = [x for x in table["live"] if x["mode"] == "full" and x["status"] == "completed" and not x["partial"]]
    segs = {x["segment"] for x in full_live}
    table["two_segment_status"] = {
        "early": "충족" if "early" in segs else "미측정",
        "regular": "충족" if "regular" in segs else "미측정",
        "verdict": ("두 구간 600초 실측 확보" if {"early", "regular"} <= segs
                    else "미완료: 운영 서버(live) 출처의 완전한 600초 측정이 장 초반·정규장 각각 필요. 모의·합성·짧은 시험은 세지 않음"),
    }
    return table
