"""5차: 실시간 모니터링(관찰 목록). 현재값·남은 조건·무효 이유·상태 전환 이력, 지연·끊김·무체결 구분, 반복 알림 억제.

상태: 후보 발견 → 관찰 → 형성 중 → 충족 → 결과 추적 → 종료, 그리고 무효·재관찰·데이터 부족.
알림은 로컬 이력(alerts 테이블)에만 남긴다. 실제 발송은 하지 않는다(channel='local', delivered=0).
"""

from __future__ import annotations

import time
from typing import Any

from . import lab, watchlist
from .engine.conditions import Evaluator
from .engine.evaluate import engine_for, evaluate_at, root_series, symbol_data_state
from .engine.indicators import node_key
from .repo import Ctx, Repo
from .timeutil import day_open_ts, kst, minute_label

TRACK_MIN = 30


def add_watch(repo: Repo, symbol: str, strategy_id: str, version: int, date: str) -> dict[str, Any]:
    s = lab.get(repo, strategy_id, version)
    if not s["runnable"] and s["status"] != "data_missing":
        raise lab.Blocked(s["analysis"])
    if symbol not in repo.symbols():
        raise KeyError(symbol)
    ex = _same(repo, symbol, strategy_id, version, date)
    if ex:
        return {"watch_id": ex["watch_id"], "existing": True, "registered_date": ex["date"]}
    wid = repo.db.insert_id("INSERT INTO watchlist (symbol, strategy_id, version, date, created_at, active) VALUES (?,?,?,?,?,1)",
                            (symbol, strategy_id, version, date, int(time.time())), "watch_id")
    return {"watch_id": wid, "existing": False, "registered_date": date}


def _same(repo: Repo, symbol: str, strategy_id: str, version: int, date: str) -> dict[str, Any] | None:
    """그 날짜에 보이는 같은 종목·기법·버전의 관찰."""
    return next((w for w in watchlist.active(repo.db, date, carry=repo.watch_carry, symbol=symbol)
                 if w["strategy_id"] == strategy_id and w["version"] == version), None)


def remove_watch(repo: Repo, wid: int) -> None:
    """관찰 해제(행은 남긴다). 예전에 날마다 등록해 둔 같은 관찰이 대신 나타나지 않게 함께 해제한다."""
    w = repo.db.one("SELECT * FROM watchlist WHERE watch_id=?", (wid,))
    if w and repo.watch_carry:
        repo.db.execute("UPDATE watchlist SET active=0 WHERE symbol=? AND strategy_id=? AND version=?", (w["symbol"], w["strategy_id"], w["version"]))
    else:
        repo.db.execute("UPDATE watchlist SET active=0 WHERE watch_id=?", (wid,))


def restore_watch(repo: Repo, wid: int) -> dict[str, Any]:
    """관찰 해제 되돌리기. 같은 종목·전략·버전·날짜가 이미 다시 등록돼 있으면 그대로 둔다."""
    w = repo.db.one("SELECT * FROM watchlist WHERE watch_id=?", (wid,))
    if not w:
        raise KeyError(wid)
    ex = repo.db.one("SELECT watch_id FROM watchlist WHERE symbol=? AND strategy_id=? AND version=? AND active=1" + ("" if repo.watch_carry else " AND date=?")
                     + " ORDER BY date DESC, watch_id DESC", (w["symbol"], w["strategy_id"], w["version"], *(() if repo.watch_carry else (w["date"],))))
    if ex:
        return {"watch_id": ex["watch_id"], "restored": False, "reason": "이미 관찰 중"}
    repo.db.execute("UPDATE watchlist SET active=1 WHERE watch_id=?", (wid,))
    return {"watch_id": wid, "restored": True}


def watches_for(repo: Repo, symbol: str, date: str) -> list[dict[str, Any]]:
    rows = watchlist.active(repo.db, date, carry=repo.watch_carry, symbol=symbol)
    out = []
    for w in rows:
        try:
            nm = lab.get(repo, w["strategy_id"], w["version"])["name"]
        except KeyError:
            nm = w["strategy_id"]
        out.append({"watch_id": w["watch_id"], "strategy_id": w["strategy_id"], "version": w["version"], "strategy_name": nm, "date": w["date"]})
    return out


NEAR_RULE = ("근접: 순서 조건이면 마지막 단계만 남은 '형성 중', 동시 조건(AND)이면 무효 조건을 뺀 조건 중 하나만 남은 경우. "
             "OR·단일 조건처럼 '하나만 남음'을 정의할 수 없는 기법은 근접 판단을 하지 않습니다(추정하지 않음).")
BUCKET_RULE = "한 관찰은 한 칸에만 셉니다. 우선순위: 지연(자료 지연·끊김·공백) > 무효 > 충족(결과 추적 포함) > 근접 > 관찰 중(관찰·형성 중·재관찰·추적 종료). 전체 = 각 칸의 합."


def _near(spec: dict, ev: dict) -> dict[str, Any]:
    root = spec["root"]
    if ev.get("status") in ("실행 차단", "평가 불가") or not ev.get("conditions"):
        return {"applicable": False, "near": False}
    if root.get("op") == "THEN":
        n = len(root["steps"])
        prog = ev.get("progress") or ""
        try:
            done = int(prog.split("중 ")[1].split("단계")[0])
        except (IndexError, ValueError):
            return {"applicable": False, "near": False}
        return {"applicable": True, "near": ev.get("status") == "형성 중" and done == n - 1, "left": n - done}
    if root.get("op") == "AND":
        conds = [c for c in ev["conditions"] if c["role"] != "invalidate"]
        if any(c["missing"] for c in conds):
            return {"applicable": False, "near": False}
        left = sum(1 for c in conds if c["satisfied_now"] is not True)
        return {"applicable": True, "near": left == 1, "left": left}
    return {"applicable": False, "near": False}


def _bucket(item: dict) -> str:
    ds = item["data_state"]["state"]
    if item["hold_reason"] and ds in ("지연", "끊김", "수신 공백"):
        return "지연"
    if item["state"] == "무효":
        return "무효"
    if item["state"] in ("충족", "결과 추적"):
        return "충족"
    if item.get("near", {}).get("near"):
        return "근접"
    return "관찰 중"  # 관찰·형성 중(근접 아님)·재관찰·종료


def bar_avail_ts(repo: Repo, date: str, symbol: str, i: int) -> int:
    """i분 봉 자료가 처음 이용 가능해진 시각(없으면 봉 마감 + 설정 지연). 상태 전환·알림 시각은 이 시각을 쓴다."""
    b = repo.day(date).get(symbol)
    if b is not None and 0 <= i < len(b.avail) and b.avail[i] is not None:
        return b.avail[i]
    return day_open_ts(date) + 60 * (i + 1) + repo.bar_latency_s


def _minute_states(repo: Repo, ctx: Ctx, spec: dict, symbol: str, upto: int) -> list[str]:
    ev = Evaluator(engine_for(repo, ctx.date), symbol)
    s, states = root_series(ev, spec["root"])
    out = []
    for i in range(upto):
        if states is not None:
            st = states[i]["state"]
            out.append({"대기": "관찰", "형성 중": "형성 중", "충족": "충족", "무효": "무효", "알 수 없음": "데이터 부족"}[st])
        else:
            out.append("데이터 부족" if s[i] is None else ("충족" if s[i] else "관찰"))
    return out


def timeline(repo: Repo, ctx: Ctx, spec: dict, symbol: str) -> list[dict[str, Any]]:
    """분 단위 상태를 사용자 상태로 바꾸고 전환만 남긴다. 충족 후 TRACK_MIN 동안 '결과 추적', 이후 '종료'."""
    upto = repo.cutoff(ctx, symbol)
    raw = _minute_states(repo, ctx, spec, symbol, upto)
    e = engine_for(repo, ctx.date)
    close = e.series(node_key("close", symbol))
    trans = [{"t": "후보 등록", "i": -1, "state": "후보 발견", "reason": "관찰 목록에 추가"}]
    cur = "후보 발견"
    sig_i = None
    was_invalid = False
    for i, st in enumerate(raw):
        new = st
        reason = ""
        rising = st == "충족" and (i == 0 or raw[i - 1] != "충족")
        if sig_i is not None:
            if st == "무효":
                new, reason = "무효", "충족 후 무효 조건"
                sig_i = None
            elif i - sig_i < TRACK_MIN:
                new = "결과 추적"
            else:
                new, sig_i = "종료", None
                reason = f"추적 {TRACK_MIN}분 종료"
        elif cur == "종료" and st == "충족":
            new = "종료"  # 같은 충족이 계속되는 중: 새 신호가 아님
        if rising and sig_i is None and new != "종료" or (rising and cur == "종료"):
            new, sig_i = "충족", i
            reason = "모든 조건 충족(완성 봉 기준)"
        if new == "관찰" and was_invalid:
            new, reason = "재관찰", "무효 후 다시 관찰"
        if new == "무효":
            was_invalid = True
            reason = reason or "무효 조건 충족 또는 유지 실패"
        elif new in ("형성 중", "충족"):
            was_invalid = False
        if new != cur:
            av = bar_avail_ts(repo, ctx.date, symbol, i)
            item = {"t": minute_label(i), "i": i, "ts": av, "kst": kst(av), "bar_end_kst": kst(day_open_ts(ctx.date) + 60 * (i + 1)),
                    "state": new, "from": cur, "reason": reason}
            if new in ("결과 추적", "종료") and sig_i is not None and close[sig_i] and close[i]:
                item["after_signal_pct"] = round((close[i] / close[sig_i] - 1) * 100, 3)
                item["reason"] = f"신호 후 가격 변화 {item['after_signal_pct']:+.2f}%(가상 체결 손익 아님)"
            trans.append(item)
            cur = new
    return trans


def _alerts_for(repo: Repo, wid: int, trans: list[dict], ctx: Ctx, cooldown_min: int, alert_ok_now: bool, since: int = 0) -> list[dict]:
    """충족·무효 전환을 로컬 알림으로. 같은 상태 반복은 쿨다운 안에서 억제(수만 늘림). 판단 보류 중이면 신규 충족 알림 없음.
    since: 실시세에서 관찰을 등록한 시각. 등록하기 전에 지나간 변화는 상태 이력에만 보이고 알림으로 만들지 않는다."""
    made = []
    last_by_state: dict[str, int] = {}
    for r in repo.db.query("SELECT state, ts FROM alerts WHERE watch_id=? ORDER BY ts", (wid,)):
        last_by_state[r["state"]] = r["ts"]
    for t in trans:
        if t["state"] not in ("충족", "무효"):
            continue
        if t["state"] == "충족" and not alert_ok_now:
            continue  # 자료 지연·끊김 중에는 새 충족 알림을 만들지 않는다(재연결 후 원래 시각으로 기록)
        ts = t["ts"]
        if ts < since:
            continue
        key = f"{wid}:{t['state']}:{ts}"
        if repo.db.one("SELECT 1 AS x FROM alerts WHERE alert_key=?", (key,)):
            continue
        prev = last_by_state.get(t["state"])
        if prev is not None and ts - prev < cooldown_min * 60:
            repo.db.execute("UPDATE alerts SET suppressed_repeats = suppressed_repeats + 1 WHERE watch_id=? AND state=? AND ts=?",
                            (wid, t["state"], prev))
            repo.db.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?,?,?,?)",
                            (key, wid, ts, t["state"] + "(억제)", f"반복 억제: {t['state']}", "local", 0, 0, int(time.time())))
            continue
        msg = f"[{'알림' if repo.is_live else '알림·합성'}] {t['t']} {t['state']}: {t['reason']}"
        repo.db.execute("INSERT INTO alerts VALUES (?,?,?,?,?,?,?,?,?)", (key, wid, ts, t["state"], msg, "local", 0, 0, int(time.time())))
        last_by_state[t["state"]] = ts
        made.append({"key": key, "message": msg})
    return made


def watch_view(repo: Repo, ctx: Ctx, w: dict, cooldown_min: int = 30, *, make_alerts: bool | None = None) -> dict[str, Any]:
    """make_alerts: 실시간(live)일 때만 새 알림을 만든다. 시각 고정·재생 등 과거 조회는 읽기만 한다."""
    if make_alerts is None:
        make_alerts = ctx.mode == "live"
    s = lab.get(repo, w["strategy_id"], w["version"])
    cur = evaluate_at(repo, ctx, s["spec"], w["symbol"], analysis=s["analysis"])
    trans = timeline(repo, ctx, s["spec"], w["symbol"]) if s["status"] in ("valid",) else []
    if trans and w["date"] < ctx.date:
        trans[0] = {**trans[0], "t": "이어서 관찰", "reason": f"{w['date']}에 등록한 관찰을 이어서 봅니다"}
    ds = cur.get("data_state") or symbol_data_state(repo, ctx, w["symbol"])
    state = trans[-1]["state"] if trans else ("평가 불가" if s["status"] == "data_missing" else "실행 차단")
    hold = None
    if ds["state"] in ("지연", "끊김", "수신 공백", "분봉 늦음"):
        hold = f"판단 보류: 자료 {ds['state']}({ds.get('reason', '')})"
        state = "데이터 부족"
    elif ds["state"] == "무체결":
        hold = f"무체결: {ds.get('reason', '')}"
    alerts = _alerts_for(repo, w["watch_id"], trans, ctx, cooldown_min, alert_ok_now=hold is None,
                         since=w["created_at"] if repo.is_live else 0) if trans and make_alerts else []
    last_ts = trans[-1].get("ts") if trans and len(trans) > 1 else None
    near = _near(s["spec"], cur)
    k, day = repo.cutoff(ctx, w["symbol"]), repo.day(ctx.date).get(w["symbol"])
    i = next((i for i in range(k - 1, -1, -1) if day.c[i] is not None), None) if day else None
    price, prev = day.c[i] if i is not None else None, repo.prev_close(w["symbol"], ctx.date)
    return {"last_price": price, "last_price_t": minute_label(i) if i is not None else None,
            "change_pct": round((price / prev - 1) * 100, 3) if price and prev else None,
            "watch_id": w["watch_id"], "date": ctx.date, "registered_date": w["date"], "symbol": w["symbol"], "updated_kst": kst(ctx.as_of), "last_change_kst": kst(last_ts) if last_ts else None, "name": repo.symbols()[w["symbol"]]["name"],
            "strategy_id": w["strategy_id"], "version": w["version"], "strategy_name": s["name"], "state": state,
            "hold_reason": hold, "evaluation": cur, "transitions": trans, "new_alerts": alerts, "data_state": ds, "near": near,
            "progress": cur.get("progress"), "remaining": cur.get("remaining") or []}


def monitor(repo: Repo, ctx: Ctx, cooldown_min: int = 30) -> dict[str, Any]:
    """관찰 목록과 알림을 같은 날짜·같은 기준 시각으로 함께 돌려준다."""
    ws = watchlist.active(repo.db, ctx.date, carry=repo.watch_carry)
    live = ctx.mode == "live"
    items = [watch_view(repo, ctx, w, cooldown_min, make_alerts=live) for w in ws]
    for it in items:
        it["bucket"] = _bucket(it)
    counts = {b: sum(1 for it in items if it["bucket"] == b) for b in ("지연", "무효", "충족", "근접", "관찰 중")}
    alerts = alert_log(repo, ctx.date, upto_ts=ctx.as_of)
    return {"date": ctx.date, "as_of": ctx.as_of, "as_of_kst": kst(ctx.as_of), "items": items, "alerts": alerts,
            "alerts_generated": live, "summary": {"전체": len(items), **counts}, "symbols": len({w["symbol"] for w in ws}), "carry": repo.watch_carry, "bucket_rule": BUCKET_RULE, "near_rule": NEAR_RULE,
            "alerts_note": "실시간에서만 새 알림을 만듭니다" if live else "과거·고정 시각 조회: 그 시각까지 이미 기록된 알림만 보여주고 새 알림은 만들지 않습니다",
            "alert_policy": {"channel": "이 화면에만 기록합니다(문자·메신저 발송 없음)", "cooldown_min": cooldown_min,
                             "rule": "같은 관찰이 같은 상태를 되풀이하면 정해 둔 시간 동안 다시 알리지 않습니다. 자료가 늦거나 끊기면 새 충족 알림을 미룹니다"}}


def alert_log(repo: Repo, date: str, upto_ts: int | None = None) -> list[dict[str, Any]]:
    """그 날짜의 관찰에서 나온 알림. upto_ts가 있으면 그 시각까지(기준 시각 이후 알림은 보이지 않음)."""
    lo, hi = day_open_ts(date) - 3600, day_open_ts(date) + 8 * 3600
    if upto_ts is not None:
        hi = min(hi, upto_ts)
    rows = repo.db.query("SELECT a.*, w.symbol FROM alerts a JOIN watchlist w ON a.watch_id=w.watch_id WHERE a.ts BETWEEN ? AND ? ORDER BY a.ts, a.alert_key",
                         (lo, hi))
    return [r | {"kst": kst(r["ts"]), "date": date} for r in rows]
