"""분봉 시각 표기(봉 끝/봉 시작) 확인 도구. 공식 문서에 명시가 없어(미검증) 첫 실측일에 사람이 확인한다.

WebSocket 체결로 직접 모은 봉(src=kiwoom_ws)을 기준으로, REST 분봉을 end·start 두 해석으로 분 인덱스에 맞춰
거래량·종가가 일치하는 비율을 비교한다. 더 높은 쪽을 STOCKAPP_KIWOOM_BAR_LABEL / STOCKAPP_KIS_BAR_LABEL 로 정한다.
"""

from __future__ import annotations

from typing import Any

from ..db import Database
from .source import LiveSource, bar_minute


def check(db: Database, src: LiveSource, date: str, *, symbols: int = 5) -> dict[str, Any]:
    syms = [r[0] for r in db.rows("SELECT symbol FROM bars_1m WHERE date=? AND src='kiwoom_ws' GROUP BY symbol ORDER BY COUNT(*) DESC LIMIT ?",
                                  (date, symbols))]
    out: dict[str, Any] = {"date": date, "symbols": syms, "kiwoom": {"end": [0, 0], "start": [0, 0]}, "kis": {"end": [0, 0], "start": [0, 0]}}
    for s in syms:
        ws = {m: (c, v) for m, c, v in db.rows("SELECT m, c, volume FROM bars_1m WHERE date=? AND symbol=? AND src='kiwoom_ws'", (date, s))}
        raw_kw, _ = src.kw.minute_bars(s, exchange=src.s.live_exchange, base_dt=date.replace("-", ""), max_pages=2)
        raw = [("kiwoom", b) for b in raw_kw]
        if src.kis is not None:
            try:
                raw += [("kis", b) for b in src.kis.minute_bars(s, until_hhmmss="153000")[0]]
            except Exception:  # noqa: BLE001
                pass
        for prov, b in raw:
            for label in ("end", "start"):
                m = bar_minute(b.bar_time, date, label)
                if m is None or m not in ws:
                    continue
                out[prov][label][1] += 1
                if ws[m] == (b.close, b.volume):
                    out[prov][label][0] += 1
    for prov in ("kiwoom", "kis"):
        r = {k: (round(a / n, 3) if n else None) for k, (a, n) in out[prov].items()}
        best = max((k for k in r if r[k] is not None), key=lambda k: r[k], default=None)
        out[prov] = {"match_ratio": r, "compared": {k: n for k, (_, n) in out[prov].items()}, "suggest": best}
    out["note"] = "match_ratio 가 뚜렷이 높은 쪽을 설정값으로 쓴다. 둘 다 낮으면 장중 끊김·부분 봉 영향을 먼저 확인"
    return out
