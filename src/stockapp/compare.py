"""장 초반 실측 결과와 일반 장중 결과 비교(로컬 요약 도구).

- 출처(live/mock_server/synthetic)·공급원·거래소·구간·관찰 규모·계측 버전을 먼저 확인한다.
- 양쪽에 모두 있는 공통 지표만 비교하고, 없는 필드는 '미측정'으로 둔다.
- 한 번의 실측으로 운영 한도를 자동 확정하지 않는다(결과에 권고만 남김).
- 권한 검토와 PostgreSQL 검증은 별도 항목으로 유지한다.
"""

from __future__ import annotations

import json
import os
from typing import Any

UNM = "미측정"


def _load(path: str) -> dict[str, Any]:
    p = path if path.endswith(".json") else os.path.join(path, "result.json")
    r = json.load(open(p, encoding="utf-8"))
    d = os.path.dirname(p)
    dp = os.path.join(d, r.get("diagnostics_file") or "diagnostics.json")
    r["_diag"] = json.load(open(dp, encoding="utf-8")) if os.path.exists(dp) else None
    r["_path"] = p
    return r


def _get(obj: Any, path: str) -> Any:
    cur = obj
    for k in path.split("."):
        if isinstance(cur, dict) and k in cur:
            cur = cur[k]
        else:
            return UNM
    if isinstance(cur, dict) and cur.get("status") == "미측정":
        return UNM
    return cur


METRICS = [
    ("이벤트 수", "session.events", None),
    ("메시지 수", "session.messages", None),
    ("관찰 종목 수", "session.symbols_observed", None),
    ("실제 관측 시간(초)", "measurement.window.actual_s", None),
    ("처리시간 중앙값(ms)", "session.processing_ms.median", None),
    ("처리시간 p95(ms)", "session.processing_ms.p95", None),
    ("처리시간 최대(ms)", "session.processing_ms.max", None),
    ("종목별 도착 간격 p95(초)", "session.inter_arrival_s.p95", None),
    ("데이터 나이 p95(초)", "session.data_age_s.p95", None),
    ("재접속 횟수", "session.reconnects", len),
    ("순위 조회 성공", "measurement.rank_poll.successes", None),
    ("순위 조회 최대 공백(초)", "measurement.rank_poll.max_gap_between_successes_s", None),
    ("테마 조회 성공", "measurement.theme_poll.successes", None),
    ("발견→첫 체결 p95(ms)", "measurement.end_to_end_summary.discovery_to_first_trade_ms.p95", None),
    ("발견→첫 호가 p95(ms)", "measurement.end_to_end_summary.discovery_to_first_quote_ms.p95", None),
]
DIAG = [
    ("[진단] 1초 구간 이벤트 최대", "events_per_bin.1s.max"),
    ("[진단] 1초 구간 이벤트 p95", "events_per_bin.1s.p95"),
    ("[진단] 100ms 구간 이벤트 최대", "events_per_bin.100ms.max"),
    ("[진단] 수신→주 스레드 p95(ms)", "stages_ms.reader_to_main.p95"),
    ("[진단] 수신→주 스레드 최대(ms)", "stages_ms.reader_to_main.max"),
    ("[진단] 파싱 p95(ms)", "stages_ms.classify_parse.p95"),
    ("[진단] 순위 조회 정체 최대(ms)", "loop_stall_ms.rank_poll.max"),
    ("[진단] 루프 정체 합계(초)", "loop_stall_ms.total_s"),
    ("[진단] 전달 큐 최대(건)", "receive_handoff_queue.max"),
]


def compare(early_path: str, regular_path: str) -> dict[str, Any]:
    a, b = _load(early_path), _load(regular_path)

    def meta(r: dict) -> dict[str, Any]:
        m = r.get("measurement") or {}
        return {"origin": r.get("origin"), "provider": r.get("provider"), "env": r.get("env"), "status": r.get("status"),
                "segment": r.get("segment"), "exchange": (m.get("config") or {}).get("exchange", UNM),
                "window_mode": (m.get("window") or {}).get("mode", UNM), "partial": (m.get("window") or {}).get("partial", UNM),
                "start_kst": (m.get("window") or {}).get("start_kst", UNM), "top_n": (m.get("config") or {}).get("top_n", UNM),
                "diag_version": (r["_diag"] or {}).get("diag_version", UNM), "location": r.get("location"), "path": r["_path"]}

    ma, mb = meta(a), meta(b)
    warnings = []
    for k in ("origin", "provider", "exchange", "top_n"):
        if ma[k] != mb[k]:
            warnings.append(f"{k} 다름: {ma[k]} vs {mb[k]} → 같은 조건 비교 아님")
    if ma["origin"] != "live" or mb["origin"] != "live":
        warnings.append("운영 서버(live) 실측이 아닌 결과가 있음 → 실측 비교로 쓰지 않음")
    if ma["segment"] != "early":
        warnings.append(f"첫 번째 결과 구간이 early가 아님({ma['segment']})")
    if mb["segment"] not in ("regular", "adhoc"):
        warnings.append(f"두 번째 결과 구간이 regular가 아님({mb['segment']})")
    for name, m in (("장 초반", ma), ("일반 장중", mb)):
        if m["partial"] is True or m["window_mode"] != "full":
            warnings.append(f"{name}: 600초 완전 측정 아님(partial={m['partial']}, mode={m['window_mode']})")
        if m["diag_version"] == UNM:
            warnings.append(f"{name}: 진단 파일 없음 → 구간별 최대·단계 지연은 미측정")
    rows = []
    for label, path, fn in METRICS:
        va, vb = _get(a, path), _get(b, path)
        if fn and va != UNM:
            va = fn(va)
        if fn and vb != UNM:
            vb = fn(vb)
        rows.append(_row(label, va, vb))
    for label, path in DIAG:
        rows.append(_row(label, _get(a["_diag"], path) if a["_diag"] else UNM, _get(b["_diag"], path) if b["_diag"] else UNM))
    return {"early": ma, "regular": mb, "warnings": warnings, "rows": rows,
            "decision": "자동 확정하지 않음: 큐 용량·묶음 크기·조회 간격 등 운영 한도는 여러 번의 실측과 사람 검토 뒤 설정(measured=true)으로 바꾼다",
            "separate_items": ["이용 권한(저장·재생·제3자·AI) 검토는 별도", "PostgreSQL 운영 위치 검증은 별도(격리 임시 클러스터 시험만 완료)"]}


def _row(label: str, va: Any, vb: Any) -> dict[str, Any]:
    ratio = None
    if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and vb:
        ratio = round(va / vb, 3)
    return {"metric": label, "early": va, "regular": vb, "early_over_regular": ratio if ratio is not None else (UNM if UNM in (va, vb) else None)}


def to_markdown(c: dict[str, Any]) -> str:
    out = ["# 장 초반 vs 일반 장중 비교", "", f"- 장 초반: `{c['early']['path']}` (출처 {c['early']['origin']}, 구간 {c['early']['segment']}, 진단 {c['early']['diag_version']})",
           f"- 일반 장중: `{c['regular']['path']}` (출처 {c['regular']['origin']}, 구간 {c['regular']['segment']}, 진단 {c['regular']['diag_version']})", ""]
    if c["warnings"]:
        out += ["## 주의", ""] + [f"- {w}" for w in c["warnings"]] + [""]
    out += ["| 지표 | 장 초반 | 일반 장중 | 비(초반/일반) |", "|---|---|---|---|"]
    for r in c["rows"]:
        out.append(f"| {r['metric']} | {r['early']} | {r['regular']} | {r['early_over_regular'] if r['early_over_regular'] is not None else ''} |")
    out += ["", f"- {c['decision']}"] + [f"- {x}" for x in c["separate_items"]]
    return "\n".join(out) + "\n"
