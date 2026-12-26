"""관리자가 확인한 일정 파일(CSV) 넣기. 미리보기와 적용을 나눈다: 미리보기는 아무것도 쓰지 않는다.

열: 종류,이름표,날짜[,시각(현지 HH:MM),상태,종목코드,제목,출처주소]
  종류   kinds.MANUAL_TYPES (us_cpi, us_jobs, us_ppi, bok, earnings, lockup …)
  이름표 같은 일정을 가리키는 바뀌지 않는 이름. 월 통계는 다루는 달(2027-12), 회의는 해-달(2028-01), 기업은 종목-분기(005930-2027Q1)
  상태   scheduled(기본) · postponed · cancelled
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from . import store
from .kinds import KINDS, MANUAL_TYPES

HEAD = ("종류", "이름표", "날짜", "시각", "상태", "종목코드", "제목", "출처주소")
MAX_ROWS = 500


def parse(text: str, now: int) -> tuple[list[dict[str, Any]], list[str]]:
    items, bad = [], []
    for n, row in enumerate(csv.reader(io.StringIO(text.strip())), 1):
        c = [x.strip() for x in row] + [""] * 8
        if not any(c) or c[0] in ("종류", "type") or c[0].startswith("#"):
            continue
        typ, key, d, hm, st, sym, title, url = c[:8]
        try:
            if typ not in MANUAL_TYPES:
                raise ValueError(f"모르는 종류 '{typ[:20]}'")
            if not re.fullmatch(r"[0-9A-Za-z._-]{2,40}", key):
                raise ValueError("이름표는 영문·숫자·-·_ 2~40자")
            if not date(2000, 1, 1) <= date.fromisoformat(d) <= date(2100, 1, 1):
                raise ValueError("날짜 범위 오류")
            if hm and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hm):
                raise ValueError("시각은 HH:MM")
            if (st or "scheduled") not in store_status():
                raise ValueError("상태는 scheduled·postponed·cancelled")
            if KINDS[typ].group == "corp" and not re.fullmatch(r"[0-9A-Z]{6}", sym):
                raise ValueError("기업 일정은 종목코드 6자리가 필요합니다")
            if url and (urlsplit(url).scheme != "https" or len(url) > 300):
                raise ValueError("출처주소는 https 로 시작하는 300자 이하")
            items.append(store.item(typ, key, d, source="manual", fetched_at=now, known_at=now, time=hm or None, status=st or "scheduled", title=title[:150] or None, symbol=sym or None, url=url or None))
        except ValueError as e:
            bad.append(f"{n}번째 줄: {e}")
        if len(items) > MAX_ROWS:
            raise ValueError(f"한 번에 {MAX_ROWS}줄까지 넣을 수 있습니다.")
    return items, bad


def store_status() -> tuple[str, ...]:
    return ("scheduled", "postponed", "cancelled")


def load(db: Any, text: str, now: int, *, apply: bool) -> dict[str, Any]:
    items, bad = parse(text, now)
    if apply and bad:
        raise ValueError("고칠 줄이 있어 넣지 않았습니다. " + " / ".join(bad[:3]))
    r = store.upsert(db, items, now, dry_run=not apply)
    return {"applied": bool(apply), "rows": len(items), "errors": bad[:50], **r}
