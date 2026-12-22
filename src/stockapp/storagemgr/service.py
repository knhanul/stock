"""저장공간 관리 서비스(STOCK-08).

- 조회·미리보기는 로컬 파일과 마지막 NAS 확인 결과만 쓴다. NAS 접속은 관리자가 검증·재전송·정리를 실행했을 때만.
- 정리(삭제) 대상은 OVH toss.db 의 토스 1분봉뿐이다. NAS 자료는 지우지 않고, 기존 archive-nas 의 이관·정리는 그대로 둔다.
- 보관기간(정책)은 이 화면의 정리 후보를 고르는 기준이다. 바꿔도 아무것도 자동으로 지우지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import threading
import time
from datetime import datetime
from typing import Any, Callable

from .. import archive, sysdiag
from .. import storage as ST
from ..live import dayprofile
from ..mdnas import safe_error
from ..timeutil import KST
from . import diagnose as D

TBL = D.TABLE
KEEP_OPTIONS = (5, 10, 14, 21, 30)
KEEP_MIN = 5
MAX_DAYS_PER_RUN = 5
QUIET = ("07:30", "20:30")          # 평일 이 시간에는 정리하지 않음(실시간 수집·장후 채우기·16:00 이관과 겹치지 않게)
WORKER_FRESH_S = 900
META_POLICY = "storage.policy"
META_VACUUM = "storage.vacuum."
COUNT_BUDGET_S = 6.0
TREND_MIN_DAYS = 7
TASK_KO = {"verify": "상세 대조", "resend": "다시 보내기", "cleanup": "로컬 정리"}
STATE_KO = {"ok": "일치", "fixable": "불일치(다시 보내면 맞출 수 있음)", "mismatch": "불일치(원인 확인 필요)", "changing": "검증 중 자료 변경", "empty_local": "OVH 에 없음",
            "error": "검증 실패"}
# 보관기간(거래일)이 need 보다 짧을 때 어떻게 되는지. 실제 소스 확인(mdcatalog.LOCAL_DEPENDENCIES 참고)
FEATURES = (
    {"feature": "오늘의 시장·종목 발굴 — 평소 대비 거래량, 20일 고점", "need": 21, "how": "정리할 때 남기는 종목별 일 요약으로 같은 값을 계산(NAS 불필요)", "nas": False},
    {"feature": "추세 백테스트(기법 연구소)", "need": 30, "how": "정리한 날의 분봉은 실행할 때 NAS 에서 읽음. NAS 가 꺼지면 그날은 계산하지 않고 알림", "nas": True},
    {"feature": "과거 분봉 조회(통합 조회)", "need": 30, "how": "정리한 날은 NAS 에서 읽음. NAS 가 꺼지면 못 읽은 기간을 따로 표시", "nas": True},
    {"feature": "오늘의 시장 — 전일 같은 시각 거래대금", "need": 2, "how": "영향 없음(최소 보관 5거래일)", "nas": False},
    {"feature": "과거 재생·종목 실험·일괄 검증·실시간 관찰", "need": 0, "how": "키움 분봉(stockapp.db)을 쓰므로 영향 없음. 키움 분봉 보관기간은 여기서 바꾸지 않음", "nas": False},
    {"feature": "시장 이야기·과거 유사 시장", "need": 0, "how": "NAS 일별 자료와 저장된 결과를 쓰므로 영향 없음", "nas": False},
)


class Conflict(RuntimeError):
    pass


def _j(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)


class StorageManager:
    def __init__(self, *, db: Any, settings: Any, md_saved: Callable[[], dict[str, Any]], nas_open: Callable[[], archive.NasStore] | None,
                 nas_killer: Callable[[], Any] | None = None, tbt_running: Callable[[], bool] = lambda: False, wall: Callable[[], float] = time.time,
                 open_db: Callable[[], Any] | None = None, disk: Callable[[str], Any] = shutil.disk_usage) -> None:
        self.db, self.s, self.md_saved, self.nas_open, self.nas_killer = db, settings, md_saved, nas_open, nas_killer
        self.tbt_running, self.wall, self.disk = tbt_running, wall, disk
        self.open_db = open_db
        self.paths = sysdiag.file_paths(settings, db.path if db.backend == "sqlite" else None)
        self.toss = self.paths["toss"]
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ 작은 도구
    def _today(self) -> str:
        return datetime.fromtimestamp(self.wall(), KST).date().isoformat()

    def _ro(self) -> sqlite3.Connection:
        return sqlite3.connect(f"file:{self.toss}?mode=ro", uri=True, timeout=10.0)

    def _purged(self) -> dict[str, dict[str, Any]]:
        if not self.toss or not os.path.exists(self.toss):
            return {}
        con = self._ro()
        try:
            return {r[0]: {"state": r[1], "rows": r[2], "finished_at": r[3]}
                    for r in dayprofile._rows(con, "SELECT date, state, rows, finished_at FROM toss_purged ORDER BY date")}
        finally:
            con.close()

    def _verify_map(self) -> dict[str, dict[str, Any]]:
        out = {}
        for r in self.db.query("SELECT date, state, local_rows, nas_rows, detail_json, verified_at FROM storage_verify WHERE tbl=? ORDER BY date", (TBL,)):
            out[r["date"]] = {**{k: r[k] for k in ("date", "state", "local_rows", "nas_rows", "verified_at")}, **json.loads(r["detail_json"])}
        return out

    def _nas_log(self) -> dict[str, dict[str, Any]] | None:
        ok = self.md_saved().get("last_ok") or {}
        return {x["date"]: x for x in ok["archive_recent_toss"]} if ok.get("archive_recent_toss") is not None else None

    # ------------------------------------------------------------ 보관기간
    def policy(self) -> dict[str, Any]:
        cap = int(self.s.toss_keep_1m_days)
        try:
            v = json.loads(self.db.scalar("SELECT v FROM meta WHERE k=?", (META_POLICY,)) or "{}")
        except ValueError:
            v = {}
        keep = int(v.get("keep_days") or cap)
        return {"keep_days": min(keep, cap), "default_days": cap, "saved": bool(v), "updated_at": v.get("at"), "min_days": KEEP_MIN, "max_days": cap,
                "options": [n for n in KEEP_OPTIONS if n <= cap],
                "note": f"기존 이관 작업(archive-nas)은 서버 설정 toss_keep_1m_days={cap}거래일을 그대로 씁니다. 여기서 고른 기간은 관리자가 직접 실행하는 정리에만 쓰입니다."}

    def set_policy(self, keep: int, by: str | None) -> dict[str, Any]:
        self._check_keep(keep)
        self.db.upsert("meta", ["k", "v"], ["k"], [(META_POLICY, _j({"keep_days": keep, "at": int(self.wall()), "by": by}))])
        return self.policy()

    def _check_keep(self, keep: int) -> None:
        cap = int(self.s.toss_keep_1m_days)
        if not KEEP_MIN <= keep <= cap:
            raise ValueError(f"보관기간은 {KEEP_MIN}~{cap}거래일에서 고르세요(더 길게 두려면 서버 설정 STOCKAPP_TOSS_KEEP_1M_DAYS 를 먼저 늘려야 합니다)")

    def _window(self, held: list[str], purged: dict[str, Any], keep: int) -> list[str]:
        """최근 keep 거래일. 거래일 달력은 실제 자료가 있는 날 ∪ 정리한 날 ∪ trading_days."""
        today = self._today()
        cal = set(held) | set(purged) | {str(r[0]) for r in self.db.rows("SELECT date FROM trading_days")}
        return sorted(d for d in cal if d <= today)[-keep:]

    def _rows(self, dates: list[str], ver: dict[str, Any], log: dict[str, Any] | None) -> dict[str, tuple[int | None, str]]:
        """날짜별 OVH 행수: 상세 대조 실측 → 이관 기록 → 직접 세기(시간 제한) → 미확인."""
        out: dict[str, tuple[int | None, str]] = {}
        todo = []
        for d in dates:
            if ver.get(d, {}).get("local_rows"):
                out[d] = (ver[d]["local_rows"], "상세 대조")
            elif log and log.get(d, {}).get("status") == "verified" and log[d].get("rows"):
                out[d] = (log[d]["rows"], "이관 기록")
            else:
                todo.append(d)
        if todo:
            t0, con = time.monotonic(), self._ro()
            try:
                for d in todo:
                    out[d] = (None, "미확인") if time.monotonic() - t0 > COUNT_BUDGET_S else \
                        (int(con.execute(f"SELECT COUNT(*) FROM {TBL} WHERE date=?", (d,)).fetchone()[0]), "직접 셈")
            finally:
                con.close()
        return out

    def preview(self, keep: int | None = None) -> dict[str, Any]:
        """보관기간을 keep 거래일로 하면 무엇을 정리할 수 있는지. 아무것도 바꾸지 않고 NAS 에도 접속하지 않는다."""
        keep = int(keep or self.policy()["keep_days"])
        self._check_keep(keep)
        held = ST.date_list(self.toss, TBL)["dates"] if self.toss else []
        purged, ver, log = self._purged(), self._verify_map(), self._nas_log()
        win = self._window(held, purged, keep)
        first = win[0] if win else self._today()
        old = [d for d in held if d < first]
        rows = self._rows(held, ver, log)
        known = [n for n, _ in rows.values() if n is not None]
        used = ST.sqlite_usage(self.toss)
        total = sum(known) if len(known) == len(held) else None
        per_row = (used.get("used_page_bytes") or 0) / total if total else None
        cand, blocked = [], []
        for d in old:
            n, basis = rows[d]
            v, lg = ver.get(d), (log or {}).get(d)
            item = {"date": d, "rows": n, "rows_basis": basis, "est_bytes": int(n * per_row) if n and per_row else None,
                    "verified_at": v["verified_at"] if v else None, "nas_status": lg["status"] if lg else None}
            why = None
            if purged.get(d, {}).get("state") == "deleting":
                item["resume"] = True       # 앞선 정리가 중간에 멈춘 날: 남은 행을 다시 대조한 뒤 이어서
            elif v and v["state"] != "ok":
                why = STATE_KO.get(v["state"], v["state"])
            elif not v and log is None:
                why = "NAS 이관 여부 미확인(NAS 상태 확인 필요)"
            elif not v and not lg:
                why = "NAS 이관 기록 없음"
            elif not v and lg["status"] != "verified":
                why = "이관 대조 불일치 기록 — 상세 대조가 필요함"
            if why:
                blocked.append({**item, "reason": why})
            else:
                item["ready"] = bool(v)     # 상세 대조까지 끝났는지(정리할 때 어차피 다시 대조)
                cand.append(item)
        est = sum(x["est_bytes"] or 0 for x in cand) if per_row else None
        free = used.get("reusable_bytes") or 0
        n_cand = [x["rows"] for x in cand]
        out = {
            "keep_days": keep, "window_from": first, "held_days": len(held), "held_from": held[0] if held else None, "held_to": held[-1] if held else None,
            "current_rows": total, "current_rows_note": None if total is not None else "일부 날짜는 시간 제한으로 세지 못함",
            "candidate_rows": sum(n_cand) if None not in n_cand else None, "candidates": cand, "blocked": blocked,
            "logical_bytes": est,
            "os_reclaim_now": 0, "os_reclaim_after_vacuum": (est + free) if est is not None else None,
            "os_note": "행을 지워도 파일 크기는 바로 줄지 않습니다. 비워진 자리는 새 분봉이 다시 씁니다. 디스크로 돌려받으려면 별도 유지보수(VACUUM)가 필요합니다.",
            "features": [{**f, "affected": keep < f["need"]} for f in FEATURES],
            "nas_required": {"dates": [x["date"] for x in cand], "note": "정리한 날의 분봉은 NAS toss_bars_1m 이 유일한 원본이 됩니다. NAS 자료는 이 화면에서 지우지 않습니다."},
            "max_days_per_run": MAX_DAYS_PER_RUN, "basis": "용량은 '사용 중인 파일 공간 ÷ 전체 행수 × 대상 행수' 추정"}
        out["token"] = self._token(keep, [x["date"] for x in cand])
        return out

    def _token(self, keep: int, dates: list[str]) -> str:
        v = self.db.rows("SELECT date, state, verified_at FROM storage_verify WHERE tbl=? ORDER BY date", (TBL,))
        return hashlib.sha256(_j([keep, dates, [list(x) for x in v]]).encode()).hexdigest()[:16]

    # ------------------------------------------------------------ 실행 조건
    def _archive_running(self) -> bool:
        from ..jobs import STALE_RUNNING_S

        return bool(self.db.scalar("SELECT COUNT(*) FROM job_runs WHERE job='archive-nas' AND status='running' AND started_at>?",
                                   (int(self.wall()) - STALE_RUNNING_S,)))

    def gates(self) -> list[dict[str, Any]]:
        """정리 실행 조건. 모두 ok 여야 실행할 수 있다(화면 표시와 실행 직전 검사가 같은 함수)."""
        from ..provider_hub import read_toss_status

        now = datetime.fromtimestamp(self.wall(), KST)
        quiet = now.weekday() < 5 and QUIET[0] <= now.strftime("%H:%M") < QUIET[1]
        try:
            ws = read_toss_status(self.toss) or {}
        except Exception:  # noqa: BLE001
            ws = {}
        fresh = self.wall() - int(ws.get("updated_at") or 0) < WORKER_FRESH_S
        g = [
            ("enabled", "정리 기능 켜짐", bool(self.s.storage_cleanup_enabled), "기본값은 꺼짐. 서버 설정 STOCKAPP_STORAGE_CLEANUP_ENABLED=1 이 필요합니다"),
            ("nas", "NAS 연결 설정", self.nas_open is not None, "NAS 접속 정보(NAS_STOCK_DB_*)가 필요합니다"),
            ("worker", "토스 워커가 정리를 지원하는 판", bool(ws.get("cleanup_aware")),
             "토스 워커를 이 판의 이미지로 바꾼 뒤에 쓸 수 있습니다(이전 판은 정리한 날을 다시 받아 옵니다)" + ("" if fresh else ". 최근 워커 기록 없음")),
            ("time", "수집·이관 시간대가 아님", not quiet, f"평일 {QUIET[0]}~{QUIET[1]}(한국 시각)에는 실행하지 않습니다"),
            ("archive", "NAS 이관 작업이 실행 중이 아님", not self._archive_running(), "archive-nas 가 끝난 뒤 다시 시도하세요"),
            ("analysis", "추세 백테스트가 실행 중이 아님", not self.tbt_running(), "분석이 끝난 뒤 다시 시도하세요"),
        ]
        return [{"key": k, "label": lb, "ok": ok, "help": h} for k, lb, ok, h in g]

    # ------------------------------------------------------------ 작업(한 번에 하나, 백그라운드)
    def recover(self) -> None:
        """웹 시작 때: 이전 프로세스에서 끝나지 못한 작업 표시."""
        self.db.execute("UPDATE storage_task SET state='interrupted', error='웹 서버가 다시 시작되어 중단됨', finished_at=? WHERE state='running'", (int(self.wall()),))
        self.db.execute("UPDATE storage_cleanup SET state='interrupted', note='중단됨: 미리보기를 다시 하면 남은 행부터 이어서 정리할 수 있음', finished_at=? "
                        "WHERE state='running'", (int(self.wall()),))

    def tasks(self, limit: int = 20) -> list[dict[str, Any]]:
        out = []
        for r in self.db.query("SELECT id, kind, state, params_json, progress, result_json, error, created_at, finished_at FROM storage_task ORDER BY id DESC LIMIT ?",
                               (limit,)):
            r["kind_ko"] = TASK_KO.get(r["kind"], r["kind"])
            r["params"], r["result"] = json.loads(r.pop("params_json")), json.loads(r.pop("result_json") or "null")
            out.append(r)
        return out

    def start(self, kind: str, params: dict[str, Any], by: str | None, *, wait: bool = False) -> dict[str, Any]:
        if self.nas_open is None:
            raise Conflict("NAS 접속 정보가 설정되지 않아 실행할 수 없습니다")
        if self._archive_running():
            raise Conflict("NAS 이관 작업(archive-nas)이 실행 중입니다. 끝난 뒤 다시 시도하세요")
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise Conflict("다른 저장공간 작업이 실행 중입니다")
            tid = self.db.insert_id("INSERT INTO storage_task (kind, state, params_json, created_by, created_at) VALUES (?,?,?,?,?)",
                                    (kind, "running", _j(params), by, int(self.wall())), "id")
            self._thread = threading.Thread(target=self._run, args=(tid, kind, params, by), name=f"storage-{tid}", daemon=True)
            self._thread.start()
        if wait:
            self._thread.join()
        return next(t for t in self.tasks() if t["id"] == tid)

    def _run(self, tid: int, kind: str, params: dict[str, Any], by: str | None) -> None:
        db = self.open_db() if self.open_db else self.db      # 화면 연결과 분리
        nas = con = None

        def say(msg: str) -> None:
            db.execute("UPDATE storage_task SET progress=? WHERE id=?", (msg[:200], tid))
        try:
            nas, con = self.nas_open(), self._ro()
            res = {"verify": self._do_verify, "resend": self._do_resend, "cleanup": self._do_cleanup}[kind](db, nas, con, params, say, tid, by)
            db.execute("UPDATE storage_task SET state=?, result_json=?, finished_at=? WHERE id=?", ("done" if res["ok"] else "failed", _j(res), int(self.wall()), tid))
        except Exception as e:  # noqa: BLE001
            if nas is not None:
                nas.rollback()
            db.execute("UPDATE storage_task SET state='failed', error=?, finished_at=? WHERE id=?", (safe_error(e), int(self.wall()), tid))
        finally:
            for c in (con, nas, db if db is not self.db else None):
                if c is not None:
                    c.close()

    def _save_verify(self, db: Any, r: dict[str, Any]) -> None:
        db.upsert("storage_verify", ["tbl", "date", "state", "local_rows", "nas_rows", "detail_json", "verified_at"], ["tbl", "date"],
                  [(TBL, r["date"], r["state"], r["local_rows"], r["nas_rows"], _j({k: r[k] for k in ("counts", "samples", "resend", "bad_symbols", "symbols")}),
                    int(self.wall()))])

    def _compare(self, nas: Any, con: Any, d: str, say: Callable[[str], None], **kw: Any) -> dict[str, Any]:
        r = D.compare_day(D.local_q(con), D.nas_q(nas, float(self.s.md_nas_query_timeout_s) * 6, self.nas_killer), d,
                          on_step=lambda a, b: say(f"{d} 대조 {a}/{b} 종목"), **kw)
        nas.commit()        # 읽기 스냅숏을 놓는다
        return r

    def _dates(self, params: dict[str, Any]) -> list[str]:
        ds = sorted({str(x) for x in params.get("dates") or []})
        if not ds or len(ds) > 10:
            raise ValueError("날짜를 1~10일 고르세요")
        for d in ds:
            datetime.strptime(d, "%Y-%m-%d")
            if d >= self._today():
                raise ValueError("오늘 자료는 수집 중이라 대상이 아닙니다")
        return ds

    def _do_verify(self, db, nas, con, params, say, tid, by) -> dict[str, Any]:
        out = []
        for d in self._dates(params):
            r = self._compare(nas, con, d, say)
            self._save_verify(db, r)
            out.append({"date": d, "state": r["state"], "counts": {k: v for k, v in r["counts"].items() if v}})
        return {"ok": True, "days": out}

    def _do_resend(self, db, nas, con, params, say, tid, by) -> dict[str, Any]:
        """차이 난 종목만 다시 보내고(멱등 UPSERT) 하루 전체를 다시 대조한다. NAS 에만 있는 행은 지우지 않는다."""
        out, cols = [], ["date", "symbol", "t", *D.VAL, "avail"]
        for d in self._dates(params):
            if d in dayprofile.purged_dates(con):
                raise Conflict(f"{d} 은 로컬에서 정리 중인 날이라 다시 보낼 수 없습니다")
            before = self._compare(nas, con, d, say)
            sent = 0
            for i in range(0, len(before["resend"]), 20):
                part = before["resend"][i:i + 20]
                rows = con.execute(f"SELECT {', '.join(cols)} FROM {TBL} WHERE date=? AND symbol IN ({','.join('?' * len(part))})", (d, *part)).fetchall()
                for j in range(0, len(rows), 1000):
                    sent += nas.upsert(TBL, cols, ["date", "symbol", "t"], rows[j:j + 1000])
                nas.commit()
                say(f"{d} 다시 보내기 {min(i + 20, len(before['resend']))}/{len(before['resend'])} 종목")
            r = self._compare(nas, con, d, say) if sent else before
            self._save_verify(db, r)
            if sent:        # 기존 이관 기록에도 결과를 남긴다(archive-nas 와 같은 대조값: 건수·거래량 합·종가 합)
                n, a, b = archive._extra_stats(nas.query, next(t for t in archive.EXTRA_TABLES if t.name == TBL), [d], "%s")[d]
                archive._log_table_day(nas, d, TBL, "verified" if r["state"] == "ok" else "mismatch", (n, a, b),
                                       "" if r["state"] == "ok" else "상세 대조: " + ", ".join(f"{D.KIND_KO[k]} {v}" for k, v in r["counts"].items() if v))
                nas.commit()
            out.append({"date": d, "sent_rows": sent, "sent_symbols": len(before["resend"]), "state": r["state"]})
        return {"ok": all(x["state"] == "ok" for x in out), "days": out}

    # ------------------------------------------------------------ 정리(삭제)
    def request_cleanup(self, *, keep: int, dates: list[str], token: str, confirm: str, by: str | None, wait: bool = False) -> dict[str, Any]:
        p = self.preview(keep)
        bad = [g for g in self.gates() if not g["ok"]]
        if bad:
            raise Conflict("실행할 수 없습니다: " + " / ".join(f"{g['label']} 아님 — {g['help']}" for g in bad))
        if token != p["token"]:
            raise Conflict("미리보기 이후 상태가 바뀌었습니다. 미리보기를 다시 하고 실행하세요")
        ok = {x["date"] for x in p["candidates"]}
        dates = sorted(set(dates))
        if not dates or not set(dates) <= ok:
            raise ValueError("정리할 수 있는 날만 고르세요")
        if len(dates) > MAX_DAYS_PER_RUN:
            raise ValueError(f"한 번에 {MAX_DAYS_PER_RUN}일까지 정리할 수 있습니다")
        if confirm != f"정리 {len(dates)}일":
            raise ValueError(f"확인 문구가 다릅니다. '정리 {len(dates)}일' 을 입력하세요")
        return self.start("cleanup", {"dates": dates, "keep_days": keep, "est": {x["date"]: x["est_bytes"] for x in p["candidates"] if x["date"] in dates}}, by, wait=wait)

    def _do_cleanup(self, db, nas, con, params, say, tid, by) -> dict[str, Any]:
        out = []
        for d in self._dates(params):
            bad = [g["label"] for g in self.gates() if not g["ok"]]
            if bad:
                out.append({"date": d, "state": "stopped", "note": "실행 조건이 바뀌어 멈춤: " + ", ".join(bad)})
                break
            resume = d in dayprofile.purged_dates(con)
            expect: dict[str, tuple] = {}
            only = D.symbols(D.local_q(con), d) if resume else None      # 이어서 할 때는 아직 남은 종목만 대조
            r = self._compare(nas, con, d, say, expect=expect, only=only)
            if not resume:
                self._save_verify(db, r)
            if not (r["state"] == "ok" or (resume and r["state"] == "empty_local")):
                out.append({"date": d, "state": "blocked", "note": "삭제 직전 대조가 일치하지 않음: " + STATE_KO.get(r["state"], r["state"])})
                continue
            cid = db.insert_id("INSERT INTO storage_cleanup (tbl, date, rows, est_bytes, keep_days, state, task_id, done_by, started_at) VALUES (?,?,?,?,?,?,?,?,?)",
                               (TBL, d, 0, (params.get("est") or {}).get(d), params["keep_days"], "running", tid, by, int(self.wall())), "id")
            n, err = self._delete_day(d, expect, r["local_rows"], resume, say)
            db.execute("UPDATE storage_cleanup SET rows=?, state=?, finished_at=?, note=? WHERE id=?", (n, "failed" if err else "done", int(self.wall()), err, cid))
            if err:
                out.append({"date": d, "state": "failed", "rows": n, "note": err})
                break
            nas.execute("UPDATE archive_table_log SET hot_purged_at=%s WHERE date=%s AND tbl=%s", (int(self.wall()), d, TBL))
            nas.commit()
            out.append({"date": d, "state": "done", "rows": n})
        return {"ok": all(x["state"] == "done" for x in out), "days": out, "deleted_rows": sum(x.get("rows", 0) for x in out)}

    def _delete_day(self, d: str, expect: dict[str, tuple], rows: int, resume: bool, say: Callable[[str], None]) -> tuple[int, str | None]:
        """요약·정리 표시를 먼저 남기고, 종목 묶음마다 '대조한 값 그대로인지' 확인하면서 지운다(짧은 트랜잭션)."""
        con = sqlite3.connect(self.toss, timeout=30.0, isolation_level=None)
        n = 0
        try:
            con.executescript(dayprofile.SCHEMA)
            if not resume:
                con.execute("BEGIN IMMEDIATE")
                try:
                    dayprofile.build(con, d)
                    con.execute("INSERT INTO toss_purged (date, state, rows, started_at) VALUES (?,?,?,?)", (d, "deleting", rows, int(self.wall())))
                    con.execute("COMMIT")
                except Exception:
                    con.execute("ROLLBACK")
                    raise
            syms = sorted(expect)
            for i in range(0, len(syms), 50):
                part = syms[i:i + 50]
                con.execute("BEGIN IMMEDIATE")
                try:
                    if D.aggregates(D.local_q(con), d, part) != {s: expect[s] for s in part}:
                        con.execute("ROLLBACK")
                        return n, "대조한 뒤 OVH 자료가 바뀌어 멈춤. 다시 미리보기 하면 남은 행부터 이어서 할 수 있음"
                    n += con.execute(f"DELETE FROM {TBL} WHERE date=? AND symbol IN ({','.join('?' * len(part))})", (d, *part)).rowcount
                    con.execute("COMMIT")
                except Exception:
                    if con.in_transaction:
                        con.execute("ROLLBACK")
                    raise
                say(f"{d} 정리 {min(i + 50, len(syms))}/{len(syms)} 종목")
                time.sleep(0.05)
            if con.execute(f"SELECT 1 FROM {TBL} WHERE date=? LIMIT 1", (d,)).fetchone():
                return n, "대조에 없던 행이 남아 있어 멈춤. 다시 실행하면 남은 행을 대조한 뒤 이어서 정리함"
            con.execute("UPDATE toss_purged SET state='done', finished_at=? WHERE date=?", (int(self.wall()), d))
            dayprofile.prune(con)
            return n, None
        except sqlite3.Error as e:
            return n, f"{type(e).__name__}: {str(e)[:150]}"
        finally:
            con.close()

    def history(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.db.query("SELECT id, tbl, date, rows, est_bytes, keep_days, state, started_at, finished_at, note FROM storage_cleanup ORDER BY id DESC LIMIT ?", (limit,))

    # ------------------------------------------------------------ 용량 기록·추세
    def measure(self) -> int:
        """하루 한 줄(같은 날은 마지막 값). OVH 파일 크기와 마지막 NAS 확인의 표 용량만 쓴다."""
        now, day = int(self.wall()), self._today()
        m: dict[str, int] = {}
        for k, p in self.paths.items():
            u = ST.sqlite_usage(p)
            if u.get("exists"):
                m[f"ovh.{k}"] = u["total_bytes"]
        m["ovh.total"] = sum(m.values())
        try:
            du = self.disk(self.s.data_dir if os.path.exists(self.s.data_dir) else ".")
            m["disk.used"], m["disk.total"] = du.used, du.total
        except OSError:
            pass
        ok = self.md_saved().get("last_ok") or {}
        if ok.get("checked_at") and now - int(ok["checked_at"]) < 86400:
            g = nas_groups(ok)
            m.update({f"nas.{k}": v["bytes"] for k, v in g.items()})
            m["nas.total"] = sum(v["bytes"] for v in g.values())
        self.db.upsert("storage_measure", ["day", "name", "bytes", "at"], ["day", "name"], [(day, k, int(v), now) for k, v in m.items()])
        return len(m)

    def trend(self) -> dict[str, Any]:
        hist: dict[str, list[tuple[str, int]]] = {}
        for d, n, b in self.db.rows("SELECT day, name, bytes FROM storage_measure WHERE name IN ('disk.used','disk.total','ovh.total','ovh.toss','nas.total') ORDER BY day DESC LIMIT 600"):
            hist.setdefault(n, []).append((d, int(b)))
        out: dict[str, Any] = {}
        for n, xs in hist.items():
            xs = xs[::-1][-60:]
            r: dict[str, Any] = {"points": [{"day": d, "bytes": b} for d, b in xs], "per_day": None, "note": "이력 부족"}
            w = xs[-30:]
            span = (datetime.fromisoformat(w[-1][0]) - datetime.fromisoformat(w[0][0])).days
            if span >= TREND_MIN_DAYS and len(w) >= 5:
                r["per_day"], r["note"] = round((w[-1][1] - w[0][1]) / span), f"최근 {span}일 기록 기준"
            out[n] = r
        du = out.get("disk.used")
        ex: dict[str, Any] = {"days_left": None, "note": f"용량 기록이 {TREND_MIN_DAYS}일 이상 쌓이면 계산합니다"}
        if du and du["per_day"] is not None:
            free = hist["disk.total"][0][1] - hist["disk.used"][0][1] if hist.get("disk.total") else None
            if du["per_day"] <= 0:
                ex["note"] = "사용량이 늘지 않아 소진 시점을 계산하지 않음"
            elif free is not None:
                ex = {"days_left": int(free / du["per_day"]), "note": du["note"] + ", 같은 속도로 늘어난다고 가정한 추정"}
        return {"series": out, "exhaustion": ex}

    # ------------------------------------------------------------ SQLite 파일 상태·유지보수 확인
    def sqlite_files(self) -> list[dict[str, Any]]:
        last = self.db.scalar("SELECT MAX(finished_at) FROM storage_cleanup WHERE state='done'")
        nas_purge = [d for d, x in (self._nas_log() or {}).items() if x.get("purged")]
        out = []
        for k in ("stockapp", "toss", "toss_deep", "quotes", "yahoo"):
            u = ST.sqlite_usage(self.paths.get(k))
            if not u.get("exists"):
                continue
            v = self.db.scalar("SELECT v FROM meta WHERE k=?", (META_VACUUM + k,))
            out.append({"name": k, **{x: u.get(x) for x in ("main_bytes", "wal_bytes", "shm_bytes", "used_page_bytes", "reusable_bytes", "error")},
                        "last_cleanup_at": last if k == "toss" else None, "last_archive_purge": max(nas_purge) if nas_purge and k == "toss" else None,
                        "last_vacuum_at": int(v) if v else None, "vacuum": self.vacuum_check(k, u)})
        return out

    def vacuum_check(self, name: str, u: dict[str, Any] | None = None) -> dict[str, Any]:
        """VACUUM 을 해도 되는 상태인지 계산만 한다. 실행은 서버에서 stockapp storage vacuum(웹에는 실행 버튼 없음)."""
        u = u or ST.sqlite_usage(self.paths.get(name))
        used = u.get("used_page_bytes") or 0
        need = int(used * 2.1)      # 새로 쓴 사본 + WAL 에 같은 크기
        try:
            free = self.disk(os.path.dirname(os.path.abspath(self.paths[name]))).free
        except (OSError, TypeError):
            free = None
        gain, why = u.get("reusable_bytes") or 0, []
        if free is None:
            why.append("디스크 여유를 확인하지 못함")
        elif free < need:
            why.append("디스크 여유가 부족함")
        if gain < 0.2 * (u.get("main_bytes") or 1):
            why.append("돌려받을 공간이 파일의 20% 미만이라 효과가 작음")
        return {"need_bytes": need, "free_bytes": free, "gain_bytes": gain, "ok": not why, "why": why,
                "impact": "하는 동안 이 파일에 쓰는 프로그램이 멈춥니다. 관련 수집기를 세운 뒤 서버에서 실행해야 합니다"}

    def vacuum(self, name: str) -> dict[str, Any]:
        """서버 유지보수(CLI 전용). 수집기가 멈춰 있고 여유 공간이 충분할 때만 실행한다."""
        from ..provider_hub import read_toss_status

        if name not in ("toss", "toss_deep", "quotes"):
            raise ValueError("toss·toss_deep·quotes 만 가능합니다(운영 DB 와 야후 원본은 제외)")
        c = self.vacuum_check(name)
        ws = read_toss_status(self.toss) or {}
        if self.wall() - int(ws.get("updated_at") or 0) < 300 and ws.get("state") != "stopped":
            c["why"].append("토스 워커가 실행 중(최근 5분 안에 기록을 남김) — 먼저 멈춰야 함")
        if self._archive_running():
            c["why"].append("archive-nas 실행 중")
        if c["why"]:
            return {"ok": False, **c}
        before = ST.sqlite_usage(self.paths[name])
        con = sqlite3.connect(self.paths[name], timeout=5.0, isolation_level=None)
        try:
            con.execute("VACUUM")
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            con.close()
        self.db.upsert("meta", ["k", "v"], ["k"], [(META_VACUUM + name, str(int(self.wall())))])
        after = ST.sqlite_usage(self.paths[name])
        return {"ok": True, "before_bytes": before["total_bytes"], "after_bytes": after["total_bytes"]}

    # ------------------------------------------------------------ 화면
    def overview(self) -> dict[str, Any]:
        held = ST.date_list(self.toss, TBL)["dates"] if self.toss else []
        purged, ver, log = self._purged(), self._verify_map(), self._nas_log()
        days = []
        for d in sorted(set(held) | set(purged) | set(ver), reverse=True)[:60]:
            lg, v = (log or {}).get(d), ver.get(d)
            days.append({"date": d, "where": "NAS" if d in purged and d not in held else ("정리 중(OVH 일부·NAS)" if d in purged else "OVH"),
                         "nas_status": lg["status"] if lg else (None if log is None else "none"), "nas_rows": lg.get("rows") if lg else None,
                         "nas_message": lg.get("message") if lg else None,
                         "verify": ({k: v[k] for k in ("state", "local_rows", "nas_rows", "verified_at", "samples", "bad_symbols")} | {
                             "state_ko": STATE_KO.get(v["state"], v["state"]), "resend": len(v["resend"]),
                             "counts": [{"kind": k, "label": D.KIND_KO[k], "n": n} for k, n in v["counts"].items() if n]}) if v else None})
        ok = self.md_saved().get("last_ok") or {}
        today = self._today()
        wait = [d for d in held if d < today and (log is None or (log.get(d) or {}).get("status") != "verified")
                and (ver.get(d) or {}).get("state") != "ok"]
        used = ST.sqlite_usage(self.toss)
        per_day = int((used.get("used_page_bytes") or 0) / len(held)) if held else None
        return {
            "policy": self.policy(), "gates": self.gates(), "cleanup_enabled": bool(self.s.storage_cleanup_enabled), "days": days, "nas_checked_at": ok.get("checked_at"),
            "waiting": {"known": log is not None, "dates": wait, "est_bytes": per_day * len(wait) if per_day else None,
                        "deep_bytes": ST.sqlite_usage(self.paths.get("toss_deep")).get("used_page_bytes"),
                        "note": "대조가 끝나지 않은 날의 추정 용량. 3년 백필 임시 파일은 따로 표시"},
            "failed_dates": [x["date"] for x in days if x["nas_status"] == "mismatch" and (x["verify"] or {}).get("state") != "ok"
                             or (x["verify"] or {}).get("state") in ("fixable", "mismatch")],
            "nas_groups": [{"name": k, **v} for k, v in nas_groups(ok).items()],
            "nas_volume": {"total_bytes": None, "free_bytes": None, "note": "미확인 — MySQL 접속만으로는 NAS 디스크 전체·잔여를 알 수 없음(NAS 관리 화면에서 확인)"},
            "trend": self.trend(), "files": self.sqlite_files(), "tasks": self.tasks(10), "history": self.history()}


GROUPS = (("토스 1분봉", ("toss_bars_1m", "toss_bars_5m")), ("키움 분봉", ("bars_1m", "index_1m", "prev_close", "feed_gaps", "trade_side_1m")),
          ("일봉·지수 분봉", ("toss_bars_1d", "toss_index_1m")), ("추세 기록", ("trend_market", "trend_theme", "trend_market_hist", "trend_theme_hist")))


def nas_groups(ok: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """마지막 NAS 확인의 표 용량(information_schema 추정) → 유형별."""
    out: dict[str, dict[str, Any]] = {}
    for t in (ok.get("tables_existing") or []) + (ok.get("tables_md") or []):
        if not t.get("exists") or t.get("data_bytes") is None:
            continue
        g = next((k for k, ts in GROUPS if t["table"] in ts), "통합 금융데이터(md_)" if t["table"].startswith("md_") else "기준정보·이관 기록")
        x = out.setdefault(g, {"bytes": 0, "rows": 0})
        x["bytes"] += (t.get("data_bytes") or 0) + (t.get("index_bytes") or 0)
        x["rows"] += t.get("rows") or 0
    return out
