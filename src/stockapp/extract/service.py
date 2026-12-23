"""데이터 추출 검증 서비스(STOCK-05). 웹 프로세스 안에 하나.

원칙
- 화면을 열거나 조건을 바꾸는 것만으로 외부 공급처를 부르지 않는다. catalog()·plan() 은 외부 호출 0회.
- 외부 호출은 관리자가 실행 버튼을 눌렀을 때(start)만, 허용 목록 경로만, 공급처별 1개씩(동시 요청 제한)·호출 간격·호출 상한·중지.
- 한 항목 실패(미등록·미지원 포함)가 다른 항목을 멈추지 않는다. 이미 끝난 항목은 중지해도 남는다.
- 시세 원본 값은 메모리(최근 실행 몇 개)에만 두고 버린다. 운영 DB 에는 메타데이터(extract_check)만, NAS 에는 CLI 로만 보낸다.
- 표본 조회로 본 가장 오래된 날짜를 '실제 최초 제공일'로 단정하지 않는다. 전체 과거를 내려받아 탐색하지 않는다.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Callable

from stockp0.secrets import REDACTOR

from .. import mdcatalog
from .. import provider_policy as PP
from .. import provider_registry as PR
from ..timeutil import KST, kst
from . import allowlist as AL
from . import compare as CMP
from . import quality as Q
from . import readiness as RD
from . import verify_state as VS
from .adapters import ADAPTERS, Ctx, EcosAdapter, FredAdapter
from .model import CAP, ERROR_TYPE, FAILED, STATUS, SUCCESS, ExtractError, Fetch
from .sources import (GROUPS, Source, all_sources, canonical, datago_listed_source, ecos_candidate, fred_candidate, kis_index_candidate,
                      preference, series_list)

PERIODS = {"5d": ("최근 5거래일", 5, 10), "20d": ("최근 20거래일", 20, 32), "60d": ("최근 60거래일", 60, 92), "1y": ("최근 1년", 250, 366),
           "custom": ("사용자 지정", None, None)}
MODES = {"stored": "저장된 데이터 조회", "external": "외부 공급처 추출 검증", "range": "과거 조회 가능 범위 탐색", "compare": "공급처 간 비교"}
MAX_ITEMS = 120              # 한 번에 고를 수 있는 항목
MAX_JOB_CALLS = 150          # 한 실행의 외부 호출 총 상한
MAX_CUSTOM_DAYS = 366 * 3    # 사용자 지정 기간 최대(외부 추출)
ROWS_KEEP = 3000             # 항목당 메모리에 두는 행 수(최근 쪽)
JOBS_KEEP = 5
FRESH_S = 30 * 86400         # 이보다 오래된 수신 성공은 '최근 검증'으로 세지 않음
PROBES = [("최근", 0), ("1년 전", 1), ("3년 전", 3), ("5년 전", 5), ("10년 전", 10), ("15년 전", 15), ("20년 전", 20), ("2000년 전후", None)]
PROBE_WINDOW = {"D": 10, "W": 21, "M": 70, "Q": 200, "A": 400}
# STOCK-05A 5절: 시장 유사도 검증 대상 위기 구간(구간 중심일 — 앞뒤 PROBE_WINDOW 를 함께 조회)
CRISIS_PROBES = [("2008 금융위기", date(2008, 10, 15)), ("2011 유럽 재정위기", date(2011, 8, 10)), ("2015 중국 증시 급락", date(2015, 8, 24)),
                 ("2018 미중 무역분쟁", date(2018, 10, 15)), ("2020 코로나19", date(2020, 3, 16))]
PROBE_SETS = {"default": "최근~2000년 표본", "crisis": "위기 구간 5개", "all": "표본 + 위기 구간"}
EMPTY_STOP = 2               # 오래된 쪽으로 연속 '자료 없음' 이 이만큼이면 나머지 표본은 생략(추가 확인 필요)


class Busy(Exception):
    pass


def _now_date(wall: Callable[[], float]) -> date:
    return datetime.fromtimestamp(wall(), KST).date()


class Job:
    def __init__(self, jid: str, req: dict[str, Any], plan: list[dict[str, Any]], by: str | None, now: int) -> None:
        self.id, self.req, self.plan, self.by = jid, req, plan, by
        self.created = now
        self.finished: int | None = None
        self.state = "running"
        self.stop = threading.Event()
        self.items: dict[str, dict[str, Any]] = {p["key"]: {**p, "status": "pending", "status_label": STATUS["pending"]} for p in plan}
        self.rows: dict[str, list[dict[str, Any]]] = {}
        self.compare: list[dict[str, Any]] = []
        self.calls = 0
        self.lock = threading.Lock()
        self.budget: AL.Budget | None = None

    def view(self, *, rows: bool = False) -> dict[str, Any]:
        with self.lock:
            items = [dict(v) for v in self.items.values()]
        done = sum(1 for i in items if i["status"] not in ("pending", "running"))
        return {"id": self.id, "state": self.state, "state_label": {"running": "진행 중", "done": "완료", "stopped": "중지됨"}.get(self.state, self.state),
                "created_kst": kst(self.created), "finished_kst": kst(self.finished) if self.finished else None, "request": self.req,
                "mode_label": MODES.get(self.req.get("mode"), ""), "progress": {"done": done, "total": len(items)},
                "calls": dict(self.budget.used) if self.budget else {}, "items": items, "compare": self.compare if rows else
                [{k: v for k, v in c.items() if k != "rows"} for c in self.compare]}


class ExtractService:
    def __init__(self, *, db: Any, hub: Any, macro_svc: Any, keys: Any, yahoo_store: Any = None, quotes_path: str | None = None,
                 md_svc: Any = None, transport: Any = None, external_allowed: Callable[[], tuple[bool, str]] | None = None,
                 collector: Callable[[], dict[str, Any]] | None = None, toss_status: Callable[[], dict[str, Any] | None] | None = None,
                 mode: str = "synthetic", wall: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
                 enabled: bool = True) -> None:
        self.db, self.hub, self.macro, self.keys = db, hub, macro_svc, keys
        self.yahoo, self.quotes_path, self.md = yahoo_store, quotes_path, md_svc
        self.tr = transport
        self.external_allowed = external_allowed or (lambda: (False, "외부 호출 차단"))
        self.collector = collector or (lambda: {})
        self.toss_status = toss_status or (lambda: None)
        self.mode = mode
        self.wall, self.sleep = wall, sleep
        self.enabled = enabled
        self.jobs: dict[str, Job] = {}
        self._run_lock = threading.Lock()
        self._sources: dict[str, Source] = {s.key: s for s in all_sources()}
        self.has_table = self._probe()

    # ------------------------------------------------------------ 기본
    def _probe(self) -> bool:
        try:
            self.db.scalar("SELECT COUNT(*) FROM extract_check WHERE id < 0")
            return True
        except Exception:  # noqa: BLE001 - 006 마이그레이션 전: 이력 없이 동작
            return False

    def _cred(self, pid: str) -> dict[str, Any]:
        """공급처 인증정보 상태(provider_hub 와 같은 계산)."""
        try:
            row = next((r for r in self.hub.rows() if r["id"] == pid), None)
        except Exception:  # noqa: BLE001
            row = None
        if row is None:
            return {"registered": False, "label": "미확인"}
        return {"registered": bool(row.get("registered")) or row.get("cred_state") == "인증키 불필요", "label": row.get("cred_state")}

    def _key(self, pid: str, env_name: str) -> str:
        try:
            return str(self.keys.resolve(pid).values.get(env_name, "") or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    def _ident(self, pid: str) -> tuple[str | None, int | None, str | None]:
        try:
            r = self.keys.resolve(pid)
            return r.source, r.revision, r.server
        except Exception:  # noqa: BLE001
            return None, None, None

    def _nas_read(self, fn: Callable[..., Any]) -> Any:
        if self.md is None:
            raise ExtractError("nas_failed", "NAS 기능 없음")
        from ..mdnas import NasUnavailable

        try:
            return self.md.read(fn)
        except NasUnavailable as e:
            raise ExtractError("nas_failed", f"NAS {e.kind}: {REDACTOR.text(str(e))[:160]}") from None

    def source(self, key: str) -> Source:
        s = self._sources.get(key)
        if s is None:
            if key.startswith("~FRED:"):
                code = key.split("|", 1)[0][len("~FRED:"):]
                AL.check_code("fred", code)
                return fred_candidate(code)
            if key.startswith("~KISIDX:"):
                code = key.split("|", 1)[0][len("~KISIDX:"):]
                AL.check_code("kis_upjong", code)
                return kis_index_candidate(code)
            raise ValueError(f"알 수 없는 추출 대상: {key[:60]}")
        return s

    # ------------------------------------------------------------ 최근 결과(운영 DB 메타데이터)
    def latest(self) -> dict[tuple[str, str], dict[str, Any]]:
        if not self.has_table:
            return {}
        rows = self.db.query("SELECT e.* FROM extract_check e JOIN (SELECT series_id, provider_id, mode, MAX(id) AS m FROM extract_check "
                             "GROUP BY series_id, provider_id, mode) x ON e.id=x.m")
        out: dict[tuple[str, str], dict[str, Any]] = {}
        for r in rows:
            k = (r["series_id"], r["provider_id"])
            cur = out.setdefault(k, {})
            cur[r["mode"]] = self._hist_row(r)
        return out

    def _hist_row(self, r: dict[str, Any]) -> dict[str, Any]:
        def j(s: Any) -> Any:
            try:
                return json.loads(s) if s else None
            except ValueError:
                return None
        return {"id": r["id"], "job_id": r["job_id"], "series_id": r["series_id"], "provider_id": r["provider_id"], "provider_code": r["provider_code"],
                "mode": r["mode"], "status": r["status"], "status_label": STATUS.get(r["status"], r["status"]), "error_type": r["error_type"],
                "req_from": r["req_from"], "req_to": r["req_to"], "got_from": r["got_from"], "got_to": r["got_to"], "n_rows": r["n_rows"],
                "range": j(r["range_json"]), "unit_state": r["unit_state"], "quality": j(r["quality_json"]), "duration_ms": r["duration_ms"],
                "calls": r["calls"], "checked_at": r["checked_at"], "checked_kst": kst(int(r["checked_at"])), "nas_state": r["nas_state"],
                "nas_kst": kst(int(r["nas_at"])) if r.get("nas_at") else None, "nas_error": r.get("nas_error"),
                "stale": (r["source"], r["revision"], r["server"]) != self._ident(r["provider_id"]) if r["source"] is not None else False}

    def history(self, limit: int = 100, series_id: str | None = None) -> list[dict[str, Any]]:
        if not self.has_table:
            return []
        q, a = "SELECT * FROM extract_check", []
        if series_id:
            q += " WHERE series_id=?"
            a.append(series_id)
        return [self._hist_row(r) for r in self.db.query(q + " ORDER BY id DESC LIMIT ?", (*a, max(1, min(int(limit), 500))))]

    # ------------------------------------------------------------ 검증 상태(STOCK-05A): 마지막 성공·최근 시도 분리
    def verify_index(self) -> dict[tuple[str, str], dict[str, Any]]:
        """운영 DB 검증 이력 전체(메타데이터) → 공급처 연결별 상태. 후보 ID(~ECOS:…)는 지금 등록된 표준 ID 로 이어 붙인다."""
        if not self.has_table:
            return {}
        try:
            rows = self.db.query("SELECT id, series_id, provider_id, provider_code, mode, status, error_type, got_from, got_to, n_rows, checked_at "
                                 "FROM extract_check ORDER BY id DESC LIMIT 20000")
        except Exception:  # noqa: BLE001
            return {}
        by: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for r in rows:
            sid = canonical(r["series_id"], r["provider_id"], r.get("provider_code"))
            by.setdefault((sid, r["provider_id"]), []).append(dict(r))
        return {k: VS.fold(v) for k, v in by.items()}

    @staticmethod
    def static_state(src: dict[str, Any] | Source, cred_registered: bool, holding: dict[str, Any] | None) -> str:
        """검증 기록이 없을 때 정의만으로 정하는 상태(호출하지 않음)."""
        cap = src["cap"] if isinstance(src, dict) else src.cap
        if cap in ("needs_check", "not_supported"):
            return "needs_impl"
        if cap == "worker_needed":
            return "worker_needed"
        if cap == "unconfirmed":
            return "unconfirmed"
        if cap == "stored":
            return "stored" if holding and holding.get("last") else "not_checked"
        if not cred_registered:
            return "no_cred"
        return "not_checked"

    # ------------------------------------------------------------ 보유 자료(외부 호출·NAS 없음)
    def _ctx_local(self) -> Ctx:
        return Ctx(budget=AL.Budget({}, {}), transport=None, today=_now_date(self.wall), external_ok=False, db=self.db,
                   yahoo_store=self.yahoo, quotes_path=self.quotes_path, use_nas=False)

    def holdings(self, max_age_s: float = 60.0) -> dict[str, dict[str, Any]]:
        """저장 자료 보유 범위(로컬 DB만, NAS·외부 호출 없음). 화면을 여러 번 열어도 부담이 없게 짧게 캐시."""
        c = getattr(self, "_hold_cache", None)
        if c and self.wall() - c[0] <= max_age_s:
            return c[1]
        out = self._holdings()
        self._hold_cache = (self.wall(), out)
        return out

    def _holdings(self) -> dict[str, dict[str, Any]]:
        ctx = self._ctx_local()
        out: dict[str, dict[str, Any]] = {}
        for s in self._sources.values():
            if s.cap != "stored":
                continue
            try:
                r = ADAPTERS[s.provider_id].stored_range(s, ctx)
            except Exception:  # noqa: BLE001
                r = None
            if r:
                out[s.key] = r
        return out

    # ------------------------------------------------------------ 공급처 상태 6가지(15절) — 공급처 화면·시스템 진단과 같은 계산
    def dims_all(self, rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """공급처 화면·시스템 진단이 쓰는 같은 계산(15절 일관성). 추출 검증 표가 없으면 빈 결과."""
        if not self.has_table:
            return {}
        latest, hold = self.latest(), self.holdings()
        return {r["id"]: self.provider_dims(r["id"], r, latest=latest, hold=hold) for r in rows}

    def provider_dims(self, pid: str, row: dict[str, Any] | None = None, *, latest: dict | None = None, hold: dict | None = None) -> dict[str, Any]:
        latest = self.latest() if latest is None else latest
        hold = self.holdings() if hold is None else hold
        now = int(self.wall())
        if row is None:
            row = next((r for r in self.hub.rows() if r["id"] == pid), {}) if self.hub else {}
        ext = [v.get("external") or v.get("compare") for (sid, p), v in latest.items() if p == pid and (v.get("external") or v.get("compare"))]
        ext = [e for e in ext if e]
        ok = [e for e in ext if e["status"] == "ok" and not e["stale"] and now - e["checked_at"] <= FRESH_S]
        bad = [e for e in ext if e["status"] in FAILED and not e["stale"]]
        last = max(ext, key=lambda e: e["checked_at"]) if ext else None
        if ADAPTERS.get(pid) and not ADAPTERS[pid].external:
            recv = {"state": "해당 없음", "detail": "웹이 이 공급처를 직접 부르지 않음(워커 기록·저장 자료로 판단)"}
        elif ok:
            recv = {"state": "실제 수신 확인", "detail": f"최근 {len(ok)}개 항목 수신 성공(마지막 {kst(max(e['checked_at'] for e in ok))})"}
        elif bad:
            recv = {"state": "최근 검증 실패", "detail": f"{len(bad)}개 항목 실패 · {bad[0].get('error_type') or ''}"}
        elif last:
            recv = {"state": "미확인", "detail": f"마지막 실행 {last['status_label']}"}
        else:
            recv = {"state": "미확인", "detail": "추출 검증 기록 없음"}
        mine = {k: v for k, v in hold.items() if k.split("|")[1] == pid}
        held_last = max((v.get("last") or "" for v in mine.values()), default="") or None
        if pid == "yahoo":
            rows = sum(int(v.get("rows") or 0) for v in mine.values())
            holding = {"state": "보유" if rows else "없음", "detail": f"yahoo.db {rows:,}행" if rows else "저장 자료 없음"}
        elif mine:
            holding = {"state": "보유" if held_last else "없음", "detail": " / ".join(
                f"{k.split('|')[0]} {v.get('first') or '확인 불가'}~{v['last']}" if v.get("last") else f"{k.split('|')[0]} 저장 자료 없음"
                for k, v in mine.items())}
        else:
            holding = {"state": "해당 없음", "detail": "이 공급처 자료를 보관하지 않음(외부 추출 검증만)"}
        if held_last:
            lag = (_now_date(self.wall) - date.fromisoformat(held_last)).days
            fresh = {"state": "최신" if lag <= 4 else "지연", "detail": f"마지막 기준일 {held_last}({lag}일 전)"}
        else:
            fresh = {"state": "해당 없음" if holding["state"] == "해당 없음" else "확인 불가", "detail": ""}
        worker = self._worker_state(pid)
        return {"cred": {"state": row.get("cred_state") or "미확인", "detail": row.get("cred_detail") or ""},
                "conn_test": {"state": row.get("verdict_label") or "미확인", "detail": (row.get("checked_kst") or "기록 없음")},
                "reception": recv, "holding": holding, "freshness": fresh, "worker": worker,
                "rule": "여섯 상태는 서로 독립. 저장된 자료가 있다는 사실만으로 연결 성공으로 보지 않음. 워커 휴지 시간은 장애로 보지 않음"}

    def _worker_state(self, pid: str) -> dict[str, Any]:
        if pid == "kiwoom":
            c = self.collector() or {}
            st = c.get("state")
            if st in (None, "not_started"):
                return {"state": "기록 없음", "detail": "수집기 상태 기록 없음"}
            if st == "synthetic":
                return {"state": "해당 없음", "detail": "합성 모드"}
            if not c.get("alive"):
                return {"state": "응답 없음", "detail": f"마지막 신호 {c.get('heartbeat_age_s')}초 전"}
            if st in ("idle", "waiting", "closed", "sleeping"):
                return {"state": "휴지 시간(정상)", "detail": f"수집기 {st} — 장 시간 밖 대기"}
            return {"state": "동작 중", "detail": f"수집기 {st}, 신호 {c.get('heartbeat_age_s')}초 전"}
        if pid == "toss":
            t = self.toss_status()
            if not t:
                return {"state": "기록 없음", "detail": "토스 워커 기록 없음(합성 모드이거나 다른 볼륨)"}
            age = int(self.wall()) - int(t.get("updated_at") or 0)
            st = t.get("state")
            if age > 900 and st != "stopped":
                return {"state": "응답 없음", "detail": f"상태 기록 {age // 60}분 전({st})"}
            if st == "idle":
                return {"state": "휴지 시간(정상)", "detail": "토스 워커 idle — 백필 쉬는 시간·장 시간 밖(장애 아님)"}
            return {"state": "동작 중" if st != "stopped" else "중지", "detail": f"토스 워커 {st}"}
        if pid in ("kis",):
            return {"state": "해당 없음", "detail": "웹 조회 전용(당일 분봉 보완은 수집기 안)"}
        return {"state": "해당 없음", "detail": "수집기 없음(버튼 조회만)"}

    # ------------------------------------------------------------ 화면 정의(외부 호출 0)
    def catalog(self) -> dict[str, Any]:
        latest = self.latest()
        hold = self.holdings()
        rows = self.hub.rows() if self.hub else []
        rowmap = {r["id"]: r for r in rows}
        creds = {pid: {"registered": bool(r.get("registered")) or r.get("cred_state") == "인증키 불필요", "label": r.get("cred_state")}
                 for pid, r in rowmap.items()}
        ok_ext, why = self.external_allowed()
        series = series_list()
        now = int(self.wall())
        vidx = self.verify_index()
        summary = {"total": len(series), "received": 0, "stored": 0, "no_cred": 0, "unconfirmed": 0, "needs_check": 0, "recent_fail": 0}
        for s in series:
            flags = set()
            for src in s["sources"]:
                lt = latest.get((s["series_id"], src["provider_id"])) or {}
                last = max(lt.values(), key=lambda x: x["checked_at"]) if lt else None
                ext = lt.get("external") or lt.get("compare")
                src["latest"] = last
                src["received_recent"] = bool(ext and ext["status"] == "ok" and not ext["stale"] and now - ext["checked_at"] <= FRESH_S)
                src["cred"] = creds.get(src["provider_id"], {"registered": False, "label": "미확인"})
                src["holding"] = hold.get(src["key"])
                v = vidx.get((s["series_id"], src["provider_id"])) or VS.fold([])
                if v["state"] == "not_checked" or (not v["has_success"] and v["last_attempt_status"] not in VS.ATTEMPTED):
                    st = self.static_state(src, src["cred"]["registered"], src["holding"])
                    if v["state"] != "not_checked" and st == "not_checked":
                        st = v["state"]
                    v = {**v, "state": st, "label": VS.LABEL[st], "from_definition": v["attempts"] == 0}
                    v["summary"] = VS.summary_text(v)
                if v["has_success"] and not src["cred"]["registered"] and src["cap"] == "external":
                    v = {**v, "note": "현재 인증정보 미등록 — 이전 실제 수신 성공 기록은 유지"}
                src["verify"] = v
                if src["received_recent"]:
                    flags.add("received")
                if src["cap"] == "stored" and src["holding"] and src["holding"].get("last"):
                    flags.add("stored")
                if last and last["status"] in FAILED and not last["stale"]:
                    flags.add("fail")
                src["state"] = v["label"]
            caps = {x["cap"] for x in s["sources"]}
            if not s["sources"]:
                flags.add("unconfirmed")
            elif caps <= {"needs_check", "worker_needed", "not_supported"}:
                flags.add("needs_check")
            ext_src = [x for x in s["sources"] if x["cap"] == "external"]
            if ext_src and not any(x["cred"]["registered"] for x in ext_src) and "stored" not in flags:
                flags.add("no_cred")
            s["flags"] = sorted(flags)
            s["receivable"] = [x["provider_id"] for x in s["sources"] if x["received_recent"] or (x["cap"] == "stored" and x["holding"] and x["holding"].get("last"))]
            s["candidates"] = [x["provider_id"] for x in s["sources"] if x["provider_id"] not in s["receivable"]]
            pref = [x["provider_id"] for x in s["sources"] if x["cap"] in ("external", "stored")]
            s["primary"] = next((p for p in pref if p in s["receivable"]), pref[0] if pref else None)
            s["secondary"] = [p for p in pref if p != s["primary"]]
            s["primary_basis"] = "실제 수신·보유 확인" if s["primary"] in s["receivable"] else ("후보(수신 미확인)" if s["primary"] else "공급처 미확정")
            summary["received"] += "received" in flags
            summary["stored"] += "stored" in flags
            summary["no_cred"] += "no_cred" in flags
            summary["unconfirmed"] += "unconfirmed" in flags
            summary["needs_check"] += "needs_check" in flags
            summary["recent_fail"] += "fail" in flags
        counts, count_rules = RD.counts(series)
        cands = []
        for code in sorted({k.split("|")[0][len("~FRED:"):] for k in self._sources if k.startswith("~FRED:")}):
            src = fred_candidate(code)
            lt = latest.get((src.series_id, "fred")) or {}
            cands.append({**src.to_dict(), "latest": max(lt.values(), key=lambda x: x["checked_at"]) if lt else None,
                          "cred": creds.get("fred", {"registered": False})})
        ecos_hist = [v for (sid, p), v in latest.items() if sid.startswith("~ECOS:")]
        hl = {k: v for k, v in latest.items()}
        provs = []
        for pid, a in ADAPTERS.items():
            r = rowmap.get(pid, {})
            provs.append({"id": pid, "name": r.get("name") or pid, **a.describe(), "cred": creds.get(pid),
                          "dims": self.provider_dims(pid, r, latest=hl, hold=hold)})
        return {"series": series, "summary": summary, "counts": counts, "count_rules": count_rules, "verify_states": [
                    {"id": k, "label": v[0]} for k, v in VS.STATES.items()], "groups": [{"id": k, "label": v} for k, v in GROUPS.items()],
                "listed_source": datago_listed_source().to_dict(), "summary_rules": {
                    "received": f"최근 실제 수신 성공: 외부 추출 검증이 {FRESH_S // 86400}일 안에 수신 성공(현재 인증정보 기준)한 공급처가 하나 이상",
                    "stored": "기존 DB 조회 가능: 저장 자료(야후·키움 수집기·토스 워커)가 있음 — 연결 성공을 뜻하지 않음",
                    "no_cred": "인증정보 미등록: 외부 추출 공급처의 인증정보가 하나도 없고 저장 자료도 없음",
                    "unconfirmed": "공급처 미확정: 공식 매핑 없음(예: ICE 달러인덱스)",
                    "needs_check": "구현 확인 필요: 매핑은 있으나 코드·시장 구분 미확인 또는 워커 연동 필요",
                    "recent_fail": "최근 실제 호출 실패: 가장 최근 실제 호출이 실패(현재 인증정보 기준). 인증정보 미등록·구현 확인 필요·워커 연동 필요는 실패로 세지 않음"},
                "fred_candidates": cands, "ecos_candidates": ecos_hist, "providers": provs, "allowlist": AL.table(),
                "periods": [{"id": k, "label": v[0]} for k, v in PERIODS.items()],
                "probe_sets": [{"id": k, "label": v} for k, v in PROBE_SETS.items()], "crisis_probes": [{"label": l, "center": c.isoformat()} for l, c in CRISIS_PROBES], "modes": [{"id": k, "label": v} for k, v in MODES.items()],
                "core15": mdcatalog.CORE15, "yahoo9": [s.key for s in self._sources.values() if s.provider_id == "yahoo"],
                "external_allowed": ok_ext, "external_blocked_reason": why, "limits": {"max_items": MAX_ITEMS, "max_job_calls": MAX_JOB_CALLS,
                                                                                       "max_custom_days": MAX_CUSTOM_DAYS, "per_provider": AL.provider_limits()[0],
                                                                                       "min_interval_s": AL.provider_limits()[1]},
                "not_same_series": CMP.NOT_SAME_SERIES, "has_history_table": self.has_table, "nas_configured": bool(self.md and self.md.configured),
                "now_kst": kst(now), "running": next((j.id for j in self.jobs.values() if j.state == "running"), None),
                "jobs": [{"id": j.id, "state": j.state, "created_kst": kst(j.created), "mode": j.req.get("mode"), "items": len(j.items)}
                         for j in sorted(self.jobs.values(), key=lambda x: -x.created)]}

    def candidates(self, cat: dict[str, Any] | None = None, allow: Callable[[str, str, str | None], bool] | None = None) -> dict[str, Any]:
        """장기 수집 후보·NAS 적재 준비 상태(외부 호출·NAS 없음). allow 를 주면 그 이용조건 판정으로 계산(STOCK-06 일괄 적용 미리보기)."""
        cat = cat or self.catalog()

        def _allow(pid: str, item: str, ds: str | None) -> bool:
            try:
                return bool(self.hub.terms_allow(pid, item, ds)) if self.hub else False
            except Exception:  # noqa: BLE001
                return False

        def _reason(pid: str, item: str, ds: str | None) -> str | None:
            try:
                return PP.block_reason(self.hub.terms_effective(pid, item, ds)) if self.hub else None
            except Exception:  # noqa: BLE001
                return None
        out = RD.candidates(cat, allow or _allow, None if allow else _reason)
        out["counts"], out["count_rules"] = cat["counts"], cat["count_rules"]
        out["now_kst"] = cat["now_kst"]
        return out

    @staticmethod
    def _source_state(src: dict[str, Any], last: dict[str, Any] | None) -> str:
        if src["received_recent"]:
            return "실제 수신 검증 완료"
        if src["cap"] == "stored":
            return "기존 DB 조회 가능" if src.get("holding") and src["holding"].get("last") else "저장 자료 없음"
        if src["cap"] in ("needs_check", "worker_needed", "not_supported", "unconfirmed"):
            return CAP[src["cap"]]
        if not src["cred"]["registered"]:
            return "인증정보 미등록"
        if last and last["status"] in FAILED and not last["stale"]:
            return "최근 검증 실패"
        return "수신 미확인(후보)"

    # ------------------------------------------------------------ 실행 계획(외부 호출 0)
    def _period(self, req: dict[str, Any], src: Source, today: date) -> tuple[date, date, str]:
        p = req.get("period") or "20d"
        if p not in PERIODS:
            raise ValueError("기간은 " + ", ".join(PERIODS) + " 중 하나")
        if p == "custom":
            try:
                a, b = date.fromisoformat(str(req.get("from"))), date.fromisoformat(str(req.get("to")))
            except ValueError:
                raise ValueError("사용자 지정 기간은 YYYY-MM-DD 형식의 from·to") from None
            if a > b:
                raise ValueError("시작일이 종료일보다 늦습니다")
            if b > today:
                b = today
            if (b - a).days > MAX_CUSTOM_DAYS and req.get("mode") != "stored":
                raise ValueError(f"외부 추출의 사용자 지정 기간은 최대 {MAX_CUSTOM_DAYS}일(대량 과거 수집은 STOCK-06)")
            return a, b, f"{a}~{b}"
        label, n, cal = PERIODS[p]
        f = src.frequency
        if f in ("M", "Q", "A") and p != "1y":
            months = {"M": 1, "Q": 3, "A": 12}[f] * n
            return today - timedelta(days=int(months * 30.5) + 15), today, f"{label} → 최근 {n}개 {({'M': '월', 'Q': '분기', 'A': '연'})[f]}(통계 주기)"
        if f == "?" and p != "1y":
            return today - timedelta(days=366 * 3), today, f"{label} → 주기 미확인 후보는 최근 3년"
        return today - timedelta(days=cal), today, f"{label}(달력 {cal}일)"

    def _est_calls(self, mode: str, src: Source, a: date, b: date) -> int:
        if src.cap != "external":
            return 0
        if mode == "range":
            n = len(self._probe_list(self._probe_set_req))
            return n + (1 if src.provider_id in ("fred", "ecos") else 0)
        pid = src.provider_id
        days = (b - a).days + 1
        if pid == "kis":
            return 1 + max(1, -(-days // 140))
        if pid == "fred":
            return 2
        return 1

    @staticmethod
    def _probe_list(probe_set: str) -> list[tuple[str, int | None, date | None]]:
        base = [(l, y, None) for l, y in PROBES]
        crisis = [(l, None, c) for l, c in CRISIS_PROBES]
        return {"crisis": crisis, "all": base + crisis}.get(probe_set, base)

    _probe_set_req = "default"

    def plan(self, req: dict[str, Any]) -> dict[str, Any]:
        mode = req.get("mode") or "external"
        if mode not in MODES:
            raise ValueError("조회 방식은 " + ", ".join(MODES) + " 중 하나")
        ps = req.get("probe_set") or "default"
        if ps not in PROBE_SETS:
            raise ValueError("표본 구간은 " + ", ".join(PROBE_SETS) + " 중 하나")
        self._probe_set_req = ps
        keys = req.get("keys") or []
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            raise ValueError("keys 는 문자열 목록")
        extra: list[Source] = []
        for e in req.get("ecos") or []:
            if not isinstance(e, dict):
                raise ValueError("ecos 항목 형식 오류")
            t = AL.check_code("ecos_table", str(e.get("table") or ""))
            i = AL.check_code("ecos_item", str(e.get("item") or ""))
            c = AL.check_code("ecos_cycle", str(e.get("cycle") or "D"))
            extra.append(ecos_candidate(t, i, c, str(e.get("name") or "")[:60]))
        for code in req.get("kis_index") or []:
            extra.append(kis_index_candidate(AL.check_code("kis_upjong", str(code))))
        srcs = [self.source(k) for k in dict.fromkeys(keys)] + extra
        if not srcs:
            raise ValueError("추출할 지표를 하나 이상 고르세요")
        if len(srcs) > MAX_ITEMS:
            raise ValueError(f"한 번에 최대 {MAX_ITEMS}개")
        if mode == "compare":
            cnt: dict[str, int] = {}
            for s in srcs:
                cnt[s.series_id] = cnt.get(s.series_id, 0) + 1
        today = _now_date(self.wall)
        ok_ext, why = self.external_allowed()
        prefer_stored = bool(req.get("prefer_stored", True))
        only_reg = bool(req.get("only_registered", False))
        creds: dict[str, dict[str, Any]] = {}
        out, skipped = [], []
        calls: dict[str, int] = {}
        for s in srcs:
            if s.provider_id not in creds:
                creds[s.provider_id] = self._cred(s.provider_id)
            a, b, plabel = self._period(req, s, today)
            act, reason = "run", ""
            if s.cap in ("needs_check", "worker_needed", "not_supported", "unconfirmed"):
                act, reason = s.cap, s.cap_note
            elif s.cap == "external":
                if mode == "stored":
                    act, reason = "not_supported", "저장 자료 없음 — 이 공급처 자료는 보관하지 않음(외부 추출 검증으로 확인)"
                elif not creds[s.provider_id]["registered"]:
                    act, reason = "no_cred", f"인증정보 {creds[s.provider_id]['label']} — 데이터 공급처 화면에서 등록"
                elif not ok_ext:
                    act, reason = "blocked", why
            elif s.cap == "stored" and mode == "external" and not prefer_stored:
                reason = "외부 추출 경로 없음 — 저장 자료로 확인"
            if act != "run" and only_reg and act == "no_cred":
                skipped.append(s.key)
            est = self._est_calls(mode, s, a, b) if act == "run" else 0
            calls[s.provider_id] = calls.get(s.provider_id, 0) + est
            out.append({"key": s.key, "series_id": s.series_id, "provider_id": s.provider_id, "code": s.code, "name": s.name,
                        "cap": s.cap, "cap_label": CAP.get(s.cap, s.cap), "candidate": s.candidate, "frequency": s.frequency,
                        "from": a.isoformat(), "to": b.isoformat(), "period_label": plabel, "action": act,
                        "action_label": "실행" if act == "run" else STATUS.get(act, act), "reason": reason, "est_calls": est,
                        "reads_nas": bool(req.get("use_nas")) and s.provider_id == "toss"})
        if only_reg:
            out = [o for o in out if o["key"] not in skipped]
        lim, gap = AL.provider_limits()
        warn = [f"{p}: 예상 {n}회 > 상한 {lim.get(p, 0)}회 — 상한을 넘는 항목은 건너뜀" for p, n in calls.items() if n > lim.get(p, 0)]
        total = sum(calls.values())
        if total > MAX_JOB_CALLS:
            warn.append(f"예상 외부 호출 {total}회 > 실행 상한 {MAX_JOB_CALLS}회")
        return {"mode": mode, "mode_label": MODES[mode], "items": out, "skipped_no_cred": skipped, "est_calls": calls, "est_total": total,
                "limits": {p: lim.get(p, 0) for p in calls}, "min_interval_s": {p: gap.get(p) for p in calls}, "warnings": warn,
                "external_allowed": ok_ext, "external_blocked_reason": why,
                "note": "실행 전 계획입니다. 이 화면을 열거나 조건을 바꾸는 것만으로는 외부 공급처를 부르지 않습니다."}

    # ------------------------------------------------------------ 실행
    def start(self, req: dict[str, Any], by: str | None = None) -> dict[str, Any]:
        if not self.enabled:
            raise PermissionError("데이터 추출 검증 기능이 꺼져 있습니다(STOCKAPP_EXTRACT_ENABLED=0)")
        p = self.plan(req)
        if not self._run_lock.acquire(blocking=False):
            raise Busy("다른 추출 검증이 진행 중입니다. 끝나거나 중지한 뒤 다시 실행하세요.")
        try:
            now = int(self.wall())
            job = Job(time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-" + uuid.uuid4().hex[:6], {k: req.get(k) for k in (
                "mode", "period", "from", "to", "prefer_stored", "only_registered", "use_nas", "as_of", "probe_set")} | {"count": len(p["items"])}, p["items"], by, now)
            lim, gap = AL.provider_limits()
            job.budget = AL.Budget(dict(lim), dict(gap), stop=job.stop, sleep=self.sleep)
            self.jobs[job.id] = job
            for old in sorted(self.jobs.values(), key=lambda j: j.created)[:-JOBS_KEEP]:
                if old.state != "running":
                    self.jobs.pop(old.id, None)
        except Exception:
            self._run_lock.release()
            raise
        th = threading.Thread(target=self._run, args=(job,), name=f"extract-{job.id}", daemon=True)
        th.start()
        if req.get("wait"):
            th.join(timeout=float(req.get("wait")) if isinstance(req.get("wait"), (int, float)) else 30.0)
        return job.view()

    def _run(self, job: Job) -> None:
        try:
            by: dict[str, list[dict[str, Any]]] = {}
            for it in job.plan:
                by.setdefault(it["provider_id"], []).append(it)
            sem = threading.Semaphore(4)
            ths = []
            for pid, items in by.items():
                def work(pid=pid, items=items) -> None:
                    with sem:
                        for it in items:
                            self._one(job, it)
                ths.append(threading.Thread(target=work, daemon=True, name=f"extract-{pid}"))
            for t in ths:
                t.start()
            for t in ths:
                t.join()
            if job.req.get("mode") == "compare" or len({i["provider_id"] for i in job.plan}) > 1:
                res = [dict(v) for v in job.items.values()]
                job.compare = CMP.compare_results(res, lambda k: job.rows.get(k, []))
        finally:
            job.state = "stopped" if job.stop.is_set() else "done"
            job.finished = int(self.wall())
            self._run_lock.release()

    def stop(self, jid: str) -> dict[str, Any]:
        job = self.jobs.get(jid)
        if job is None:
            raise KeyError(jid)
        job.stop.set()
        return job.view()

    def retry_failed(self, jid: str, by: str | None = None) -> dict[str, Any]:
        job = self.jobs.get(jid)
        if job is None:
            raise KeyError(jid)
        keys = [k for k, v in job.items.items() if v["status"] in FAILED | {"stopped", "call_limit"}]
        if not keys:
            raise ValueError("다시 검증할 실패 항목이 없습니다")
        req = {k: v for k, v in job.req.items() if k != "count"}
        ecos = [{"table": job.items[k]["code"].split("/")[0], "item": job.items[k]["code"].split("/")[1],
                 "cycle": job.items[k]["series_id"].rsplit(":", 1)[1]} for k in keys if k.startswith("~ECOS:")]
        req.update(keys=[k for k in keys if not k.startswith("~ECOS:")], ecos=ecos)
        return self.start(req, by)

    def _set(self, job: Job, key: str, **kv: Any) -> None:
        with job.lock:
            job.items[key].update(kv)
            if "status" in kv:
                job.items[key]["status_label"] = STATUS.get(kv["status"], kv["status"])

    def _ctx(self, job: Job) -> Ctx:
        ok, why = self.external_allowed()
        return Ctx(budget=job.budget, transport=self.tr, today=_now_date(self.wall), external_ok=ok, external_reason=why, key=self._key,
                   cred=self._cred, macro_svc=self.macro, db=self.db, yahoo_store=self.yahoo, quotes_path=self.quotes_path,
                   nas_read=(lambda fn: self._nas_read(fn)) if (self.md and self.md.configured) else None, use_nas=bool(job.req.get("use_nas")))

    def _one(self, job: Job, it: dict[str, Any]) -> None:
        key = it["key"]
        if job.stop.is_set():
            self._set(job, key, status="stopped", message="중지 요청으로 실행하지 않음")
            return
        if it["action"] != "run":
            self._set(job, key, status=it["action"], message=it["reason"], error_type=ERROR_TYPE.get(it["action"]))
            self._save(job, it, {"status": it["action"], "error_type": ERROR_TYPE.get(it["action"])})
            return
        src = self.source(key) if not key.startswith("~ECOS:") else ecos_candidate(*it["code"].split("/"), it["series_id"].rsplit(":", 1)[1])
        self._set(job, key, status="running")
        t0 = time.monotonic()
        ctx = self._ctx(job)
        a, b = date.fromisoformat(it["from"]), date.fromisoformat(it["to"])
        mode = job.req.get("mode")
        res: dict[str, Any] = {}
        try:
            if mode == "range":
                res = self._range(src, ctx, job)
            else:
                res = self._extract(src, a, b, ctx, job)
        except AL.Stopped:
            res = {"status": "stopped", "message": "중지 요청 — 이 항목은 끝나지 않음"}
        except AL.CallLimit as e:
            res = {"status": "call_limit", "message": str(e)}
        except ExtractError as e:
            res = {"status": e.code, "message": REDACTOR.text(e.message)[:300], "error_type": ERROR_TYPE.get(e.code), "calls": e.calls}
        except Exception as e:  # noqa: BLE001 - 예상 밖 오류도 이 항목만 실패
            res = {"status": "provider_error", "message": f"예상 밖 오류: {type(e).__name__}", "error_type": ERROR_TYPE["provider_error"]}
        res["duration_ms"] = int((time.monotonic() - t0) * 1000)
        self._set(job, key, **res)
        self._save(job, it, res)

    def _calendar(self, src: Source, a: str, b: str, ctx: Ctx) -> tuple[list[str] | None, str]:
        s = mdcatalog.SERIES_BY_ID.get(src.series_id)
        if not s or s.calendar_id != "KRX" or src.frequency != "D":
            return None, "달력 미확인(이 시장의 거래일 달력 미적재)"
        if ctx.use_nas and ctx.nas_read is not None:
            try:
                rows = ctx.nas_read(lambda nas, lim, killer: _q(nas, "SELECT trade_date FROM md_market_calendar WHERE market_id='KRX' AND is_open=1 "
                                                                   "AND trade_date BETWEEN %s AND %s", (a, b), lim, killer))
                cal = [str(r[0])[:10] for r in rows]
                if cal:
                    return cal, "NAS md_market_calendar KRX(토스 일봉 기준 실제 거래일)"
            except ExtractError:
                pass
        try:
            cal = [r["date"] for r in self.db.query("SELECT date FROM trading_days WHERE date BETWEEN ? AND ?", (a, b))]
        except Exception:  # noqa: BLE001
            cal = []
        if cal and min(cal) <= a:
            return cal, "OVH trading_days(최근 보관 기간)"
        return None, "달력 미확인(이 기간 거래일 달력 없음)"

    def _extract(self, src: Source, a: date, b: date, ctx: Ctx, job: Job) -> dict[str, Any]:
        ad = ADAPTERS[src.provider_id]
        if src.cap == "external" and not ctx.external_ok:
            raise ExtractError("blocked", ctx.external_reason)
        kw: dict[str, Any] = {}
        if src.provider_id == "fred" and job.req.get("as_of"):
            kw["as_of"] = str(job.req["as_of"])
        f = ad.fetch(src, a, b, ctx, **kw)
        return self._finish(src, f, a, b, ctx, job)

    def _finish(self, src: Source, f: Fetch, a: date, b: date, ctx: Ctx, job: Job, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        rows = f.rows
        stored = src.cap == "stored"
        status = ("stored_ok" if rows else "stored_empty") if stored else ("ok" if rows else "empty")
        freq = src.frequency
        info = f.meta.get("series_info") or {}
        if freq == "?":
            freq = {"D": "D", "W": "W", "BW": "W", "M": "M", "Q": "Q", "SA": "A", "A": "A"}.get(str(f.meta.get("frequency_short") or ""), "D")
        s = mdcatalog.SERIES_BY_ID.get(src.series_id)
        cal, cal_label = self._calendar(src, rows[0]["date"], rows[-1]["date"], ctx) if rows else (None, "")
        kind = src.kind if src.kind != "unknown_meta" else ("rate" if "Percent" in str(info.get("units") or "") else "stat")
        qc = Q.check(rows, frequency=freq, kind=kind, unit_expected=src.unit or info.get("units"), unit_source=f.unit_source,
                     negative_allowed=bool(s and s.negative_allowed) or src.series_id.startswith("~FRED:T10Y"),
                     req_from=a.isoformat(), req_to=b.isoformat(), calendar=cal, calendar_label=cal_label, raw_order=f.raw_order,
                     today=ctx.today, invalid_dates=int(f.meta.get("invalid_dates") or 0), series_id=src.series_id)
        if f.meta.get("dup_raw"):
            qc["checks"].append(Q._c("dup_raw", "원본 응답의 같은 기준일 반복", Q.WARN, f"{f.meta['dup_raw']}건(마지막 값만 사용)"))
        keep = rows[-ROWS_KEEP:]
        job.rows[src.key] = keep
        last = rows[-1] if rows else None
        prev = rows[-2] if len(rows) >= 2 else None
        chg = (last["value"] - prev["value"]) if last and prev and last.get("value") is not None and prev.get("value") is not None else None
        ust = next((c["state"] for c in qc["checks"] if c["id"] == "unit"), Q.UNK)
        unit_state = "일치" if ust == Q.PASS else "응답 단위 다름" if ust == Q.WARN else "응답에 단위 없음(등록 단위)"
        trend = [r.get("value") for r in rows[-30:]]
        return {"status": status, "n": len(rows), "first": rows[0]["date"] if rows else None, "last": last["date"] if last else None,
                "latest": last.get("value") if last else None, "prev": prev.get("value") if prev else None, "change": chg,
                "change_pct": (chg / prev["value"] * 100) if (chg is not None and prev and prev["value"]) else None, "trend": trend,
                "unit": src.unit or info.get("units"), "unit_source": f.unit_source, "unit_state": unit_state, "kind": kind,
                "calls": f.calls, "pages": f.pages, "has_more": f.has_more, "max_rows_per_call": f.max_rows_per_call, "raw_order": f.raw_order,
                "quality": qc, "notes": f.notes, "meta": {k: v for k, v in f.meta.items() if k not in ("dup_raw",)}, "basis": src.basis,
                "message": "" if rows else ("요청 기간 안 자료 없음(휴장·제공 범위·코드 확인)"), "error_type": None if rows else ERROR_TYPE["stored_empty" if stored else "empty"],
                "req_from": a.isoformat(), "req_to": b.isoformat(), "truncated": len(rows) > ROWS_KEEP, **(extra or {})}

    # ------------------------------------------------------------ 과거 범위 탐색(표본)
    def _range(self, src: Source, ctx: Ctx, job: Job) -> dict[str, Any]:
        ad = ADAPTERS[src.provider_id]
        if src.cap == "stored":
            r = ad.stored_range(src, ctx) or {}
            return {"status": "stored_ok" if r.get("first") else "stored_empty", "range": {
                        "official_start": src.official_start, "oldest_seen": None, "db_first": r.get("first"), "db_last": r.get("last"),
                        "db_where": r.get("where"), "probes": [], "limited": False, "full_history": "전체 이력 수집 안 함(현재 DB 보유 범위만)",
                        "note": "저장 자료의 최초·최종일(외부 요청 없음). 공급처가 제공하는 범위와 다를 수 있음"},
                    "first": r.get("first"), "last": r.get("last"), "n": r.get("rows") or r.get("days"), "calls": 0, "basis": src.basis,
                    "message": "" if r.get("first") else "저장 자료 없음", "kind": src.kind, "unit": src.unit}
        if not ctx.external_ok:
            raise ExtractError("blocked", ctx.external_reason)
        today = ctx.today
        official = src.official_start
        calls = 0
        info: dict[str, Any] = {}
        freq = src.frequency
        official_basis = None
        if src.provider_id == "fred":
            info = FredAdapter().series_info(src.params["series"], ctx)
            calls += 1
            official = info.get("observation_start") or official
            official_basis = "FRED series 정보(observation_start)"
            freq = {"D": "D", "W": "W", "M": "M", "Q": "Q", "A": "A", "SA": "A"}.get(str(info.get("frequency_short") or ""), freq if freq != "?" else "D")
        elif src.provider_id == "ecos" and src.params.get("table"):
            # STOCK-05A: ECOS 항목 목록의 START_TIME 을 공식 시작으로(1회). 실패해도 표본 조회는 계속
            try:
                il = EcosAdapter().item_list(src.params["table"], ctx)
                calls += 1
                hit = next((x for x in il["items"] if x.get("item") == src.params.get("item") and (x.get("cycle") or "") == src.params.get("cycle")), None) \
                    or next((x for x in il["items"] if x.get("item") == src.params.get("item")), None)
                st = str((hit or {}).get("start") or "")
                if st:
                    official = (f"{st[:4]}-{st[4:6]}-{st[6:8]}" if len(st) == 8 else f"{st[:4]}-{st[4:6]}" if len(st) == 6 else st)
                    official_basis = f"ECOS 항목 목록 START_TIME(자료 {hit.get('count') or '?'}건)"
            except ExtractError as e:
                calls += e.calls or 1
        w = PROBE_WINDOW.get(freq, 30)
        probes = []
        empties = 0
        oldest = None
        newest = None
        limited = False
        probe_set = str(job.req.get("probe_set") or "default")
        for label, years, fixed in self._probe_list(probe_set):
            center = fixed if fixed is not None else date(2000, 1, 15) if years is None else (today - timedelta(days=int(365.25 * years)))
            a, b = center - timedelta(days=w), min(today, center + timedelta(days=w))
            off = (official or "")[:10]
            if off and len(off) == 10 and b.isoformat() < off:
                probes.append({"label": label, "from": a.isoformat(), "to": b.isoformat(), "state": "공식 시작 이전(조회 생략)"})
                continue
            if empties >= EMPTY_STOP and fixed is None:
                probes.append({"label": label, "from": a.isoformat(), "to": b.isoformat(), "state": "생략(추가 확인 필요)"})
                limited = True
                continue
            try:
                f = ad.fetch(src, a, b, ctx, **({"with_info": False} if src.provider_id == "fred" else {}))
                calls += f.calls
                got = [r for r in f.rows if r.get("value") is not None]
                if got:
                    empties = 0
                    lo, hi = got[0]["date"], got[-1]["date"]
                    oldest = lo if oldest is None or lo < oldest else oldest
                    newest = hi if newest is None or hi > newest else newest
                    probes.append({"label": label, "from": a.isoformat(), "to": b.isoformat(), "state": "자료 있음", "n": len(got), "first": lo, "last": hi})
                else:
                    empties += 1 if years is not None and years > 0 else 0
                    probes.append({"label": label, "from": a.isoformat(), "to": b.isoformat(), "state": "자료 없음(휴장일만일 수 있음 — 앞뒤 구간 포함 조회)",
                                   "n": 0})
            except ExtractError as e:
                calls += e.calls
                probes.append({"label": label, "from": a.isoformat(), "to": b.isoformat(), "state": STATUS.get(e.code, e.code), "error": e.message[:160]})
                if e.code in ("rate_limited", "auth_failed", "no_cred", "not_allowed"):
                    limited = True
                    for l2, _y2, _f2 in self._probe_list(probe_set)[len(probes):]:
                        probes.append({"label": l2, "state": "요청 제한으로 추가 확인 필요"})
                    break
            except AL.CallLimit:
                limited = True
                probes.append({"label": label, "state": "호출 상한 — 추가 확인 필요"})
                break
        crisis = [p for p in probes if p["label"] in {c[0] for c in CRISIS_PROBES}]
        rng = {"official_start": official, "official_basis": official_basis or ("등록부 공식 문서 기록" if official else "확인 못함"),
               "oldest_seen": oldest, "newest_seen": newest, "db_first": None, "probes": probes, "limited": limited, "frequency": freq,
               "probe_set": probe_set, "crisis": [{"label": p["label"], "state": p["state"], "n": p.get("n")} for p in crisis],
               **range_view(official, oldest, newest, src.provider_id),
               "full_history": "전체 이력 수집 안 함(표본 조회)", "window_days": w,
               "note": "표본으로 확인한 가장 오래된 날짜이며 실제 최초 제공일로 단정하지 않습니다. 휴장일 때문에 하루만 보지 않고 앞뒤 구간을 조회했습니다."}
        ok = oldest is not None
        return {"status": "ok" if ok else "empty", "range": rng, "first": oldest, "last": newest, "n": sum(p.get("n") or 0 for p in probes),
                "calls": calls, "basis": src.basis, "kind": src.kind, "unit": src.unit or info.get("units"), "meta": {"series_info": info} if info else {},
                "message": "" if ok else "표본 구간 모두 자료 없음", "error_type": None if ok else ERROR_TYPE["empty"]}

    # ------------------------------------------------------------ 결과 메타데이터 저장(운영 DB, 원본 값 없음)
    def _save(self, job: Job, it: dict[str, Any], res: dict[str, Any]) -> None:
        if not self.has_table or res.get("status") in ("stopped", "pending", "running"):
            return
        src_, rev, srv = self._ident(it["provider_id"])
        q = res.get("quality") or {}
        qs = {"overall": q.get("overall"), "summary": q.get("summary"), "counts": q.get("counts"),
              "fails": [c["label"] for c in q.get("checks", []) if c["state"] == Q.FAIL],
              "warns": [c["label"] for c in q.get("checks", []) if c["state"] == Q.WARN],
              "max_rows_per_call": res.get("max_rows_per_call"), "has_more": res.get("has_more"), "mode": self.mode} if q else {"mode": self.mode}
        rng = res.get("range")
        try:
            self.db.execute(
                "INSERT INTO extract_check (job_id, series_id, provider_id, provider_code, mode, status, error_type, req_from, req_to, got_from, got_to, "
                "n_rows, range_json, unit_state, quality_json, duration_ms, calls, checked_at, source, revision, server, by_sub) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (job.id, it["series_id"], it["provider_id"], it.get("code"), job.req.get("mode") or "external", res.get("status"), res.get("error_type"),
                 it.get("from"), it.get("to"), res.get("first"), res.get("last"), res.get("n"),
                 json.dumps({k: v for k, v in (rng or {}).items() if k != "probes"} | {"probes": [{k: p.get(k) for k in ("label", "state", "first", "last", "n")}
                                                                                         for p in (rng or {}).get("probes", [])]}, ensure_ascii=False) if rng else None,
                 res.get("unit_state"), json.dumps(qs, ensure_ascii=False), res.get("duration_ms"), res.get("calls"), int(self.wall()),
                 src_, rev, srv, "admin" if job.by else None))
        except Exception:  # noqa: BLE001 - 기록 실패가 실행을 멈추지 않게
            pass

    # ------------------------------------------------------------ 조회
    def job(self, jid: str) -> Job:
        j = self.jobs.get(jid)
        if j is None:
            raise KeyError(jid)
        return j

    def item_detail(self, jid: str, key: str) -> dict[str, Any]:
        j = self.job(jid)
        it = j.items.get(key)
        if it is None:
            raise KeyError(key)
        src = self._sources.get(key)
        s = mdcatalog.SERIES_BY_ID.get(it["series_id"])
        return {"item": dict(it), "rows": j.rows.get(key, []), "series": {"name": s.name_ko, "description": s.purpose, "unit": s.unit, "note": s.note,
                                                                        "price_type": s.price_type, "instrument": s.instrument} if s else None,
                "source": src.to_dict() if src else None, "terms": self._terms_note(it["provider_id"]),
                "compare": [c for c in j.compare if c["series_id"] == it["series_id"]]}

    def _terms_note(self, pid: str) -> dict[str, Any]:
        try:
            t = self.hub.terms(pid)
            items = {i["item"]: i["status_label"] for i in t["items"]}
        except Exception:  # noqa: BLE001
            items = {}
        blocked = items.get("personal_view") in (PR.TERMS_STATUS["forbidden"], PR.TERMS_STATUS["policy_block"])
        return {"personal_view": items.get("personal_view", "미확인"), "public": items.get("public", "미확인"), "external_ai": items.get("external_ai", "미확인"),
                "download_allowed": not blocked,
                "note": "내려받기는 개인 내부 활용 범위(외부 공개·재배포·외부 AI 전송 금지)" + (" — 야후 원본은 D-029 로 외부 공개·외부 AI 전송 금지" if pid == "yahoo" else "")}


def range_view(official: str | None, oldest: str | None, newest: str | None, pid: str) -> dict[str, Any]:
    """실제 확인 기간(표본으로 받은 가장 오래된·최근 날)과 추정 기간(그 밖, 공급처가 줄 것으로 보이나 받지 않은 구간)을 나눈다(STOCK-05A 8절)."""
    confirmed = {"from": oldest, "to": newest} if oldest else None
    if official and oldest and official[:10] < oldest:
        est = {"from": official[:10], "to": oldest, "basis": "공식 시작일 기준 — 표본으로 받지 않은 구간(연속 제공은 STOCK-06 에서 확인)"}
    elif oldest:
        est = {"from": None, "to": oldest, "basis": "공식 시작일 미공개 — 표본 가장 오래된 날보다 앞선 구간은 미확인"}
    else:
        est = None
    return {"confirmed_range": confirmed, "estimated_range": est,
            "range_rule": "확인 기간 = 표본 조회로 실제 받은 날짜 범위. 추정 기간은 받지 않은 구간이라 연속 제공·결측 여부를 단정하지 않음"}


def _q(nas: Any, sql: str, params: tuple, lim: float, killer: Any) -> list[tuple]:
    from ..mdnas import timed_query

    return timed_query(nas, sql, params, limit_s=lim, killer=killer)


def ecos_items(svc: ExtractService, table: str) -> dict[str, Any]:
    """ECOS 통계표 항목 목록(관리자 버튼, 외부 호출 1회). 결과로 통계 코드를 확인한 뒤 후보로 실행한다(코드 하드코딩 안 함)."""
    ok, why = svc.external_allowed()
    if not ok:
        raise PermissionError(why)
    b = AL.Budget({"ecos": 1}, {"ecos": 1.0}, sleep=svc.sleep)
    ctx = Ctx(budget=b, transport=svc.tr, today=_now_date(svc.wall), external_ok=True, key=svc._key)
    return EcosAdapter().item_list(table, ctx)


def ecos_tables(svc: ExtractService, keyword: str) -> dict[str, Any]:
    ok, why = svc.external_allowed()
    if not ok:
        raise PermissionError(why)
    b = AL.Budget({"ecos": 1}, {"ecos": 1.0}, sleep=svc.sleep)
    ctx = Ctx(budget=b, transport=svc.tr, today=_now_date(svc.wall), external_ok=True, key=svc._key)
    return EcosAdapter().table_list(keyword, ctx)


def fred_vintages(svc: ExtractService, code: str) -> dict[str, Any]:
    ok, why = svc.external_allowed()
    if not ok:
        raise PermissionError(why)
    b = AL.Budget({"fred": 1}, {"fred": 0.6}, sleep=svc.sleep)
    ctx = Ctx(budget=b, transport=svc.tr, today=_now_date(svc.wall), external_ok=True, key=svc._key)
    return FredAdapter().vintage_dates(code, ctx)


__all__ = ["ExtractService", "Busy", "PERIODS", "MODES", "PROBE_SETS", "CRISIS_PROBES", "ecos_items", "ecos_tables", "fred_vintages", "preference",
           "range_view"]


# ====================================================================== CLI: 검증 결과 메타데이터 → NAS(웹은 NAS 에 쓰지 않음)
def pending_nas(db: Any, limit: int = 500) -> list[dict[str, Any]]:
    """아직 NAS 로 보내지 않은 검증 결과(메타데이터만). 표가 없으면 빈 목록."""
    try:
        rows = db.query("SELECT * FROM extract_check WHERE nas_state IN ('미전송','전송 실패') ORDER BY id LIMIT ?", (max(1, min(int(limit), 5000)),))
    except Exception:  # noqa: BLE001
        return []
    out = []
    for r in rows:
        def j(s: Any) -> Any:
            try:
                return json.loads(s) if s else None
            except ValueError:
                return None
        out.append({"id": r["id"], "series_id": r["series_id"], "provider_id": r["provider_id"], "mode": r["mode"], "status": r["status"],
                    "status_label": STATUS.get(r["status"], r["status"]), "error_type": r["error_type"], "got_from": r["got_from"], "got_to": r["got_to"],
                    "n_rows": r["n_rows"], "range": j(r["range_json"]), "unit_state": r["unit_state"], "quality": j(r["quality_json"]),
                    "duration_ms": r["duration_ms"], "checked_at": r["checked_at"]})
    return out


def mark_nas(db: Any, ids: list[int], *, ok: bool, error: str | None = None, now: int | None = None) -> None:
    now = int(now or time.time())
    for i in ids:
        db.execute("UPDATE extract_check SET nas_state=?, nas_at=?, nas_error=? WHERE id=?",
                   ("전송 완료" if ok else "전송 실패", now, None if ok else (error or "")[:200], int(i)))


def local_status(db: Any) -> dict[str, Any]:
    try:
        rows = db.query("SELECT nas_state, COUNT(*) AS n FROM extract_check GROUP BY nas_state")
        last = db.scalar("SELECT MAX(checked_at) FROM extract_check")
    except Exception:  # noqa: BLE001
        return {"table": False, "note": "extract_check 표 없음(웹을 한 번 띄우면 006 마이그레이션이 적용됨)"}
    return {"table": True, "by_nas_state": {r["nas_state"]: r["n"] for r in rows}, "last_checked_kst": kst(int(last)) if last else None}
