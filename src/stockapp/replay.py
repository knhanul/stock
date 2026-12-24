"""9차: 시장 다시보기. 당시 이용 가능했던 종목·순위·테마 구성만으로 그 시각의 화면을 다시 만든다.

- 재생은 시계만 바꾸고 실시간과 같은 계산(MarketView·discover·evaluate_at)을 쓴다.
- 기록 대조: '기록(실시간 흉내)'은 매 분마다 그 시각까지의 봉만 남긴 별도 저장소 보기(TruncatedRepo)로 새로 계산해 남기고,
  재생은 전체 자료에서 같은 시각을 읽는다. 신호 시각·상태·근거 해시가 같아야 한다(미래 참조가 있으면 어긋난다).
- 수신 공백은 채우지 않는다.
"""

from __future__ import annotations

import time
from typing import Any

from . import lab
from .discovery import Filters, discover
from .engine.evaluate import evaluate_at, evidence_hash
from .market import MarketView
from .repo import Ctx, DayBars, Repo, theme_label
from .timeutil import MINUTES, day_open_ts, kst, minute_label


def ctx_at(repo: Repo, date: str, as_of: int) -> Ctx:
    return Ctx(date, as_of, mode="replay")


def frame(repo: Repo, date: str, as_of: int, *, strategy_id: str | None = None, version: int | None = None, scope: str = "full") -> dict[str, Any]:
    ctx = ctx_at(repo, date, as_of)
    mv = MarketView(repo, ctx, scope)
    snap = mv.snapshot()
    disc = discover(repo, ctx, Filters())
    sig = []
    strat = None
    if strategy_id:
        s = lab.get(repo, strategy_id, version)
        strat = {"strategy_id": strategy_id, "version": s["version"], "name": s["name"]}
        for c in disc["candidates"][:8]:
            r = evaluate_at(repo, ctx, s["spec"], c["symbol"], analysis=s["analysis"])
            sig.append({"symbol": c["symbol"], "name": c["name"], "status": r["status"], "progress": r.get("progress"), "reason": r.get("reason")})
    gaps = [g | {"from": minute_label(g["start_m"]), "to": minute_label(g["end_m"]) if _gap_known_end(repo, date, g, as_of) else "진행 중"}
            for g in repo.gaps(date) if _bar_due_ts(repo, date, g["start_m"]) <= as_of]
    k = repo.market_cutoff(ctx)
    return {"date": date, "as_of": as_of, "as_of_kst": kst(as_of), "feed": repo.feed_status(ctx), "market": snap,
            "candidates": disc["candidates"], "history": disc["history"], "signals": sig, "gaps": gaps, "strategy": strat,
            "bars_available": k, "last_bar": minute_label(k - 1) if k else None,
            "listed": len(repo.listed_on(date)), "note": "재생: 이 시각까지 이용 가능했던 자료만 사용(이후 자료·이후 구성 변경 제외)"}


def _bar_due_ts(repo: Repo, date: str, m: int) -> int:
    """m분 봉이 정상이라면 도착했을 시각(설정된 봉 지연 기준). 미래 자료가 아니라 일정이다."""
    return day_open_ts(date) + 60 * (m + 1) + repo.bar_latency_s


def _gap_known_end(repo: Repo, date: str, g: dict, as_of: int) -> bool:
    return _bar_due_ts(repo, date, g["end_m"] + 1) <= as_of


def _avail_of(repo: Repo, date: str, symbol: str | None, m: int) -> int:
    """m분 봉의 실제 최초 이용 가능 시각. 종목이 없으면 지수 분봉 기준."""
    if symbol:
        b = repo.day(date).get(symbol)
        if b is not None and b.avail[m] is not None:
            return b.avail[m]
    arr = repo.index_day(date)
    if arr[m] is not None:
        return arr[m][1]
    return _bar_due_ts(repo, date, m)


def _m_of(label: str) -> int:
    h, mm = map(int, label.split(":")[:2])
    return (h - 9) * 60 + mm


def events(repo: Repo, date: str, upto_ts: int | None = None, *, strategy_id: str | None = None, version: int | None = None,
           reveal: str = "training") -> list[dict[str, Any]]:
    """사건 목록: 테마 상태 전환, 후보 편입·탈락·재진입, 신호, 수신 공백. ts = 그 사건을 판단할 자료가 처음 이용 가능해진 시각.

    reveal='training'(기본, 모의훈련): 기준 시각(upto_ts)까지 알 수 있었던 사건만 돌려준다. 미래 사건의 제목·건수·시각은 없다.
    reveal='review'(전체 복기): 하루 전체 사건을 계산하고 기준 시각 이후 사건에 future=True를 붙인다(명시적 전환에서만).
    """
    close = day_open_ts(date) + MINUTES * 60 + 60 + repo.bar_latency_s
    as_of = upto_ts if upto_ts is not None else close
    end = close if reveal == "review" else as_of
    ctx = ctx_at(repo, date, end)
    out = []
    mv = MarketView(repo, ctx)
    for t, hist in mv.theme_states(mv.i).items():
        for h in hist[1:]:
            out.append({"t": h["t"], "kind": "theme", "label": f"{theme_label(repo.themes()[t])}: {h['from']} → {h['state']}", "symbol": None})
    disc_hist = discover(repo, ctx, Filters())["history"]
    for e in disc_hist:
        out.append({"t": e["t"], "kind": "candidate", "label": f"{e['name']} {e['action']}", "symbol": e.get("symbol")})
    for g in repo.gaps(date):
        out.append({"t": minute_label(g["start_m"]), "kind": "gap", "symbol": None, "due": True,
                    "label": f"{repo.symbols()[g['symbol']]['name'] if g['symbol'] else '전체'} {g['note']}"})
    if strategy_id:
        from .engine.evaluate import signals
        s = lab.get(repo, strategy_id, version)
        if s["runnable"]:
            k = repo.market_cutoff(ctx)
            for sym in sorted({e["symbol"] for e in disc_hist}):
                for i in signals(repo, s["spec"], sym, date, upto=k):
                    out.append({"t": minute_label(i), "kind": "signal", "label": f"{repo.symbols()[sym]['name']} 신호({s['name']} v{s['version']})",
                                "symbol": sym, "strategy_id": strategy_id, "version": s["version"]})
    for x in out:
        m = _m_of(x["t"])
        x["ts"] = _bar_due_ts(repo, date, m) if x.pop("due", False) else _avail_of(repo, date, x.get("symbol"), m)
        x["avail_kst"] = kst(x["ts"])
        x["future"] = x["ts"] > as_of
    out = [x for x in out if reveal == "review" or not x["future"]]
    out.sort(key=lambda x: (x["ts"], x["kind"], x["label"]))
    return out


def step(repo: Repo, date: str, as_of: int, *, direction: str = "next", unit: str = "bar", reveal: str = "training",
         strategy_id: str | None = None, version: int | None = None) -> dict[str, Any]:
    """미래를 조회하지 않고 한 단계 이동한다.

    - 다음 봉: 다음 분봉이 정상 도착할 예정 시각(봉 마감 + 설정 지연). 자료 내용은 보지 않는다.
    - 이전 봉: 직전 봉의 실제 이용 가능 시각으로 되돌아간다(과거 자료라 허용).
    - 이전 사건: 기준 시각 이전 사건의 실제 이용 가능 시각.
    - 다음 사건: 전체 복기(reveal='review')에서만. 모의훈련에서는 다음 사건 시각 자체가 미래 정보라 제공하지 않는다.
    """
    ctx = ctx_at(repo, date, as_of)
    k = repo.market_cutoff(ctx)
    if unit == "bar":
        if direction == "next":
            if k >= MINUTES:
                return {"ok": False, "reason": "장 마감: 더 갈 봉이 없음", "ts": as_of}
            ts = _bar_due_ts(repo, date, k)
            return {"ok": True, "ts": ts, "t": kst(ts)[11:], "basis": f"{minute_label(k)} 봉 도착 예정 시각(봉 마감 + {repo.bar_latency_s}초, 설정값)"}
        if k <= 1:
            return {"ok": False, "reason": "장 시작 전으로는 갈 수 없음", "ts": as_of}
        ts = _avail_of(repo, date, None, k - 2)
        return {"ok": True, "ts": ts, "t": kst(ts)[11:], "basis": f"{minute_label(k - 2)} 봉 실제 이용 가능 시각"}
    if direction == "prev":
        ev = [e for e in events(repo, date, as_of, strategy_id=strategy_id, version=version) if e["ts"] < as_of]
        if not ev:
            return {"ok": False, "reason": "이전 사건 없음", "ts": as_of}
        e = ev[-1]
        return {"ok": True, "ts": e["ts"], "t": kst(e["ts"])[11:], "basis": f"이전 사건: {e['label']}"}
    if reveal != "review":
        return {"ok": False, "reason": "모의훈련에서는 다음 사건을 미리 알 수 없습니다. '다음 봉'으로 한 단계씩 전진하거나 전체 복기로 전환하세요.", "ts": as_of}
    ev = [e for e in events(repo, date, as_of, strategy_id=strategy_id, version=version, reveal="review") if e["ts"] > as_of]
    if not ev:
        return {"ok": False, "reason": "이후 사건 없음", "ts": as_of}
    e = ev[0]
    return {"ok": True, "ts": e["ts"], "t": kst(e["ts"])[11:], "basis": f"다음 사건(전체 복기): {e['label']}", "revealed": True}


def next_event(repo: Repo, date: str, after_ts: int, **kw) -> dict[str, Any] | None:
    return next((e for e in events(repo, date, reveal="review", **kw) if e["ts"] > after_ts), None)


class TruncatedRepo(Repo):
    """기준 시각 이후 봉을 지운 저장소 보기(실시간 기록 흉내). 같은 DB를 읽지만 미래 봉은 None."""

    def __init__(self, base: Repo, date: str, as_of: int) -> None:
        super().__init__(base.db, live_date=base.live_date, bar_latency_s=base.bar_latency_s, seed=base.seed, origin=base.origin,
                         today=base._today)
        self._base, self._date, self._as_of = base, date, as_of
        self._meta_cache = base._meta_cache
        self.past = base.past
        self.data_version = base.data_version

    def day(self, d: str) -> dict[str, DayBars]:
        full = self._base.day(d)
        if d != self._date:
            return full
        if d not in self._day_cache:
            out = {}
            for s, b in full.items():
                keep = [b.avail[m] is not None and b.avail[m] <= self._as_of for m in range(MINUTES)]
                out[s] = DayBars(*[[x if keep[m] else None for m, x in enumerate(arr)] for arr in (b.o, b.h, b.l, b.c, b.v, b.val, b.avail)])
            self._day_cache[d] = out
        return self._day_cache[d]

    def index_day(self, d: str):
        arr = self._base.index_day(d)
        if d != self._date:
            return arr
        return [a if a is not None and a[1] <= self._as_of else None for a in arr]


def _sig_record(r: dict[str, Any]) -> dict[str, Any]:
    ev = [(c["id"], c["current"], c["satisfied_now"]) for c in r.get("conditions", [])]
    return {"state": r["status"], "evidence_hash": evidence_hash(ev)}


def record(repo: Repo, date: str, strategy_id: str, symbols: list[str], *, version: int | None = None, step_min: int = 1,
           until_m: int = MINUTES, rec_id: str | None = None) -> dict[str, Any]:
    """실시간 흉내 기록: 매 분 그 시각까지의 봉만 가진 저장소로 새로 계산한 상태·근거를 남긴다(상태가 바뀔 때만)."""
    s = lab.runnable(repo, strategy_id, version)
    rec_id = rec_id or f"rec-{date}-{strategy_id}-{int(time.time() * 1000) % 10_000_000}"
    rows, last = [], {}
    seq = 0
    for m in range(0, until_m, step_min):
        as_of = day_open_ts(date) + 60 * (m + 1) + repo.bar_latency_s
        tr = TruncatedRepo(repo, date, as_of)
        ctx = Ctx(date, as_of, mode="replay")
        for sym in symbols:
            r = evaluate_at(tr, ctx, s["spec"], sym, analysis=s["analysis"])
            rec = _sig_record(r)
            if last.get(sym) != rec:
                seq += 1
                rows.append((rec_id, date, seq, as_of, sym, strategy_id, s["version"], rec["state"], rec["evidence_hash"]))
                last[sym] = rec
    repo.db.executemany("INSERT INTO recorded_signals VALUES (?,?,?,?,?,?,?,?,?)", rows)
    return {"rec_id": rec_id, "rows": len(rows), "strategy_id": strategy_id, "version": s["version"], "symbols": symbols}


def verify(repo: Repo, rec_id: str) -> dict[str, Any]:
    """기록과 같은 입력·같은 순서로 재생해 신호 시각·상태·근거를 자동 대조한다."""
    rows = repo.db.query("SELECT * FROM recorded_signals WHERE rec_id=? ORDER BY seq", (rec_id,))
    if not rows:
        return {"status": "기록 없음"}
    date, sid, ver = rows[0]["date"], rows[0]["strategy_id"], rows[0]["version"]
    s = lab.get(repo, sid, ver)
    symbols = list(dict.fromkeys(r["symbol"] for r in rows))  # 기록 순서 그대로
    ts_list = sorted({r["ts"] for r in rows})
    mism = []
    last: dict[str, Any] = {}
    replayed = []
    all_ts = sorted(set(ts_list) | {day_open_ts(date) + 60 * (m + 1) + repo.bar_latency_s for m in range(MINUTES)})
    max_ts = max(r["ts"] for r in rows)
    for ts in all_ts:
        if ts > max_ts:
            break
        ctx = Ctx(date, ts, mode="replay")
        for sym in symbols:
            rec = _sig_record(evaluate_at(repo, ctx, s["spec"], sym, analysis=s["analysis"]))
            if last.get(sym) != rec:
                replayed.append({"ts": ts, "symbol": sym} | rec)
                last[sym] = rec
    recd = [{"ts": r["ts"], "symbol": r["symbol"], "state": r["state"], "evidence_hash": r["evidence_hash"]} for r in rows]
    n = max(len(recd), len(replayed))
    for i in range(n):
        a = recd[i] if i < len(recd) else None
        b = replayed[i] if i < len(replayed) else None
        if a != b:
            mism.append({"index": i, "recorded": a, "replayed": b})
    return {"rec_id": rec_id, "date": date, "strategy_id": sid, "version": ver, "recorded": len(recd), "replayed": len(replayed),
            "match": not mism, "mismatches": mism[:20],
            "method": "기록: 매 분 그 시각까지의 봉만 남긴 보기로 새로 계산 / 재생: 전체 자료에서 같은 시각을 읽음. 상태가 바뀐 시각·상태·근거 해시를 순서대로 비교"}
