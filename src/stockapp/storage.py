"""OVH 저장공간 관리 기반(STOCK-04) — 조회·계산 전용. 아무것도 지우지 않는다.

- 디스크 사용률 단계(설정 storage_levels, 기본 60·70·75·80%)와 단계별 권장 조치. 기존 토스 수집기의 80% 백필 정지 정책은 그대로 둔다.
- SQLite 파일: 본 파일·WAL·SHM 크기, 내부 재사용 가능 공간(freelist 페이지 × 페이지 크기).
  행을 지워도 파일 크기는 줄지 않는다(내부 재사용 공간이 될 뿐). 파일시스템 공간은 VACUUM 해야 돌아오며 운영 중 자동 VACUUM 은 하지 않는다.
  WAL 은 체크포인트 뒤 재사용되며 직접 지우지 않는다.
- 정리 후보: 보관 기간 밖 날짜(기존 설정 기준 = 기존 archive-nas 가 NAS 대조 뒤 지우는 대상, 권장 정책 기준 = 미적용 참고값).
  NAS 이관 여부는 마지막 NAS 확인 결과(archive_table_log)로만 판정하고, 없으면 '미확인'.
- 큰 파일은 COUNT 하지 않는다. 날짜 목록은 기본키 앞 열(date) 인덱스로 하나씩 건너뛰어 읽는다(skip-scan, 시간 제한).
- 다른 서비스의 파일은 보지 않는다(설정에 정해진 스톡 파일만).
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from typing import Any, Callable

from . import mdcatalog

LEVEL_LABELS = (
    ("normal", "정상", "조치 없음"),
    ("caution", "주의", "용량 추세 확인, 불필요한 임시 파일 점검"),
    ("limit_bulk", "신규 대량 수집 제한 검토", "새 대량 수집(과거 데이터)은 시작하지 않도록 검토"),
    ("stop_backfill", "신규 백필 중지 검토", "진행 중 신규 백필은 멈추는 것을 검토(기존 토스 3년 백필은 자체 기준 70%로 이미 멈춤)"),
    ("stop_nonessential", "비필수 수집 중지", "실시간 외 수집 중지(기존 토스 과거 백필 80% 정지 정책과 같은 선)"),
)
RECO_TOSS_KEEP_DAYS = 21     # 추세 기준표 20거래일 + 당일(STORAGE-POLICY 3절)
RECO_HOT_KEEP_DAYS = 20      # 기법 평가 상대 거래량 5일 + 시뮬레이션 기간 여유
DATE_SCAN_BUDGET_S = 1.5


def parse_levels(s: str) -> tuple[float, float, float, float]:
    try:
        v = tuple(float(x) for x in str(s).split(","))
    except ValueError:
        raise ValueError("storage_levels 는 숫자 4개(쉼표 구분, 예: 60,70,75,80)") from None
    if len(v) != 4 or not all(0 < a < b <= 100 for a, b in zip(v, v[1:])) or v[0] <= 0:
        raise ValueError("storage_levels 는 0~100 사이 오름차순 숫자 4개(예: 60,70,75,80)")
    return v  # type: ignore[return-value]


def disk_level(used_pct: float | None, levels: tuple[float, float, float, float]) -> dict[str, Any]:
    if used_pct is None:
        return {"level": None, "key": "unknown", "label": "미확인", "action": "디스크 사용률을 읽지 못함"}
    i = sum(1 for x in levels if used_pct >= x)
    k, label, action = LEVEL_LABELS[i]
    return {"level": i, "key": k, "label": label, "action": action, "used_pct": round(used_pct, 1),
            "thresholds": [{"from_pct": 0 if j == 0 else levels[j - 1], "to_pct": levels[j] if j < 4 else 100, "label": LEVEL_LABELS[j][1]}
                           for j in range(5)]}


def allow_bulk(used_pct: float | None, levels: tuple[float, float, float, float], kind: str) -> tuple[bool, str]:
    """신규 수집 작업 판정(향후 STOCK-06·07 워커가 쓴다). kind: realtime·incremental·bulk·backfill."""
    if used_pct is None:
        return kind in ("realtime", "incremental"), "디스크 사용률 미확인: 실시간·증분만 허용"
    lv = sum(1 for x in levels if used_pct >= x)
    if kind == "realtime":
        return True, "실시간은 계속"
    if kind == "incremental":
        return lv < 4, "비필수 수집 중지 단계" if lv >= 4 else "허용"
    if kind == "bulk":
        return lv < 2, "신규 대량 수집 제한 단계" if lv >= 2 else "허용"
    if kind == "backfill":
        return lv < 3, "신규 백필 중지 단계" if lv >= 3 else "허용"
    raise ValueError(kind)


def temp_budget(current_bytes: int, max_mb: int) -> dict[str, Any]:
    """임시 저장(NAS 이관 전 대기) 상한. 넘으면 새로 쌓지 말고 과거 대량 수집부터 멈춘다."""
    cap = int(max_mb) * 1024 * 1024
    return {"used_bytes": int(current_bytes), "cap_bytes": cap, "over": current_bytes >= cap, "pct": round(100 * current_bytes / cap, 1) if cap else None}


def _size(p: str) -> int | None:
    try:
        return os.path.getsize(p)
    except OSError:
        return None


def sqlite_usage(path: str | None) -> dict[str, Any]:
    """파일 크기(본·WAL·SHM)와 내부 재사용 가능 공간. 읽기 전용 연결, PRAGMA 만(표를 읽지 않음)."""
    if not path or not os.path.exists(path):
        return {"exists": False}
    main, wal, shm = _size(path), _size(path + "-wal"), _size(path + "-shm")
    out: dict[str, Any] = {"exists": True, "main_bytes": main, "wal_bytes": wal or 0, "shm_bytes": shm or 0,
                           "total_bytes": (main or 0) + (wal or 0) + (shm or 0), "modified_at": int(os.path.getmtime(path))}
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1.0)
        try:
            ps = con.execute("PRAGMA page_size").fetchone()[0]
            pc = con.execute("PRAGMA page_count").fetchone()[0]
            fl = con.execute("PRAGMA freelist_count").fetchone()[0]
            out.update(page_size=ps, page_count=pc, freelist_pages=fl, reusable_bytes=fl * ps, used_page_bytes=(pc - fl) * ps,
                       journal_mode=con.execute("PRAGMA journal_mode").fetchone()[0])
        finally:
            con.close()
    except sqlite3.Error as e:
        out["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    return out


def date_list(path: str, table: str, col: str = "date", *, budget_s: float = DATE_SCAN_BUDGET_S, limit: int = 400) -> dict[str, Any]:
    """앞 열이 날짜인 인덱스(기본키)를 타고 서로 다른 날짜를 하나씩(skip-scan). 행 전체를 세지 않는다."""
    out: dict[str, Any] = {"dates": [], "complete": False}
    if not os.path.exists(path):
        return out
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1.0)
    t0 = time.monotonic()
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            out["missing_table"] = True
            return out
        d = con.execute(f"SELECT MIN({col}) FROM {table}").fetchone()[0]
        while d is not None and len(out["dates"]) < limit:
            out["dates"].append(str(d))
            if time.monotonic() - t0 > budget_s:
                out["note"] = "시간 제한으로 일부만"
                return out
            d = con.execute(f"SELECT MIN({col}) FROM {table} WHERE {col} > ?", (d,)).fetchone()[0]
        out["complete"] = d is None
    except sqlite3.Error as e:
        out["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    finally:
        con.close()
    return out


def cleanup_candidates(dates: list[str], keep_current: int, keep_reco: int, used_page_bytes: int | None,
                       nas_status: dict[str, str] | None) -> dict[str, Any]:
    """보관 기간 밖 날짜와 추정 용량. 실제 삭제는 하지 않는다. 날짜당 용량 = 사용 페이지 ÷ 날짜 수(추정)."""
    n = len(dates)
    per = int(used_page_bytes / n) if (used_page_bytes and n) else None

    def rows(keep: int) -> list[dict[str, Any]]:
        old = dates[:-keep] if keep and n > keep else []
        out = []
        for d in old:
            st = (nas_status or {}).get(d)
            out.append({"date": d, "nas": {"verified": "이관·대조 완료", "mismatch": "대조 불일치"}.get(st or "", "미확인" if nas_status is None else "NAS 기록 없음"),
                        "est_bytes": per})
        return out

    cur, reco = rows(keep_current), rows(keep_reco)
    v = [x for x in reco if x["nas"] == "이관·대조 완료"]
    return {"held_days": n, "first": dates[0] if dates else None, "last": dates[-1] if dates else None, "est_bytes_per_day": per,
            "keep_current": keep_current, "keep_recommended": keep_reco, "current_policy": cur, "recommended_policy": reco,
            "recommended_verified_days": len(v), "recommended_verified_est_bytes": (per or 0) * len(v) if per else None,
            "basis": "날짜당 용량 = 사용 중인 페이지 용량 ÷ 보유 날짜 수(추정, 날마다 종목 수가 달라 실제와 다름)"}


def local_report(*, paths: dict[str, str | None], data_dir: str, levels: str, toss_keep_days: int, hot_keep_days: int,
                 nas_snapshot: dict[str, Any] | None, temp_max_mb: int, disk: Callable[[str], Any] = shutil.disk_usage) -> dict[str, Any]:
    t0 = time.monotonic()
    lv = parse_levels(levels)
    try:
        du = disk(data_dir if os.path.exists(data_dir) else ".")
        used_pct = 100.0 * du.used / du.total if du.total else None
        dsk = {"total_bytes": du.total, "used_bytes": du.used, "free_bytes": du.free, "used_pct": round(used_pct, 1) if used_pct is not None else None}
    except OSError:
        used_pct, dsk = None, {}
    dsk["scope"] = "데이터 폴더가 있는 파일시스템(컨테이너에서는 호스트 디스크 공유 — 다른 서비스 사용량 포함)"
    level = disk_level(used_pct, lv)
    files = []
    for name in ("stockapp", "toss", "toss_deep", "quotes", "yahoo"):
        u = sqlite_usage(paths.get(name))
        u["name"] = name
        u["label"] = {"stockapp": "운영 DB(실시간·사용자 데이터)", "toss": "토스 1분봉 최근 창", "toss_deep": "토스 3년 백필 임시",
                      "quotes": "현재가·장중 추세", "yahoo": "야후 원자재(원본)"}[name]
        files.append(u)
    # NAS 이관 상태(마지막 NAS 확인 결과에 있으면)
    toss_nas = None
    if nas_snapshot and nas_snapshot.get("archive_recent_toss") is not None:
        toss_nas = {x["date"]: x["status"] for x in nas_snapshot["archive_recent_toss"]}
    toss_dates = date_list(paths["toss"], "toss_bars_1m") if paths.get("toss") else {"dates": []}
    hot_dates = date_list(paths["stockapp"], "bars_1m") if paths.get("stockapp") else {"dates": []}
    fu = {f["name"]: f for f in files}
    cands = {
        "toss_bars_1m": {"file": "toss.db", "table": "toss_bars_1m", "setting": "toss_keep_1m_days", "dates_complete": toss_dates.get("complete"),
                         **cleanup_candidates(toss_dates["dates"], toss_keep_days, RECO_TOSS_KEEP_DAYS, fu["toss"].get("used_page_bytes"), toss_nas)},
        "bars_1m": {"file": "stockapp.db", "table": "bars_1m", "setting": "hot_retention_days", "dates_complete": hot_dates.get("complete"),
                    **cleanup_candidates(hot_dates["dates"], hot_keep_days, RECO_HOT_KEEP_DAYS, None, None)},
    }
    stock_total = sum(f.get("total_bytes") or 0 for f in files)
    reusable = sum(f.get("reusable_bytes") or 0 for f in files)
    wal = sum(f.get("wal_bytes") or 0 for f in files)
    deep = fu["toss_deep"].get("total_bytes") or 0
    return {
        "disk": dsk, "level": level, "levels_setting": list(lv),
        "existing_policy": "기존 토스 수집기: 디스크 80% 이상이면 과거 백필 일시정지(toss_disk_max_pct), 3년 백필 받기는 70%(toss_deep_disk_max_pct) — 그대로 유지",
        "files": files, "stock_total_bytes": stock_total, "stock_share_pct": round(100 * stock_total / dsk["total_bytes"], 2) if dsk.get("total_bytes") else None,
        "reclaim": {
            "logical_deletable_bytes": cands["toss_bars_1m"].get("recommended_verified_est_bytes"),
            "logical_note": "권장 정책(미적용)으로 줄일 때 NAS 이관·대조가 확인된 날의 추정 용량. 지워도 파일 크기는 그대로(내부 재사용 공간이 됨)",
            "sqlite_reusable_bytes": reusable, "sqlite_reusable_note": "이미 지워진 행이 남긴 파일 안 빈 페이지. 새 자료가 이 공간을 먼저 씀",
            "filesystem_reclaimable_bytes": 0, "filesystem_note": "VACUUM 전에는 0. VACUUM 은 파일 크기만큼 여유 공간과 잠금이 필요해 운영 중 자동 실행하지 않음",
            "wal_bytes": wal, "wal_note": "체크포인트 뒤 재사용. 직접 지우지 않음",
        },
        "temp": temp_budget(deep, temp_max_mb) | {"what": "toss_deep.db(기존 3년 백필 임시 파일)", "note": "기존 백필에는 상한을 적용하지 않음(참고 표시). 신규 수집 워커가 이 상한을 따름"},
        "candidates": cands, "auto_delete": False,
        "auto_delete_note": "STOCK-04 는 새 삭제를 하지 않는다. 기존 archive-nas 의 '보관 기간 밖 + NAS 대조 일치' 삭제만 기존대로 동작",
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
    }


def holdings_table(nas_snapshot: dict[str, Any] | None, yahoo_counts: dict[str, dict[str, Any]] | None) -> list[dict[str, Any]]:
    """금융데이터 보유 현황: 데이터 사전 × (로컬 보유, NAS 보유). 기준정보만 있는 항목을 수집 완료로 보이지 않게."""
    nas_h: dict[str, list[dict[str, Any]]] = {}
    for h in (nas_snapshot or {}).get("holdings") or []:
        nas_h.setdefault(h["series_id"], []).append(h)
    ysym = {std: sym for sym, _, std in mdcatalog.reg.YAHOO_SYMBOLS if std}
    out = []
    for s in mdcatalog.SERIES:
        loc = None
        if s.series_id in ysym and yahoo_counts and ysym[s.series_id] in yahoo_counts:
            y = yahoo_counts[ysym[s.series_id]]
            loc = {"where": f"yahoo.db ({ysym[s.series_id]})", "rows": y.get("rows"), "first": y.get("first_date"), "last": y.get("last_date"),
                   "provider": "yahoo", "count_method": "exact"}
        nh = nas_h.get(s.series_id) or []
        nas = None
        if nh:
            nas = {"where": ", ".join(sorted({h["table"] for h in nh})), "rows": sum(h["rows"] for h in nh),
                   "first": min(h["first"] for h in nh if h["first"]), "last": max(h["last"] for h in nh if h["last"]),
                   "provider": ", ".join(sorted({h["provider_id"] for h in nh})), "count_method": "exact"}
        state = mdcatalog.HOLD_HAS_DATA if (loc or nas) else mdcatalog.HOLD_REFERENCE_ONLY
        if nas_snapshot is None and not loc:
            state = mdcatalog.HOLD_UNKNOWN
        origin = "NAS MySQL" if nas else ("OVH yahoo.db(이관 전)" if loc else "—")
        out.append({"series_id": s.series_id, "name": s.name_ko, "category": mdcatalog.CATEGORY_KO.get(s.category, s.category), "priority": s.priority,
                    "unit": s.unit, "frequency": s.frequency, "local": loc, "nas": nas, "origin": origin, "state": state,
                    "nas_checked": nas_snapshot is not None})
    return out
