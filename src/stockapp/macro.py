"""매크로 데이터 연결·추출(운영·설정 > 진단). 공급처 연결 상태를 확인하고 최근 일별 자료를 화면·다운로드용으로 받는다.

- 조회는 사용자가 버튼을 눌렀을 때만 한다(이 모듈은 스스로 호출하지 않는다). 장기 저장·배치 없음: 결과는 응답으로만 돌려준다.
- 비밀값(앱키·시크릿·토큰·서비스키)은 응답·로그·예외 문구에 넣지 않는다(REDACTOR 등록 + 사유 문구 가림).
- 주문·계좌 API는 쓰지 않는다. 시세 조회 TR만.
- 한 지표가 실패해도 나머지는 계속한다. 한 번에 한 조회만(동시 실행 거절).

공급처와 근거(2026-12-19 확인):
- 한국투자증권: 공식 GitHub koreainvestment/open-trading-api(f098dc7) examples_llm/overseas_stock/inquire_daily_chartprice
  — GET /uapi/overseas-price/v1/quotations/inquire-daily-chartprice, TR FHKST03030100,
  FID_COND_MRKT_DIV_CODE N 해외지수·X 환율·I 국채·S 금선물. 종목코드는 공식 해외지수 마스터 frgn_code.mst(2026-12-19 내려받음).
  원자재는 마스터에 코드(C·E 구분)가 있지만 이 API의 시장 구분(N/X/I/S 중 무엇)으로 조회하는지 공식 문서에 없어 '구현 확인 필요'.
- 키움: 공식 GitHub Kiwoom-Securities/Kiwoom-REST-API(9234fda) 명세 ka20006 업종일봉(001 KOSPI, 101 KOSDAQ, 값 100배).
  새 토큰 발급이 수집기 토큰·실시간 세션에 주는 영향이 문서에 없어 직접 호출은 기본 끔(macro_kiwoom_live). 끄면 수집기가 이미 쌓은 코스피 분봉의 일별 마지막 값을 보여 준다.
- 한국은행 ECOS: StatisticSearch 731Y001/0000001(원/미국달러 매매기준율, 단위 원) — 공개 시험키(sample)로 경로·코드 확인.
- 공공데이터포털: 금융위원회_지수시세정보 GetMarketIndexInfoService_V3/getStockMarketIndex_V3(포털 Swagger 로 경로·인자 확인).
"""

from __future__ import annotations

import os
import threading
import time
import urllib.parse
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from typing import Any, Callable, Mapping

from stockp0.clock import Clock
from stockp0.config import load_credentials
from stockp0.http import Transport, UrllibTransport
from stockp0.providers.base import ProviderError, to_float
from stockp0.secrets import REDACTOR

from .timeutil import KST

PERIODS = (7, 30, 90)
ECOS_ENV = "BOK_ECOS_API_KEY"
DATAGO_ENV = "DATA_GO_KR_SERVICE_KEY"
KIS_DAILY = ("FHKST03030100", "/uapi/overseas-price/v1/quotations/inquire-daily-chartprice")
KIS_TOKEN_EXPIRED = {"EGW00123", "EGW00121"}  # 기간 만료·유효하지 않은 토큰 → 한 번만 다시 발급
ECOS_URL = "https://ecos.bok.or.kr/api/StatisticSearch"
DATAGO_URL = "https://apis.data.go.kr/1160100/GetMarketIndexInfoService_V3/getStockMarketIndex_V3"

PROVIDERS = {
    "kis": {"name": "한국투자증권", "keys": ["KIS_APP_KEY", "KIS_APP_SECRET", "KIS_ENV"]},
    "kiwoom": {"name": "키움증권", "keys": ["KIWOOM_APP_KEY", "KIWOOM_SECRET_KEY", "KIWOOM_ENV"]},
    "ecos": {"name": "한국은행 ECOS", "keys": [ECOS_ENV]},
    "datago": {"name": "공공데이터포털", "keys": [DATAGO_ENV]},
}


@dataclass(frozen=True)
class Indicator:
    id: str
    provider: str
    group: str
    name: str
    code: str | None          # 조회 코드(확인된 것만). 후보는 note 에
    kind: str                 # 지수·환율·국채·현물·선물·미확인
    unit: str | None = None   # 확인된 단위만
    div: str | None = None    # 한투 FID_COND_MRKT_DIV_CODE
    ready: bool = True        # False → '구현 확인 필요'(호출하지 않음)
    basis: str = ""           # 코드 근거
    note: str = ""


def _k(id_, group, name, code, div, kind, basis, unit=None, note=""):
    return Indicator(id_, "kis", group, name, code, kind, unit, div, True, basis, note)


def _todo(id_, group, name, kind, note):
    return Indicator(id_, "kis", group, name, None, kind, None, None, False, "", note)


M = "한투 해외지수 마스터 frgn_code.mst"
CATALOG: list[Indicator] = [
    _k("us_dji", "미국 증시", "다우존스", ".DJI", "N", "지수", f"{M}: P .DJI 다우존스 산업지수"),
    _k("us_spx", "미국 증시", "S&P500", "SPX", "N", "지수", f"{M}: P SPX S&P500"),
    _k("us_comp", "미국 증시", "나스닥 종합", "COMP", "N", "지수", f"{M}: P COMP 나스닥 종합"),
    _k("us_ndx", "미국 증시", "나스닥100", "NDX", "N", "지수", f"{M}: P NDX 나스닥 100"),
    _k("us_sox", "미국 증시", "필라델피아 반도체", "SOX", "N", "지수", f"{M}: P SOX 필라델피아 반도체지수"),
    _k("us_vix", "미국 증시", "VIX", "VIX", "N", "지수", f"{M}: P VIX Volatility Index"),
    _k("jp_n225", "주요국 증시", "일본 닛케이225", "JP#NI225", "N", "지수", f"{M}: W JP#NI225 일본니케이 225지수"),
    _k("cn_shcomp", "주요국 증시", "중국 상하이종합", "SHANG", "N", "지수", f"{M}: W SHANG 중국상해종합지수"),
    _k("hk_hsi", "주요국 증시", "홍콩 항셍", "HK#HS", "N", "지수", f"{M}: W HK#HS 항셍지수"),
    _k("tw_taiex", "주요국 증시", "대만 가권", "TW#WT", "N", "지수", f"{M}: W TW#WT 대만가권"),
    _k("de_dax", "주요국 증시", "독일 DAX", "GR#DAX", "N", "지수", f"{M}: W GR#DAX Frankfurt Dax",
       note="마스터 한글명은 'DAX 30'(2021년 40종목으로 확대 전 표기)"),
    _k("gb_ftse", "주요국 증시", "영국 FTSE100", "GB#FTSE", "N", "지수", f"{M}: W GB#FTSE FTSE 100"),
    _todo("cm_wti", "원자재", "WTI 원유", "선물(후보)", "마스터 후보: C WTIF(WTI 근월) · E M0402(WTI 뉴욕근월물)/M0401(WTI 뉴욕현물). 조회 시장 구분 코드 미확인"),
    _todo("cm_brent", "원자재", "브렌트유", "선물(후보)", "마스터 후보: C BRENTF(Brent 북해산 근월) · E M0405(근월물)/M0404(현물). 조회 시장 구분 코드 미확인"),
    _todo("cm_gold", "원자재", "금", "선물·현물(후보)", "마스터 후보: C NYGOLD(COMEX) · GOLDLNPM(런던 현물) · E M0101(금 뉴욕근월물). API 설명의 'S: 금선물'이 어느 코드인지 미확인"),
    _todo("cm_silver", "원자재", "은", "선물·현물(후보)", "마스터 후보: C NYSILV(COMEX) · SLVRLN(런던 현물) · E M0102(은 뉴욕근월물). 조회 시장 구분 코드 미확인"),
    _todo("cm_copper", "원자재", "구리", "현물·선물(후보)", "마스터 후보: C LMECOC(LME 현물) · E M0201(LME 현물)/M0202(LME 3개월)/M0203(COMEX 근월물). 조회 시장 구분 코드 미확인"),
    _todo("cm_natgas", "원자재", "천연가스", "미확인", "해외지수 마스터에서 천연가스 코드를 찾지 못함"),
    _k("fx_usdkrw", "환율", "원·달러", "FX@KRW", "X", "환율", f"{M}: X FX@KRW 원/달러(KMB)",
       note="마스터에 FX@KRWKFTC(원/달러)도 있음. 어느 쪽이 매매기준율인지 미확인"),
    _k("fx_usdjpy", "환율", "엔·달러", "FX@JPY", "X", "환율", f"{M}: X FX@JPY 엔/달러"),
    _k("fx_usdcny", "환율", "위안·달러", "FX@CNY", "X", "환율", f"{M}: X FX@CNY 위엔/달러"),
    _todo("ust_2y", "금리", "미국 국채 2년물", "국채", "해외지수 마스터 B 구분에 2년물 코드가 없음(1년 T-BILL·10년·30년만)"),
    _k("ust_10y", "금리", "미국 국채 10년물", "Y0202", "I", "국채(마스터 표기: 수익률, 수신 값으로 미확인)", f"{M}: B Y0202 미국 10년T-NOTE 수익률"),
    _k("ust_30y", "금리", "미국 국채 30년물", "Y0201", "I", "국채(가격·수익률 미확인)", f"{M}: B Y0201 미국 30년T-BOND(영문명 '(Y)')"),
    Indicator("kw_kospi", "kiwoom", "국내 지수", "코스피", "001", "지수", "지수", None, True, "키움 ka20006 업종코드 001 종합(KOSPI)"),
    Indicator("kw_kosdaq", "kiwoom", "국내 지수", "코스닥", "101", "지수", "지수", None, True, "키움 ka20006 업종코드 101 종합(KOSDAQ)"),
    Indicator("ecos_usdkrw", "ecos", "환율", "원·달러(매매기준율)", "731Y001/0000001", "환율", "원", None, True,
              "ECOS 731Y001 주요국 통화의 대원화환율 · 0000001 원/미국달러(매매기준율)"),
    Indicator("dg_kospi", "datago", "국내 지수", "코스피", "코스피", "지수", None, None, True,
              "금융위원회_지수시세정보 getStockMarketIndex_V3 idxNm", "지수명 '코스피' 일치 여부는 키 설정 뒤 확인"),
    Indicator("dg_kosdaq", "datago", "국내 지수", "코스닥", "코스닥", "지수", None, None, True,
              "금융위원회_지수시세정보 getStockMarketIndex_V3 idxNm", "지수명 '코스닥' 일치 여부는 키 설정 뒤 확인"),
]
BY_ID = {i.id: i for i in CATALOG}


class Busy(Exception):
    pass


def _safe(e: BaseException | str) -> str:
    """사유 문구: 비밀값을 가리고 길이를 줄인다."""
    if isinstance(e, ProviderError):
        msg = e.safe_message
    elif isinstance(e, BaseException):
        msg = f"{type(e).__name__}: {e}"
    else:
        msg = str(e)
    return REDACTOR.text(msg)[:300]


def _ymd(d: date) -> str:
    return d.strftime("%Y%m%d")


def _iso(s: str) -> str | None:
    s = str(s or "").strip()
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else None


class MacroService:
    """웹 프로세스 안에서 하나만 둔다(토큰을 프로세스 안에서 재사용)."""

    def __init__(self, settings, *, environ: Mapping[str, str] | None = None, transport: Transport | None = None,
                 clock: Clock | None = None, today: Callable[[], date] | None = None,
                 kiwoom_stored: Callable[[str, str, str], list[dict[str, Any]]] | None = None) -> None:
        self.s = settings
        self.env = os.environ if environ is None else environ
        self.tr = transport or UrllibTransport()
        self.clock = clock or Clock()
        self.today = today or (lambda: datetime.now(KST).date())
        self.kiwoom_stored = kiwoom_stored
        self._lock = threading.Lock()
        self._kis = None
        self._kiwoom = None
        for k in (ECOS_ENV, DATAGO_ENV):
            v = self._key(k)
            if v:
                REDACTOR.register(v, urllib.parse.quote(v, safe=""), urllib.parse.quote_plus(v))

    # ------------------------------------------------------------ 상태
    def _key(self, name: str) -> str:
        return str(self.env.get(name, "") or "").strip()

    def allowed(self) -> tuple[bool, str]:
        if self.s.is_live or getattr(self.s, "real_provider_enabled", False):
            return True, ""
        return False, "합성 모드: 실제 공급처 호출 차단(STOCKAPP_MODE=live 에서만)"

    def provider_static(self, pid: str) -> dict[str, Any]:
        p = PROVIDERS[pid]
        out = {"id": pid, "name": p["name"], "key_env": p["keys"]}
        if pid in ("kis", "kiwoom"):
            c = load_credentials(pid, self.env)
            out.update(configured=c.configured, env={"real": "실전", "mock": "모의"}.get(c.env, c.env))
        else:
            out.update(configured=bool(self._key(p["keys"][0])), env="-")
        if pid == "kiwoom":
            out["live_call"] = bool(getattr(self.s, "macro_kiwoom_live", False))
        return out

    def catalog(self) -> dict[str, Any]:
        ok, why = self.allowed()
        return {"periods": list(PERIODS), "allowed": ok, "blocked_reason": why,
                "providers": [self.provider_static(p) for p in PROVIDERS],
                "indicators": [asdict(i) for i in CATALOG],
                "note": "조회 기간은 달력일 기준입니다. 실제 수신 건수는 거래일·공급처 제공 범위에 따라 다릅니다."}

    # ------------------------------------------------------------ 조회
    def run(self, ids: list[str], days: int) -> dict[str, Any]:
        if days not in PERIODS:
            raise ValueError(f"조회 기간은 {PERIODS} 중 하나")
        unknown = [i for i in ids if i not in BY_ID]
        if unknown or not ids:
            raise ValueError("알 수 없는 지표: " + ", ".join(unknown) if unknown else "지표를 하나 이상 고르세요")
        ok, why = self.allowed()
        if not ok:
            raise PermissionError(why)
        if not self._lock.acquire(blocking=False):
            raise Busy("다른 조회가 진행 중입니다. 끝난 뒤 다시 누르세요.")
        try:
            return self._run([BY_ID[i] for i in dict.fromkeys(ids)], days)
        finally:
            self._lock.release()

    def _run(self, inds: list[Indicator], days: int) -> dict[str, Any]:
        end = self.today()
        start = end - timedelta(days=days - 1)
        at = int(time.time())
        req = {"from": start.isoformat(), "to": end.isoformat(), "days": days, "basis": "달력일"}
        results: list[dict[str, Any]] = []
        provs: dict[str, dict[str, Any]] = {}
        for pid in PROVIDERS:
            mine = [i for i in inds if i.provider == pid]
            if not mine:
                continue
            st = {**self.provider_static(pid), "auth": "시도 안 함", "auth_reason": None, "requested_at": at}
            rows = getattr(self, f"_run_{pid}")(mine, start, end, st)
            got = [r for r in rows if r["status"] == "성공"]
            st["data"] = f"성공 {len(got)}/{len(rows)}" if got else ("실패" if any(r["status"] in ("실패", "인증 실패") for r in rows) else "수신 없음")
            st["count"] = sum(r["count"] for r in rows)
            st["latest_date"] = max((r["latest"]["date"] for r in got if r.get("latest")), default=None)
            provs[pid] = st
            results.extend(rows)
        for r in results:
            r["requested_at"] = at
            r["requested"] = req
        return {"requested_at": at, "requested": req, "providers": list(provs.values()), "indicators": results,
                "note": "조회 기간은 달력일 기준입니다. 실제 수신 건수는 거래일·휴장일·공급처 제공 범위에 따라 다르고, 당일 값은 미확정일 수 있습니다."}

    @staticmethod
    def _row(ind: Indicator, status: str, reason: str | None = None, data: list[dict[str, Any]] | None = None,
             **extra: Any) -> dict[str, Any]:
        data = sorted(data or [], key=lambda r: r["date"])
        latest = data[-1] if data else None
        return {"id": ind.id, "provider": ind.provider, "provider_name": PROVIDERS[ind.provider]["name"], "group": ind.group,
                "name": ind.name, "code": ind.code, "div": ind.div, "kind": ind.kind, "unit": ind.unit, "basis": ind.basis,
                "note": ind.note, "status": status, "reason": reason, "count": len(data),
                "latest": {"date": latest["date"], "value": latest["value"]} if latest else None, "rows": data, **extra}

    @staticmethod
    def _clip(rows: list[dict[str, Any]], start: date, end: date) -> list[dict[str, Any]]:
        a, b = start.isoformat(), end.isoformat()
        seen: dict[str, dict[str, Any]] = {}
        for r in rows:
            if r.get("date") and a <= r["date"] <= b and r.get("value") is not None:
                seen[r["date"]] = r
        return list(seen.values())

    def _keyless(self, inds: list[Indicator], st: dict[str, Any]) -> list[dict[str, Any]] | None:
        if st["configured"]:
            return None
        st["auth"] = "키 미설정"
        return [self._row(i, "키 미설정", f"환경변수 {', '.join(st['key_env'])} 가 설정되지 않음") for i in inds]

    # ---------------- 한국투자증권
    def _kis_client(self):
        if self._kis is None:
            from stockp0.providers.kis import KisRest
            self._kis = KisRest(load_credentials("kis", self.env), self.tr, self.clock)
        return self._kis

    def _run_kis(self, inds, start, end, st):
        out = self._keyless(inds, st)
        if out is not None:
            return out
        todo = [i for i in inds if not i.ready]
        live = [i for i in inds if i.ready]
        out = [self._row(i, "구현 확인 필요", i.note) for i in todo]
        if not live:
            return out
        kis = self._kis_client()
        try:
            kis.token()
            st["auth"] = "성공"
        except Exception as e:  # noqa: BLE001
            st["auth"], st["auth_reason"] = "실패", _safe(e)
            return out + [self._row(i, "인증 실패", st["auth_reason"]) for i in live]
        for i in live:
            try:
                rows, meta = self._kis_daily(kis, i, start, end)
                out.append(self._row(i, "성공" if rows else "데이터 없음",
                                     None if rows else "응답은 정상(rt_cd=0)이지만 기간 안 일별 자료 없음(휴장·코드·계정 권한 확인)",
                                     rows, provider_label=meta.get("name")))
            except Exception as e:  # noqa: BLE001
                out.append(self._row(i, "실패", _safe(e)))
        return out

    def _kis_daily(self, kis, ind: Indicator, start: date, end: date) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        tr_id, path = KIS_DAILY
        q = urllib.parse.urlencode({"FID_COND_MRKT_DIV_CODE": ind.div, "FID_INPUT_ISCD": ind.code, "FID_INPUT_DATE_1": _ymd(start),
                                    "FID_INPUT_DATE_2": _ymd(end), "FID_PERIOD_DIV_CODE": "D"})
        for attempt in (1, 2):
            resp = kis.exec.call("GET", f"{kis.base_url}{path}?{q}", kis._headers(tr_id), None)
            b = resp.body if isinstance(resp.body, dict) else {}
            if str(b.get("msg_cd", "")) in KIS_TOKEN_EXPIRED and attempt == 1:
                kis._token = None
                continue
            break
        if resp.status != 200 or str(b.get("rt_cd", "")) != "0":
            msg = b.get("msg1") if b else (str(resp.body)[:120] if resp.body else "")
            raise ProviderError("kis", f"{tr_id} 실패 status={resp.status} msg_cd={b.get('msg_cd')} msg={msg}", status=resp.status, code=b.get("msg_cd"))
        o1 = b.get("output1") or {}
        if isinstance(o1, list):
            o1 = o1[0] if o1 else {}
        rows = []
        for r in b.get("output2") or []:
            d = _iso(r.get("stck_bsop_date"))
            rows.append({"date": d, "value": to_float(r.get("ovrs_nmix_prpr")), "open": to_float(r.get("ovrs_nmix_oprc")),
                         "high": to_float(r.get("ovrs_nmix_hgpr")), "low": to_float(r.get("ovrs_nmix_lwpr"))})
        return self._clip(rows, start, end), {"name": o1.get("hts_kor_isnm")}

    # ---------------- 키움
    def _run_kiwoom(self, inds, start, end, st):
        out = self._keyless(inds, st)
        if out is not None:
            return out
        if not st.get("live_call"):
            st["auth"] = "시도 안 함(직접 호출 꺼짐)"
            st["auth_reason"] = ("새 토큰 발급이 수집기 토큰·실시간 세션에 주는 영향이 확인되지 않아 기본으로 끔(STOCKAPP_MACRO_KIWOOM_LIVE). "
                                 "수집기가 이미 저장한 자료를 보여 줍니다")
            res = []
            for i in inds:
                rows = self.kiwoom_stored(i.code, start.isoformat(), end.isoformat()) if self.kiwoom_stored else []
                if rows:
                    res.append(self._row(i, "성공", None, self._clip(rows, start, end), source="수집기 저장 자료(키움 업종분봉 ka20005의 날짜별 마지막 값)"))
                else:
                    why = ("키움 수집기는 코스피(001) 지수만 저장함" if i.code != getattr(self.s, "live_index_code", "001")
                           else "수집기 저장 자료에 이 기간 값이 없음")
                    res.append(self._row(i, "데이터 없음", why + " · 직접 호출(ka20006)은 꺼짐", source="수집기 저장 자료"))
            return res
        from stockp0.providers.kiwoom import KiwoomRest
        if self._kiwoom is None:
            self._kiwoom = KiwoomRest(load_credentials("kiwoom", self.env), self.tr, self.clock)
        kw = self._kiwoom
        try:
            kw.token()
            st["auth"] = "성공"
        except Exception as e:  # noqa: BLE001
            st["auth"], st["auth_reason"] = "실패", _safe(e)
            return [self._row(i, "인증 실패", st["auth_reason"]) for i in inds]
        res = []
        for i in inds:
            try:
                pages, _complete, _ = kw.call_tr("index_daily_chart", {"inds_cd": i.code, "base_dt": _ymd(end)}, max_pages=1)
                rows = []
                for p in pages:
                    for r in p.get("inds_dt_pole_qry") or []:
                        c = to_float(r.get("cur_prc"))
                        rows.append({"date": _iso(r.get("dt")), "value": None if c is None else abs(c) / 100.0,
                                     **{k: (None if (v := to_float(r.get(f))) is None else abs(v) / 100.0)
                                        for k, f in (("open", "open_pric"), ("high", "high_pric"), ("low", "low_pric"))}})
                rows = self._clip(rows, start, end)
                res.append(self._row(i, "성공" if rows else "데이터 없음", None if rows else "응답 정상이지만 기간 안 자료 없음", rows,
                                     source="키움 ka20006 직접 호출"))
            except Exception as e:  # noqa: BLE001
                res.append(self._row(i, "실패", _safe(e)))
        return res

    # ---------------- 한국은행 ECOS
    def _run_ecos(self, inds, start, end, st):
        out = self._keyless(inds, st)
        if out is not None:
            return out
        key = self._key(ECOS_ENV)
        st["auth"] = "별도 인증 단계 없음(조회 응답으로 판단)"
        res = []
        for i in inds:
            stat, item = i.code.split("/")
            url = f"{ECOS_URL}/{urllib.parse.quote(key, safe='')}/json/kr/1/400/{stat}/D/{_ymd(start)}/{_ymd(end)}/{item}"
            try:
                resp = self.tr.request("GET", url, {"Accept": "application/json"}, None, 10.0)
                b = resp.body if isinstance(resp.body, dict) else {}
                if "StatisticSearch" in b:
                    rows = [{"date": _iso(r.get("TIME")), "value": to_float(r.get("DATA_VALUE"))} for r in b["StatisticSearch"].get("row") or []]
                    st["auth"] = "성공(키 유효)"
                    rows = self._clip(rows, start, end)
                    res.append(self._row(i, "성공" if rows else "데이터 없음", None if rows else "기간 안 자료 없음", rows))
                    continue
                code, msg = (b.get("RESULT") or {}).get("CODE"), (b.get("RESULT") or {}).get("MESSAGE")
                if code == "INFO-200":
                    st["auth"] = "성공(키 유효)"
                    res.append(self._row(i, "데이터 없음", f"{code} {msg}"))
                elif code in ("INFO-100", "ERROR-100"):
                    st["auth"], st["auth_reason"] = "실패", _safe(f"{code} {msg}")
                    res.append(self._row(i, "인증 실패", st["auth_reason"]))
                else:
                    res.append(self._row(i, "실패", _safe(f"status={resp.status} {code or ''} {msg or str(resp.body)[:120]}")))
            except Exception as e:  # noqa: BLE001
                res.append(self._row(i, "실패", _safe(e)))
        return res

    # ---------------- 공공데이터포털
    def _run_datago(self, inds, start, end, st):
        out = self._keyless(inds, st)
        if out is not None:
            return out
        key = self._key(DATAGO_ENV)
        st["auth"] = "별도 인증 단계 없음(조회 응답으로 판단)"
        res = []
        for i in inds:
            q = urllib.parse.urlencode({"serviceKey": key, "resultType": "json", "numOfRows": 200, "pageNo": 1,
                                        "beginBasDt": _ymd(start), "endBasDt": _ymd(end + timedelta(days=1)), "idxNm": i.code})
            try:
                resp = self.tr.request("GET", f"{DATAGO_URL}?{q}", {"Accept": "application/json"}, None, 10.0)
                b = resp.body if isinstance(resp.body, dict) else None
                if b is None:
                    txt = str(resp.body or "")
                    auth_bad = "SERVICE_KEY" in txt or resp.status in (401, 403)
                    reason = _safe(f"status={resp.status} " + ("서비스키 오류(포털 응답: " + txt[txt.find("SERVICE_KEY"):][:60] + ")" if "SERVICE_KEY" in txt else txt[:120]))
                    if auth_bad:
                        st["auth"], st["auth_reason"] = "실패", reason
                    res.append(self._row(i, "인증 실패" if auth_bad else "실패", reason))
                    continue
                r0 = b.get("response") or {}
                hd, body = r0.get("header") or {}, r0.get("body") or {}
                if str(hd.get("resultCode")) not in ("00", "0"):
                    res.append(self._row(i, "실패", _safe(f"resultCode={hd.get('resultCode')} {hd.get('resultMsg')}")))
                    continue
                st["auth"] = "성공(키 유효)"
                items = (body.get("items") or {}).get("item") or []
                if isinstance(items, dict):
                    items = [items]
                rows = [{"date": _iso(x.get("basDt")), "value": to_float(x.get("clpr")), "open": to_float(x.get("mkp")),
                         "high": to_float(x.get("hipr")), "low": to_float(x.get("lopr"))} for x in items if x.get("idxNm") == i.code]
                rows = self._clip(rows, start, end)
                res.append(self._row(i, "성공" if rows else "데이터 없음",
                                     None if rows else f"정상 응답이지만 지수명 '{i.code}' 자료 없음(총 {body.get('totalCount', len(items))}건)", rows))
            except Exception as e:  # noqa: BLE001
                res.append(self._row(i, "실패", _safe(e)))
        return res


def stored_kospi_daily(db) -> Callable[[str, str, str], list[dict[str, Any]]]:
    """키움 수집기가 저장한 지수 분봉(index_1m)에서 날짜별 마지막 값. 수집기는 live_index_code(기본 001) 하나만 저장한다."""
    def f(code: str, start: str, end: str) -> list[dict[str, Any]]:
        if code != "001":
            return []
        rows = db.query("SELECT i.date AS date, i.value AS value FROM index_1m i JOIN (SELECT date, MAX(m) AS m FROM index_1m "
                        "WHERE date BETWEEN ? AND ? AND value IS NOT NULL GROUP BY date) x ON x.date=i.date AND x.m=i.m ORDER BY i.date",
                        (start, end))
        return [{"date": r["date"], "value": float(r["value"])} for r in rows]
    return f


CSV_COLS = ["공급처", "지표명", "조회 코드", "상품 유형", "단위", "기준일", "값", "조회 시각", "조회 상태", "실패 사유"]


def to_csv(res: dict[str, Any]) -> str:
    """UTF-8 BOM 포함(엑셀 한글). 실패한 지표도 한 줄(기준일·값 빈칸)."""
    import csv
    import io

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(CSV_COLS)
    for r in res.get("indicators", []):
        at = datetime.fromtimestamp(r.get("requested_at") or res.get("requested_at") or 0, tz=KST).strftime("%Y-%m-%d %H:%M:%S")
        base = [r["provider_name"], r["name"], r.get("code") or "", r.get("kind") or "미확인", r.get("unit") or "미확인"]
        if r.get("rows"):
            for x in r["rows"]:
                w.writerow(base + [x["date"], x["value"], at, r["status"], r.get("reason") or ""])
        else:
            w.writerow(base + ["", "", at, r["status"], r.get("reason") or ""])
    return "\ufeff" + buf.getvalue()
