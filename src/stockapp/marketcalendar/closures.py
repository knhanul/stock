"""휴장·특별 거래시간 목록. 거래일 달력(autocollect.markets.Calendar)에 가장 낮은 우선순위로 합친다.

- 목록 파일 범위 안의 평일은 휴장으로 적힌 날이 아니면 거래일이다(official). 범위 밖 평일은 '달력 미확인'으로 남는다.
- level=law: 공휴일 규정으로 미리 계산한 날(거래소 공지 전). 화면은 쉬는 날로 다루되 만기일은 '확인 중'으로 표시한다.
- announced: 뒤늦게 정해진 임시공휴일의 발표일. 그 전 시점을 재현할 때는 거래일로 본다.
- 행 형식 {"o": 1|0, "c": 마감|None, "v": 근거, "op": 늦은 개장, "why": 휴장 사유, "lv": official|law, "an": 발표일}
"""

from __future__ import annotations

import csv
import os
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

FILE = os.path.join(os.path.dirname(__file__), "data", "closures.csv")
COVER = {"KRX": ("2016-01-01", "2026-12-31"), "NYSE": ("2016-01-01", "2029-12-31")}      # 빠짐없이 확인한 범위
OFFICIAL, LAW, BROKER = "거래소 휴장일 목록", "공휴일 규정으로 계산(거래소 공지 전)", "증권사 휴장일 조회"
META_BROKER = "mc.krx_open"             # {"days": {날짜: 1|0}, "at": 받은 시각} — 한국투자증권 휴장일 조회 결과(운영 DB 에만 짧게 둔다)


@lru_cache(maxsize=1)
def _file() -> dict[str, dict[str, dict[str, Any]]]:
    out: dict[str, dict[str, dict[str, Any]]] = {m: {} for m in COVER}
    for m, (a, b) in COVER.items():
        d, end = date.fromisoformat(a), date.fromisoformat(b)
        while d <= end:
            if d.weekday() < 5:
                out[m][d.isoformat()] = {"o": 1, "c": None, "v": OFFICIAL, "lv": "official"}
            d += timedelta(days=1)
    with open(FILE, encoding="utf-8") as f:
        for r in csv.DictReader(x for x in f if not x.startswith("#")):
            row: dict[str, Any] = {"o": 0 if r["kind"] == "closed" else 1, "c": r["close_local"] or None, "v": OFFICIAL if r["level"] == "official" else LAW, "lv": r["level"], "why": r["reason"]}
            if r["open_local"]:
                row["op"] = r["open_local"]
            if r["announced"]:
                row["an"] = r["announced"]
            out[r["market"]][r["date"]] = row
    return out


def merge(data: dict[str, dict[str, dict[str, Any]]], broker: dict[str, int] | None = None) -> dict[str, dict[str, dict[str, Any]]]:
    """기존 달력(우선) 아래에 목록을 깐다. 휴장 사유·발표일·늦은 개장은 기존 행에 없으면 채운다."""
    out = dict(data)
    for m, base in _file().items():
        cur = dict(base)
        if m == "KRX":
            for d, o in (broker or {}).items():
                old = cur.get(d)
                if old is None or old["lv"] == "law":                          # 거래소 목록이 있는 날은 덮어쓰지 않는다
                    cur[d] = {**(old if old and old["o"] == o else {}), "o": int(o), "c": (old or {}).get("c"), "v": BROKER, "lv": "official"}
        for d, r in (data.get(m) or {}).items():
            b = cur.get(d)
            if r.get("o") is None and b is not None:
                continue
            cur[d] = {**{k: b[k] for k in ("why", "an", "op") if k in b}, **r, "c": r.get("c") or b.get("c")} if b and b["o"] == r.get("o") else r
        out[m] = cur
    return out


def conflicts(official: dict[str, dict[str, Any]], broker: dict[str, int] | None) -> list[dict[str, Any]]:
    """거래소 목록과 다른 자료가 어긋난 날(관리자에게 보여 줌, 자동으로 고치지 않음)."""
    base = _file()["KRX"]
    out = [{"date": d, "what": f"거래소 목록은 {'개장' if base[d]['o'] else '휴장'}, 저장된 달력은 {'개장' if r['o'] else '휴장'}"} for d, r in official.items()
           if r.get("o") is not None and d in base and int(r["o"]) != base[d]["o"]]
    return out + [{"date": d, "what": f"목록은 {'개장' if base[d]['o'] else '휴장'}, 증권사 조회는 {'개장' if o else '휴장'}"} for d, o in (broker or {}).items()
                  if d in base and int(o) != base[d]["o"]]
