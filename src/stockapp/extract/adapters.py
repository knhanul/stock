"""공급처 공통 어댑터(ProviderAdapter, STOCK-05 6절).

공급처가 달라도 같은 형식(model.Fetch·표준 행)으로 자료를 돌려준다. 기존 구현을 재사용한다:
- 한국투자증권: macro.MacroService 의 토큰·클라이언트(웹 프로세스 안 같은 토큰 재사용, 발급 1분 1회)와 같은 TR·인자.
- 키움: 수집기 저장 자료(macro.stored_kospi_daily)만. 웹은 키움 토큰을 발급하지 않는다.
- 토스: 토스 워커가 쓴 quotes.db 마지막 지수 값과 NAS toss_index_1m(읽기 전용). 토스 API 는 부르지 않는다.
- ECOS·공공데이터포털·FRED: 기존 macro·fred 와 같은 경로·오류 분류. 경로는 allowlist 에 있는 것만(전송 계층이 한 번 더 검사).
- 야후: yahoo.db 저장 자료만(외부 요청 없음).

지원하지 않는 기능은 '지원하지 않음'·'구현 확인 필요'·'워커 연동 필요'로 돌려주고, 정상 수신처럼 꾸미지 않는다.
오류 문구에 주소(인증키 포함)를 넣지 않는다.
"""

from __future__ import annotations

import os
import sqlite3
import time
import urllib.parse
from datetime import date, timedelta
from typing import Any, Callable

from stockp0.http import TransportTimeout
from stockp0.secrets import REDACTOR

from .. import macro
from . import allowlist as AL
from .model import ExtractError, Fetch, iso_day, num, order_of, period_start
from .sources import Source

TIMEOUT_S = 15.0



def retry_after(resp: Any) -> float | None:
    """HTTP Retry-After(초) — 공급처가 대기시간을 알려 주면 그 값을 따른다(날짜 형식은 무시)."""
    try:
        h = {str(k).lower(): v for k, v in (getattr(resp, "headers", None) or {}).items()}
        v = float(str(h.get("retry-after", "")).strip())
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None

def _safe(s: Any) -> str:
    t = REDACTOR.text(str(s))
    import re

    t = re.sub(r"(api_key=|serviceKey=)[^&\s\"']+", r"\1***", t)
    t = re.sub(r"(/api/Statistic\w+/)[^/\s]+", r"\1***", t)
    return t[:300]


class Ctx:
    """한 번의 실행에 필요한 것들. 어댑터는 이것만 본다(시험에서 바꿔 끼움)."""

    def __init__(self, *, budget: AL.Budget, transport: Any, today: date, external_ok: bool, external_reason: str = "",
                 key: Callable[[str, str], str] | None = None, cred: Callable[[str], dict[str, Any]] | None = None,
                 macro_svc: Any = None, db: Any = None, yahoo_store: Any = None, quotes_path: str | None = None,
                 nas_read: Callable[[Callable[..., Any]], Any] | None = None, use_nas: bool = False, timeout_s: float = TIMEOUT_S) -> None:
        self.budget, self.tr, self.today = budget, transport, today
        self.external_ok, self.external_reason = external_ok, external_reason
        self.key = key or (lambda _p, _n: "")
        self.cred = cred or (lambda _p: {"registered": False, "label": "미확인"})
        self.macro, self.db, self.yahoo, self.quotes_path = macro_svc, db, yahoo_store, quotes_path
        self.nas_read, self.use_nas = nas_read, use_nas
        self.timeout_s = timeout_s

    def get(self, pid: str, url: str, headers: dict[str, str] | None = None, *, method: str = "GET", body: Any = None):
        self.budget.spend(pid)
        try:
            return self.tr.request(method, url, headers or {"Accept": "application/json"}, body, self.timeout_s)
        except AL.NotAllowed as e:
            raise ExtractError("not_allowed", str(e)) from None
        except (TransportTimeout, TimeoutError):
            raise ExtractError("network", f"응답 시간 초과({self.timeout_s:.0f}초)") from None
        except Exception as e:  # noqa: BLE001 - 주소를 문구에 넣지 않음
            raise ExtractError("network", f"통신 오류: {type(e).__name__}") from None


class ProviderAdapter:
    pid = ""
    management = "web"           # web(웹이 조회 전용 호출) · worker(워커 기록·저장 자료만) · stored(저장 자료만)
    external = True
    paging = "확인 필요"
    rate_note = "확인 필요"
    unsupported: tuple[str, ...] = ()

    def describe(self) -> dict[str, Any]:
        return {"provider": self.pid, "management": self.management, "external": self.external, "paging": self.paging,
                "rate_note": self.rate_note, "unsupported": list(self.unsupported)}

    def needs_cred(self) -> bool:
        return self.external

    def fetch(self, src: Source, start: date, end: date, ctx: Ctx, **kw: Any) -> Fetch:
        raise ExtractError("not_supported", "이 공급처는 이 조회를 지원하지 않습니다")

    def stored_range(self, src: Source, ctx: Ctx) -> dict[str, Any] | None:
        return None


def _chk_range(start: date, end: date, max_days: int | None) -> None:
    if start > end:
        raise ExtractError("invalid", f"시작일 {start} 이 종료일 {end} 보다 늦습니다")
    if max_days and (end - start).days > max_days * 30:
        raise ExtractError("invalid", f"조회 범위가 너무 깁니다({(end - start).days}일)")


# ====================================================================== 한국투자증권
class KisAdapter(ProviderAdapter):
    pid = "kis"
    paging = "기간을 앞으로 옮겨 다시 조회(연속 조회 키 대신 종료일 이동, 최대 5회)"
    rate_note = "토큰 발급 1분 1회(공식 안내), 조회는 초당 제한(기존 공통 제한기 2회/초)"
    unsupported = ("원자재(시장 구분 코드 미확인)", "미국 국채 2년(마스터에 코드 없음)",
                   "코스닥·코스피200·코스닥150 업종코드(업종코드 마스터 확인 전 — 관리자가 코드를 넣어 표본 조회)")
    MAX_PAGES = 5
    # 국내 업종(지수) 일별: 공식 예제 inquire_daily_indexchartprice(FHKUP03500100) output2 필드
    DOMESTIC_INDEX = ("FHKUP03500100", "/uapi/domestic-stock/v1/quotations/inquire-daily-indexchartprice")
    # 시장별 투자자매매동향(일별): 공식 예제 inquire_investor_daily_by_market(FHPTJ04040000) output 필드
    INVESTOR_MARKET = ("FHPTJ04040000", "/uapi/domestic-stock/v1/quotations/inquire-investor-daily-by-market")
    INVESTOR_FIELDS = {"frgn_ntby_tr_pbmn": "외국인 순매수 거래대금", "orgn_ntby_tr_pbmn": "기관계 순매수 거래대금",
                       "prsn_ntby_tr_pbmn": "개인 순매수 거래대금", "fund_ntby_tr_pbmn": "기금(연기금 등) 순매수 거래대금",
                       "frgn_ntby_qty": "외국인 순매수 수량", "orgn_ntby_qty": "기관계 순매수 수량", "prsn_ntby_qty": "개인 순매수 수량",
                       "fund_ntby_qty": "기금 순매수 수량"}

    def fetch(self, src: Source, start: date, end: date, ctx: Ctx, **kw: Any) -> Fetch:
        m = ctx.macro
        if m is None:
            raise ExtractError("not_supported", "한투 클라이언트가 없습니다")
        if not m._lock.acquire(blocking=False):
            raise ExtractError("provider_error", "기존 매크로 조회·연결 확인이 진행 중입니다(같은 토큰 사용). 끝난 뒤 다시 실행하세요")
        try:
            m._snap = m.env
            from stockp0.config import load_credentials

            c = load_credentials("kis", m.env)
            if not c.configured:
                raise ExtractError("no_cred", "한투 App Key·Secret 미등록")
            kis = m._kis_client()
            f = Fetch()
            if kis._token is None:
                w = m._token_wait(m._kis_token_fail_at, "한투")
                if w:
                    raise ExtractError("rate_limited", w["message"])
                try:
                    ctx.budget.spend("kis")
                    f.calls += 1
                    kis.token()
                except (AL.Stopped, AL.CallLimit):
                    raise
                except Exception as e:  # noqa: BLE001
                    m._kis_token_fail_at = time.time()
                    oc, msg = macro._classify(e)
                    raise ExtractError("auth_failed" if oc in ("auth_failed", "permission") else oc if oc in ("rate_limited", "network") else "provider_error",
                                       msg, calls=f.calls) from None
            op = src.params.get("op") or "overseas"
            if op == "investor":
                return self._investor(kis, src, start, end, ctx, f)
            if op == "domestic_index":
                tr_id, path = self.DOMESTIC_INDEX
                code = AL.check_code("kis_upjong", src.params["code"])
                fields = ("bstp_nmix_prpr", "bstp_nmix_oprc", "bstp_nmix_hgpr", "bstp_nmix_lwpr")
                div = "U"
            else:
                tr_id, path = macro.KIS_DAILY
                code = AL.check_code("kis", src.params["code"])
                fields = ("ovrs_nmix_prpr", "ovrs_nmix_oprc", "ovrs_nmix_hgpr", "ovrs_nmix_lwpr")
                div = src.params["div"]
            return self._paged(kis, tr_id, path, div, code, fields, op, start, end, ctx, f)
        finally:
            m._snap = None
            m._lock.release()

    def _get(self, kis: Any, tr_id: str, path: str, q: dict[str, str], ctx: Ctx, f: Fetch) -> dict[str, Any]:
        ctx.budget.spend("kis")
        f.calls += 1
        f.pages += 1
        try:
            resp = kis.exec.call("GET", f"{kis.base_url}{path}?{urllib.parse.urlencode(q)}", kis._headers(tr_id), None)
        except AL.NotAllowed as e:
            raise ExtractError("not_allowed", str(e), calls=f.calls) from None
        except Exception as e:  # noqa: BLE001
            oc, msg = macro._classify(e)
            raise ExtractError(oc if oc in ("rate_limited", "network", "auth_failed") else "provider_error", msg, calls=f.calls) from None
        b = resp.body if isinstance(resp.body, dict) else {}
        if str(b.get("msg_cd", "")) in macro.KIS_TOKEN_EXPIRED:
            kis._token = None
            raise ExtractError("auth_failed", f"토큰 만료({b.get('msg_cd')}) — 다시 실행하면 새 토큰을 받습니다", calls=f.calls)
        if resp.status != 200:
            raise ExtractError("rate_limited" if resp.status == 429 else "provider_error", f"status={resp.status} msg_cd={b.get('msg_cd')}",
                               calls=f.calls, retry_after=retry_after(resp))
        if str(b.get("rt_cd", "")) != "0":
            raise ExtractError("http200_error", f"rt_cd={b.get('rt_cd')} msg_cd={b.get('msg_cd')} {str(b.get('msg1') or '')[:80]}", calls=f.calls)
        return b

    def _paged(self, kis: Any, tr_id: str, path: str, div: str, code: str, fields: tuple[str, str, str, str], op: str, start: date, end: date,
               ctx: Ctx, f: Fetch) -> Fetch:
        cur_end = end
        seen: dict[str, dict[str, Any]] = {}
        raw_dates: list[str] = []
        invalid = 0
        for _ in range(self.MAX_PAGES):
            b = self._get(kis, tr_id, path, {"FID_COND_MRKT_DIV_CODE": div, "FID_INPUT_ISCD": code, "FID_INPUT_DATE_1": start.strftime("%Y%m%d"),
                                             "FID_INPUT_DATE_2": cur_end.strftime("%Y%m%d"), "FID_PERIOD_DIV_CODE": "D"}, ctx, f)
            o1 = b.get("output1") or {}
            if isinstance(o1, list):
                o1 = o1[0] if o1 else {}
            f.meta.setdefault("provider_label", o1.get("hts_kor_isnm"))
            out2 = b.get("output2") or []
            f.max_rows_per_call = max(f.max_rows_per_call or 0, len(out2))
            page_dates = []
            for r in out2:
                raw = r.get("stck_bsop_date")
                d = iso_day(raw)
                if raw and not d:
                    invalid += 1
                    continue
                if not d:
                    continue
                raw_dates.append(d)
                page_dates.append(d)
                if start.isoformat() <= d <= end.isoformat():
                    row = {"date": d, "value": num(r.get(fields[0])), "open": num(r.get(fields[1])), "high": num(r.get(fields[2])),
                           "low": num(r.get(fields[3])), "raw_date": raw}
                    if op == "domestic_index":
                        row["volume"] = num(r.get("acml_vol"))
                        row["amount"] = num(r.get("acml_tr_pbmn"))
                        if r.get("mod_yn") not in (None, "", "N"):
                            f.meta["mod_yn"] = r.get("mod_yn")
                    if d in seen:
                        f.meta["dup_raw"] = f.meta.get("dup_raw", 0) + 1
                    seen[d] = row
                else:
                    f.meta["outside"] = f.meta.get("outside", 0) + 1     # 요청 기간 밖 응답(STOCK-06 이상 응답 판정용)
            if not page_dates or min(page_dates) <= start.isoformat():
                f.has_more = False
                break
            nxt = date.fromisoformat(min(page_dates)) - timedelta(days=1)
            if nxt < start or nxt >= cur_end:
                f.has_more = False
                break
            cur_end = nxt
            f.has_more = True
        f.rows = sorted(seen.values(), key=lambda r: r["date"])
        f.raw_order = order_of(raw_dates)
        f.meta["invalid_dates"] = invalid
        f.unit_source = None
        f.notes.append("한투 응답에는 단위 필드가 없어 등록 단위(공급처 문서·마스터 기준)로 표시")
        if op == "domestic_index":
            f.notes.append("거래량(acml_vol)·거래대금(acml_tr_pbmn) 단위는 공식 예제에 표기 없음 — 확인 필요. 변경 여부(mod_yn)가 N 이 아닌 행은 기준 변경 확인")
        return f

    def _investor(self, kis: Any, src: Source, start: date, end: date, ctx: Ctx, f: Fetch) -> Fetch:
        tr_id, path = self.INVESTOR_MARKET
        up = AL.check_code("kis_upjong", src.params.get("code") or "")
        mk = AL.check_code("kis_market", src.params.get("market") or "")
        fld = AL.check_code("kis_investor_field", src.params.get("field") or "")
        if fld not in self.INVESTOR_FIELDS:
            raise ExtractError("invalid", "허용되지 않은 투자자 필드")
        d2 = end.strftime("%Y%m%d")
        b = self._get(kis, tr_id, path, {"FID_COND_MRKT_DIV_CODE": "U", "FID_INPUT_ISCD": up, "FID_INPUT_DATE_1": d2, "FID_INPUT_ISCD_1": mk,
                                         "FID_INPUT_DATE_2": d2, "FID_INPUT_ISCD_2": up}, ctx, f)
        out = b.get("output") or []
        if isinstance(out, dict):
            out = [out]
        f.max_rows_per_call = len(out)
        seen: dict[str, dict[str, Any]] = {}
        raw_dates: list[str] = []
        invalid = 0
        for r in out:
            raw = r.get("stck_bsop_date")
            d = iso_day(raw)
            if not d:
                invalid += 1 if raw else 0
                continue
            raw_dates.append(d)
            if start.isoformat() <= d <= end.isoformat():
                seen[d] = {"date": d, "value": num(r.get(fld)), "raw_date": raw}
        f.rows = sorted(seen.values(), key=lambda r: r["date"])
        f.raw_order = order_of(raw_dates)
        f.meta["invalid_dates"] = invalid
        f.has_more = None
        f.notes.append(f"{self.INVESTOR_FIELDS[fld]} — 1회 응답이 몇 거래일을 돌려주는지와 금액 단위는 공식 예제에 없어 운영 표본으로 확인 필요")
        return f


# ====================================================================== 키움(수집기 저장 자료)
class KiwoomAdapter(ProviderAdapter):
    pid = "kiwoom"
    management = "worker"
    external = False
    paging = "해당 없음(저장 자료)"
    rate_note = "웹은 키움을 부르지 않음(수집기가 토큰·호출 관리)"
    unsupported = ("코스닥·코스피200·업종지수 일봉(수집기가 저장하지 않음 — 워커 연동 필요)", "시장별 투자자 수급(워커 연동 필요)",
                   "웹에서 키움 토큰 발급(금지)")

    def fetch(self, src: Source, start: date, end: date, ctx: Ctx, **kw: Any) -> Fetch:
        if src.cap != "stored":
            raise ExtractError("worker_needed", src.cap_note)
        rows = macro.stored_kospi_daily(ctx.db)(src.params["code"], start.isoformat(), end.isoformat()) if ctx.db is not None else []
        f = Fetch(rows=[{"date": r["date"], "value": r["value"]} for r in rows], raw_order="asc")
        f.notes.append("수집기 저장 자료: 키움 업종 분봉(ka20005)의 날짜별 마지막 값 — 공식 종가와 다를 수 있음(장중이면 미확정)")
        return f

    def stored_range(self, src: Source, ctx: Ctx) -> dict[str, Any] | None:
        if src.cap != "stored" or ctx.db is None:
            return None
        try:
            # MIN·MAX 를 따로(각각 색인 끝만 읽음). 행 수·날짜 수를 세는 전체 조회는 하지 않는다
            a = ctx.db.scalar("SELECT MIN(date) FROM index_1m")
            b = ctx.db.scalar("SELECT MAX(date) FROM index_1m")
        except Exception:  # noqa: BLE001
            return None
        return {"first": a, "last": b, "where": "OVH stockapp.db index_1m(보관 기간 안만)"}


# ====================================================================== 토스(워커 기록·NAS 보유 자료)
NAS_TOSS_INDEX_DAILY = ("SELECT i.date, i.c FROM toss_index_1m i JOIN (SELECT date, MAX(t) AS m FROM toss_index_1m WHERE code=%s AND date BETWEEN %s AND %s "
                        "GROUP BY date) x ON i.date=x.date AND i.t=x.m WHERE i.code=%s ORDER BY i.date")


class TossAdapter(ProviderAdapter):
    pid = "toss"
    management = "worker"
    external = False
    paging = "해당 없음(저장 자료)"
    rate_note = "웹은 토스를 부르지 않음(토스 워커만 토큰 발급·호출). 3년 백필과 경쟁하는 신규 요청 없음"
    unsupported = ("웹에서 토스 API 직접 조회(금지)", "환율·거래일·투자자 수급(U5 미확인)")

    def _last_index(self, ctx: Ctx) -> dict[str, Any]:
        p = ctx.quotes_path
        if not p or not os.path.exists(p):
            return {}
        try:
            con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=1.0)
            try:
                r = con.execute("SELECT v FROM quotes_meta WHERE k='last_index'").fetchone()
            finally:
                con.close()
            import json

            return json.loads(r[0]) if r and r[0] else {}
        except Exception:  # noqa: BLE001
            return {}

    def fetch(self, src: Source, start: date, end: date, ctx: Ctx, **kw: Any) -> Fetch:
        code = src.params.get("code") or ""
        f = Fetch(raw_order="asc")
        rows: dict[str, dict[str, Any]] = {}
        li = self._last_index(ctx).get(code) or {}
        if li.get("prev_date") and li.get("prev_close") is not None and start.isoformat() <= li["prev_date"] <= end.isoformat():
            rows[li["prev_date"]] = {"date": li["prev_date"], "value": float(li["prev_close"])}
        if li.get("date") and li.get("value") is not None and start.isoformat() <= li["date"] <= end.isoformat():
            rows[li["date"]] = {"date": li["date"], "value": float(li["value"])}
        if li:
            f.notes.append(f"토스 워커 기록(quotes.db last_index): 마지막 거래일 {li.get('date')} 값과 전 거래일 종가")
        if ctx.use_nas and ctx.nas_read is not None:
            try:
                got = ctx.nas_read(lambda nas, lim, killer: _nas_q(nas, NAS_TOSS_INDEX_DAILY, (code, start.isoformat(), end.isoformat(), code), lim, killer))
                for d, c in got:
                    d = str(d)[:10]
                    rows.setdefault(d, {"date": d, "value": None if c is None else float(c)})
                f.notes.append(f"NAS toss_index_1m 날짜별 마지막 1분봉 종가 {len(got)}일")
                f.meta["nas"] = "읽음"
            except ExtractError:
                raise
            except Exception as e:  # noqa: BLE001
                f.meta["nas"] = "실패"
                f.notes.append("NAS 읽기 실패: " + _safe(e))
                if not rows:
                    raise ExtractError("nas_failed", "NAS toss_index_1m 읽기 실패: " + _safe(e)) from None
        elif ctx.use_nas:
            f.notes.append("NAS 미설정 — 워커 기록만 표시")
        f.rows = sorted(rows.values(), key=lambda r: r["date"])
        return f

    def stored_range(self, src: Source, ctx: Ctx) -> dict[str, Any] | None:
        code = src.params.get("code") or ""
        out: dict[str, Any] = {"where": "quotes.db last_index(마지막 값만)"}
        li = self._last_index(ctx).get(code) or {}
        out["last"] = li.get("date")
        out["first"] = li.get("prev_date") or li.get("date")
        if ctx.use_nas and ctx.nas_read is not None:
            try:
                # 기본키 (date, code, t) 순서로 양 끝에서 첫 행만(전체 조회·COUNT 없음)
                def ends(nas, lim, killer):
                    a = _nas_q(nas, "SELECT date FROM toss_index_1m WHERE code=%s ORDER BY date LIMIT 1", (code,), lim, killer)
                    b = _nas_q(nas, "SELECT date FROM toss_index_1m WHERE code=%s ORDER BY date DESC LIMIT 1", (code,), lim, killer)
                    return [(a[0][0] if a else None, b[0][0] if b else None)]
                r = ctx.nas_read(ends)
                if r and r[0][0]:
                    out.update(first=str(r[0][0])[:10], last=max(out.get("last") or "", str(r[0][1])[:10]), where="NAS toss_index_1m + quotes.db")
            except Exception as e:  # noqa: BLE001
                out["nas_error"] = _safe(e)
        return out


def _nas_q(nas: Any, sql: str, params: tuple, lim: float, killer: Any) -> list[tuple]:
    from ..mdnas import timed_query

    return timed_query(nas, sql, params, limit_s=lim, killer=killer)


# ====================================================================== 야후(yahoo.db 저장 자료)
class YahooAdapter(ProviderAdapter):
    pid = "yahoo"
    management = "stored"
    external = False
    paging = "해당 없음(저장 자료)"
    rate_note = "추출 검증은 야후에 요청하지 않음(기존 수집 버튼만 외부 요청)"
    unsupported = ("신규 자동 수집(이용조건 U15 확인 전)", "외부 공개·외부 AI 전송(D-029 금지)", "ICE 달러인덱스(공식 매핑 없음)")

    @staticmethod
    def _present(ctx: Ctx) -> bool:
        """yahoo.db 가 실제로 있을 때만 연다(YahooStore 는 처음 열 때 파일을 만들기 때문, 조회가 파일을 만들면 안 됨)."""
        p = getattr(ctx.yahoo, "path", None)
        return ctx.yahoo is not None and (p is None or os.path.exists(p))

    def fetch(self, src: Source, start: date, end: date, ctx: Ctx, **kw: Any) -> Fetch:
        if not self._present(ctx):
            raise ExtractError("stored_empty", "yahoo.db 없음(이 서버에 파일이 없음)")
        sym = src.params["symbol"]
        rows = [r for r in ctx.yahoo.bars(sym, start.isoformat()) if r["date"] <= end.isoformat()]
        f = Fetch(rows=[{"date": r["date"], "value": r.get("close"), "open": r.get("open"), "high": r.get("high"), "low": r.get("low"),
                         "volume": r.get("volume")} for r in rows], raw_order="asc")
        st = next((s for s in ctx.yahoo.status() if s["symbol"] == sym), {})
        f.unit_source = st.get("unit")
        f.meta.update(currency=st.get("currency"), last_synced_kst=st.get("last_synced_kst"))
        f.notes.append("야후 원본은 개인 내부 조회·분석용(외부 공개·외부 AI 전송 금지, D-029). 선물 연속 근월물(월물 교체 시 가격 점프 가능)")
        return f

    def stored_range(self, src: Source, ctx: Ctx) -> dict[str, Any] | None:
        if not self._present(ctx):
            return None
        st = next((s for s in ctx.yahoo.status() if s["symbol"] == src.params["symbol"]), {})
        return {"first": st.get("first_date"), "last": st.get("last_date"), "rows": st.get("stored_rows"), "where": "OVH yahoo.db(읽기 전용 보존)"}


# ====================================================================== 한국은행 ECOS
ECOS_BASE = "https://ecos.bok.or.kr/api"
ECOS_PAGE = 1000


def _ecos_fmt(d: date, cycle: str) -> str:
    return {"D": d.strftime("%Y%m%d"), "M": d.strftime("%Y%m"), "Q": f"{d.year}Q{(d.month - 1) // 3 + 1}", "A": str(d.year)}.get(cycle, d.strftime("%Y%m%d"))


def _ecos_err(b: Any, status: int, calls: int) -> ExtractError | None:
    if not isinstance(b, dict):
        return ExtractError("provider_error", f"status={status} JSON 아님", calls=calls)
    rc = b.get("RESULT") or {}
    code, msg = str(rc.get("CODE") or ""), str(rc.get("MESSAGE") or "")[:120]
    if not code:
        return None
    if code == "INFO-200":
        return ExtractError("empty", f"{code} 해당 자료 없음", calls=calls)
    if code in ("INFO-100", "ERROR-100"):
        return ExtractError("auth_failed", f"{code} 인증키 오류", calls=calls)
    if code == "ERROR-602":
        return ExtractError("rate_limited", f"{code} 과도한 호출", calls=calls)
    if code.startswith("ERROR-1") or code.startswith("ERROR-3"):
        return ExtractError("invalid", f"{code} {msg}", calls=calls)
    return ExtractError("http200_error" if status == 200 else "provider_error", f"{code} {msg}", calls=calls)


class EcosAdapter(ProviderAdapter):
    pid = "ecos"
    paging = f"행 번호 구간(1~{ECOS_PAGE}, 다음 구간) — 최대 3구간"
    rate_note = "공식 호출 한도 미확인(U7). 과도한 호출 시 ERROR-602"
    unsupported = ("국고채 3년 등 통계표·항목 코드(미확인 — 항목 검색으로 확인)",)

    def _key(self, ctx: Ctx) -> str:
        k = ctx.key("ecos", macro.ECOS_ENV)
        if not k:
            raise ExtractError("no_cred", "ECOS 인증키 미등록")
        REDACTOR.register(k, urllib.parse.quote(k, safe=""))
        return urllib.parse.quote(k, safe="")

    def fetch(self, src: Source, start: date, end: date, ctx: Ctx, **kw: Any) -> Fetch:
        if src.cap != "external":
            raise ExtractError("needs_check", src.cap_note)
        p = src.params
        table, item, cycle = AL.check_code("ecos_table", p["table"]), AL.check_code("ecos_item", p["item"]), AL.check_code("ecos_cycle", p["cycle"])
        _chk_range(start, end, None)
        key = self._key(ctx)
        f = Fetch()
        raw_dates: list[str] = []
        seen: dict[str, dict[str, Any]] = {}
        invalid = 0
        for page in range(3):
            a, b_ = page * ECOS_PAGE + 1, (page + 1) * ECOS_PAGE
            url = f"{ECOS_BASE}/StatisticSearch/{key}/json/kr/{a}/{b_}/{table}/{cycle}/{_ecos_fmt(start, cycle)}/{_ecos_fmt(end, cycle)}/{item}"
            resp = ctx.get("ecos", url)
            f.calls += 1
            f.pages += 1
            b = resp.body
            if isinstance(b, dict) and "StatisticSearch" in b:
                ss = b["StatisticSearch"]
                rows = ss.get("row") or []
                f.max_rows_per_call = max(f.max_rows_per_call or 0, len(rows))
                total = int(ss.get("list_total_count") or len(rows))
                for r in rows:
                    raw = r.get("TIME")
                    d = period_start(raw, cycle)
                    if not d:
                        invalid += 1
                        continue
                    raw_dates.append(d)
                    if d in seen:
                        f.meta["dup_raw"] = f.meta.get("dup_raw", 0) + 1
                    seen[d] = {"date": d, "period": raw, "value": num(r.get("DATA_VALUE")), "raw_date": raw}
                    f.unit_source = f.unit_source or (r.get("UNIT_NAME") or None)
                    f.meta.setdefault("stat_name", r.get("STAT_NAME"))
                    f.meta.setdefault("item_name", r.get("ITEM_NAME1"))
                if total <= b_:
                    f.has_more = False
                    break
                f.has_more = True
                continue
            err = _ecos_err(b, resp.status, f.calls)
            if err and err.code == "empty":
                f.has_more = False
                break
            raise err or ExtractError("http200_error" if resp.status == 200 else "provider_error", f"status={resp.status} 응답 구조 다름", calls=f.calls)
        f.rows = sorted(seen.values(), key=lambda r: r["date"])
        f.raw_order = order_of(raw_dates)
        f.meta["invalid_dates"] = invalid
        if cycle != "D":
            f.notes.append("기준기간(월·분기·연)을 기간 시작일로 표시 — 발표일이 아님(발표판 구분은 ECOS 에서 제공 여부 확인 필요)")
        return f

    def item_list(self, table: str, ctx: Ctx) -> dict[str, Any]:
        table = AL.check_code("ecos_table", table)
        key = self._key(ctx)
        resp = ctx.get("ecos", f"{ECOS_BASE}/StatisticItemList/{key}/json/kr/1/{ECOS_PAGE}/{table}")
        b = resp.body
        if isinstance(b, dict) and "StatisticItemList" in b:
            rows = b["StatisticItemList"].get("row") or []
            return {"table": table, "total": b["StatisticItemList"].get("list_total_count"),
                    "items": [{"table": r.get("STAT_CODE"), "table_name": r.get("STAT_NAME"), "item": r.get("ITEM_CODE"), "item_name": r.get("ITEM_NAME"),
                               "cycle": r.get("CYCLE"), "start": r.get("START_TIME"), "end": r.get("END_TIME"), "count": r.get("DATA_CNT"),
                               "unit": r.get("UNIT_NAME")} for r in rows]}
        err = _ecos_err(b, resp.status, 1)
        if err and err.code == "empty":
            return {"table": table, "total": 0, "items": []}
        raise err or ExtractError("provider_error", "항목 목록 응답 구조 다름")

    def table_list(self, keyword: str, ctx: Ctx) -> dict[str, Any]:
        kw = str(keyword or "").strip()[:30]
        key = self._key(ctx)
        resp = ctx.get("ecos", f"{ECOS_BASE}/StatisticTableList/{key}/json/kr/1/{ECOS_PAGE}")
        b = resp.body
        if isinstance(b, dict) and "StatisticTableList" in b:
            rows = b["StatisticTableList"].get("row") or []
            hit = [r for r in rows if not kw or kw in str(r.get("STAT_NAME") or "")]
            return {"keyword": kw, "total": b["StatisticTableList"].get("list_total_count"), "scanned": len(rows),
                    "note": f"앞 {ECOS_PAGE}개 통계표에서만 찾음" if int(b["StatisticTableList"].get("list_total_count") or 0) > ECOS_PAGE else "",
                    "tables": [{"table": r.get("STAT_CODE"), "name": r.get("STAT_NAME"), "cycle": r.get("CYCLE"), "searchable": r.get("SRCH_YN")}
                               for r in hit[:200]]}
        err = _ecos_err(b, resp.status, 1)
        raise err or ExtractError("provider_error", "통계표 목록 응답 구조 다름")


# ====================================================================== 공공데이터포털(금융위원회)
DATAGO_OPS = {
    "index": ("https://apis.data.go.kr/1160100/GetMarketIndexInfoService_V3/getStockMarketIndex_V3", "idxNm", "datago_idx"),
    "stock": ("https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3", "srtnCd", "datago_srtn"),
    "etf": ("https://apis.data.go.kr/1160100/GetSecuritiesProductInfoService_V3/getETFPriceInfo_V3", "srtnCd", "datago_srtn"),
    # 오퍼레이션 이름 추정(allowlist confirmed=False). 기준일의 상장 종목 수(totalCount)만 본다 — 과거 시점 상장 목록 확보 가능성 확인용
    "listed": ("https://apis.data.go.kr/1160100/GetKrxListedInfoService/getItemInfo", "basDt", ""),
}
DATAGO_ROWS = 1000
# 같은 인증키로 다른 서비스는 수신되는데 이 서비스만 거절되는 경우(운영 STOCK-05: 증권상품시세 ETF V3) — '자료 없음'·일반 실패와 구분
DATAGO_PERMISSION = {
    "SERVICE_KEY_IS_NOT_REGISTERED_ERROR": "이 서비스에 인증키가 등록되지 않음 — 포털에서 해당 서비스 활용 신청(승인) 필요. 같은 키로 다른 서비스가 수신되면 키 자체는 유효",
    "SERVICE_ACCESS_DENIED_ERROR": "이 서비스 접근 거부 — 활용 신청·승인 필요",
}


class DatagoAdapter(ProviderAdapter):
    pid = "datago"
    paging = f"pageNo·numOfRows({DATAGO_ROWS}) · totalCount 로 다음 페이지 판단 — 최대 3페이지"
    rate_note = "개발계정 일 10,000건(주식시세 서비스 페이지 표기), 서비스별 활용 신청 필요"
    unsupported = ("주식·증권상품 서비스 오퍼레이션 이름(V3) — 서비스 주소만 공식 확인, 운영 첫 호출로 확인",)

    def fetch(self, src: Source, start: date, end: date, ctx: Ctx, **kw: Any) -> Fetch:
        op = src.params.get("op") or "index"
        url, fld, fmt = DATAGO_OPS[op]
        val = AL.check_code(fmt, src.params.get("idx") or src.params.get("srtn") or "") if fmt else ""
        key = ctx.key("datago", macro.DATAGO_ENV)
        if not key:
            raise ExtractError("no_cred", "공공데이터포털 인증키 미등록")
        REDACTOR.register(key, urllib.parse.quote(key, safe=""), urllib.parse.quote_plus(key))
        if op == "listed":
            return self._listed(url, key, start, end, ctx)
        f = Fetch()
        seen: dict[str, dict[str, Any]] = {}
        raw_dates: list[str] = []
        invalid = 0
        for page in range(1, 4):
            q = urllib.parse.urlencode({"serviceKey": key, "resultType": "json", "numOfRows": DATAGO_ROWS, "pageNo": page,
                                        "beginBasDt": start.strftime("%Y%m%d"), "endBasDt": (end + timedelta(days=1)).strftime("%Y%m%d"), fld: val})
            resp = ctx.get("datago", f"{url}?{q}")
            f.calls += 1
            f.pages += 1
            b = resp.body if isinstance(resp.body, dict) else None
            if b is None or "response" not in b:
                txt = str(resp.body or "")
                code = next((c for c in macro.DATAGO_CODES if c in txt), None)
                if code:
                    oc, why = macro.DATAGO_CODES[code]
                    st = {"auth_failed": "auth_failed", "permission": "auth_failed", "rate_limited": "rate_limited", "no_data": "empty"}.get(oc, "provider_error")
                    if code in DATAGO_PERMISSION:
                        st, why = "needs_permission", DATAGO_PERMISSION[code]
                    if code == "NO_OPENAPI_SERVICE_ERROR":
                        st, why = "invalid", why + " — 오퍼레이션 이름(추정) 확인 필요"
                    raise ExtractError(st, f"{code}: {why}", calls=f.calls)
                if resp.status in (401, 403):
                    raise ExtractError("auth_failed", f"status={resp.status} 인증 거절(키·활용 신청 승인 확인)", calls=f.calls)
                if resp.status == 404:
                    raise ExtractError("invalid", "status=404 경로 없음 — 오퍼레이션 이름(추정) 확인 필요", calls=f.calls)
                raise ExtractError("rate_limited" if resp.status == 429 else "provider_error", f"status={resp.status} {_safe(txt[:80])}", calls=f.calls,
                                   retry_after=retry_after(resp))
            hd, body = (b["response"].get("header") or {}), (b["response"].get("body") or {})
            rc = str(hd.get("resultCode") or "")
            if rc not in ("00", "0"):
                name = macro.DATAGO_NUM.get(rc.lstrip("0") or "0") or macro.DATAGO_NUM.get(rc)
                oc, why = macro.DATAGO_CODES.get(name or "", ("provider_error", str(hd.get("resultMsg") or "")))
                if oc == "no_data":
                    break
                if name in DATAGO_PERMISSION:
                    raise ExtractError("needs_permission", f"resultCode={rc} {name}: {DATAGO_PERMISSION[name]}", calls=f.calls)
                raise ExtractError({"auth_failed": "auth_failed", "permission": "auth_failed", "rate_limited": "rate_limited"}.get(oc, "http200_error"),
                                   f"resultCode={rc} {why}", calls=f.calls)
            items = (body.get("items") or {}).get("item") or [] if isinstance(body.get("items"), dict) else []
            if isinstance(items, dict):
                items = [items]
            f.max_rows_per_call = max(f.max_rows_per_call or 0, len(items))
            for x in items:
                if op == "index" and x.get("idxNm") != val:
                    continue
                if op != "index" and x.get("srtnCd") not in (val, None):
                    continue
                raw = x.get("basDt")
                d = iso_day(raw)
                if not d:
                    invalid += 1
                    continue
                raw_dates.append(d)
                if not (start.isoformat() <= d <= end.isoformat()):
                    continue
                if d in seen:
                    f.meta["dup_raw"] = f.meta.get("dup_raw", 0) + 1
                seen[d] = {"date": d, "value": num(x.get("clpr")), "open": num(x.get("mkp")), "high": num(x.get("hipr")), "low": num(x.get("lopr")),
                           "volume": num(x.get("trqu")) if op != "index" else None, "raw_date": raw}
                if "clpr" not in x:
                    f.meta["missing_field"] = "clpr"
                f.meta.setdefault("provider_label", x.get("idxNm") or x.get("itmsNm"))
            total = int(body.get("totalCount") or 0)
            if total <= page * DATAGO_ROWS:
                f.has_more = False
                break
            f.has_more = True
        f.rows = sorted(seen.values(), key=lambda r: r["date"])
        f.raw_order = order_of(raw_dates)
        f.meta["invalid_dates"] = invalid
        if f.meta.get("missing_field"):
            f.notes.append("응답에 종가(clpr) 필드가 없음 — 응답 구조 확인 필요(값을 만들지 않음)")
        f.notes.append("금융위원회 자료는 기준일 다음 영업일 오후 1시 이후 갱신(서비스 페이지) — 최근 1~2일 없음은 제공 지연이며 오류 아님")
        return f


    def _listed(self, url: str, key: str, start: date, end: date, ctx: Ctx) -> Fetch:
        """기준일 상장 종목 수 표본: 구간 끝에서 앞으로 영업일을 찾되 최대 3번(numOfRows=1, totalCount 만 사용)."""
        f = Fetch()
        d = end
        for _ in range(3):
            if d < start:
                break
            q = urllib.parse.urlencode({"serviceKey": key, "resultType": "json", "numOfRows": 1, "pageNo": 1, "basDt": d.strftime("%Y%m%d")})
            resp = ctx.get("datago", f"{url}?{q}")
            f.calls += 1
            f.pages += 1
            b = resp.body if isinstance(resp.body, dict) else None
            if b is None or "response" not in b:
                txt = str(resp.body or "")
                code = next((c for c in macro.DATAGO_CODES if c in txt), None)
                if code in DATAGO_PERMISSION:
                    raise ExtractError("needs_permission", f"{code}: {DATAGO_PERMISSION[code]}", calls=f.calls)
                if resp.status == 404 or code == "NO_OPENAPI_SERVICE_ERROR":
                    raise ExtractError("invalid", "경로 없음 — 오퍼레이션 이름(추정) 확인 필요", calls=f.calls)
                raise ExtractError("rate_limited" if resp.status == 429 else "provider_error", f"status={resp.status} {_safe(txt[:80])}", calls=f.calls,
                                   retry_after=retry_after(resp))
            hd, body = (b["response"].get("header") or {}), (b["response"].get("body") or {})
            rc = str(hd.get("resultCode") or "")
            if rc not in ("00", "0"):
                name = macro.DATAGO_NUM.get(rc.lstrip("0") or "0") or macro.DATAGO_NUM.get(rc)
                if name in DATAGO_PERMISSION:
                    raise ExtractError("needs_permission", f"resultCode={rc} {name}", calls=f.calls)
                if name != "NODATA_ERROR":
                    raise ExtractError("http200_error", f"resultCode={rc} {name or ''}", calls=f.calls)
            n = int(body.get("totalCount") or 0)
            if n > 0:
                f.rows = [{"date": d.isoformat(), "value": float(n), "raw_date": d.strftime("%Y%m%d")}]
                break
            d -= timedelta(days=1)
        f.max_rows_per_call = 1
        f.has_more = False
        f.notes.append("값 = 기준일 상장 종목 수(totalCount). 과거 기준일 조회가 되면 상장폐지 종목을 포함한 그 시점 목록 확보 가능(전체 목록 수집은 STOCK-06 이후)")
        return f


# ====================================================================== FRED
FRED_BASE = "https://api.stlouisfed.org/fred"


def _fred_err(resp: Any, calls: int) -> ExtractError | None:
    b = resp.body if isinstance(resp.body, dict) else None
    if b is not None and "error_code" not in b and resp.status == 200:
        return None
    msg = str((b or {}).get("error_message") or (resp.body if isinstance(resp.body, str) else "") or "")[:160]
    low = msg.lower()
    if resp.status == 429:
        return ExtractError("rate_limited", "status=429 분당 120회 초과", calls=calls, retry_after=retry_after(resp))
    if "api_key" in low:
        return ExtractError("auth_failed", f"status={resp.status} API Key 오류", calls=calls)
    if resp.status == 400:
        return ExtractError("invalid", f"status=400 {_safe(msg)}", calls=calls)
    if resp.status == 200:
        return ExtractError("http200_error", f"오류 본문: {_safe(msg)}", calls=calls)
    return ExtractError("provider_error", f"status={resp.status} {_safe(msg)}", calls=calls)


class FredAdapter(ProviderAdapter):
    pid = "fred"
    paging = "limit 최대 100000(공식) — 한 번에 받음, offset 으로 다음 묶음"
    rate_note = "분당 120회(공식 errors 문서), 초과 시 429"

    def _key(self, ctx: Ctx) -> str:
        k = ctx.key("fred", "FRED_API_KEY")
        if not k:
            raise ExtractError("no_cred", "FRED API Key 미등록 — 데이터 공급처 > FRED 에서 등록")
        REDACTOR.register(k, urllib.parse.quote(k, safe=""))
        return k

    def series_info(self, code: str, ctx: Ctx) -> dict[str, Any]:
        key = self._key(ctx)
        q = urllib.parse.urlencode({"series_id": AL.check_code("fred", code), "api_key": key, "file_type": "json"})
        resp = ctx.get("fred", f"{FRED_BASE}/series?{q}")
        err = _fred_err(resp, 1)
        if err:
            raise err
        s = ((resp.body or {}).get("seriess") or [{}])[0]
        return {"title": s.get("title"), "units": s.get("units"), "frequency": s.get("frequency"), "frequency_short": s.get("frequency_short"),
                "seasonal_adjustment": s.get("seasonal_adjustment"), "observation_start": s.get("observation_start"),
                "observation_end": s.get("observation_end"), "last_updated": s.get("last_updated"), "notes_present": bool(s.get("notes"))}

    def fetch(self, src: Source, start: date, end: date, ctx: Ctx, *, as_of: str | None = None, with_info: bool = True, **kw: Any) -> Fetch:
        code = AL.check_code("fred", src.params.get("series") or "")
        key = self._key(ctx)
        f = Fetch()
        if with_info:
            info = self.series_info(code, ctx)
            f.calls += 1
            f.meta["series_info"] = info
            f.unit_source = info.get("units")
            f.meta["frequency_short"] = info.get("frequency_short")
        params = {"series_id": code, "api_key": key, "file_type": "json", "sort_order": "asc", "limit": 100000,
                  "observation_start": start.isoformat(), "observation_end": end.isoformat()}
        if as_of:
            if not iso_day(as_of):
                raise ExtractError("invalid", "발표판 기준일 형식 오류(YYYY-MM-DD)")
            params.update(realtime_start=as_of, realtime_end=as_of)
        resp = ctx.get("fred", f"{FRED_BASE}/series/observations?{urllib.parse.urlencode(params)}")
        f.calls += 1
        f.pages += 1
        err = _fred_err(resp, f.calls)
        if err:
            raise err
        b = resp.body
        if not isinstance(b.get("observations"), list):
            raise ExtractError("http200_error", "HTTP 200 이지만 observations 목록 없음(응답 구조 변경 가능성)", calls=f.calls)
        obs = b["observations"]
        f.max_rows_per_call = len(obs)
        total = int(b.get("count") or len(obs))
        f.has_more = total > len(obs)
        seen: dict[str, dict[str, Any]] = {}
        raw_dates, invalid = [], 0
        for o in obs:
            d = iso_day(o.get("date"))
            if not d:
                invalid += 1
                continue
            raw_dates.append(d)
            if d in seen:
                f.meta["dup_raw"] = f.meta.get("dup_raw", 0) + 1
            seen[d] = {"date": d, "value": num(o.get("value")), "raw_date": o.get("date"),
                       "realtime_start": o.get("realtime_start"), "realtime_end": o.get("realtime_end")}
        f.rows = sorted(seen.values(), key=lambda r: r["date"])
        f.raw_order = order_of(raw_dates)
        f.meta["invalid_dates"] = invalid
        f.meta["as_of"] = as_of
        if as_of:
            f.notes.append(f"ALFRED 발표판: {as_of} 시점에 알려진 값(realtime_start=realtime_end={as_of})")
        f.notes.append("결측('.')은 0 으로 바꾸지 않고 결측으로 표시")
        return f

    def vintage_dates(self, code: str, ctx: Ctx, limit: int = 20) -> dict[str, Any]:
        key = self._key(ctx)
        q = urllib.parse.urlencode({"series_id": AL.check_code("fred", code), "api_key": key, "file_type": "json", "sort_order": "desc",
                                    "limit": max(1, min(int(limit), 100))})
        resp = ctx.get("fred", f"{FRED_BASE}/series/vintagedates?{q}")
        err = _fred_err(resp, 1)
        if err:
            raise err
        vd = (resp.body or {}).get("vintage_dates") or []
        return {"series": code, "count_total": (resp.body or {}).get("count"), "recent": vd}


ADAPTERS: dict[str, ProviderAdapter] = {a.pid: a for a in (KisAdapter(), KiwoomAdapter(), TossAdapter(), YahooAdapter(), EcosAdapter(),
                                                             DatagoAdapter(), FredAdapter())}


def adapter(pid: str) -> ProviderAdapter:
    try:
        return ADAPTERS[pid]
    except KeyError:
        raise ExtractError("not_supported", f"어댑터 없음: {pid}") from None
