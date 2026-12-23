"""데이터 공급처 통합 관리(STOCK-03): 상태 계산·연결 확인·이력·이용조건을 한 곳에서.

- 공급처 정의는 provider_registry, 인증정보 저장은 기존 provider_keys(같은 표·같은 암호화 키·같은 우선순위)를 그대로 쓴다.
- 상태 계산은 rows() 한 곳. 데이터 관리 대시보드(/api/data/overview)·공급처 목록·상세가 같은 결과를 쓴다(D-038 확장).
- 화면 조회(rows·detail)는 저장된 상태만 읽는다. 외부 연결은 check() 에서만, 사용자가 버튼을 눌렀을 때만.
- 토스·키움은 워커가 토큰을 관리한다. 웹은 토큰을 발급하지 않고 워커가 남긴 기록으로 판단한다.
- 야후는 저장 결과만 읽는다(새 요청 없음). 인증키 불필요를 연결 성공으로 보지 않는다.
- 응답·로그·이력에 비밀값을 넣지 않는다(REDACTOR).
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable, Mapping

from stockp0.http import Transport, UrllibTransport
from stockp0.secrets import REDACTOR

from . import fred, macro, provider_keys
from . import provider_policy as PP
from . import provider_registry as R
from .timeutil import kst

# ------------------------------------------------------------------ 독립 상태 이름
C_SCREEN, C_ENV, C_PARTIAL, C_NONE, C_KEYLESS, C_WORKER = "등록됨", "환경변수 사용", "일부 설정", "미등록", "인증키 불필요", "워커 관리"
A_OK, A_FAIL, A_EXPIRED, A_UNKNOWN, A_NA = "인증 성공", "인증 실패", "만료", "미확인", "해당 없음"
D_OK, D_FAIL, D_EMPTY, D_IMPL, D_UNKNOWN = "수신 성공", "수신 실패", "수신 데이터 없음", "구현 확인 필요", "미확인"

OUTCOME_LABEL = {**macro.OUTCOME_LABEL,
                 "worker_ok": "워커 기록 정상", "worker_down": "워커 응답 없음", "worker_unknown": "워커 확인 필요",
                 "stored_ok": "저장 결과 성공", "stored_fail": "저장 결과 실패", "stored_none": "저장 기록 없음",
                 "unsupported": "연결 확인 미구현"}
_DEFAULT_ERR = {"no_key": "인증정보 누락", "auth_failed": "잘못된 인증정보", "permission": "권한 부족", "rate_limited": "호출 한도 초과",
                "network": "네트워크 오류", "provider_error": "공급처 오류(원인 미확인)", "no_data": "조회 결과 없음",
                "worker_down": "워커 연결 실패", "worker_unknown": "워커 연결 필요", "stored_fail": "저장 실패(기존 기록)",
                "unsupported": "지원 여부 미확인"}

FRESH_S = 7 * 86400          # 이보다 오래된 성공은 '최근 연결 성공'으로 세지 않는다
WORKER_STALE_S = 900         # 워커 상태 기록이 이보다 오래되면 응답 없음
CHECK_COOLDOWN_S = macro.CHECK_COOLDOWN_S
HISTORY_KEEP = 200           # 공급처·서비스별 보이는 이력 수(표에서 지우지는 않음)


class Busy(Exception):
    pass


def _auth_code(outcome: str, text: str) -> str:
    t = str(text or "")
    if outcome == "auth_failed" or t.startswith("실패"):
        return A_FAIL
    if t.startswith("성공"):
        return A_OK
    if outcome in ("blocked", "wait", "unsupported", "stored_ok", "stored_fail", "stored_none"):
        return A_UNKNOWN if not outcome.startswith("stored") else A_NA
    return A_UNKNOWN


def _data_code(outcome: str, text: str) -> str:
    t = str(text or "")
    if t.startswith("수신 성공"):
        return D_OK
    if outcome == "no_data" or t.startswith("자료 없음"):
        return D_EMPTY
    if t.startswith("실패"):
        return D_FAIL
    if outcome == "unsupported":
        return D_IMPL
    return D_UNKNOWN


def _error_type(outcome: str, res: Mapping[str, Any], pid: str) -> str | None:
    if res.get("error_type"):
        return str(res["error_type"])
    if outcome in ("ok", "blocked", "wait", "worker_ok", "stored_ok", "stored_none"):
        return None
    msg = str(res.get("message") or "")
    if outcome == "permission" and pid == "datago" and ("ACCESS_DENIED" in msg or "활용 신청" in msg):
        return "서비스 활용 미신청"
    if outcome == "auth_failed" and any(c in msg for c in macro.KIS_TOKEN_EXPIRED):
        return "토큰 만료"
    if outcome == "network" and ("시간 초과" in msg or "imeout" in msg or "timed out" in msg):
        return "응답 시간 초과"
    return _DEFAULT_ERR.get(outcome)


def _age_label(age: int | None) -> str | None:
    if age is None:
        return None
    if age < 90:
        return "방금"
    if age < 3600:
        return f"{age // 60}분 전"
    if age < 86400:
        return f"{age // 3600}시간 전"
    return f"{age // 86400}일 전"


class ProviderHub:
    def __init__(self, db, keys: provider_keys.ProviderKeyStore, macro_svc: macro.MacroService, *, env: Mapping[str, Any],
                 yahoo_status: Callable[[], list[dict[str, Any]]], collector: Callable[[], dict[str, Any]],
                 collector_raw: Callable[[], dict[str, Any] | None], toss_status: Callable[[], dict[str, Any] | None],
                 transport: Transport | None = None, wall: Callable[[], float] = time.time) -> None:
        self.db = db
        self.keys = keys
        self.macro = macro_svc
        self.env = env
        self.yahoo_status = yahoo_status
        self.collector = collector
        self.collector_raw = collector_raw
        self.toss_status = toss_status
        self.tr = transport or UrllibTransport()
        self.wall = wall
        self._locks = {p.id: threading.Lock() for p in R.PROVIDERS}
        self._last: dict[str, float] = {}
        self.has_tables = self._probe_tables()
        # STOCK-05: 공급처 상태를 독립 차원(인증정보·연결 확인·실제 수신·저장 보유·최신성·수집 상태)으로 붙이는 선택 훅.
        # 추출 검증 모듈이 주입한다(이 모듈은 추출 검증에 의존하지 않음). rows(with_dims=True) 에서만 쓴다.
        self.dims_all: Callable[[list[dict[str, Any]]], dict[str, dict[str, Any]]] | None = None

    def _probe_tables(self) -> bool:
        try:
            self.db.scalar("SELECT COUNT(*) FROM provider_check_log")
            return True
        except Exception:  # noqa: BLE001 - 마이그레이션 전 DB: 이력·이용조건 없이 동작
            return False

    # ------------------------------------------------------------ 이력
    def _log(self, pid: str, service: str, res: Mapping[str, Any], by: str | None, *, source=None, revision=None, server=None) -> None:
        if not self.has_tables:
            return
        body = {k: res.get(k) for k in ("checked_at", "outcome", "outcome_label", "auth", "data", "message", "hint", "detail",
                                         "error_type", "duration_ms", "requested_at", "responded_at", "auth_state", "data_state")}
        body["message"] = REDACTOR.text(str(body.get("message") or ""))[:300]
        txt = REDACTOR.text(json.dumps(body, ensure_ascii=False, default=str))
        self.db.execute("INSERT INTO provider_check_log (provider, service, checked_at, duration_ms, outcome, source, revision, server, by_sub, result_json) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (pid, service or "", int(res.get("checked_at") or self.wall()), res.get("duration_ms"), res.get("outcome"),
                         source, revision, server, "admin" if by else None, txt))

    def history(self, pid: str, limit: int = 20, service: str | None = None) -> list[dict[str, Any]]:
        if not self.has_tables:
            return []
        q = "SELECT id, service, checked_at, duration_ms, outcome, source, revision, server, result_json FROM provider_check_log WHERE provider=?"
        args: list[Any] = [pid]
        if service is not None:
            q += " AND service=?"
            args.append(service)
        rows = self.db.query(q + " ORDER BY id DESC LIMIT ?", (*args, min(int(limit), HISTORY_KEEP)))
        cur = self._cred_identity(pid)
        out = []
        for r in rows:
            try:
                b = json.loads(r["result_json"])
            except ValueError:
                b = {}
            b.update(id=r["id"], service=r["service"], checked_at=r["checked_at"], checked_kst=kst(int(r["checked_at"])),
                     duration_ms=r["duration_ms"], outcome=r["outcome"], outcome_label=OUTCOME_LABEL.get(r["outcome"], r["outcome"]))
            b["stale"] = cur is not None and r["source"] is not None and (r["source"], r["revision"], r["server"]) != cur
            out.append(b)
        return out

    def _latest(self, pid: str, service: str = "") -> dict[str, Any] | None:
        h = self.history(pid, 1, service)
        return h[0] if h else None

    def _cred_identity(self, pid: str) -> tuple | None:
        if pid not in provider_keys.PROVIDERS:
            return None
        r = self.keys.resolve(pid)
        return (r.source, r.revision, r.server)

    # ------------------------------------------------------------ 상태 계산(한 곳)
    def _cred(self, d: R.ProviderDef, ks: dict[str, Any] | None) -> dict[str, Any]:
        if d.cred_mode == "none":
            return {"state": C_KEYLESS, "detail": "인증키가 필요 없는 공개 조회(연결 성공을 뜻하지 않음)", "needs_setup": False, "registered": None}
        if d.cred_mode == "worker_env":
            have = [bool(str(self.env.get(n) or "").strip()) for n, _ in d.env_vars]
            ts = self.toss_status() or {}
            missing_err = any("CREDENTIALS_MISSING" in str(e) for e in ts.get("recent_errors") or [])
            if all(have):
                det, reg = "웹 서버 환경변수에 설정됨(토스 워커 컨테이너도 같은 값을 쓰는지는 워커 기록으로 확인)", True
            elif any(have):
                det, reg = "웹 서버 환경변수에 일부만 있음", False
            elif ts and not missing_err:
                det, reg = "웹 서버에는 없지만 토스 워커가 동작 기록을 남김(워커 컨테이너 환경변수 사용)", True
            else:
                det, reg = "웹 서버 환경변수에 없고 토스 워커 기록도 없음", False
            return {"state": C_WORKER, "detail": det, "needs_setup": not reg, "registered": reg,
                    "env_present": {n: h for (n, _), h in zip(d.env_vars, have)}}
        assert ks is not None
        src = ks["source"]
        screen_any = any(f["screen"] for f in ks["fields"])
        env_any = any(f["env_set"] for f in ks["fields"])
        if src == "screen":
            st, det = C_SCREEN, "화면에서 등록(암호화 저장)"
        elif src == "env":
            st, det = C_ENV, "서버 환경변수 사용 중"
        elif screen_any or env_any:
            st, det = C_PARTIAL, "필요한 항목 중 일부만 있음: " + ", ".join(f["label"] for f in ks["fields"] if not (f["screen_readable"] or f["env_set"]))
        else:
            st, det = C_NONE, "화면 등록값과 서버 환경변수 모두 없음"
        if ks.get("warnings"):
            det += " · " + " / ".join(ks["warnings"])
        return {"state": st, "detail": det, "needs_setup": st in (C_NONE, C_PARTIAL) or bool(ks.get("warnings")),
                "registered": st in (C_SCREEN, C_ENV)}

    def _row(self, d: R.ProviderDef, ks_all: dict[str, dict[str, Any]], now: int) -> dict[str, Any]:
        ks = ks_all.get(d.id)
        cred = self._cred(d, ks)
        chk: dict[str, Any] | None
        if ks is not None:
            chk = ks.get("last_check")
            # 서비스 구분이 있는 공급처는 대표 서비스(연결 확인 구현된 첫 서비스) 결과를 쓴다
        else:
            chk = self._latest(d.id)
        stale = bool(chk and chk.get("stale"))
        out: dict[str, Any] = {
            "id": d.id, "name": d.name, "summary": d.summary, "auth_method": d.auth_method, "management": d.management,
            "management_label": {"web": "웹 서버 연결 확인", "worker": "워커 관리", "stored": "저장 결과 조회"}[d.management],
            "cred_state": cred["state"], "cred_detail": cred["detail"], "needs_setup": cred["needs_setup"], "registered": cred["registered"],
            "server": ks.get("server") if ks else None, "server_label": ks.get("server_label") if ks else None,
        }
        if not chk:
            a = A_NA if d.cred_mode == "none" else A_UNKNOWN
            note = ("인증정보가 없어 연결을 확인할 수 없습니다" if cred["state"] in (C_NONE, C_PARTIAL)
                    else "저장된 확인 결과가 없습니다. '연결 확인'을 눌러 확인하세요")
            out.update(auth=a, data=D_UNKNOWN, error_type="인증정보 누락" if cred["state"] in (C_NONE, C_PARTIAL) else None, error=None,
                       checked_at=None, checked_kst=None, age_s=None, age_label=None, stale=False, note=note, outcome=None, outcome_label=None)
        else:
            oc = str(chk.get("outcome") or "")
            age = max(0, now - int(chk.get("checked_at") or now))
            a = chk.get("auth_state") or _auth_code(oc, chk.get("auth"))
            dd = chk.get("data_state") or _data_code(oc, chk.get("data"))
            et = chk.get("error_type") or _error_type(oc, chk, d.id)
            note = chk.get("outcome_label") or ""
            if stale:
                note = f"인증정보(또는 실전·모의)가 바뀐 뒤 아직 다시 확인하지 않았습니다. 이전 결과: {chk.get('outcome_label') or '—'}"
                a, dd, et = A_UNKNOWN, D_UNKNOWN, None
            elif oc == "blocked":
                a, dd = A_UNKNOWN, D_UNKNOWN
                note = "외부 호출 차단 상태에서 시도: " + str(chk.get("message") or "")
            out.update(auth=a, data=dd, error_type=et, error=None if stale or not et else str(chk.get("message") or "")[:200],
                       checked_at=chk.get("checked_at"), checked_kst=kst(int(chk["checked_at"])) if chk.get("checked_at") else None,
                       age_s=age, age_label=_age_label(age), stale=stale, note=note, outcome=oc, outcome_label=chk.get("outcome_label"))
        # 집계용 판정
        fresh = out["age_s"] is not None and out["age_s"] <= FRESH_S
        if out["stale"] or out["outcome"] in (None, "blocked", "wait", "worker_unknown", "stored_none", "unsupported"):
            verdict = "unknown"
        elif out["data"] == D_OK and out["auth"] in (A_OK, A_NA, A_UNKNOWN) and out["outcome"] in ("ok", "worker_ok", "stored_ok"):
            verdict = "ok" if fresh else "unknown"
        elif out["data"] == D_EMPTY and out["auth"] == A_OK:
            verdict = "unknown"   # 인증 성공·자료 없음: 실패도 성공도 아님
        else:
            verdict = "fail"
        out["verdict"] = verdict
        out["verdict_label"] = {"ok": "최근 연결 성공", "fail": "최근 연결 실패", "unknown": "미확인"}[verdict]
        if verdict == "unknown" and out["outcome"] in ("ok", "worker_ok", "stored_ok") and not fresh and not out["stale"]:
            out["note"] = f"마지막 성공이 {out['age_label']}라 현재 상태로 보지 않습니다. 다시 확인하세요"
        out["terms"] = self.terms_summary(d.id)
        if d.id == "datago":
            out["services"] = self.services(d.id)
        return out

    def rows(self, with_dims: bool = False) -> list[dict[str, Any]]:
        ks_all = {p["id"]: p for p in self.keys.status_all()["providers"]}
        now = int(self.wall())
        out = [self._row(d, ks_all, now) for d in R.PROVIDERS]
        if with_dims and self.dims_all is not None:
            try:
                dims = self.dims_all(out)
            except Exception:  # noqa: BLE001 - 차원 계산 실패가 공급처 화면을 막지 않게
                dims = {}
            for r in out:
                if r["id"] in dims:
                    r["dims"] = dims[r["id"]]
        return out

    @staticmethod
    def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
        need_key = [r for r in rows if r["cred_state"] != C_KEYLESS]
        return {
            "total": len(rows),
            "registered": sum(1 for r in need_key if r["registered"]),
            "needs_setup": sum(1 for r in need_key if r["needs_setup"]),
            "keyless": len(rows) - len(need_key),
            "recent_ok": sum(1 for r in rows if r["verdict"] == "ok"),
            "recent_fail": sum(1 for r in rows if r["verdict"] == "fail"),
            "unknown": sum(1 for r in rows if r["verdict"] == "unknown"),
            "rules": {
                "registered": "인증정보 등록 완료: 필요한 항목이 모두 있는 공급처(화면 등록 또는 서버 환경변수, 토스는 웹 환경변수 또는 워커 동작 기록). 인증키가 필요 없는 공급처는 세지 않음",
                "needs_setup": "추가 설정 필요: 인증정보가 없거나 일부만 있거나, 화면 등록값을 풀 수 없는 공급처. 인증키가 필요 없는 공급처는 세지 않음",
                "recent_ok": f"최근 연결 성공: 현재 인증정보로 한 마지막 확인이 자료 수신 성공이고 {FRESH_S // 86400}일 이내",
                "recent_fail": "최근 연결 실패: 현재 인증정보로 한 마지막 확인이 실패(인증 실패·권한·한도·통신·응답 오류·워커 응답 없음 등)",
                "unknown": f"미확인: 확인 기록 없음, 인증정보 변경 뒤 미확인, 합성 모드 차단, 인증 성공·자료 없음, {FRESH_S // 86400}일보다 오래된 성공, 워커 기록 없음",
            },
        }

    def overview(self) -> dict[str, Any]:
        rows = self.rows(with_dims=True)
        crypto = self.keys.box
        ok, why = self.macro.allowed()
        return {"providers": rows, "summary": self.summary(rows), "crypto": {"ready": crypto.ready, "reason": crypto.reason, "env": provider_keys.KEY_ENV},
                "call_allowed": ok, "call_blocked_reason": why, "catalog": R.catalog(), "now": int(self.wall()), "now_kst": kst(int(self.wall()))}

    # ------------------------------------------------------------ 공공데이터포털 서비스별
    def services(self, pid: str) -> list[dict[str, Any]]:
        d = R.BY_ID[pid]
        now = int(self.wall())
        out = []
        for s in d.services:
            last = self._latest(pid, s.id)
            if last is None and s.id == "index":
                # 서비스 구분 이전(/ops 연결 확인)에 남은 결과는 지수시세 서비스 결과다
                ks = self.keys.status(pid).get("last_check")
                last = ks if ks and not ks.get("service") else None
            oc = (last or {}).get("outcome")
            stale = bool(last and last.get("stale"))
            if not s.check:
                app_state, conn = "미확인", D_IMPL
            elif not last or stale or oc in ("blocked", "wait"):
                app_state, conn = "미확인", D_UNKNOWN
            elif oc in ("ok", "no_data"):
                app_state, conn = "승인 확인(응답 기준)", _data_code(oc, last.get("data"))
            elif oc == "permission":
                app_state, conn = "미신청·미승인 가능성(포털 응답)", D_FAIL
            else:
                app_state, conn = "미확인", _data_code(oc, last.get("data"))
            out.append({"id": s.id, "name": s.name, "page": s.page, "endpoint": s.endpoint, "check": s.check, "support": s.support, "note": s.note,
                        "application": app_state, "data": conn, "stale": stale,
                        "outcome_label": (last or {}).get("outcome_label"), "message": (last or {}).get("message"),
                        "checked_at": (last or {}).get("checked_at"), "checked_kst": kst(int(last["checked_at"])) if last and last.get("checked_at") else None,
                        "age_label": _age_label(now - int(last["checked_at"])) if last and last.get("checked_at") else None})
        return out

    # ------------------------------------------------------------ 상세
    def detail(self, pid: str) -> dict[str, Any]:
        if pid not in R.BY_ID:
            raise KeyError(pid)
        d = R.BY_ID[pid]
        rows = {r["id"]: r for r in self.rows()}
        row = rows[pid]
        ks = self.keys.status(pid) if pid in provider_keys.PROVIDERS else None
        hist = self.history(pid, 20)
        return {"row": row, "definition": R.definition(pid), "credentials": ks, "crypto_ready": self.keys.box.ready,
                "crypto_reason": self.keys.box.reason, "datasets": self.datasets(pid, row), "history": hist,
                "terms": self.terms(pid), "worker": self.worker_info(pid), "call_allowed": self.macro.allowed()[0],
                "call_blocked_reason": self.macro.allowed()[1]}

    def datasets(self, pid: str, row: dict[str, Any]) -> list[dict[str, Any]]:
        terms = self.terms(pid)
        out = []
        last_ok = row.get("outcome") == "ok" and not row.get("stale")
        probe_hit = None
        if last_ok:
            h = self._latest(pid) or {}
            probe_hit = ((h.get("detail") or {}).get("series") or (h.get("detail") or {}).get("probe"))
        svc_ok = {s["id"]: s["data"] == D_OK for s in row.get("services", [])}
        for ds in R.DATASETS.get(pid, []):
            x = {k: getattr(ds, k) for k in ("id", "name", "category", "code", "std_id", "freq", "unit", "support", "extract", "history", "probe",
                                               "service", "basis", "note")}
            got = False
            if ds.probe and last_ok:
                if pid == "fred":
                    got = probe_hit == ds.id
                elif pid == "datago":
                    got = svc_ok.get(ds.service or "", False) and ds.id == "dg_kospi"
                else:
                    got = True
            x["received"] = got
            x["status"] = R.SUP_RECEIVED if got else ds.support
            x["connection"] = "확인됨(" + (row.get("checked_kst") or "")[:16] + ")" if got else ("연결 확인 대상" if ds.probe else "연결 확인 대상 아님")
            x["terms"] = self.collect_state(pid, ds.id, terms=terms)
            out.append(x)
        return out

    def worker_info(self, pid: str) -> dict[str, Any] | None:
        if pid == "kiwoom" or pid == "kis":
            c = self.collector()
            raw = self.collector_raw() or {}
            return {"name": "수집기(story-stock-collector)", "state": c.get("state"), "alive": c.get("alive"),
                    "heartbeat_age_s": c.get("heartbeat_age_s"), "ws": c.get("ws"), "last_event_kst": kst(int(c["last_event_ts"])) if c.get("last_event_ts") else None,
                    "cred": (raw.get("cred") or {}).get(pid), "note": c.get("note")}
        if pid == "toss":
            t = self.toss_status()
            if not t:
                return {"name": "토스 워커(story-stock-toss)", "state": None, "note": "토스 워커 상태 기록(toss.db)이 없습니다"}
            lf = t.get("last_fill") or {}
            return {"name": "토스 워커(story-stock-toss)", "state": t.get("state"), "updated_kst": kst(int(t["updated_at"])) if t.get("updated_at") else None,
                    "age_s": int(self.wall()) - int(t.get("updated_at") or 0) if t.get("updated_at") else None,
                    "token_issued": (t.get("client") or {}).get("token_issued"), "last_fill_kst": kst(int(lf["at"])) if lf.get("at") else None,
                    "last_fill_bars": lf.get("bars"), "recent_errors": [REDACTOR.text(str(e))[:160] for e in (t.get("recent_errors") or [])][-5:]}
        return None

    # ------------------------------------------------------------ 연결 확인(버튼으로만)
    def check(self, pid: str, *, service: str | None = None, by: str | None = None, external_ok: bool = True) -> dict[str, Any]:
        if pid not in R.BY_ID:
            raise KeyError(pid)
        d = R.BY_ID[pid]
        if service and service not in {s.id for s in d.services}:
            raise ValueError("없는 서비스")
        lock = self._locks[pid]
        if not lock.acquire(blocking=False):
            raise Busy(f"{d.name} 연결 확인이 이미 진행 중입니다. 끝난 뒤 결과를 확인하세요.")
        t0 = self.wall()
        try:
            res = self._dispatch(d, service, external_ok)
        finally:
            lock.release()
        t1 = self.wall()
        res.setdefault("checked_at", int(t0))
        res["requested_at"] = int(t0)
        res["responded_at"] = int(t1)
        res["duration_ms"] = int(round((t1 - t0) * 1000))
        oc = res["outcome"]
        res["outcome_label"] = OUTCOME_LABEL.get(oc, oc)
        res["message"] = REDACTOR.text(str(res.get("message") or ""))[:300]
        res["error_type"] = _error_type(oc, res, pid)
        res["auth_state"] = A_NA if d.cred_mode == "none" else _auth_code(oc, res.get("auth"))
        res["data_state"] = _data_code(oc, res.get("data"))
        res["provider"], res["provider_name"], res["service"] = pid, d.name, service or ""
        ident = self._cred_identity(pid)
        if pid in provider_keys.PROVIDERS and oc not in ("blocked", "unsupported") and (pid != "datago" or (service or "index") == "index"):
            try:
                self.keys.record_check(pid, res)      # 대시보드·/ops 화면이 쓰는 마지막 결과(기존 표)
            except Exception:  # noqa: BLE001
                pass
        self._log(pid, service or ("index" if pid == "datago" else ""), res, by,
                  source=ident[0] if ident else None, revision=ident[1] if ident else None, server=ident[2] if ident else None)
        return res

    def _dispatch(self, d: R.ProviderDef, service: str | None, external_ok: bool) -> dict[str, Any]:
        pid = d.id
        if pid == "kiwoom":
            return self._check_collector()
        if pid == "toss":
            return self._check_toss()
        if pid == "yahoo":
            return self._check_yahoo()
        if not external_ok:
            return macro._check_res("blocked", "시도 안 함", "시도 안 함", "로그인 없는 서버에서는 실제 공급처에 연결하지 않습니다(시험용 설정만)",
                                    "누니 ID 로그인이 켜진 실시세 서버에서 관리자로 확인하세요")
        if pid == "datago" and service and service != "index":
            s = next(x for x in d.services if x.id == service)
            return macro._check_res("unsupported", "시도 안 함", "구현 확인 필요", f"{s.name}: 연결 확인이 아직 구현되지 않았습니다. {s.note}",
                                    "공식 문서에서 호출 경로·인자를 확인한 뒤 추가합니다. 다른 서비스의 성공은 이 서비스의 성공이 아닙니다")
        if pid in ("kis", "ecos", "datago"):
            try:
                return dict(self.macro.check(pid))
            except macro.Busy as e:
                raise Busy(str(e)) from None
        if pid == "fred":
            ok, why = self.macro.allowed()
            if not ok:
                return macro._check_res("blocked", "시도 안 함", "시도 안 함", why, "실시세 서버(STOCKAPP_MODE=live)에서 확인하세요")
            left = CHECK_COOLDOWN_S - (self.wall() - self._last.get(pid, 0.0))
            if left > 0:
                raise Busy(f"연결 확인은 공급처마다 {CHECK_COOLDOWN_S}초에 한 번입니다. {int(left) + 1}초 뒤 다시 누르세요.")
            self._last[pid] = self.wall()
            key = self.keys.resolve("fred").values.get(fred.ENV, "")
            return fred.check(key, self.tr)
        raise KeyError(pid)

    def _check_collector(self) -> dict[str, Any]:
        """키움: 웹은 토큰을 발급하지 않는다. 수집기 기록으로만."""
        c = self.collector()
        stt = c.get("state")
        if stt == "synthetic":
            return macro._check_res("worker_unknown", "확인 불가", "확인 불가", "합성 모드: 실시세 수집기가 없어 키움 연결을 확인할 수 없습니다",
                                    "실시세 서버에서 수집기(stockapp collect) 기록으로 확인합니다")
        if stt == "not_started":
            return macro._check_res("worker_unknown", "확인 불가", "확인 불가", "수집기 상태 기록이 없습니다(워커 연결 필요)",
                                    "수집기 컨테이너(story-stock-collector)가 실행 중인지 확인하세요")
        age = c.get("heartbeat_age_s")
        if not c.get("alive"):
            return macro._check_res("worker_down", "확인 불가", "확인 불가", f"수집기 응답 없음(마지막 신호 {age}초 전, 상태 {stt})",
                                    "수집기 컨테이너 로그를 확인하세요", detail={"worker_state": stt})
        raw = self.collector_raw() or {}
        cur = self.keys.resolve("kiwoom")
        cred = (raw.get("cred") or {}).get("kiwoom")
        cred_note = ""
        if cred is not None and (int(cred.get("revision") or 0) != cur.revision or cred.get("source") != cur.source):
            cred_note = " · 수집기는 이전 인증정보로 실행 중(재시작해야 현재 설정을 씀)"
        ws = str(c.get("ws") or "")
        last = c.get("last_event_ts")
        now = int(self.wall())
        auth = "성공(워커 기록: 실시간 연결 중)" if ws == "connected" else f"확인 불가(실시간 연결 상태: {ws or '기록 없음'})"
        if last:
            data = f"수신 성공(워커 기록, 마지막 수신 {_age_label(now - int(last))})"
            oc = "worker_ok"
        else:
            data = "확인 불가(수신 기록 없음 — 장 시간 밖일 수 있음)"
            oc = "worker_ok" if ws == "connected" else "worker_unknown"
        errs = [REDACTOR.text(str(e))[:120] for e in (c.get("recent_errors") or [])][-3:]
        return macro._check_res(oc, auth, data, f"수집기 상태 {stt}, 신호 {age}초 전{cred_note}" + (f" · 최근 오류: {' / '.join(errs)}" if errs else ""),
                                "키움 토큰은 수집기가 관리합니다. 웹 서버는 새 토큰을 발급하지 않습니다",
                                detail={"probe": "수집기 상태 기록(Hot DB meta)", "worker_state": stt, "ws": ws, "cred_matches": not cred_note})

    def _check_toss(self) -> dict[str, Any]:
        t = self.toss_status()
        if not t:
            return macro._check_res("worker_unknown", "확인 불가", "확인 불가", "토스 워커 상태 기록이 없습니다(워커 연결 필요 또는 합성 모드)",
                                    "토스 워커(stockapp toss-collect)가 toss.db 에 상태를 남깁니다. 웹 서버는 토스 토큰을 발급하지 않습니다")
        now = int(self.wall())
        age = now - int(t.get("updated_at") or 0)
        errs = [str(e) for e in (t.get("recent_errors") or [])]
        st = t.get("state")
        if st != "stopped" and age > WORKER_STALE_S:
            return macro._check_res("worker_down", "확인 불가", "확인 불가", f"토스 워커 상태 기록이 {_age_label(age)} 것입니다(상태 {st})",
                                    "토스 워커 컨테이너를 확인하세요")
        auth_bad = next((e for e in errs if "AUTH_REJECTED" in e or "TOKEN_REJECTED" in e or "CREDENTIALS_MISSING" in e), None)
        lf = t.get("last_fill") or {}
        tok = (t.get("client") or {}).get("token_issued")
        if auth_bad:
            et = "인증정보 누락" if "CREDENTIALS_MISSING" in auth_bad else "잘못된 인증정보"
            return {**macro._check_res("auth_failed", "실패(워커 기록)", "확인 불가", "토스 워커 최근 오류: " + REDACTOR.text(auth_bad)[:160],
                                       "토스 워커 컨테이너의 TOSS_CLIENT_ID·TOSS_CLIENT_SECRET 을 확인하세요"), "error_type": et}
        auth = "성공(워커 기록: 토큰 발급 " + str(tok) + "회)" if tok else "확인 불가(워커 기록에 토큰 발급 없음)"
        if lf.get("at"):
            bars = int(lf.get("bars") or 0)
            data = f"수신 성공(워커 기록 {bars}봉, {_age_label(now - int(lf['at']))})" if bars > 0 else f"자료 없음(마지막 채우기 0봉, {_age_label(now - int(lf['at']))})"
            oc = "worker_ok" if bars > 0 else "no_data"
        else:
            data, oc = "확인 불가(채우기 기록 없음)", "worker_ok" if tok else "worker_unknown"
        return macro._check_res(oc, auth, data, f"토스 워커 상태 {st}, 기록 {_age_label(age)}" + (f" · 최근 오류 {len(errs)}건" if errs else ""),
                                "웹 서버는 토스에 연결하지 않습니다(토큰은 토스 워커만 발급)", detail={"probe": "토스 워커 상태 기록(toss.db toss_meta)"})

    def _check_yahoo(self) -> dict[str, Any]:
        cs = self.yahoo_status()
        done = [c for c in cs if c.get("last_status")]
        if not done:
            return macro._check_res("stored_none", "해당 없음", "확인 불가", "yahoo.db 에 저장 기록이 없습니다(외부에 새로 요청하지 않음)",
                                    "새 조회는 데이터 수집 화면의 기존 버튼으로만 합니다")
        last = max(done, key=lambda c: c.get("last_synced_at") or 0)
        failed = [c["symbol"] for c in done if c.get("last_status") == "실패"]
        rows = sum(int(c.get("stored_rows") or 0) for c in cs)
        if failed:
            return macro._check_res("stored_fail", "해당 없음", f"실패(저장 기록: {', '.join(failed[:5])})",
                                    f"마지막 저장 실패 {len(failed)}종목 · 저장 {rows:,}행", "외부에 새로 요청하지 않았습니다(저장 결과 조회)")
        return macro._check_res("stored_ok", "해당 없음", f"수신 성공(저장 기록, {len(done)}종목)",
                                f"마지막 저장 {last.get('last_synced_kst') or '—'} · 저장 {rows:,}행 · 최근 기준일 {max((c.get('last_date') or '') for c in cs) or '—'}",
                                "외부에 새로 요청하지 않았습니다(저장 결과 조회)", detail={"probe": "yahoo.db 저장 결과"})

    # ------------------------------------------------------------ 이용조건
    def _has_detail(self) -> bool:
        if getattr(self, "_detail_ok", None) is None:
            try:
                self.db.scalar("SELECT COUNT(*) FROM provider_terms_detail WHERE terms_id < 0")
                self._detail_ok = True
            except Exception:  # noqa: BLE001 - 007 마이그레이션 전
                self._detail_ok = False
        return bool(self._detail_ok)

    def terms(self, pid: str) -> dict[str, Any]:
        if pid not in R.BY_ID:
            raise KeyError(pid)
        stored: dict[tuple[str, str], dict[str, Any]] = {}
        if self.has_tables:
            for r in self.db.query("SELECT id, dataset, item, status, url, checked_on, basis, note, updated_at FROM provider_terms WHERE provider=? ORDER BY id",
                                   (pid,)):
                stored[(r["dataset"], r["item"])] = r
        ignored = [k for k, r in stored.items() if PP.unverified(r)]
        for k in ignored:
            del stored[k]
        det: dict[int, dict[str, Any]] = {}
        if stored and self._has_detail():
            ids = [int(r["id"]) for r in stored.values()]
            for i in range(0, len(ids), 500):
                part = ids[i:i + 500]
                for d in self.db.query(f"SELECT terms_id, restriction, series_id, source_ref FROM provider_terms_detail WHERE terms_id IN ({','.join('?' * len(part))})",
                                       part):
                    det[int(d["terms_id"])] = d
        items = []
        for key, label in R.TERMS_ITEMS:
            r = stored.get(("", key))
            x = det.get(int(r["id"]), {}) if r else {}
            row = ({"status": r["status"], "url": r["url"], "checked_on": r["checked_on"], "basis": r["basis"], "restriction": x.get("restriction"),
                    "source_ref": x.get("source_ref")} if r else PP.default_item(pid, key))
            items.append({**row, "item": key, "label": label, "status_label": R.TERMS_STATUS.get(row["status"], row["status"]),
                          "note": r["note"] if r else None, "updated_kst": kst(int(r["updated_at"])) if r else None, "default": r is None})
        exceptions = []
        for (ds, it), r in stored.items():
            if not ds:
                continue
            d = det.get(int(r["id"])) or {}
            exceptions.append({"dataset": ds, "item": it, "label": dict(R.TERMS_ITEMS).get(it, it), "status": r["status"],
                               "status_label": R.TERMS_STATUS.get(r["status"], r["status"]), "basis": r["basis"], "checked_on": r["checked_on"],
                               "url": r["url"], "note": r["note"], "restriction": d.get("restriction"), "series_id": d.get("series_id"),
                               "source_ref": d.get("source_ref"), "updated_kst": kst(int(r["updated_at"])), "default": False})
        for x in PP.default_exceptions(pid):
            if (x["dataset"], x["item"]) not in stored:
                exceptions.append({**x, "label": dict(R.TERMS_ITEMS).get(x["item"], x["item"]), "status_label": R.TERMS_STATUS.get(x["status"], x["status"]),
                                   "note": None, "updated_kst": None, "default": True})
        out = {"items": items, "exceptions": exceptions, "note": R.BY_ID[pid].terms_note, "summary": (PP.DEFAULTS.get(pid) or {}).get("summary"), "ignored_records": len(ignored),
               "rule": "공급처별로 확인한 이용 범위를 프로그램이 기본으로 적용합니다. 따로 입력하거나 승인할 필요가 없습니다. "
                       "제한되거나 확인이 필요한 항목은 그 자료만 막습니다. 외부 공개와 제3자 재배포는 기본으로 막습니다."}
        for i in items:
            i["use"] = PP.use_label(self.terms_effective(pid, i["item"], terms=out))
        for e in exceptions:
            e["use"] = PP.use_label(self.terms_effective(pid, e["item"], e["dataset"], terms=out))
        out["overall"] = self.collect_state(pid, None, terms=out)
        return out

    def collect_state(self, pid: str, dataset: str | None, *, terms: dict[str, Any] | None = None) -> str:
        """장기 저장·자동 수집 정책만 본 판정(인증정보·실제 수신은 따로): 저장·수집 가능 / 저장·수집 제한 / 확인 필요."""
        t = terms or self.terms(pid)
        es = [self.terms_effective(pid, k, dataset, terms=t) for k in ("long_term", "auto_collect")]
        if all(e["permitted"] for e in es):
            return "저장·수집 가능"
        return "저장·수집 제한" if any(e["status"] in PP.BLOCKING for e in es) else "확인 필요"

    def terms_summary(self, pid: str) -> dict[str, Any]:
        t = self.terms(pid)
        cnt: dict[str, int] = {}
        for i in t["items"]:
            cnt[i["status_label"]] = cnt.get(i["status_label"], 0) + 1
        return {"overall": t["overall"], "counts": cnt}

    def terms_effective(self, pid: str, item: str, dataset: str | None = None, *, terms: dict[str, Any] | None = None) -> dict[str, Any]:
        """한 항목의 실제 적용 상태: 지표별 기록 → 지표별 기본 정책 → 공급처 기록 → 공급처 기본 정책(provider_policy) 순서. permitted 는 켜도 되는지(조건부 규칙 포함)."""
        t = terms or self.terms(pid)
        row = next((e for e in t["exceptions"] if e["dataset"] == dataset and e["item"] == item), None) if dataset else None
        prov = next((i for i in t["items"] if i["item"] == item), None)
        src = "exception"
        if row is not None and row.get("default"):
            src = "default_exception"
            if prov and not prov.get("default") and prov["status"] in PP.BLOCKING:      # 공급처 전체를 금지로 기록했으면 그 기록이 우선
                row = None
        if row is None:
            row = prov
            src = "default" if row and row.get("default") else "provider"
        st = (row or {}).get("status") or "unknown"
        restr = (row or {}).get("restriction")
        permitted = st in R.TERMS_ENABLING or (st == "conditional" and item in R.TERMS_CONDITIONAL_OK and bool(str(restr or "").strip()))
        review = R.TERMS_INDIVIDUAL_REVIEW.get((pid, dataset or ""))
        if review and src != "exception":
            permitted = False   # 개별 검토 대상: 지표별 기록이 있어야만 허용
        return {"individual_review": review, "item": item, "status": st, "status_label": R.TERMS_STATUS.get(st, st), "restriction": restr, "source": src,
                "source_label": {"exception": "지표별 기록", "default_exception": "지표별 기본 정책", "provider": "공급처 기록", "default": "공급처 기본 정책"}[src],
                "basis": (row or {}).get("basis"), "url": (row or {}).get("url"), "checked_on": (row or {}).get("checked_on"), "permitted": permitted}

    def terms_allow(self, pid: str, item: str, dataset: str | None = None) -> bool:
        """신규 자동 수집·외부 AI 전달 등 활성화 전에 부른다. '허용'일 때만 True(데이터별 예외가 있으면 예외 우선).
        장기 데이터 저장·자동 수집은 '조건부 허용' + 제한 사항 기록도 True(STOCK-06, R.TERMS_CONDITIONAL_OK)."""
        return bool(self.terms_effective(pid, item, dataset)["permitted"])

    def set_terms(self, pid: str, changes: list[Mapping[str, Any]], by: str | None) -> dict[str, Any]:
        rows = self.validate_terms(pid, changes)
        self.write_terms(rows, by)
        return self.terms(pid)

    def validate_terms(self, pid: str, changes: list[Mapping[str, Any]], *, max_changes: int = 50) -> list[dict[str, Any]]:
        """이용조건 변경 검사(쓰기 없음). 일괄 적용 미리보기도 같은 검사를 거친다."""
        if pid not in R.BY_ID:
            raise KeyError(pid)
        if not self.has_tables:
            raise ValueError("이용조건 표가 없습니다(마이그레이션 005 전)")
        if not isinstance(changes, list) or not changes or len(changes) > max_changes:
            raise ValueError(f"changes(1~{max_changes}개 목록)가 필요합니다")
        ds_ids = {d.id for d in R.DATASETS.get(pid, [])}
        rows = []
        for c in changes:
            if not isinstance(c, Mapping):
                raise ValueError("항목 형식 오류")
            item, st = c.get("item"), c.get("status")
            ds = str(c.get("dataset") or "")
            if item not in R.TERMS_KEYS:
                raise ValueError(f"알 수 없는 이용조건 항목: {item}")
            if st not in R.TERMS_STATUS:
                raise ValueError("상태는 " + ", ".join(R.TERMS_STATUS) + " 중 하나")
            if ds and ds not in ds_ids:
                raise ValueError(f"이 공급처에 없는 데이터 항목: {ds}")
            url = str(c.get("url") or "").strip() or None
            if url and not (url.startswith("https://") or url.startswith("http://")):
                raise ValueError("공식 약관 URL 은 http(s) 주소")
            day = str(c.get("checked_on") or "").strip() or None
            if day and not (len(day) == 10 and day[4] == "-" and day[7] == "-"):
                raise ValueError("확인일은 YYYY-MM-DD")
            basis = str(c.get("basis") or "").strip()[:500] or None
            note = str(c.get("note") or "").strip()[:500] or None
            restriction = str(c.get("restriction") or "").strip()[:500] or None
            if st in ("allowed", "conditional", "forbidden") and not url and (not basis or basis.startswith(PP.PLACEHOLDER)):
                raise ValueError("허용·조건부 허용·금지로 바꿀 때는 확인 근거나 약관 URL 을 함께 적어야 합니다")
            if st == "conditional" and item in R.TERMS_CONDITIONAL_OK and not restriction:
                raise ValueError("장기 데이터 저장·자동 수집을 '조건부 허용'으로 둘 때는 제한 사항(지켜야 할 조건)을 적어야 합니다")
            if pid == "yahoo" and item in ("external_ai", "public") and st not in ("policy_block", "forbidden"):
                raise ValueError("야후 원본 외부 공개·외부 AI 전달 제한은 사용자 결정(D-029)으로 유지합니다")
            if pid == "yahoo" and item == "auto_collect" and st in ("allowed", "conditional"):
                raise ValueError("야후 신규 자동 수집은 허용하지 않습니다(STOCK-06 지시: 야후에 새로 외부 호출하지 않음)")
            series_id = str(c.get("series_id") or "").strip()[:64] or None
            source_ref = str(c.get("source_ref") or "").strip()[:100] or None
            rows.append({"provider": pid, "dataset": ds, "item": item, "status": st, "url": url, "checked_on": day, "basis": basis, "note": note,
                         "restriction": restriction, "series_id": series_id, "source_ref": source_ref})
        return rows

    def write_terms(self, rows: list[dict[str, Any]], by: str | None) -> int:
        """검사를 마친 변경을 이력 표에 추가(이전 값은 지우지 않음). 제한 사항·적용 지표는 같은 id 로 provider_terms_detail 에."""
        now = int(self.wall())
        detail = self._has_detail()
        with self.db.tx():
            for r in rows:
                vals = (r["provider"], r["dataset"], r["item"], r["status"], r["url"], r["checked_on"], r["basis"], r["note"], now, "admin" if by else None)
                sql = "INSERT INTO provider_terms (provider, dataset, item, status, url, checked_on, basis, note, updated_at, updated_by) VALUES (?,?,?,?,?,?,?,?,?,?)"
                if detail and (r.get("restriction") or r.get("series_id") or r.get("source_ref")):
                    tid = self.db.insert_id(sql, vals, "id")
                    self.db.execute("INSERT INTO provider_terms_detail (terms_id, restriction, series_id, source_ref, updated_at) VALUES (?,?,?,?,?)",
                                    (tid, r.get("restriction"), r.get("series_id"), r.get("source_ref"), now))
                else:
                    self.db.execute(sql, vals)
        return len(rows)


def read_toss_status(path: str) -> dict[str, Any] | None:
    """토스 워커가 toss.db 에 남긴 상태(읽기 전용으로 열고, 파일이 없으면 만들지 않는다)."""
    import os
    import sqlite3

    if not path or not os.path.exists(path):
        return None
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2.0)
        try:
            row = con.execute("SELECT v FROM toss_meta WHERE k='toss_status'").fetchone()
        finally:
            con.close()
        return json.loads(row[0]) if row and row[0] else None
    except Exception:  # noqa: BLE001 - 표 없음·잠김: 기록 없음으로
        return None
