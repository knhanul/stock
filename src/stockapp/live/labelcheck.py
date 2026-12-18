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


def check_toss(db: Database, client, date: str, *, symbols: int = 5) -> dict[str, Any]:
    """토스 1분봉 timestamp 해석 확인. 키움 WebSocket 봉(src=kiwoom_ws)과 같은 분의 시가·고가·저가·종가가 맞는 비율을
    end(봉 끝)·start(봉 시작) 두 해석으로 비교한다. 토스는 KRX·NXT 통합 시세로 보여 거래량은 비교하지 않는다."""
    from datetime import datetime

    from ..timeutil import KST, MINUTES

    syms = [r[0] for r in db.rows("SELECT symbol FROM bars_1m WHERE date=? AND src='kiwoom_ws' GROUP BY symbol ORDER BY COUNT(*) DESC LIMIT ?",
                                  (date, symbols))]
    cnt = {"end": [0, 0, 0], "start": [0, 0, 0]}  # [종가 일치, OHLC 일치, 비교 수]
    for s in syms:
        ws = {m: (o, h, l, c) for m, o, h, l, c in db.rows(
            "SELECT m, o, h, l, c FROM bars_1m WHERE date=? AND symbol=? AND src='kiwoom_ws'", (date, s))}
        candles, _ = client.candles(s)
        for cd in candles:
            for label in ("end", "start"):
                st = cd.ts - 60 if label == "end" else cd.ts
                dt = datetime.fromtimestamp(st, tz=KST)
                if dt.date().isoformat() != date:
                    continue
                m = (dt.hour - 9) * 60 + dt.minute
                if not 0 <= m < MINUTES or m not in ws:
                    continue
                cnt[label][2] += 1
                cnt[label][0] += int(ws[m][3] == cd.c)
                cnt[label][1] += int(ws[m] == (cd.o, cd.h, cd.l, cd.c))
    r = {k: {"close_match": round(a / n, 3) if n else None, "ohlc_match": round(b / n, 3) if n else None, "compared": n}
         for k, (a, b, n) in cnt.items()}
    best = max((k for k in r if r[k]["ohlc_match"] is not None), key=lambda k: r[k]["ohlc_match"], default=None)
    return {"date": date, "symbols": syms, "toss": r, "suggest": best,
            "note": "ohlc_match 가 뚜렷이 높은 쪽을 STOCKAPP_TOSS_BAR_LABEL 로 쓴다(기본 end). 통합 시세라 완전 일치는 기대하지 않는다"}
