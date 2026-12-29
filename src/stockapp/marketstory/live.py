"""장중 국내 지수(확정 전). 외부 호출·NAS 없음: 운영 DB index_1m(키움 코스피)과 토스 워커가 남긴 quotes.db last_index(코스닥, 읽기만).

- 기준시각에 이미 받아 둔 값만 쓰고(avail·수신 시각 ≤ as_of), MAX_AGE_S 보다 오래된 값은 '지금 장중'으로 쓰지 않는다.
- 등락률은 직전 거래일 종가 대비. 그 종가를 같은 공급처 기록에서 확인하지 못하면 비워 두고 지어내지 않는다.
- 일별 특징값·유사 시장 계산에는 넣지 않는다(이야기의 제목·문장과 장중 숫자 줄에만).
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime
from typing import Any, Callable, Iterable

from ..analysis.state import KST
from ..autocollect.markets import Calendar

KOSPI, KOSDAQ = "IDX.KR.KOSPI", "IDX.KR.KOSDAQ"
MAX_AGE_S = 30 * 60                     # 코스닥은 토스 워커가 약 10분마다 남긴다
OPEN_M, LAST_M = 540, 389               # 09:00, 정규장 마지막 1분봉 번호
SOURCE = {"kiwoom": "키움 분봉(장중, 확정 아님)", "toss": "토스 분봉(장중, 확정 아님)"}

Rows = Callable[[str], Iterable[tuple[int, float, int]]]      # 날짜 → (분 번호, 값, 받은 시각)


def db_rows(db: Any) -> Rows:
    return lambda d: [(int(m), float(v), int(a)) for m, v, a in db.rows("SELECT m, value, avail FROM index_1m WHERE date=? AND value IS NOT NULL ORDER BY m", (d,))]


def _last_index(path: str | None) -> dict[str, Any]:
    if not path or not os.path.exists(path):
        return {}
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1.0)
        try:
            r = con.execute("SELECT v FROM quotes_meta WHERE k='last_index'").fetchone()
        finally:
            con.close()
        x = json.loads(r[0]) if r and r[0] else {}
        return x if isinstance(x, dict) else {}
    except (sqlite3.Error, ValueError):      # 표가 없거나 잠김: 코스닥 없이 만든다
        return {}


def _item(sid: str, name: str, pid: str, d: str, value: float, end: int, known: int, prev: tuple[str, float] | None) -> dict[str, Any]:
    return {"series_id": sid, "name": name, "provider_id": pid, "date": d, "value": value, "at": f"{end // 60:02d}:{end % 60:02d}",
            "known_at_kst": datetime.fromtimestamp(known, KST).strftime("%Y-%m-%d %H:%M"), "source": SOURCE[pid],
            "prev_date": prev[0] if prev else None, "prev_close": prev[1] if prev else None, "d1": (value / prev[1] - 1) * 100 if prev and prev[1] > 0 else None}


def index_now(as_of: int, *, rows: Rows, cal: Calendar, quotes_path: str | None, index_code: str = "001") -> dict[str, Any] | None:
    """기준시각의 장중 지수. 코스피가 맨 위 값이고 items 에 코스피·코스닥이 함께 있다. 쓸 값이 없으면 None."""
    now = datetime.fromtimestamp(as_of, KST)
    d = now.date().isoformat()
    pd = cal.prev_session("KRX", date.fromisoformat(d)).isoformat()
    li, items = _last_index(quotes_path), []

    def start(end: int) -> int:
        return int(datetime(now.year, now.month, now.day, end // 60, end % 60, tzinfo=KST).timestamp())

    def toss_prev(code: str) -> tuple[str, float] | None:
        x = li.get(code)
        return (pd, float(x["prev_close"])) if isinstance(x, dict) and x.get("date") == d and x.get("prev_date") == pd and x.get("prev_close") else None
    if index_code == "001":                                              # 다른 업종코드면 코스피가 아니다
        last = next((r for r in reversed(list(rows(d))) if r[2] <= as_of and r[1] > 0), None)
        if last is not None and as_of - start(end := OPEN_M + last[0] + 1) <= MAX_AGE_S:
            before = [r for r in rows(pd) if r[1] > 0]
            prev = (pd, before[-1][1]) if before and before[-1][0] >= LAST_M else toss_prev("KOSPI")      # 장 마감 봉이 없으면 그날 종가로 보지 않는다
            items.append(_item(KOSPI, "코스피", "kiwoom", d, last[1], end, last[2], prev))
    x = li.get("KOSDAQ")
    if isinstance(x, dict) and x.get("date") == d and x.get("value") and x.get("t") and x.get("at") and int(x["at"]) <= as_of and 0 <= as_of - start(int(x["t"])) <= MAX_AGE_S:
        items.append(_item(KOSDAQ, "코스닥", "toss", d, float(x["value"]), int(x["t"]), int(x["at"]), toss_prev("KOSDAQ")))
    if not items or items[0]["series_id"] != KOSPI:
        return None                                                      # 화면·이야기 모두 코스피를 기준으로 말한다
    return {**items[0], "items": items}
