"""전 종목 장중 추세(quotes.db trend_*) 시험. 외부 통신 없음."""

from __future__ import annotations

from stockapp.db import Database
from stockapp.live.quotes import QuoteStore
from stockapp.live.tossstore import TossStore
from stockapp.live.trend import (ACC_FLOOR, NMIN, T_OPEN, SymBars, TrendEngine, load_day_bars, next_state, raw_regime,
                                 symbol_trend)
from stockapp.settings import Settings
from stockapp.timeutil import day_open_ts

D, P1, P2 = "2026-12-18", "2026-12-17", "2026-12-16"


def at_min(d: str, m: int) -> int:
    return day_open_ts(d) - 9 * 3600 + 60 * m


def bars(n_from: int, n_to: int, *, start: int, step: int, vol: int):
    """끝 시각 n_from..n_to 1분봉, 종가 start 부터 step 씩."""
    out, c = [], start
    for t in range(n_from, n_to + 1):
        out.append((t, c, c + 5, c - 5, c, vol, c * vol))
        c += step
    return out


def sb(rows) -> SymBars:
    b = SymBars()
    b.o = rows[0][1]
    for t, o, h, l, c, v, val in rows:
        b.t.append(t), b.h.append(h), b.l.append(l), b.c.append(c), b.v.append(v), b.val.append(val)
    return b


def test_symbol_trend_values():
    b = sb(bars(541, 700, start=1000, step=1, vol=1000))     # 09:01~11:40, 1분마다 +1원
    r = symbol_trend(b, 1160, 1000, 702, {"days": 5, "prof": [100000.0] * NMIN, "prev_h": 1100, "hi20": 1200})
    assert r["bar_t"] == 700 and r["lag"] == 2
    assert r["ret30"] == round((1160 / b.close_at(672) - 1) * 100, 2)
    assert r["day_pct"] == 16.0 and r["new_high"] == 0 and r["hod_gap"] < 0
    assert r["vwap_gap"] > 0 and r["slope_h"] > 0 and r["r2"] > 0.9
    assert r["acc"] == round(r["v30"] / max(b.range_sum(b.val, 640, 670), ACC_FLOOR), 2)
    assert r["rv"] == round(160 * 1000 / 100000, 2)                # 누적 거래량 ÷ 같은 시각 평소
    assert r["gap_prev_hi"] == 5.45 and r["gap_hi20"] == -3.33
    assert r["am"] is None and r["pm"] is None                      # 12:00 전
    r2 = symbol_trend(b, 1160, 1000, 702, {"days": 3, "prof": [100000.0] * NMIN})
    assert r2["rv"] is None                                         # 과거 5일 미만이면 평소 대비 없음


def test_regime_and_hysteresis():
    assert raw_regime(0.6, 0.55, 50, 5) == "허용"
    assert raw_regime(0.35, 0.3, 50, 5) == "차단"
    assert raw_regime(0.5, 0.5, 50, 5) == "주의"
    assert raw_regime(0.6, 0.6, 50, 31) == "알 수 없음"             # 분봉 30분 넘게 지연
    assert raw_regime(0.6, 0.6, 5, 5) == "알 수 없음"               # 유동성 종목 부족
    s = next_state(None, "주의", D)
    s = next_state(s, "허용", D)
    assert s["state"] == "주의" and s["pending"] == "허용"            # 한 바퀴로는 안 바뀜
    s = next_state(s, "허용", D)
    assert s["state"] == "허용"
    s = next_state(s, "차단", D)
    s = next_state(s, "주의", D)
    assert s["state"] == "허용" and s["pending"] == "주의" and s["n"] == 1
    assert next_state(s, "알 수 없음", D)["state"] == "알 수 없음"
    assert next_state(s, "차단", "2026-12-21")["state"] == "차단"     # 날이 바뀌면 처음 판정


def setup(tmp_path, n=40):
    db = Database("sqlite", path=str(tmp_path / "main.db"))
    db.execute("CREATE TABLE symbols (symbol TEXT, name TEXT, kind TEXT)")
    db.execute("CREATE TABLE theme_membership (theme_id TEXT, symbol TEXT, valid_from TEXT, valid_to TEXT, known_at INTEGER)")
    syms = [f"{i:06d}" for i in range(1, n + 1)]
    db.executemany("INSERT INTO symbols VALUES (?,?,?)", [(s, f"N{s}", "stock") for s in syms] + [("ETF001", "E", "etf")])
    db.executemany("INSERT INTO theme_membership VALUES (?,?,?,?,?)",
                   [("UP", s, "2020-01-01", None, 0) for s in syms[:10]] + [("DN", s, "2020-01-01", None, 0) for s in syms[10:20]]
                   + [("OLD", s, "2020-01-01", "2026-01-01", 0) for s in syms[:10]])
    ts = TossStore(str(tmp_path / "toss.db"))
    rows = []
    for i, s in enumerate(syms):
        up = i < 10 or i >= 20 and i % 4 != 3
        for d in (P2, P1):
            rows += [(d, s, t, o, h, l, c, v, val, "krx", 0) for t, o, h, l, c, v, val in bars(541, 931, start=1000, step=0, vol=500)]
        rows += [(D, s, t, o, h, l, c, v, val, "krx", 0)
                 for t, o, h, l, c, v, val in bars(541, 700, start=1000, step=1 if up else -1, vol=200000)]
    rows += [(D, "ETF001", 600, 1, 1, 1, 1, 1, 1, "krx", 0)]
    rows += [(D, syms[0], 960, 1, 1, 1, 9999, 1, 9999, "nxt", 0)]  # NXT 봉은 빼야 함
    ts.write_1m(rows)
    qs = QuoteStore(str(tmp_path / "quotes.db"))
    now = at_min(D, 705)
    qrows = []
    for i, s in enumerate(syms):
        up = i < 10 or i >= 20 and i % 4 != 3
        qrows.append((s, 1170 if up else 830, 1000, 17.0 if up else -17.0, now))
    qs.write_prices(D, qrows, now)
    eng = TrendEngine(Settings(mode="live", data_dir=str(tmp_path)), db, str(tmp_path / "toss.db"), qs.path, wall=lambda: now)
    return db, ts, qs, eng, syms, now


def test_build_ref_profile(tmp_path):
    db, ts, qs, eng, syms, now = setup(tmp_path)
    r = eng.build_ref(P1)
    assert r["days"] == 2 and r["from"] == P2 and r["symbols"] == len(syms)
    ref = eng.ref[syms[0]]
    assert ref["days"] == 2 and ref["prev_date"] == P1 and ref["prev_c"] == 1000 and ref["hi20"] == 1005
    assert ref["prof"][0] == 500 and ref["prof"][NMIN - 1] == 500 * NMIN    # 같은 시각 누적 거래량 평균
    assert not eng.ref_due(P1) and eng.ref_due(D)
    assert eng.get_meta("trend_ref")["base_date"] == P1
    b = load_day_bars(str(tmp_path / "toss.db"), D)
    assert b[syms[0]].t[-1] == 700                                            # NXT 봉 제외


def test_update_writes_trend_regime_themes(tmp_path):
    db, ts, qs, eng, syms, now = setup(tmp_path)
    r = eng.update(D, now)
    assert r["symbols"] == len(syms) and r["liquid"] == len(syms) and r["themes"] == 2
    assert r["bars_asof"] == 700 and r["bars_lag"] == 5 and r["raw"] == "허용"   # 상승 25/40, VWAP 위 25/40
    rows = {s: (ret30, rs_m, rs_t, score, liquid) for s, ret30, rs_m, rs_t, score, liquid in
            qs.conn.execute("SELECT symbol, ret30, rs_mkt, rs_theme, score, liquid FROM trend_now")}
    assert rows[syms[0]][0] > 0 and rows[syms[10]][0] < 0
    assert rows[syms[0]][2] == 0.0                                             # 자기 테마가 가장 강한 테마
    assert rows[syms[0]][3] > rows[syms[10]][3]
    th = dict(qs.conn.execute("SELECT theme_id, rank FROM trend_theme WHERE at=?", (now,)).fetchall())
    assert th == {"UP": 1, "DN": 2}                                            # 끝난 소속(OLD)은 안 씀
    m = qs.conn.execute("SELECT state, n_liquid, up30 FROM trend_market").fetchone()
    assert m == ("허용", 40, 0.625)
    # 다음 바퀴: 테마 두 바퀴 평균, 30분 전 순위
    r2 = eng.update(D, now + 1800)
    assert r2["bars_lag"] == 35 and r2["symbols"] == 0 and r2["state"] == "알 수 없음"   # 분봉 30분 넘게 늦으면 뺌
    assert qs.conn.execute("SELECT COUNT(*) FROM trend_now").fetchone()[0] == 0


def test_quote_round_calls_trend(tmp_path):
    from stockapp.live.quotes import QuoteFeed

    db, ts, qs, eng, syms, now = setup(tmp_path)
    db.execute("CREATE TABLE prev_close (symbol TEXT, date TEXT, close INTEGER)")

    class C:
        def prices(self, s):
            raise AssertionError

    qf = QuoteFeed(Settings(mode="live", data_dir=str(tmp_path)), db, C(), qs, universe=lambda: [], wall=lambda: now)
    seen = []
    qf.on_round = lambda d, at: seen.append((d, at)) or (_ for _ in ()).throw(RuntimeError("x"))
    qf.round(D)                                                                # 추세 실패가 현재가 바퀴를 깨지 않음
    assert seen == [(D, now)] and qs.get_meta("trend_error")["error"].startswith("RuntimeError")


def test_final_update_ignores_trade_ts(tmp_path):
    db, ts, qs, eng, syms, now = setup(tmp_path)
    qs.conn.execute("UPDATE quotes SET price_ts=NULL")
    assert eng.update(D, now)["symbols"] == 0
    assert eng.update(D, now, final=True)["symbols"] == len(syms)
    assert T_OPEN == 541


class StubRepo:
    def __init__(self, syms):
        self.syms = syms

    def symbols(self):
        return {s: {"symbol": s, "name": f"N{s}", "kind": "stock", "market": "KOSPI"} for s in self.syms}

    def themes(self):
        return {"UP": "오름", "DN": "내림"}

    def members(self, t, d, as_of):
        return {"UP": self.syms[:10], "DN": self.syms[10:20]}.get(t, [])


def test_trend_view_blocks(tmp_path, monkeypatch):
    import stockapp.trendview as tv
    from stockapp.repo import Ctx

    db, ts, qs, eng, syms, now = setup(tmp_path)
    eng.update(D, now - 1800 - 60)
    eng.update(D, now)
    monkeypatch.setattr(tv, "today_kst", lambda: D)
    v = tv.TrendView(Settings(mode="live", data_dir=str(tmp_path)), now=lambda: now + 30)
    repo = StubRepo(syms)
    ctx = Ctx(D, now, mode="live", scope="full")
    m = v.market(ctx, repo)
    assert m["status"] == "ok" and m["regime"]["state"] in ("허용", "주의") and m["bars_asof"] == "11:40"
    assert m["label"].startswith("분봉 11:40까지(5분 전) + 현재가 11:45") and not m["delayed"]
    assert m["themes"]["UP"]["rank"] == 1 and m["rotation"][0]["name"] == "오름"
    assert m["themes"]["UP"]["rank_change"] == 0                                # 30분 전에도 1위
    assert m["candidates"] and all(c["ret30"] > 0 for c in m["candidates"]) and isinstance(m["candidates"][0]["reasons"], list)
    d = v.discovery(ctx, repo)
    assert len(d["candidates"]) == 20 and "formula" in d          # 상위 20(오른 종목 25개 중)
    t = v.theme(ctx, repo, "DN")
    assert t["theme"]["rank"] == 2 and len(t["members"]) == 10 and t["missing"] == 0
    # 20분 넘게 새 분봉이 없으면 '지연'
    v2 = tv.TrendView(Settings(mode="live", data_dir=str(tmp_path)), now=lambda: now + 16 * 60)
    m2 = v2.market(ctx, repo)
    assert m2["delayed"] and m2["status"] == "stale" and m2["label"].endswith("지연")
    # 다른 날·고정 시점에는 안 붙임
    assert v.market(Ctx("2026-12-17", now, mode="live", scope="full"), repo) is None
    assert v.market(Ctx(D, now, mode="fixed", scope="full"), repo) is None
