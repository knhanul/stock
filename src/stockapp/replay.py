"""9차: 시장 재생. 당시 이용 가능했던 종목·순위·테마 구성만으로 그 시각의 화면을 다시 만든다.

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
from .repo import Ctx, DayBars, Repo
from .timeutil import MINUTES, day_open_ts, kst, minute_label


def ctx_at(repo: Repo, date: str, as_of: int) -> Ctx:
    return Ctx(date, as_of, mode="replay")


def frame(repo: Repo, date: str, as_of: int, *, strategy_id: str | None = None, version: int | None = None, scope: str = "full") -> dict[str, Any]:
    ctx = ctx_at(repo, date, as_of)
    mv = MarketView(repo, ctx, scope)
    snap = mv.snapshot()
    disc = discover(repo, ctx, Filters())
    sig = []
    if strategy_id:
        s = lab.get(repo, strategy_id, version)
        for c in disc["candidates"][:8]:
            r = evaluate_at(repo, ctx, s["spec"], c["symbol"], analysis=s["analysis"])
            sig.append({"symbol": c["symbol"], "name": c["name"], "status": r["status"], "progress": r.get("progress"), "reason": r.get("reason")})
    gaps = [g | {"from": minute_label(g["start_m"]), "to": minute_label(g["end_m"])} for g in repo.gaps(date) if day_open_ts(date) + 60 * g["start_m"] <= as_of]
    return {"date": date, "as_of_kst": kst(as_of), "feed": repo.feed_status(ctx), "market": snap,
            "candidates": disc["candidates"], "history": disc["history"], "signals": sig, "gaps": gaps,
            "listed": len(repo.listed_on(date)), "note": "재생: 이 시각까지 이용 가능했던 자료만 사용(이후 자료·이후 구성 변경 제외)"}


def events(repo: Repo, date: str, upto_ts: int | None = None, *, strategy_id: str | None = None, version: int | None = None) -> list[dict[str, Any]]:
    """다음 사건 이동용 사건 목록: 테마 상태 전환, 후보 편입·탈락·재진입, 신호, 수신 공백."""
    end = upto_ts or (day_open_ts(date) + MINUTES * 60 + 60)
    ctx = ctx_at(repo, date, end)
    out = []
    mv = MarketView(repo, ctx)
    for t, hist in mv.theme_states(mv.i).items():
        for h in hist[1:]:
            out.append({"t": h["t"], "kind": "theme", "label": f"{repo.themes()[t]}: {h['from']} → {h['state']}"})
    for e in discover(repo, ctx, Filters())["history"]:
        out.append({"t": e["t"], "kind": "candidate", "label": f"{e['name']} {e['action']}"})
    for g in repo.gaps(date):
        out.append({"t": minute_label(g["start_m"]), "kind": "gap", "label": f"{repo.symbols()[g['symbol']]['name'] if g['symbol'] else '전체'} {g['note']}"})
    if strategy_id:
        from .engine.evaluate import signals
        s = lab.get(repo, strategy_id, version)
        if s["runnable"]:
            for sym in sorted({e["symbol"] for e in discover(repo, ctx, Filters())["history"]}):
                for i in signals(repo, s["spec"], sym, date):
                    out.append({"t": minute_label(i), "kind": "signal", "label": f"{repo.symbols()[sym]['name']} 신호({s['name']})"})
    out.sort(key=lambda x: (x["t"], x["kind"], x["label"]))
    for x in out:
        h, m = map(int, x["t"].split(":"))
        x["ts"] = day_open_ts(date) + ((h - 9) * 60 + m + 1) * 60 + repo.bar_latency_s  # 그 분봉을 이용할 수 있게 된 시각
    return out


def next_event(repo: Repo, date: str, after_ts: int, **kw) -> dict[str, Any] | None:
    return next((e for e in events(repo, date, **kw) if e["ts"] > after_ts), None)


class TruncatedRepo(Repo):
    """기준 시각 이후 봉을 지운 저장소 보기(실시간 기록 흉내). 같은 DB를 읽지만 미래 봉은 None."""

    def __init__(self, base: Repo, date: str, as_of: int) -> None:
        super().__init__(base.db, live_date=base.live_date, bar_latency_s=base.bar_latency_s, seed=base.seed)
        self._base, self._date, self._as_of = base, date, as_of
        self._meta_cache = base._meta_cache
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
