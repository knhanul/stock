"""전 종목 현재가 표(quotes.db)와 '오늘의 시장' data.wide 시험. 외부 통신 없음."""

from __future__ import annotations

import urllib.parse
from datetime import datetime
from types import SimpleNamespace

from stockp0.http import HttpResponse
from stockp0.secrets import Secret

from stockapp.db import Database
from stockapp.live.quotes import QuoteFeed, QuoteStore, update_values_from_toss
from stockapp.live.toss import TossClient, TossCredentials, TossError, TossRateGate
from stockapp.live.tossstore import TossStore
from stockapp.repo import Ctx
from stockapp.settings import Settings
from stockapp.timeutil import KST, day_open_ts
from stockapp.wide import WideMarket

D = "2026-12-18"
NOW = day_open_ts(D) + 3600  # 10:00


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=KST).isoformat()


class FakePrices:
    def __init__(self, px: dict[str, tuple[int, int | None]], *, fail_first: int = 0) -> None:
        self.px, self.calls, self.fail_first = px, [], fail_first

    def request(self, method, url, headers, body, timeout_s):
        u = urllib.parse.urlparse(url)
        if u.path == "/oauth2/token":
            return HttpResponse(200, {}, {"access_token": "tok", "expires_in": 86400})
        assert u.path == "/api/v1/prices"
        syms = dict(urllib.parse.parse_qsl(u.query))["symbols"].split(",")
        self.calls.append(syms)
        if self.fail_first:
            self.fail_first -= 1
            return HttpResponse(400, {}, {"error": "x"})
        out = []
        for s in syms:
            if s in self.px:
                p, ts = self.px[s]
                out.append({"symbol": s, "lastPrice": f"{p}.0", "currency": "KRW", **({"timestamp": iso(ts)} if ts else {})})
        return HttpResponse(200, {}, {"result": out})


def client(fake) -> TossClient:
    g = TossRateGate(margin=1.0, now=lambda: 0.0, sleep=lambda x: None)
    return TossClient(TossCredentials(Secret("cid-123456"), Secret("sec-123456")), fake, gate=g, wall=lambda: NOW, sleep=lambda x: None)


def setup(tmp_path, n=450):
    db = Database("sqlite", path=str(tmp_path / "main.db"))
    db.execute("CREATE TABLE prev_close (symbol TEXT, date TEXT, close INTEGER)")
    syms = [f"{i:06d}" for i in range(1, n + 1)]
    db.executemany("INSERT INTO prev_close VALUES (?,?,?)", [(s, D, 1000) for s in syms])
    return db, syms


def test_quote_round_batches_and_change(tmp_path):
    db, syms = setup(tmp_path)
    px = {s: (1000 + (i % 3 - 1) * 50, NOW - 30) for i, s in enumerate(syms)}
    px[syms[0]] = (1200, day_open_ts("2026-12-17") + 3600)   # 어제 시각 → 오늘 체결 없음
    px[syms[1]] = (1100, None)                                  # 시각 없음
    fake = FakePrices(px)
    qs = QuoteStore(str(tmp_path / "quotes.db"))
    qf = QuoteFeed(Settings(mode="live", data_dir=str(tmp_path)), db, client(fake), qs, universe=lambda: syms, wall=lambda: NOW)
    r = qf.round(D)
    assert [len(c) for c in fake.calls] == [200, 200, 50]
    assert r["quoted"] == 450 and r["traded_today"] == 448 and r["errors"] == 0
    rows = dict(qs.conn.execute("SELECT symbol, change_pct FROM quotes").fetchall())
    assert rows[syms[0]] is None and rows[syms[1]] is None
    assert rows[syms[2]] == 5.0 and rows[syms[3]] == -5.0 and rows[syms[4]] == 0.0
    assert qs.get_meta("last_round")["date"] == D


def test_quote_round_survives_batch_error(tmp_path):
    db, syms = setup(tmp_path)
    fake = FakePrices({s: (1010, NOW) for s in syms}, fail_first=1)
    qs = QuoteStore(str(tmp_path / "quotes.db"))
    r = QuoteFeed(Settings(mode="live", data_dir=str(tmp_path)), db, client(fake), qs, universe=lambda: syms, wall=lambda: NOW).round(D)
    assert r["errors"] == 1 and r["quoted"] == 250


def test_prices_rejects_oversize_batch():
    c = client(FakePrices({}))
    try:
        c.prices([f"{i:06d}" for i in range(201)])
    except TossError as e:
        assert e.code == "TOSS_BAD_INPUT"
    else:
        raise AssertionError


def test_values_and_final_close(tmp_path):
    qs = QuoteStore(str(tmp_path / "quotes.db"))
    qs.write_prices(D, [("A", 1100, 1000, 10.0, NOW), ("B", 900, 1000, -10.0, NOW)], NOW)
    ts = TossStore(str(tmp_path / "toss.db"))
    ts.write_1m([(D, "A", 541, 1, 1, 1, 1000, 10, 10000, "krx", 0), (D, "A", 931, 1, 1, 1, 1050, 10, 10500, "krx", 0),
                 (D, "A", 950, 1, 1, 1, 1300, 10, 13000, "nxt", 0), (D, "B", 600, 1, 1, 1, 950, 2, 1900, "krx", 0)])
    r = update_values_from_toss(ts, qs, D)
    assert r["symbols"] == 2 and r["asof"] == day_open_ts(D) - 9 * 3600 + 931 * 60
    v = dict(qs.conn.execute("SELECT symbol, value_cum FROM quotes").fetchall())
    assert v == {"A": 20500, "B": 1900}                          # NXT 봉 제외
    assert qs.conn.execute("SELECT price FROM quotes WHERE symbol='A'").fetchone()[0] == 1100   # final 아니면 가격 유지
    update_values_from_toss(ts, qs, D, final=True)
    a = qs.conn.execute("SELECT price, change_pct FROM quotes WHERE symbol='A'").fetchone()
    assert a == (1050, 5.0)                                      # 정규장 마지막 봉 종가(NXT 1300 아님)
    # 다음 날 첫 바퀴는 거래대금을 비운다
    qs.write_prices("2026-12-21", [("A", 1000, 1050, -4.762, NOW + 86400 * 3)], NOW + 86400 * 3)
    assert qs.conn.execute("SELECT value_cum FROM quotes WHERE symbol='A'").fetchone()[0] is None


class StubRepo:
    def __init__(self, kinds):
        self.kinds = kinds

    def symbols(self):
        return {s: {"symbol": s, "name": f"N{s}", "kind": k, "market": "KOSPI"} for s, k in self.kinds.items()}

    def themes(self):
        return {"T1": "반도체", "T2": "바이오"}

    def members(self, t, d, as_of):
        return {"T1": ["A", "B", "E"], "T2": ["C", "Z"]}[t]


def test_wide_block(tmp_path, monkeypatch):
    s = Settings(mode="live", data_dir=str(tmp_path))
    qs = QuoteStore(str(tmp_path / "quotes.db"))
    qs.write_prices(D, [("A", 1100, 1000, 10.0, NOW), ("B", 990, 1000, -1.0, NOW), ("C", 1000, 1000, 0.0, NOW),
                        ("E", 1030, 1000, 3.0, NOW), ("P", 1000, 1000, None, None)], NOW)
    qs.set_meta("last_round", {"date": D, "at": NOW, "symbols": 5, "quoted": 5})
    repo = StubRepo({"A": "stock", "B": "stock", "C": "stock", "E": "etf", "P": "stock"})
    w = WideMarket(s, now=lambda: NOW + 30)
    ctx = Ctx(D, NOW, mode="live", scope="full")
    monkeypatch.setattr("stockapp.wide.today_kst", lambda: D)
    out = w.get(ctx, repo)
    assert out["status"] == "ok" and out["age_s"] == 30
    assert out["breadth"] == {"up": 1, "down": 1, "flat": 1, "observed": 3, "ratio": 0.333}   # ETF·시세 없는 종목 제외
    t1 = next(t for t in out["themes"] if t["theme_id"] == "T1")
    assert t1["members_total"] == 2 and t1["avg_change_pct"] == 4.5 and t1["up"] == 1 and t1["value"] is None
    assert [g["symbol"] for g in out["top_gainers"]] == ["A", "C", "B"] and out["top_value"] == []
    qs.write_values(D, {"A": 500, "B": 1500, "C": 0}, NOW - 300)
    qs.set_meta("last_values", {"date": D, "asof": NOW - 300})
    out = w.get(ctx, repo)
    t1 = next(t for t in out["themes"] if t["theme_id"] == "T1")
    assert out["total_value"] == 2000 and t1["value"] == 2000 and t1["share"] == 1.0 and t1["leader_by_value"]["symbol"] == "B"
    assert [g["symbol"] for g in out["top_value"]] == ["B", "A"]
    # 오래된 바퀴 → stale, 다른 날·고정 시점·합성 → 붙이지 않음
    assert WideMarket(s, now=lambda: NOW + 900).get(ctx, repo)["status"] == "stale"
    assert w.get(Ctx(D, NOW, mode="fixed", scope="full"), repo) is None
    assert w.get(Ctx(D, NOW, mode="live", scope="top:50"), repo) is None
    assert WideMarket(Settings(mode="synthetic", data_dir=str(tmp_path))).get(ctx, repo) is None
    assert WideMarket(Settings(mode="live", data_dir=str(tmp_path / "x"))).get(ctx, repo)["status"] == "none"


def test_wide_on_last_trading_day_and_prev_compare(tmp_path, monkeypatch):
    """주말엔 '오늘' 대신 현재가 표의 마지막 거래일에 전 종목 수치를 붙이고, 전일 같은 시각 거래대금은 같은 종목끼리 비교한다."""
    s = Settings(mode="live", data_dir=str(tmp_path))
    qs = QuoteStore(str(tmp_path / "quotes.db"))
    rows = [(x, 1000, 1000, 1.0, NOW) for x in "ABCDE"]
    qs.write_prices(D, rows, NOW)
    qs.write_values(D, {"A": 300, "B": 300, "C": 300, "D": 300, "E": 300}, NOW)
    t_end = 600
    asof = day_open_ts(D) - 9 * 3600 + 60 * t_end
    qs.set_meta("last_round", {"date": D, "at": NOW, "final": True})
    qs.set_meta("last_values", {"date": D, "asof": asof, "final": True})
    qs.set_meta("last_index", {"KOSDAQ": {"date": D, "t": 930, "value": 746.92, "change_pct": 0.465},
                               "KOSPI": {"date": "2026-12-17", "value": 1.0}})
    ts = TossStore(str(tmp_path / "toss.db"))
    P = "2026-12-17"
    ts.write_1m([(P, x, 590, 1, 1, 1, 1, 1, 100, "krx", 0) for x in "ABCD"]
                + [(P, "A", 700, 1, 1, 1, 1, 1, 999, "krx", 0), (P, "A", 595, 1, 1, 1, 1, 1, 999, "nxt", 0)])
    qs.write_prices(D, [("F", 1000, 1000, 1.0, NOW)], NOW)
    qs.write_values(D, {"F": 5000}, asof)   # 우선주: 대표 거래대금·전일 비교에서 빠지고 테마 점유 분모(total_value)에만
    repo = StubRepo({**{x: "stock" for x in "ABCDE"}, "F": "preferred"})
    monkeypatch.setattr("stockapp.wide.today_kst", lambda: "2026-12-19")   # 토요일
    w = WideMarket(s, now=lambda: NOW + 86400)
    out = w.get(Ctx(D, NOW + 86400, mode="live", scope="full"), repo)
    assert out["status"] == "ok" and out["breadth"]["observed"] == 5
    assert out["total_value_stock"] == 1500 and out["total_value"] == 6500
    pc = out["prev_compare"]
    assert pc["status"] == "비교 가능" and pc["symbols"] == 4 and pc["symbols_today"] == 5   # 4/5=0.8
    assert pc["prev"] == 400 and pc["today_same"] == 1200 and pc["ratio"] == 3.0 and pc["until"] == "10:00"  # 10:00 뒤·NXT 제외
    assert out["indices"] == {"KOSDAQ": {"date": D, "t": 930, "value": 746.92, "change_pct": 0.465}}
    assert w.get(Ctx("2026-12-17", NOW, mode="live", scope="full"), repo) is None   # 마지막 거래일이 아닌 날
    # 겹치는 종목이 적으면 판단 보류(비교 종목 수 표시)
    ts.conn.execute("DELETE FROM toss_bars_1m WHERE symbol IN ('C','D')")
    w2 = WideMarket(s, now=lambda: NOW + 86400)
    pc2 = w2.get(Ctx(D, NOW + 86400, mode="live", scope="full"), repo)["prev_compare"]
    assert pc2["ratio"] is None and pc2["status"] == "판단 보류(전일 자료가 있는 종목 2/5개뿐)"


class FakeIndex:
    def __init__(self, bars):
        self.bars = bars  # code -> [(ts_end, close)] 최신순
        self.calls = []

    def index_candles(self, code, before=None, count=200):
        self.calls.append((code, before))
        b = self.bars[code]
        k = int(before) if before else 0
        page = b[k:k + 3]
        nb = str(k + 3) if k + 3 < len(b) else None
        return [SimpleNamespace(ts=t, c=c) for t, c in page], nb


def test_sync_index_from_toss(tmp_path):
    from stockapp.live.quotes import sync_index_from_toss
    P = "2026-12-17"
    end = lambda d, hm: day_open_ts(d) + (int(hm[:2]) - 9) * 60 * 60 + int(hm[3:]) * 60   # noqa: E731
    now = end(D, "15:40")
    kosdaq = [(end(D, "15:30"), 746.92), (end(D, "15:19"), 745.0), (end(D, "15:18"), 744.0), (end(D, "09:01"), 740.0),
              (end(P, "15:30"), 743.46), (end(P, "15:19"), 742.0)]
    kospi = [(now + 60, 1.0), (end(D, "15:30"), 5150.48), (end(P, "15:30"), 5153.66)]   # 진행 중 봉은 버림
    fake = FakeIndex({"KOSDAQ": kosdaq, "KOSPI": kospi})
    qs = QuoteStore(str(tmp_path / "quotes.db"))
    r = sync_index_from_toss(fake, qs, now=now)
    k = qs.get_meta("last_index")
    assert k["KOSDAQ"]["date"] == D and k["KOSDAQ"]["t"] == 930 and k["KOSDAQ"]["prev_close"] == 743.46
    assert k["KOSDAQ"]["change_pct"] == round((746.92 / 743.46 - 1) * 100, 3) == 0.465
    assert k["KOSPI"]["value"] == 5150.48 and k["KOSPI"]["prev_date"] == P and r["KOSPI"]["change_pct"] == -0.062
    assert len([c for c in fake.calls if c[0] == "KOSDAQ"]) == 2   # 전일 봉이 보이면 멈춤
