"""초기 검증 후보 12개와 ORB 이야기 사례. 수치는 설명용 실험 설정이며 검증된 수익 기준이 아니다(experimental=True)."""

from __future__ import annotations

from typing import Any

EXIT_DEFAULT = {"stop_pct": -2.0, "target_pct": 3.0, "time_exit_min": 60, "eod": True}


def C(id_: str, ind: str, cmp: str, value: float, **kw) -> dict[str, Any]:
    return {"op": "CMP", "id": id_, "ind": ind, "cmp": cmp, "value": value, **kw}


def X(id_: str, ind: str, ref: dict, direction: str = "up", **kw) -> dict[str, Any]:
    return {"op": "CROSS", "id": id_, "ind": ind, "ref": ref, "dir": direction, **kw}


def _t(key, name, root, desc, *, needs=None, level="minute") -> dict[str, Any]:
    return {"key": key, "name": name, "description": desc, "experimental": True, "root": root,
            "exit": dict(EXIT_DEFAULT), "needs_theme": needs == "theme", "level": level}


TECHNIQUES: list[dict[str, Any]] = [
    _t("market_breadth", "시장 상승 종목 비율", C("c1", "market_adv_ratio", ">=", 0.6),
       "시장 전체에서 오른 종목 비율이 60% 이상"),
    _t("theme_value_up", "테마 거래대금 증가", C("c1", "theme_value_ratio", ">=", 1.5, theme="T04"),
       "테마 거래대금이 전일 같은 시각보다 1.5배 이상", needs="theme"),
    _t("theme_corise", "테마 동반 상승", C("c1", "theme_breadth", ">=", 0.6, theme="T04"),
       "테마 구성 종목 중 60% 이상 상승", needs="theme"),
    _t("theme_rs", "테마 상대강도", C("c1", "theme_rel_strength", ">=", 1.0, theme="T04"),
       "테마 평균 등락률이 지수보다 1%p 이상 높음", needs="theme"),
    _t("value_top", "거래대금 상위 종목", C("c1", "value_rank", "<=", 10), "누적 거래대금 10위 이내"),
    _t("relvol_surge", "상대 거래량 급증", C("c1", "rel_volume_cum", ">=", 2.0), "같은 시각 평소(5일 평균)보다 누적 거래량 2배 이상"),
    _t("stock_rs", "종목 상대강도", C("c1", "rel_strength", ">=", 2.0), "종목 등락률이 지수보다 2%p 이상 높음"),
    _t("orb5", "5분 ORB", {"op": "AND", "id": "g1", "args": [
        X("c1", "close", {"ind": "or_high", "params": {"window": 5}}),
        C("c2", "rel_volume_1m", ">=", 2.0)]}, "첫 5분 고가를 거래 2배와 함께 상향 돌파"),
    _t("orb15", "15분 ORB", {"op": "AND", "id": "g1", "args": [
        X("c1", "close", {"ind": "or_high", "params": {"window": 15}}),
        C("c2", "rel_volume_1m", ">=", 2.0)]}, "첫 15분 고가를 거래 2배와 함께 상향 돌파"),
    _t("vwap_cross", "VWAP 상향 돌파", X("c1", "close", {"ind": "vwap"}), "종가가 VWAP를 아래에서 위로 돌파"),
    _t("exec_strength", "체결강도 증가", C("c1", "exec_strength", ">=", 120.0),
       "체결강도 120% 이상(키움 실시간 체결 FID 228, 실시세만. 합성 분봉 자료로는 평가 불가)", level="trade"),
    _t("pullback_rebound", "거래량 감소 후 눌림목 반등", {"op": "THEN", "id": "p1", "steps": [
        {"cond": C("s1", "change_pct", ">=", 3.0)},
        {"cond": {"op": "AND", "id": "s2", "args": [C("s2a", "drawdown_pct", "<=", -1.0), C("s2b", "vol_trend", "<=", 0.8)]}, "within_min": 60},
        {"cond": C("s3", "change_3m", ">=", 0.8), "within_min": 45}],
        "invalidate": C("v1", "drawdown_pct", "<=", -4.0), "reset": "restart"},
       "3% 이상 상승 → 60분 안에 고점 대비 1% 이상 조정·거래 감소 → 45분 안에 3분 0.8% 반등. 고점 대비 -4%면 무효"),
    _t("failed_breakout", "고점 돌파 실패", {"op": "THEN", "id": "p1", "steps": [
        {"cond": X("s1", "close", {"ind": "prev_high"})},
        {"cond": X("s2", "close", {"ind": "prev_high"}, "down"), "within_min": 10}]},
       "전일 고가를 돌파한 뒤 10분 안에 다시 아래로(실패 패턴 관찰용)"),
]

ORB_STORY = {
    "key": "orb_story", "name": "5분 ORB 유지 확인(이야기 사례)", "experimental": True,
    "description": "첫 5분 고가를 거래 2배와 함께 넘은 뒤 10분 동안 그 위에서 유지되는지 본다. 유지 중 기준선 아래로 내려오면 무효",
    "root": {"op": "THEN", "id": "p1", "steps": [
        {"cond": {"op": "AND", "id": "s1", "args": [
            X("s1a", "close", {"ind": "or_high", "params": {"window": 5}}),
            C("s1b", "rel_volume_1m", ">=", 2.0)]}},
        {"cond": C("s2", "dist_or_high_pct", ">=", 0.0, params={"window": 5}), "hold_min": 10, "within_min": 15}],
        "invalidate": C("v1", "dist_or_high_pct", "<", 0.0, params={"window": 5}), "reset": "restart"},
    "exit": dict(EXIT_DEFAULT), "level": "minute",
}


def by_key(k: str) -> dict[str, Any]:
    if k == "orb_story":
        return ORB_STORY
    for t in TECHNIQUES:
        if t["key"] == k:
            return t
    raise KeyError(k)
