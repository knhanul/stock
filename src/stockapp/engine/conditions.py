"""조건식 트리(AST)·조합 검증·평가.

지원 연산: AND, OR, NOT, THEN(단계별 WITHIN·HOLD), HOLD, CROSS, COUNT, RESET·INVALIDATE(패턴 속성).
미지원 연산은 생략하지 않고 '미지원'으로 차단한다.

조합 검증 규칙(CLAUDE.md 5절)
1. 같은 NodeKey(종목·시간 단위·창·단위·비교 집단·산식 버전·완성 봉)의 동시 AND 비교만 범위 교집합으로 좁힌다.
   경계 포함 여부를 보존하고, 통합 후에도 원래 조건 ID와 변환 근거를 남긴다. 계산은 노드당 한 번.
2. OR 대안, THEN의 과거·현재 단계는 합치지 않는다.
3. 교집합이 비면 '충돌'로 실행·활성화를 차단한다. 미지원 연산도 차단한다.
   필요한 자료가 없어 평가할 수 없는 것('데이터 부재')과 단위가 다른 것('단위 불일치')은 논리 충돌과 구분한다.
4. 같은 원천(거래량·거래대금 등)을 쓰는 서로 다른 지표는 '근거 중복'으로 표시하고 독립 증거로 가산하지 않는다.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from ..josa import josa
from .indicators import DATA_LEVEL, IND, LEVEL_KO, LEVEL_ORDER, NodeKey, node_key

SUPPORTED = {"AND", "OR", "NOT", "THEN", "HOLD", "CROSS", "COUNT", "CMP"}
CMPS = {">=", ">", "<=", "<", "=="}
INF = float("inf")


def spec_hash(spec: dict) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


# ------------------------------------------------------------------ 범위
@dataclass
class Interval:
    lo: float = -INF
    hi: float = INF
    lo_incl: bool = False
    hi_incl: bool = False

    @staticmethod
    def of_leaf(leaf: dict) -> "Interval":
        if "min" in leaf or "max" in leaf:
            return Interval(leaf.get("min", -INF) if leaf.get("min") is not None else -INF,
                            leaf.get("max", INF) if leaf.get("max") is not None else INF,
                            bool(leaf.get("min_incl", True)), bool(leaf.get("max_incl", True)))
        op, v = leaf["cmp"], float(leaf["value"])
        return {">=": Interval(v, INF, True, False), ">": Interval(v, INF, False, False), "<=": Interval(-INF, v, False, True),
                "<": Interval(-INF, v, False, False), "==": Interval(v, v, True, True)}[op]

    def intersect(self, o: "Interval") -> "Interval":
        if self.lo > o.lo:
            lo, li = self.lo, self.lo_incl
        elif o.lo > self.lo:
            lo, li = o.lo, o.lo_incl
        else:
            lo, li = self.lo, self.lo_incl and o.lo_incl
        if self.hi < o.hi:
            hi, hii = self.hi, self.hi_incl
        elif o.hi < self.hi:
            hi, hii = o.hi, o.hi_incl
        else:
            hi, hii = self.hi, self.hi_incl and o.hi_incl
        return Interval(lo, hi, li, hii)

    def empty(self) -> bool:
        return self.lo > self.hi or (self.lo == self.hi and not (self.lo_incl and self.hi_incl))

    def contains(self, x: float) -> bool:
        if x < self.lo or (x == self.lo and not self.lo_incl):
            return False
        if x > self.hi or (x == self.hi and not self.hi_incl):
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        f = lambda v: None if v in (INF, -INF) else v  # noqa: E731
        return {"min": f(self.lo), "max": f(self.hi), "min_incl": self.lo_incl, "max_incl": self.hi_incl}

    def text(self, unit: str = "") -> str:
        a = "" if self.lo == -INF else f"{self.lo:g}{unit} {'이상' if self.lo_incl else '초과'}"
        b = "" if self.hi == INF else f"{self.hi:g}{unit} {'이하' if self.hi_incl else '미만'}"
        return " ~ ".join(x for x in (a, b) if x) or "제한 없음"


# ------------------------------------------------------------------ 분석
def _kind(n: dict) -> str:
    op = n.get("op", "CMP")
    return op


def _leaf_key(n: dict, target: str) -> NodeKey:
    t = target
    scope = IND[n["ind"]].scope
    if scope == "market":
        t = "MARKET"
    elif scope == "theme":
        t = n.get("theme") or "THEME?"
    return node_key(n["ind"], t, n.get("params"))


def analyze(spec: dict, target: str = "SYMBOL", *, data_level: str = DATA_LEVEL) -> dict[str, Any]:
    """조합 검증. status: valid | conflict | unsupported | unit_mismatch | data_missing | invalid
    data_level: 보유 자료 수준(repo.data_level). 합성은 minute, 실시세는 trade(체결강도 사용 가능)."""
    errors: list[dict] = []
    conflicts: list[dict] = []
    data_missing: list[dict] = []
    unit_err: list[dict] = []
    merged: list[dict] = []
    warnings: list[dict] = []
    nodes: set[NodeKey] = set()
    ids: set[str] = set()

    def leaf_check(n: dict) -> NodeKey | None:
        cid = n.get("id")
        if not cid:
            errors.append({"reason": "조건 ID 없음", "cond": n})
            return None
        if cid in ids:
            errors.append({"cond": cid, "reason": "조건 ID 중복"})
        ids.add(cid)
        ind = n.get("ind")
        if ind not in IND:
            errors.append({"cond": cid, "reason": f"알 수 없는 지표: {ind}"})
            return None
        d = IND[ind]
        if n.get("unit") and n["unit"] != d.unit:
            unit_err.append({"cond": cid, "reason": f"단위 불일치: 지표 {d.ko}는 '{d.unit}', 조건 값은 '{n['unit']}'"})
        if "cmp" in n and n["cmp"] not in CMPS:
            errors.append({"cond": cid, "reason": f"지원하지 않는 비교: {n['cmp']}"})
        if LEVEL_ORDER[d.level] > LEVEL_ORDER[data_level]:
            data_missing.append({"cond": cid, "indicator": ind,
                                 "reason": f"{d.ko}: {LEVEL_KO[d.level]} 자료 필요(보유: {LEVEL_KO[data_level]}). {d.note}".strip()})
        for pk, pv in (n.get("params") or {}).items():
            if pk == "window" and (not isinstance(pv, (int, float)) or int(pv) != pv or pv < 1):
                errors.append({"cond": cid, "field": "params.window", "reason": f"기간은 1 이상의 정수(분)여야 합니다: {pv}"})
        if "cmp" in n and not isinstance(n.get("value"), (int, float)):
            errors.append({"cond": cid, "field": "value", "reason": "기준값은 숫자여야 합니다"})
        if d.scope == "theme" and not n.get("theme"):
            errors.append({"cond": cid, "reason": "테마 지표에는 theme 지정 필요"})
        k = _leaf_key(n, target)
        nodes.add(k)
        return k

    def walk(n: dict, ctx_path: str) -> None:
        op = _kind(n)
        if op not in SUPPORTED:
            errors.append({"cond": n.get("id"), "reason": f"미지원 연산 '{op}'(생략하지 않고 차단)", "unsupported": True})
            return
        if op == "CMP":
            leaf_check(n)
            return
        if op == "CROSS":
            k = leaf_check(n)
            ref = n.get("ref") or {}
            for pk, pv in (ref.get("params") or {}).items():
                if pk == "window" and (not isinstance(pv, (int, float)) or int(pv) != pv or pv < 1):
                    errors.append({"cond": n.get("id"), "field": "ref.params.window", "reason": f"기간은 1 이상의 정수(분)여야 합니다: {pv}"})
            if "ind" in ref:
                if ref["ind"] not in IND:
                    errors.append({"cond": n.get("id"), "reason": f"알 수 없는 기준 지표: {ref['ind']}"})
                else:
                    rk = node_key(ref["ind"], target, ref.get("params"))
                    nodes.add(rk)
                    if k and IND[ref["ind"]].unit != IND[n["ind"]].unit:
                        unit_err.append({"cond": n.get("id"), "reason": f"CROSS 단위 불일치: {IND[n['ind']].unit} vs {IND[ref['ind']].unit}"})
                    if LEVEL_ORDER[IND[ref["ind"]].level] > LEVEL_ORDER[data_level]:
                        data_missing.append({"cond": n.get("id"), "indicator": ref["ind"], "reason": "기준 지표 자료 부재"})
            elif "value" not in ref:
                errors.append({"cond": n.get("id"), "reason": "CROSS 기준(ref) 필요"})
            return
        if op in ("AND", "OR"):
            args = n.get("args") or []
            if not args:
                errors.append({"cond": n.get("id"), "reason": f"{op}에 조건 없음"})
            for a in args:
                walk(a, ctx_path + op)
            if op == "AND":
                and_merge(args)
            return
        if op == "NOT":
            walk(n["arg"], ctx_path + "NOT")
            return
        if op in ("HOLD", "COUNT"):
            if op == "HOLD" and int(n.get("minutes", 0)) < 1:
                errors.append({"cond": n.get("id"), "reason": "HOLD 유지 시간(분) ≥ 1"})
            if op == "COUNT" and (int(n.get("min_count", 0)) < 1 or int(n.get("window", 0)) < 1):
                errors.append({"cond": n.get("id"), "reason": "COUNT 횟수·창 ≥ 1"})
            walk(n["arg"], ctx_path + op)
            return
        if op == "THEN":
            steps = n.get("steps") or []
            if len(steps) < 2:
                errors.append({"cond": n.get("id"), "reason": "THEN은 2단계 이상"})
            for i, st in enumerate(steps):
                if st.get("hold_min") is not None and (not isinstance(st["hold_min"], (int, float)) or st["hold_min"] < 0):
                    errors.append({"cond": n.get("id"), "field": f"steps.{i}.hold_min", "reason": f"{i + 1}단계 유지 시간은 0분 이상"})
                if i > 0 and st.get("within_min") is not None and int(st["within_min"]) < 1:
                    errors.append({"cond": n.get("id"), "reason": f"{i + 1}단계 WITHIN ≥ 1분"})
                walk(st["cond"], ctx_path + f"THEN{i}")  # 단계끼리는 교집합하지 않는다
            if n.get("invalidate"):
                walk(n["invalidate"], ctx_path + "INV")
            if n.get("reset", "restart") not in ("restart", "stop"):
                errors.append({"cond": n.get("id"), "reason": "RESET 규칙은 restart 또는 stop"})

    def and_merge(args: list[dict]) -> None:
        groups: dict[NodeKey, list[dict]] = {}
        for a in args:
            if _kind(a) == "CMP" and a.get("ind") in IND:
                groups.setdefault(_leaf_key(a, target), []).append(a)
        for k, leaves in groups.items():
            iv = Interval()
            for lf in leaves:
                iv = iv.intersect(Interval.of_leaf(lf))
            if len(leaves) > 1:
                rec = {"node": k.label(), "from": [lf["id"] for lf in leaves], "merged": iv.to_dict(),
                       "text": iv.text(IND[k.ind].unit), "rule": "같은 기준의 동시 AND → 범위 교집합(경계 포함 여부 보존)"}
                merged.append(rec)
            if iv.empty():
                conflicts.append({"conds": [lf["id"] for lf in leaves], "node": k.label(),
                                  "reason": f"같은 시점·같은 기준({IND[k.ind].ko})에서 동시에 만족할 수 없음(교집합 공집합)"})
        srcs: dict[str, list[str]] = {}
        for a in args:
            if _kind(a) in ("CMP", "CROSS") and a.get("ind") in IND:
                srcs.setdefault(IND[a["ind"]].source, []).append(a["ind"])
        for src, inds in srcs.items():
            if len(set(inds)) > 1:
                warnings.append({"reason": f"근거 중복: {', '.join(IND[i].ko for i in sorted(set(inds)))}는 같은 원천({src})을 써서 독립 증거로 가산하지 않음"})

    root = spec.get("root")
    if not isinstance(root, dict):
        return {"status": "invalid", "ok": False, "errors": [{"reason": "root 조건 없음"}], "conflicts": [], "data_missing": [],
                "unit_mismatch": [], "merged": [], "warnings": [], "nodes": 0}
    walk(root, "")
    unsupported = [e for e in errors if e.get("unsupported")]
    if conflicts:
        status = "conflict"
    elif unsupported:
        status = "unsupported"
    elif errors:
        status = "invalid"
    elif unit_err:
        status = "unit_mismatch"
    elif data_missing:
        status = "data_missing"
    else:
        status = "valid"
    labels = {"valid": "실행 가능", "conflict": "논리 충돌(실행 차단)", "unsupported": "미지원 연산(실행 차단)", "invalid": "형식 오류(실행 차단)",
              "unit_mismatch": "단위 불일치(실행 차단)", "data_missing": "필요 데이터 없음(평가 불가, 논리 충돌 아님)"}
    return {"status": status, "label": labels[status], "ok": status == "valid", "errors": errors, "conflicts": conflicts,
            "data_missing": data_missing, "unit_mismatch": unit_err, "merged": merged, "warnings": warnings,
            "nodes": len(nodes), "node_labels": sorted(k.label() for k in nodes)}


# ------------------------------------------------------------------ 평가
class Evaluator:
    """한 종목·하루에 대해 분 단위 3값 논리(True/False/None=알 수 없음) 시계열을 계산한다. 노드 계산은 SeriesEngine이 공유."""

    def __init__(self, engine, symbol: str) -> None:
        self.e = engine
        self.sym = symbol
        self._memo: dict[int, list] = {}

    def key(self, n: dict) -> NodeKey:
        return _leaf_key(n, self.sym)

    def vals(self, n: dict) -> list:
        return self.e.series(self.key(n))

    def eval(self, n: dict) -> list:
        mid = id(n)
        if mid in self._memo:
            return self._memo[mid]
        op = _kind(n)
        if op == "CMP":
            iv = Interval.of_leaf(n)
            s = self.vals(n)
            out = [None if v is None else iv.contains(v) for v in s]
        elif op == "AND":
            parts = [self.eval(a) for a in n["args"]]
            out = []
            for i in range(len(parts[0])):
                xs = [p[i] for p in parts]
                out.append(False if any(x is False for x in xs) else (None if any(x is None for x in xs) else True))
        elif op == "OR":
            parts = [self.eval(a) for a in n["args"]]
            out = []
            for i in range(len(parts[0])):
                xs = [p[i] for p in parts]
                out.append(True if any(x is True for x in xs) else (None if any(x is None for x in xs) else False))
        elif op == "NOT":
            out = [None if x is None else not x for x in self.eval(n["arg"])]
        elif op == "CROSS":
            a = self.vals(n)
            ref = n["ref"]
            b = self.e.series(node_key(ref["ind"], self.sym, ref.get("params"))) if "ind" in ref else [float(ref["value"])] * len(a)
            up = n.get("dir", "up") == "up"
            out = [None]
            for i in range(1, len(a)):
                if None in (a[i], a[i - 1], b[i], b[i - 1]):
                    out.append(None)
                else:
                    out.append((a[i - 1] <= b[i - 1] and a[i] > b[i]) if up else (a[i - 1] >= b[i - 1] and a[i] < b[i]))
        elif op == "HOLD":
            x = self.eval(n["arg"])
            m = int(n["minutes"])
            out = []
            for i in range(len(x)):
                w = x[max(0, i - m + 1):i + 1]
                out.append(None if i < m - 1 or any(v is None for v in w) else all(w))
        elif op == "COUNT":
            x = self.eval(n["arg"])
            w, need = int(n["window"]), int(n["min_count"])
            out = []
            for i in range(len(x)):
                seg = x[max(0, i - w + 1):i + 1]
                out.append(True if sum(1 for v in seg if v) >= need else (None if any(v is None for v in seg) else False))
        elif op == "THEN":
            out = [st["state"] == "충족" for st in self.then_states(n)]
        else:
            raise ValueError(f"미지원 연산 {op}")
        self._memo[mid] = out
        return out

    def then_states(self, n: dict, upto: int | None = None) -> list[dict]:
        """순차 패턴 상태 머신. 분마다 {state, step, events}.
        state: 대기 | 형성 중 | 충족 | 무효 | 알 수 없음. 무효 후 reset=restart면 다음 분부터 다시 관찰(재관찰)."""
        steps = n["steps"]
        conds = [self.eval(s["cond"]) for s in steps]
        inv = self.eval(n["invalidate"]) if n.get("invalidate") else None
        reset = n.get("reset", "restart")
        max_occ = int(n.get("max_occurrences", 1))
        L = len(conds[0]) if upto is None else min(upto, len(conds[0]))
        k, t_prev, hold_start, occ, stopped = 0, None, None, 0, False
        out: list[dict] = []
        for i in range(L):
            ev: list[dict] = []
            if stopped:
                out.append({"state": "무효", "step": 0, "events": ev})
                continue
            if k > 0 and inv is not None and inv[i] is True:
                ev.append({"type": "무효", "reason": f"무효 조건 충족({n['invalidate'].get('id', '')})"})
                k, t_prev, hold_start = 0, None, None
                stopped = reset == "stop"
                out.append({"state": "무효", "step": 0, "events": ev})
                continue
            if k == len(steps):
                if occ >= max_occ:
                    out.append({"state": "충족", "step": k, "events": ev})
                    continue
                k, t_prev = 0, None
            within = steps[k].get("within_min") if k > 0 else None
            if within is not None and t_prev is not None and i - t_prev > int(within):
                ev.append({"type": "초기화", "reason": f"{k + 1}단계가 {within}분 안에 충족되지 않음"})
                k, t_prev, hold_start = 0, None, None
            c = conds[k][i]
            if c is None:
                state = "알 수 없음"
            elif c:
                hold = int(steps[k].get("hold_min", 0) or 0)
                done = True
                if hold:
                    hold_start = i if hold_start is None else hold_start
                    done = i - hold_start + 1 >= hold
                if done:
                    ev.append({"type": "단계 충족", "step": k + 1})
                    t_prev, hold_start = i, None
                    k += 1
                    if k == len(steps):
                        occ += 1
                state = "충족" if k == len(steps) else ("형성 중" if (k > 0 or hold_start is not None) else "대기")
            else:
                if hold_start is not None:
                    ev.append({"type": "유지 실패", "step": k + 1})
                    hold_start = None
                state = "형성 중" if k > 0 else "대기"
            out.append({"state": state, "step": k, "events": ev})
        return out


def leaves(n: dict) -> list[dict]:
    op = _kind(n)
    if op in ("CMP", "CROSS"):
        return [n]
    if op in ("AND", "OR"):
        return [x for a in n["args"] for x in leaves(a)]
    if op in ("NOT", "HOLD", "COUNT"):
        return leaves(n["arg"])
    if op == "THEN":
        out = [x for s in n["steps"] for x in leaves(s["cond"])]
        if n.get("invalidate"):
            out += leaves(n["invalidate"])
        return out
    return []


def describe_leaf(n: dict) -> str:
    d = IND.get(n.get("ind"), None)
    name = d.ko if d else n.get("ind")
    if _kind(n) == "CROSS":
        ref = n.get("ref", {})
        rn = IND[ref["ind"]].ko if "ind" in ref else f"{ref.get('value')}"
        return f"{josa(name, '이', '가')} {josa(rn, '을', '를')} {'상향' if n.get('dir', 'up') == 'up' else '하향'} 돌파"
    if "cmp" in n:
        return f"{name} {n['cmp']} {n['value']}{d.unit if d else ''}"
    return f"{name} {Interval.of_leaf(n).text(d.unit if d else '')}"


def clone(spec: dict) -> dict:
    return copy.deepcopy(spec)
