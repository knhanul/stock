"""STOCK-05A 운영 검증 결과 반영: 검증 상태 분류·성공 보존·verify_status 재구성·단위 정규화·ECOS *AA·정의 구분·확인/추정 기간·
NAS 적재 준비 판정·후보 내보내기·관리자 권한·/data/extract 회귀·seed 반복·MySQL 5.6 호환.

외부 응답은 모두 가짜(FakeTransport), 키·회원 ID 는 가짜 값. 운영 서버·운영 NAS·실제 인증정보를 쓰지 않는다.
MySQL 5.6 시험은 STOCKAPP_TEST_MYSQL56 이 있을 때만(test_stock04_md 의 env 고정물 재사용).
"""

from __future__ import annotations

import json
import time
import urllib.parse
from datetime import date

import pytest
from fastapi.testclient import TestClient
from test_stock04_md import applied, env  # noqa: F401 - 고정물(sqlite + 선택 MySQL 5.6)
from test_stock05_extract import ADMIN, MEMBER, World, item, live, make, no_secret, nuni_env, run, weekdays  # noqa: F401

from stockapp import auth, mdcatalog, mdnas
from stockapp import provider_registry as reg
from stockapp.extract import allowlist as AL
from stockapp.extract import readiness as RD
from stockapp.extract import service as XS
from stockapp.extract import supply as SUP
from stockapp.extract import units as U
from stockapp.extract import verify_state as VS
from stockapp.extract.sources import canonical, registered, series_list
from stockp0.http import HttpResponse

T0 = 1_766_300_000          # 2025-12 근처 고정 시각(시험용)
DAY = 86400


def rec(status, t, **kw):
    return {"status": status, "checked_at": t, **kw}


# ====================================================================== 3-1 상태 분류·성공 보존
def test_non_attempts_never_recorded_as_failure():
    for st in ("no_cred", "needs_check", "worker_needed", "unconfirmed"):
        f = VS.fold([rec(st, T0)])
        assert f["state"] != "transient_fail" and "실패" not in f["label"], st
        assert VS.collection_state(st) == "skipped"                         # md_collection.state 도 failed 가 아님
    assert VS.fold([rec("no_cred", T0)])["label"] == "인증정보 미등록"
    assert VS.fold([rec("needs_check", T0)])["label"] == "구현 확인 필요"
    assert VS.fold([rec("worker_needed", T0)])["label"] == "워커 연동 필요"
    assert VS.fold([rec("unconfirmed", T0)])["label"] == "공급처 미확보"
    assert VS.fold([rec("needs_permission", T0)])["label"] == "활용 신청 필요"
    assert VS.fold([rec("empty", T0)])["label"] == "데이터 없음"
    assert VS.fold([])["label"] == "검증 전"
    assert VS.fold([rec("stored_ok", T0)])["label"] == "기존 자료 보유"
    # 진짜 호출 실패만 failed
    for st in ("network", "rate_limited", "provider_error", "http200_error"):
        assert VS.collection_state(st) == "failed" and VS.fold([rec(st, T0)])["state"] == "transient_fail"


def test_success_preserved_against_no_cred_and_not_run():
    f = VS.fold([rec("ok", T0, got_from="2000-01-04", got_to="2026-12-18"), rec("no_cred", T0 + DAY), rec("pending", T0 + 2 * DAY)])
    assert f["state"] == "received" and f["has_success"] and f["success_preserved"]
    assert f["last_success_at"] == T0 and f["last_attempt_status"] == "no_cred"      # 마지막 성공·최근 시도를 따로 보관
    assert f["sample_from"] == "2000-01-04"
    assert f["nas_text"].startswith("검증:실제수신 성공") and "시도" in f["nas_text"] and len(f["nas_text"]) <= 32
    # 실제 호출 실패가 나중이면: 현재 실패 + 마지막 성공일 함께
    g = VS.fold([rec("ok", T0), rec("network", T0 + DAY)])
    assert g["state"] == "transient_fail" and g["has_success"] and g["last_success_kst"] and "마지막 성공" in g["summary"]
    # 성공 이후 '데이터 없음'은 성공을 지우지 않음
    assert VS.fold([rec("ok", T0), rec("empty", T0 + DAY)])["state"] == "received"


def test_nas_text_parse_old_and_new_formats():
    assert VS.parse_nas_text("검증:실제 수신 261221")["state"] == "received"
    assert VS.parse_nas_text("검증:실패 261221")["state"] == "transient_fail" and "재구성" in VS.parse_nas_text("검증:실패 261221")["note"]
    assert VS.parse_nas_text("검증:인증정보미등록 시도261221")["state"] == "no_cred"
    assert VS.parse_nas_text("코드 미확인")["verified"] is False


# ====================================================================== 3-1 verify_status 재구성(원본 이력)
def _stock05_history(nas, now):
    """STOCK-05 운영처럼: 성공 이력 + 같은 연결의 '인증정보 미등록' 재실행(옛 코드가 '검증:실패'로 덮어씀) + 후보 ID 로 받은 국고채 3년."""
    rows = [
        ("x1", "fred", "RATE.US.UST10Y", "2000-01-03", "2026-12-18", now - 3 * DAY, 30, "sample", "실제 수신 성공 · - · 품질 PASS", "done"),
        ("x2", "fred", "RATE.US.UST10Y", None, None, now - DAY, 0, "sample", "인증정보 미등록 · no_cred", "failed"),
        ("x3", "ecos", "~ECOS:817Y002/010200000:D", "2000-01-05", "2026-12-18", now - 2 * DAY, 20, "sample", "실제 수신 성공", "done"),
        ("x4", "kiwoom", "IDX.KR.KOSPI", None, None, now - DAY, 0, "sample", "워커 연동 필요", "failed"),
        ("x5", "ecos", "~ECOS:999Y999/ZZZ:D", None, None, now - DAY, 0, "sample", "실제 수신 성공", "done"),
    ]
    mdnas.executemany(nas, "INSERT INTO md_collection (run_id, job_kind, provider_id, series_id, target_from, target_to, started_at, n_ok, "
                           "cursor_pos, error_summary, state, updated_at) VALUES (%s,'extract_check',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                      [r + (now,) for r in rows])
    nas.execute("UPDATE md_series_source SET verify_status=%s WHERE series_id=%s AND provider_id=%s", ("검증:실패 261221", "RATE.US.UST10Y", "fred"))
    nas.execute("UPDATE md_series_source SET verify_status=%s WHERE series_id=%s AND provider_id=%s", ("검증:실패 261221", "IDX.KR.KOSPI", "kiwoom"))
    nas.commit()


def test_rebuild_verify_dry_run_then_execute_no_delete_and_idempotent(env):  # noqa: F811
    nas, _ = applied(env)
    mdnas.seed(nas, dry_run=False, calendar=False)
    now = int(time.time())
    _stock05_history(nas, now)
    n_hist = nas.query("SELECT COUNT(*) FROM md_collection")[0][0]
    before = dict(((a, b), c) for a, b, c in nas.query("SELECT series_id, provider_id, verify_status FROM md_series_source"))
    plan = mdnas.rebuild_verify(nas)                                          # 기본 dry-run
    assert plan["dry_run"] and plan["history_rows"] == 5 and plan["changes"] >= 3
    assert dict(((a, b), c) for a, b, c in nas.query("SELECT series_id, provider_id, verify_status FROM md_series_source")) == before
    by = {(r["series_id"], r["provider_id"]): r for r in plan["rows"]}
    assert by[("RATE.US.UST10Y", "fred")]["state"] == "received"              # 성공 이후 미등록 → 성공 유지
    assert by[("RATE.KR.KTB3Y", "ecos")]["state"] == "received"               # 후보 ID → 표준 ID 로 이어 붙임
    assert by[("IDX.KR.KOSPI", "kiwoom")]["state"] == "worker_needed"         # 실패 아님
    assert plan["not_registered"] == ["~ECOS:999Y999/ZZZ:D|ecos"]
    r = mdnas.rebuild_verify(nas, execute=True)
    assert r["updated"] == plan["changes"]
    vs = dict(((a, b), c) for a, b, c in nas.query("SELECT series_id, provider_id, verify_status FROM md_series_source"))
    assert vs[("RATE.US.UST10Y", "fred")].startswith("검증:실제수신 성공") and "실패" not in vs[("IDX.KR.KOSPI", "kiwoom")]
    assert all(len(v) <= 32 for v in vs.values())
    assert nas.query("SELECT COUNT(*) FROM md_collection")[0][0] == n_hist      # 이력 행 삭제 없음
    st = dict(nas.query("SELECT run_id, state FROM md_collection"))
    assert st["x2"] == "skipped" and st["x4"] == "skipped" and st["x1"] == "done"
    again = mdnas.rebuild_verify(nas, execute=True)                           # 반복 실행: 바뀔 것 없음
    assert again["changes"] == 0 and again["updated"] == 0 and again["collection_state_fix"] == 0
    mdnas.seed(nas, dry_run=False, calendar=False)                            # seed 가 보정 결과를 덮어쓰지 않음
    assert nas.query("SELECT verify_status FROM md_series_source WHERE series_id='RATE.US.UST10Y' AND provider_id='fred'")[0][0] == vs[("RATE.US.UST10Y", "fred")]


def test_push_no_cred_after_success_keeps_success(live):  # noqa: F811
    import sqlite3

    from stockapp.archive import NasStore
    s, db, _ = live
    _, c, _ = make(s, db)
    run(c, {"keys": ["RATE.US.UST10Y|fred|DGS10"], "period": "5d"})
    _, c2, _ = make(s, db, keys=False)                                         # 키 없는 서버에서 다시 실행 → 미등록
    j = run(c2, {"keys": ["RATE.US.UST10Y|fred|DGS10"], "period": "5d"})
    assert item(j, "RATE.US.UST10Y|fred|DGS10")["status"] == "no_cred"
    nas = NasStore(sqlite3.connect(":memory:", check_same_thread=False), "sqlite")
    nas.migrate()
    mdnas.apply(nas)
    mdnas.seed(nas, dry_run=False, calendar=False)
    rows = XS.pending_nas(db)
    assert len(rows) == 2
    r = mdnas.push_extract_checks(nas, rows)
    vs = nas.query("SELECT verify_status FROM md_series_source WHERE series_id='RATE.US.UST10Y' AND provider_id='fred'")[0][0]
    assert vs.startswith("검증:실제수신 성공") and len(r["verify_changed"]) >= 0
    assert sorted(x[0] for x in nas.query("SELECT state FROM md_collection")) == ["done", "skipped"]
    # 화면(카탈로그)도 성공 유지 + 최근 시도 표시
    src = next(x for x in next(z for z in c2.get("/api/data/extract/catalog").json()["data"]["series"] if z["series_id"] == "RATE.US.UST10Y")["sources"]
               if x["provider_id"] == "fred")
    assert src["state"] == "실제 수신 성공" and src["verify"]["last_attempt_status"] == "no_cred" and src["verify"]["success_preserved"]


# ====================================================================== 3-2 ECOS *AA·임의 코드 차단
@pytest.mark.parametrize("code", ["*AA", "AA", "0", "T002", "BBHA00", "010200000", "*A1"])
def test_ecos_item_allowed(code):
    assert AL.check_code("ecos_item", code) == code


@pytest.mark.parametrize("code", ["**AA", "A*A", "*", "*aa", "../x", "*AA/", "AA%2F", "*AA\n", "AA ", "", "*" + "A" * 20, "A" * 21, "가"])
def test_ecos_item_blocked(code):
    with pytest.raises(AL.NotAllowed):
        AL.check_code("ecos_item", code)


@pytest.mark.parametrize("kind,code", [("kis_upjong", "00001"), ("kis_upjong", "0001;"), ("kis_market", "NYS"), ("kis_upjong", "../0")])
def test_kis_domestic_codes_blocked(kind, code):
    with pytest.raises(AL.NotAllowed):
        AL.check_code(kind, code)


def test_arbitrary_url_blocked_and_api_rejects_unknown_codes(live):  # noqa: F811
    for url in ("https://evil.example.com/api/StatisticSearch/x", "http://ecos.bok.or.kr/api/StatisticSearch/x",
                "https://ecos.bok.or.kr/api/Other/x", "https://openapi.koreainvestment.com:9443/uapi/domestic-stock/v1/trading/order-cash"):
        with pytest.raises(AL.NotAllowed):
            AL.find_rule("GET", url)
    s, db, _ = live
    _, c, w = make(s, db)
    for body in ({"keys": ["IDX.KR.KOSPI|kis|9999"]}, {"ecos": [{"table": "404Y014", "item": "**AA", "cycle": "M"}]},
                 {"kis_index": ["00001"]}, {"keys": ["X|https://evil|x"]}, {"keys": ["IDX.KR.KOSPI|kis|0001"], "probe_set": "weird"}):
        r = c.post("/api/data/extract/run", json=body)
        assert r.status_code == 400, (body, r.text)
    assert w.calls == []


class World05A(World):
    """STOCK-05A 가짜: 한투 국내 업종 일별·투자자 일별, ECOS 월간(*AA), 공공데이터 활용 신청 필요(ETF)·상장종목."""

    def __call__(self, method, url, headers, body):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.path.endswith("/inquire-daily-indexchartprice"):
            self.calls.append(url)
            a, b = (date(int(x[:4]), int(x[4:6]), int(x[6:])) for x in (q["FID_INPUT_DATE_1"], q["FID_INPUT_DATE_2"]))
            days = sorted(weekdays(a, b), reverse=True)[:100]
            rows = [{"stck_bsop_date": d.strftime("%Y%m%d"), "bstp_nmix_prpr": "2500.10", "bstp_nmix_oprc": "2490", "bstp_nmix_hgpr": "2510",
                     "bstp_nmix_lwpr": "2480", "acml_vol": "400000", "acml_tr_pbmn": "9000000", "mod_yn": "N"} for d in days]
            return HttpResponse(200, {}, {"rt_cd": "0", "output1": {"hts_kor_isnm": "종합"}, "output2": rows})
        if u.path.endswith("/inquire-investor-daily-by-market"):
            self.calls.append(url)
            d = q["FID_INPUT_DATE_1"]
            return HttpResponse(200, {}, {"rt_cd": "0", "output": [{"stck_bsop_date": d, "frgn_ntby_tr_pbmn": "-1234", "orgn_ntby_tr_pbmn": "500",
                                                                    "prsn_ntby_tr_pbmn": "734"}]})
        if u.netloc == "ecos.bok.or.kr" and "/StatisticSearch/" in u.path and "/M/" in u.path:
            self.calls.append(url)
            parts = u.path.split("/")
            item_ = urllib.parse.unquote(parts[-1])
            assert item_ == "*AA"
            rows = [{"TIME": f"2026{m:02d}", "DATA_VALUE": "120.1", "UNIT_NAME": "2020=100", "STAT_NAME": "생산자물가지수"} for m in range(1, 12)]
            return HttpResponse(200, {}, {"StatisticSearch": {"list_total_count": len(rows), "row": rows}})
        if u.netloc == "apis.data.go.kr" and self.mode.get("datago") == "notreg":
            self.calls.append(url)
            return HttpResponse(200, {}, "<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>SERVICE ERROR</errMsg><returnAuthMsg>"
                                         "SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg><returnReasonCode>30</returnReasonCode></cmmMsgHeader>"
                                         "</OpenAPI_ServiceResponse>")
        return super().__call__(method, url, headers, body)


def test_ecos_star_item_fetch_and_kis_domestic_index_and_investor(live):  # noqa: F811
    s, db, _ = live
    _, c, w = make(s, db, World05A())
    j = run(c, {"keys": ["ECO.KR.PPI|ecos|404Y014/*AA", "IDX.KR.KOSPI|kis|0001", "FLOW.KR.KOSPI.FOREIGN_NET|kis|0001/KSP"], "period": "1y"})
    ppi = item(j, "ECO.KR.PPI|ecos|404Y014/*AA")
    assert ppi["status"] == "ok", ppi
    kospi = item(j, "IDX.KR.KOSPI|kis|0001")
    assert kospi["status"] == "ok" and kospi["n"] > 100
    flow = item(j, "FLOW.KR.KOSPI.FOREIGN_NET|kis|0001/KSP")
    assert flow["status"] in ("ok", "empty")
    assert any("FHKUP03500100" in x or "indexchartprice" in x for x in w.calls)
    assert not any("order" in x or "trading" in x for x in w.calls)            # 주문·계좌 경로 없음
    no_secret(json.dumps(j, ensure_ascii=False))


def test_datago_not_registered_is_permission_not_empty(live):  # noqa: F811
    s, db, _ = live
    _, c, _ = make(s, db, World05A(datago="notreg"))
    j = run(c, {"keys": ["IDX.KR.KOSPI|datago|코스피"], "period": "5d"})
    it = item(j, "IDX.KR.KOSPI|datago|코스피")
    assert it["status"] == "needs_permission" and it["status_label"] == "활용 신청 필요"
    assert "SERVICE_KEY_IS_NOT_REGISTERED_ERROR" in (it.get("message") or "")
    assert VS.fold([rec("needs_permission", T0)])["state"] != "empty"
    no_secret(json.dumps(j, ensure_ascii=False))


# ====================================================================== 3-3 단위 정규화
@pytest.mark.parametrize("a,b,ctx", [("원", "원(1달러당)", {"fx": ("KRW", "USD")}), ("USd/부셸", "USd/부셸(센트)", None), ("Percent", "%", None),
                                     ("연%", "%", None), ("Index 1982-1984=100", "지수(1982-1984=100)", None), ("Billions of Dollars", "십억 달러", None),
                                     ("Thousands of Persons", "천 명", None)])
def test_units_same(a, b, ctx):
    assert U.compare(a, b, context=ctx)[0] == "same", (a, b)


@pytest.mark.parametrize("a,b", [("USD/부셸", "USd/부셸"), ("%", "bp"), ("원/달러", "달러/원"), ("2020=100", "2015=100"), ("달러", "센트"),
                                 ("Billions of Chained 2017 Dollars", "Billions of Dollars")])
def test_units_different(a, b):
    assert U.compare(a, b)[0] == "different", (a, b)


def test_units_case_preserved_usd_vs_usd_cents():
    assert U.parse("USd").currency != U.parse("USD").currency                 # 소문자로 바꿔 뜻을 잃지 않음


# ====================================================================== 정의 구분(시장환율·매매기준율 / FRED·한투 금리 / EFFR·목표 / 현물·선물)
def test_market_fx_vs_base_rate_not_same():
    assert "시장환율·매매기준율" in U.definition_conflict("FX.USDKRW", {"price_basis": "시장 종가"}, "FX.USDKRW.BOK_BASE", {"price_basis": "매매기준율"})


def test_fred_vs_kis_rate_definitions_differ():
    kis = next(x for x in registered() if x.key == "RATE.US.UST10Y|kis|Y0202")
    fred = next(x for x in registered() if x.key == "RATE.US.UST10Y|fred|DGS10")
    assert kis.basis.get("definition_confirmed") is False and kis.basis.get("kind") == "rate"   # 수익률로 관측, 공식 정의 미확인
    assert "수익률 산출 방식" in U.definition_conflict(kis.series_id, kis.basis, fred.series_id, fred.basis)
    assert U.definition_tags("RATE.US.EFFR", {})["policy"] == "effective"
    assert U.definition_tags("RATE.US.FFR_TARGET_UPPER", {})["policy"] == "target"
    assert "현물·선물" in U.definition_conflict("CMD.WTI", {"instrument": "future_cont"}, "CMD.WTI", {"instrument": "spot"})


def test_fred_broad_dollar_is_not_ice_dxy():
    ids = {x["series_id"]: x for x in series_list()}
    assert "FX.DXY" in ids and not ids["FX.DXY"]["sources"]
    assert all(s.code != "DTWEXBGS" for s in registered() if s.series_id == "FX.DXY")


def test_fred_required_series_are_extract_targets():
    codes = {s.code for s in registered() if s.provider_id == "fred"}
    for c in ("DGS2", "DGS10", "DGS30", "DFF", "T10Y2Y", "T10Y3M", "VIXCLS", "DTWEXBGS", "CPIAUCSL", "PCEPI", "PCEPILFE", "UNRATE", "PAYEMS",
              "GDP", "GDPC1", "M2SL", "ICSA", "BAMLH0A0HYM2"):
        assert c in codes, c


def test_ecos_expansion_codes_and_meta():
    want = {"RATE.KR.KTB3Y": "817Y002/010200000", "RATE.KR.KTB10Y": "817Y002/010210000", "RATE.KR.CORP3Y_AAM": "817Y002/010300000",
            "RATE.KR.BASE": "722Y001/0101000", "ECO.KR.CPI": "901Y009/0", "ECO.KR.PPI": "404Y014/*AA", "ECO.KR.EXPORT": "901Y118/T002",
            "ECO.KR.IMPORT": "901Y118/T004", "ECO.KR.M2_AVG": "161Y006/BBHA00"}
    got = {s.series_id: s.code for s in registered() if s.provider_id == "ecos"}
    for sid, code in want.items():
        assert got.get(sid) == code, sid
        m = mdcatalog.indicator_meta(sid)
        assert m.get("release") and "pit_usable" in m
    # 발표일 모르는 월간 통계는 과거 시점 분석에 쓰지 않음
    assert mdcatalog.indicator_meta("ECO.KR.CPI")["pit_usable"] is False


def test_unknown_release_snapshot_rejected_for_point_in_time(env):  # noqa: F811
    nas, _ = applied(env)
    mdnas.seed(nas, dry_run=False, calendar=False)
    now = int(time.time())
    bad = {"series_id": "ECO.KR.CPI", "provider_id": "ecos", "period_start": "2026-10-01", "realtime_start": "2026-10-31", "value": 116.0,
           "source_vintage": "snapshot", "fetched_at": now}
    with pytest.raises(mdnas.UnknownReleaseDate):
        mdnas.upsert_economic(nas, [bad])
    ok = {**bad, "realtime_start": time.strftime("%Y-%m-%d", time.gmtime(now))}
    assert mdnas.upsert_economic(nas, [ok]).new == 1


# ====================================================================== 확인 기간·추정 기간
def test_confirmed_vs_estimated_range():
    r = XS.range_view("1998-11-13", "2000-01-05", "2026-12-18", "ecos")
    assert r["confirmed_range"] == {"from": "2000-01-05", "to": "2026-12-18"}
    assert r["estimated_range"]["from"] == "1998-11-13" and r["estimated_range"]["to"] == "2000-01-05"
    r2 = XS.range_view(None, "2006-12-11", "2026-12-18", "kis")
    assert r2["estimated_range"]["from"] is None and "미확인" in r2["estimated_range"]["basis"]
    assert XS.range_view(None, None, None, "kis")["confirmed_range"] is None


def test_crisis_probe_set_listed():
    days = [d.isoformat() for _, d in XS.CRISIS_PROBES]
    for y in ("2008", "2011", "2015", "2018", "2020"):
        assert any(d.startswith(y) for d in days), y
    assert "crisis" in XS.PROBE_SETS


# ====================================================================== 3-4 집계·10 준비 판정
def _src(pid, *, kind=None, cap="external", cred=True, code="X", unit="%", terms=True, store="observation", **kw):
    v = {"success_kind": kind, "state": kw.pop("vst", "received" if kind == "external" else None), "has_success": bool(kind)}
    return {"provider_id": pid, "cap": cap, "code": code, "verify": v, "cred": {"registered": cred}, "registry_ref": f"{pid}:ds",
            "basis": kw.pop("basis", {}), "unit": unit, **kw}


def test_counts_indicator_vs_link_and_no_duplicate():
    series = [{"series_id": "A", "unit": "%", "store_kind": "observation", "sources": [_src("fred", kind="external"), _src("kis", kind="external")]},
              {"series_id": "B", "unit": "%", "store_kind": "observation", "sources": [_src("ecos", kind="stored")]},
              {"series_id": "C", "unit": "%", "store_kind": "observation", "sources": [_src("ecos")]},
              {"series_id": "D", "unit": "%", "store_kind": "observation", "sources": []}]
    c, rules = RD.counts(series)
    assert c["total_series"] == 4 and c["total_links"] == 4
    assert c["received_series"] == 1 and c["stored_series"] == 1 and c["multi_source_series"] == 1
    assert c["usable_series"] == 2 and c["missing_series"] == 2
    assert set(rules) >= {"total_series", "total_links", "usable_series", "missing_series"}


def test_readiness_rules():
    allow = lambda pid, it, ds: True   # noqa: E731
    deny = lambda pid, it, ds: False   # noqa: E731
    s = {"unit": "%", "store_kind": "observation"}
    assert RD._source_ready(s, _src("fred", kind="external"), allow)["state"] == "READY"
    assert RD._source_ready(s, _src("fred", kind="external"), deny)["state"] == "STORAGE_REVIEW"     # 수신만으로 READY 아님
    assert RD._source_ready(s, _src("fred", cred=False), allow)["state"] == "NEED_CREDENTIAL"
    assert RD._source_ready(s, _src("datago", vst="needs_permission"), allow)["state"] == "NEED_PERMISSION"
    assert RD._source_ready(s, _src("kiwoom", cap="worker_needed"), allow)["state"] == "NEED_IMPLEMENTATION"
    assert RD._source_ready(s, _src("x", cap="unconfirmed"), allow)["state"] == "UNAVAILABLE"
    assert RD._source_ready(s, _src("fred"), allow)["state"] == "NEED_VERIFICATION"
    assert RD._source_ready({"unit": "공급처 기준(확인 필요)", "store_kind": "observation"}, _src("kis", kind="external", unit=None), allow)["state"] \
        == "NEED_VERIFICATION"
    assert RD._source_ready(s, _src("kis", kind="external", basis={"definition_confirmed": False}), allow)["state"] == "NEED_VERIFICATION"
    assert RD._source_ready({"unit": "%", "store_kind": "nowhere"}, _src("fred", kind="external"), allow)["state"] == "NEED_IMPLEMENTATION"
    assert RD._source_ready(s, _src("fred", kind="external", candidate=True), allow)["state"] == "NEED_VERIFICATION"


def test_supply_items_classified_and_self_calc_not_collected():
    assert {i["status"] for i in SUP.SUPPLY_ITEMS} <= set(SUP.SUPPLY_STATUS)
    calc = [i for i in SUP.SUPPLY_ITEMS if i["status"] == "calc"]
    assert calc and all(i.get("pit_note") for i in calc)
    assert all("수집" not in (i.get("plan") or "") or "자체" in (i.get("plan") or "") for i in calc)


# ====================================================================== API: 권한·회귀·내보내기
def test_candidates_admin_only_and_export(live):  # noqa: F811
    s, db, _ = live
    app, c, w = make(s, db)
    anon = TestClient(app, raise_server_exceptions=False)
    assert anon.get("/api/data/extract/candidates").status_code == 401
    anon.cookies.set(auth.SESSION_COOKIE, auth.new_session(MEMBER, "회원", auth.config(nuni_env())))
    assert anon.get("/api/data/extract/candidates").status_code == 403
    assert anon.get("/api/data/extract/candidates/export?format=md").status_code == 403
    _, nc, _ = make(s, db, admins=None)
    assert nc.get("/api/data/extract/candidates").status_code in (403, 503)
    d = c.get("/api/data/extract/candidates").json()["data"]
    assert d["rows"] and "READY" in d["tally"]
    assert all(x["ready"] != "READY" for x in d["rows"])                    # 이 시험 DB 에는 실제 수신·장기 저장 허용이 없음
    md = c.get("/api/data/extract/candidates/export?format=md")
    assert md.status_code == 200 and "attachment" in md.headers.get("content-disposition", "") and "READY" in md.text
    js = c.get("/api/data/extract/candidates/export?format=json")
    assert js.status_code == 200 and json.loads(js.text)["items"]
    assert c.get("/api/data/extract/candidates/export?format=exe").status_code in (400, 422)
    assert w.calls == []                                                       # 외부 호출 없음
    no_secret(md.text + js.text)


def test_extract_catalog_regression_fields(live):  # noqa: F811
    s, db, _ = live
    _, c, w = make(s, db)
    d = c.get("/api/data/extract/catalog").json()["data"]
    for k in ("series", "core15", "yahoo9", "providers", "summary", "counts", "count_rules", "verify_states", "groups", "probe_sets"):
        assert k in d, k
    groups = {g["id"] if isinstance(g, dict) else g for g in d["groups"]}
    assert len(groups) >= 8
    for x in d["series"]:
        for src in x["sources"]:
            assert "verify" in src and src["state"] != "실제 수신 성공"           # 검증 안 한 것을 성공으로 표시하지 않음
    assert w.calls == []
    # 기존 페이지 경로 유지
    assert c.get("/data/extract").status_code == 200


def test_canonical_maps_candidates_to_registered():
    assert canonical("~ECOS:817Y002/010200000:D", "ecos") == "RATE.KR.KTB3Y"
    assert canonical("~FRED:DGS30", "fred") == "RATE.US.UST30Y"
    assert canonical("~ECOS:999Y999/X:D", "ecos") == "~ECOS:999Y999/X:D"
    assert canonical("IDX.KR.KOSPI", "kis") == "IDX.KR.KOSPI"


# ====================================================================== seed 반복·MySQL 5.6 호환
def test_seed_repeat_no_duplicates(env):  # noqa: F811
    nas, _ = applied(env)
    mdnas.seed(nas, dry_run=False, calendar=False)
    n1 = (nas.query("SELECT COUNT(*) FROM md_series")[0][0], nas.query("SELECT COUNT(*) FROM md_series_source")[0][0])
    mdnas.seed(nas, dry_run=False, calendar=False)
    n2 = (nas.query("SELECT COUNT(*) FROM md_series")[0][0], nas.query("SELECT COUNT(*) FROM md_series_source")[0][0])
    assert n1 == n2 and n1[0] == len(mdcatalog.SERIES)
    assert nas.query("SELECT verify_status FROM md_series_source WHERE series_id='ECO.KR.PPI' AND provider_id='ecos'")[0][0]
    lens = [len(r[0] or "") for r in nas.query("SELECT verify_status FROM md_series_source")]
    assert max(lens) <= 32


def test_registry_definitions_consistent():
    for pid, items in reg.DATASETS.items():
        for ds in items:
            if ds.std_id:
                assert ds.std_id in mdcatalog.SERIES_BY_ID, (pid, ds.id)
    assert len(mdcatalog.CORE15) == 15
