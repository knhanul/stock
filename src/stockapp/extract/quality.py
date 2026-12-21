"""추출 결과 품질 검사(STOCK-05 12절). 값을 고치지 않고 판정만 한다.

판정: 통과 · 주의 · 실패 · 확인 불가 · 해당 없음. '주의'는 오류가 아니라 사람이 확인할 점이다
(제공 지연·휴장 가능성·공급처 기준 차이는 실패로 보지 않는다).
거래일 달력이 없는 시장·기간은 누락을 판정하지 않고 '달력 미확인'으로 둔다. 평일 빈 날은 참고로만 센다(휴장일 미구분).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Iterable

from . import units

PASS, WARN, FAIL, UNK, NA = "통과", "주의", "실패", "확인 불가", "해당 없음"

# 주기별 '제공 지연'으로 볼 기준 경과일(달력일). 넘어도 오류가 아니라 주의.
DELAY_DAYS = {"D": 6, "W": 14, "M": 75, "Q": 200, "A": 500}
REPEAT_RUN = 6   # 같은 값이 이만큼 연속이면 '같은 값 반복'(주의)


def _c(cid: str, label: str, state: str, detail: str = "", **extra: Any) -> dict[str, Any]:
    return {"id": cid, "label": label, "state": state, "detail": detail, **extra}


def _d(s: str) -> date:
    return date.fromisoformat(s)


def check(rows: list[dict[str, Any]], *, frequency: str = "D", kind: str = "price", unit_expected: str | None = None,
          unit_source: str | None = None, negative_allowed: bool = False, req_from: str | None = None, req_to: str | None = None,
          calendar: Iterable[str] | None = None, calendar_label: str = "", raw_order: str = "unknown", today: date | None = None,
          invalid_dates: int = 0, has_ohlc: bool | None = None, provider_lag_note: str = "", hints: list[str] | None = None,
          series_id: str | None = None) -> dict[str, Any]:
    """rows: 표준 행 목록(어댑터 출력). kind: price(가격·지수)·rate(금리 %)·fx(환율)·stat(경제통계)·unknown(가격·수익률 미확인)."""
    today = today or date.today()
    out: list[dict[str, Any]] = []
    n = len(rows)
    dates = [r.get("date") for r in rows]
    good = [d for d in dates if d]
    # 1 필수 필드
    no_date = sum(1 for d in dates if not d)
    no_val = sum(1 for r in rows if r.get("value") is None)
    out.append(_c("required", "필수 필드(기준일·값)", FAIL if no_date else (WARN if n and no_val == n else PASS) if n else NA,
                  f"기준일 없음 {no_date}건 · 값 없음 {no_val}건" if n else "수신 자료 없음"))
    # 2 날짜 형식
    out.append(_c("date_format", "날짜 형식", FAIL if invalid_dates else (PASS if n else NA), f"형식 오류 {invalid_dates}건" if invalid_dates else ""))
    # 3 중복
    seen: dict[str, int] = {}
    for d in good:
        seen[d] = seen.get(d, 0) + 1
    dup = sorted(d for d, k in seen.items() if k > 1)
    dup_conflict = []
    for d in dup:
        vals = {r.get("value") for r in rows if r.get("date") == d}
        if len(vals) > 1:
            dup_conflict.append(d)
    out.append(_c("duplicate", "중복 데이터", FAIL if dup_conflict else (WARN if dup else (PASS if n else NA)),
                  (f"같은 기준일 {len(dup)}개" + (f"(값이 다른 중복 {len(dup_conflict)}개)" if dup_conflict else "(같은 값 반복 응답)")) if dup else "",
                  items=dup[:50]))
    # 4 결측
    miss = [r.get("date") for r in rows if r.get("value") is None]
    out.append(_c("missing", "NULL·결측값", WARN if miss else (PASS if n else NA),
                  f"결측 {len(miss)}건(0 으로 바꾸지 않음)" if miss else "", items=[d for d in miss if d][:50]))
    # 5 거래일 누락
    gaps: list[str] = []
    if not n or not good:
        out.append(_c("calendar_gap", "거래일 누락", NA))
    elif frequency != "D":
        exp = _expected_periods(frequency, min(good), max(good))
        gaps = sorted(set(exp) - set(good))
        out.append(_c("calendar_gap", "기간 누락(통계 주기)", WARN if gaps else PASS,
                      f"{frequency} 주기 기준 빈 기간 {len(gaps)}개" if gaps else f"{frequency} 주기 연속", items=gaps[:50]))
    elif calendar is not None:
        cal = sorted(set(calendar))
        lo, hi = min(good), max(good)
        inside = [d for d in cal if lo <= d <= hi]
        if not inside:
            out.append(_c("calendar_gap", "거래일 누락", UNK, f"달력에 이 기간 날짜 없음({calendar_label}) — 판정 제한"))
        else:
            gaps = sorted(set(inside) - set(good))
            extra_days = sorted(set(good) - set(cal))
            out.append(_c("calendar_gap", "거래일 누락", WARN if gaps else PASS,
                          f"달력({calendar_label}) 기준 빠진 거래일 {len(gaps)}일" + (f" · 달력에 없는 날 {len(extra_days)}일" if extra_days else ""),
                          items=gaps[:50]))
    else:
        lo, hi = _d(min(good)), _d(max(good))
        weekdays = [(lo + timedelta(i)).isoformat() for i in range((hi - lo).days + 1) if (lo + timedelta(i)).weekday() < 5]
        ref = sorted(set(weekdays) - set(good))
        out.append(_c("calendar_gap", "거래일 누락", UNK,
                      f"달력 미확인 — 누락 판정 제한. 참고: 평일 중 자료 없는 날 {len(ref)}일(휴장일과 구분 안 됨)", items=ref[:50]))
    # 6 OHLC 관계
    if has_ohlc is False or not any(r.get("high") is not None or r.get("low") is not None for r in rows):
        out.append(_c("ohlc", "시가·고가·저가·종가 관계", NA, "고가·저가 없음(종가·관측값만)"))
    else:
        bad = []
        for r in rows:
            o, h, l, c = r.get("open"), r.get("high"), r.get("low"), r.get("value")
            vs = [v for v in (o, c, l) if v is not None]
            if h is not None and vs and h + 1e-9 < max(vs):
                bad.append(r.get("date"))
            elif l is not None and [v for v in (o, c, h) if v is not None] and l - 1e-9 > min(v for v in (o, c, h) if v is not None):
                bad.append(r.get("date"))
        out.append(_c("ohlc", "시가·고가·저가·종가 관계", FAIL if bad else PASS, f"관계 어긋남 {len(bad)}건" if bad else "", items=bad[:50]))
    # 7 음수
    neg = [r.get("date") for r in rows if any((r.get(k) is not None and r.get(k) < 0) for k in ("value", "open", "high", "low"))]
    if not n:
        out.append(_c("negative", "음수 허용 여부", NA))
    elif negative_allowed or kind in ("rate", "spread"):
        out.append(_c("negative", "음수 허용 여부", PASS if not neg else WARN,
                      ("음수 허용 지표(원유 선물 2020-04-20 등·금리 스프레드)" + (f" — 음수 {len(neg)}건 있음(실제 값일 수 있음)" if neg else "")), items=neg[:20]))
    else:
        out.append(_c("negative", "음수 허용 여부", FAIL if neg else PASS, f"음수 {len(neg)}건(허용 안 되는 지표)" if neg else "", items=neg[:20]))
    # 8 거래량
    vol = [r for r in rows if r.get("volume") is not None]
    vbad = [r.get("date") for r in vol if r["volume"] < 0 or abs(r["volume"] - round(r["volume"])) > 1e-9]
    out.append(_c("volume", "거래량", NA if not vol else (FAIL if vbad else PASS), "거래량 없음(지수·관측값)" if not vol else
                  (f"음수·소수 거래량 {len(vbad)}건" if vbad else ""), items=vbad[:20]))
    # 9 통화·단위
    if unit_source and unit_expected:
        # 대소문자를 바꾸지 않는 뜻 단위 비교(STOCK-05A): 원 = 원(1달러당)(원·달러 지표), USd/부셸 = USd/부셸(센트), USD ≠ USd, % ≠ bp
        verdict, why = units.compare(unit_source, unit_expected, context=units.unit_context(series_id))
        st = PASS if verdict == units.SAME else WARN if verdict == units.DIFF else UNK
        out.append(_c("unit", "통화·단위", st, f"응답 단위 '{unit_source}' · 등록 단위 '{unit_expected}' — {why}", unit_verdict=verdict))
    elif unit_expected:
        out.append(_c("unit", "통화·단위", UNK, f"응답에 단위 없음 — 등록 단위 '{unit_expected}'(공급처 문서 기준, 값으로 확정 못함)"))
    else:
        out.append(_c("unit", "통화·단위", UNK, "등록 단위 없음(확인 필요)"))
    # 9-1 값 범위로 본 단위 단서(참고): 금리 %·bp, 가격·수익률, 환율 방향, 센트·달러
    hint = _hints(rows, kind, unit_expected)
    for h in hints or []:
        hint.append(h)
    out.append(_c("unit_hint", "금리·가격·단위 구분(값 범위 참고)", WARN if hint else (PASS if n else NA), " / ".join(hint)))
    # 10 기준일·시각
    out.append(_c("basis_date", "기준일·시각", PASS if n else NA,
                  {"D": "거래일(현지) 기준. 수신 시각과 구분", "M": "기준기간(월 시작일) — 발표일 아님", "Q": "기준기간(분기 시작일) — 발표일 아님",
                   "A": "기준기간(연) — 발표일 아님"}.get(frequency, "")))
    # 11 제공 지연
    if good:
        lag = (today - _d(max(good))).days
        lim = DELAY_DAYS.get(frequency, 6)
        out.append(_c("delay", "제공 지연", WARN if lag > lim else PASS,
                      f"마지막 기준일 {max(good)} · 오늘까지 {lag}일" + (f"(주기 {frequency} 기준 {lim}일 초과 — 오류 아님, 휴장·발표 주기·공급처 제공 시점 확인)" if lag > lim else "")
                      + (f" · {provider_lag_note}" if provider_lag_note else ""), lag_days=lag))
    else:
        out.append(_c("delay", "제공 지연", NA))
    # 12 정렬
    out.append(_c("order", "원본 정렬 상태", {"asc": PASS, "desc": PASS, "mixed": WARN}.get(raw_order, UNK),
                  {"asc": "과거→최근", "desc": "최근→과거", "mixed": "순서가 섞임(표시는 날짜순으로 정렬)", "unknown": "확인 불가(1건 이하 또는 기존 모듈이 정렬)"}[raw_order]))
    # 13 같은 값 반복
    run, best, best_at = 1, 1, None
    vals = [(r.get("date"), r.get("value")) for r in sorted(rows, key=lambda r: r.get("date") or "")]
    for (_, a), (d, b) in zip(vals, vals[1:]):
        run = run + 1 if (a is not None and a == b) else 1
        if run > best:
            best, best_at = run, d
    rep_lim = REPEAT_RUN if frequency == "D" else 4
    out.append(_c("repeat", "같은 값 반복 응답", WARN if best >= rep_lim and kind != "stat" else (PASS if n else NA),
                  f"같은 값 {best}회 연속(마지막 {best_at}) — 갱신 안 된 응답 가능성" if best >= rep_lim and kind != "stat" else ""))
    # 14 요청 기간 vs 수신 기간
    if req_from and req_to and good:
        lo, hi = min(good), max(good)
        notes = []
        if (_d(lo) - _d(req_from)).days > (7 if frequency == "D" else 95):
            notes.append(f"요청 시작 {req_from} 보다 늦게 시작({lo}) — 제공 범위·페이지 한도 확인")
        if (_d(req_to) - _d(hi)).days > DELAY_DAYS.get(frequency, 6):
            notes.append(f"요청 끝 {req_to} 보다 일찍 끝남({hi}) — 제공 지연 가능")
        out.append(_c("req_range", "요청 기간과 수신 기간", WARN if notes else PASS, " / ".join(notes) or f"요청 {req_from}~{req_to} · 수신 {lo}~{hi}"))
    else:
        out.append(_c("req_range", "요청 기간과 수신 기간", NA if not good else UNK))
    cnt = {s: sum(1 for c in out if c["state"] == s) for s in (PASS, WARN, FAIL, UNK, NA)}
    worst = FAIL if cnt[FAIL] else WARN if cnt[WARN] else PASS if cnt[PASS] else NA
    return {"checks": out, "counts": cnt, "overall": worst, "gaps": gaps[:200], "duplicates": dup[:200], "missing": [d for d in miss if d][:200],
            "summary": f"통과 {cnt[PASS]} · 주의 {cnt[WARN]} · 실패 {cnt[FAIL]} · 확인 불가 {cnt[UNK]}"}


def _unit_norm(u: str) -> str:
    """(STOCK-05 호환용) 대소문자를 바꾸지 않는다 — USD 와 USd 를 섞지 않기 위해. 비교는 units.compare 를 쓴다."""
    return u.replace(" ", "").replace("퍼센트", "%").replace("Percent", "%")


def _hints(rows: list[dict[str, Any]], kind: str, unit: str | None) -> list[str]:
    vs = [r["value"] for r in rows if r.get("value") is not None]
    if not vs:
        return []
    lo, hi = min(vs), max(vs)
    out = []
    if kind == "rate":
        if hi > 40:
            out.append(f"금리 지표인데 값이 {hi:g} 까지 — bp 단위이거나 채권 가격일 수 있음")
    elif kind == "unknown":
        out.append(f"가격·수익률 구분 미확인 지표(값 범위 {lo:g}~{hi:g}). 수익률(%)로 확정하기 전 다른 금리 지표와 같은 시계열로 저장하지 않음")
    elif kind == "fx" and unit and unit.startswith("원") and hi < 10:
        out.append(f"원·달러인데 값이 {hi:g} 이하 — 표시 방향(달러/원)이 반대일 수 있음")
    if unit and ("USd" in unit or "센트" in unit):
        out.append("센트(USd) 단위 원값 — 달러로 바꿀 때 ÷100(이 화면은 원값 그대로)")
    return out


def _expected_periods(freq: str, lo: str, hi: str) -> list[str]:
    a, b = _d(lo), _d(hi)
    out = []
    if freq == "M":
        y, m = a.year, a.month
        while (y, m) <= (b.year, b.month):
            out.append(f"{y:04d}-{m:02d}-01")
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    elif freq == "Q":
        y, q = a.year, (a.month - 1) // 3
        while (y, q) <= (b.year, (b.month - 1) // 3):
            out.append(f"{y:04d}-{q * 3 + 1:02d}-01")
            y, q = (y + 1, 0) if q == 3 else (y, q + 1)
    elif freq == "A":
        out = [f"{y:04d}-01-01" for y in range(a.year, b.year + 1)]
    elif freq == "W":
        return sorted({lo, hi})
    return out
