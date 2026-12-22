"""시장 사건 저장소(운영 DB st_*, NAS md_* 와 같은 열). 같은 사건은 하나로 합치고, 근거 수준은 서버가 계산한다."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from . import config as C
from .schema import tz_name

EV = ["event_id", "title", "title_key", "category", "countries", "importance", "status", "occurred_date", "occurred_time", "tz", "occurred_at", "published_at", "published_basis",
      "facts", "background", "market_link", "interpretation", "uncertain", "aftermath", "evidence_level", "review_state", "researched_at", "result_id", "created_at", "updated_at", "row_hash"]
SRC = ["event_id", "url_hash", "url", "title", "publisher", "published_date", "source_rank", "check_state", "checked_at", "updated_at", "row_hash"]
DT = ["event_id", "ref_date", "relation", "updated_at", "row_hash"]
MK = ["event_id", "market", "updated_at", "row_hash"]
RES = ["result_id", "task_id", "kind", "dedupe_key", "date_from", "date_to", "scope", "state", "event_ids", "payload", "dropped", "agent", "prompt_ver", "created_at", "updated_at", "row_hash"]
STORY = ["story_id", "story_date", "phase", "as_of", "version", "origin", "title", "input_hash", "data_version", "event_ids", "ai_result_id", "payload", "created_at", "created_by",
         "updated_at", "row_hash"]
# 표 이름(st_/md_ 뒤) → (열, 기본키). NAS 동기화(marketstory.sync)와 같이 쓴다
TABLES: dict[str, tuple[list[str], list[str]]] = {
    "event": (EV, ["event_id"]), "event_source": (SRC, ["event_id", "url_hash"]), "event_date": (DT, ["event_id", "ref_date", "relation"]), "event_market": (MK, ["event_id", "market"]),
    "ai_result": (RES, ["result_id"]), "story": (STORY, ["story_id"]),
}
TEXT_FIELDS = ("title", "facts", "background", "market_link", "interpretation", "uncertain")
CHECK_OK = ("opened", "admin")          # 주소가 실제로 열렸거나 관리자가 확인


def sha(x: Any, n: int = 24) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:n]


def put(db: Any, table: str, row: dict[str, Any], now: int) -> None:
    """한 행 저장. updated_at 은 내용(row_hash)이 바뀔 때만 바뀐다 → NAS 로 옮길 행을 가린다."""
    cols, pk = TABLES[table]
    body = {c: row.get(c) for c in cols if c not in ("updated_at", "row_hash")}
    h = sha(body, 40)
    old = db.one(f"SELECT row_hash FROM st_{table} WHERE " + " AND ".join(f"{k}=?" for k in pk), [row[k] for k in pk])
    if old is not None and old["row_hash"] == h:
        return
    db.upsert(f"st_{table}", cols, pk, [[{**body, "updated_at": now, "row_hash": h}[c] for c in cols]])


# ---------------------------------------------------------------------- 출처·근거 수준
def host_of(url: str) -> str:
    h = (urlsplit(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def site_of(url: str) -> str:
    """같은 기관의 여러 주소를 한 곳으로 세기 위한 대표 이름."""
    p = host_of(url).split(".")
    n = 3 if len(p) >= 3 and len(p[-1]) == 2 and p[-2] in ("co", "go", "or", "ac", "com", "gov", "org", "ne") else 2
    return ".".join(p[-n:])


def source_rank(url: str) -> int:
    """1 정부·중앙은행 · 2 통계기관·거래소 · 3 공시 · 5 그 밖(언론 등 — 신뢰도는 서버가 단정하지 않음)."""
    h = host_of(url)
    for suf, r in C.OFFICIAL_HOSTS:
        if h == suf.lstrip(".") or h.endswith(suf if suf.startswith(".") else "." + suf):
            return r
    return 5


def evidence(sources: list[dict[str, Any]]) -> str:
    """AI 가 적은 말이 아니라 '실제로 열린 주소'만 센다."""
    ok = [s for s in sources if s["check_state"] in CHECK_OK]
    if any(int(s["source_rank"]) <= 3 for s in ok):
        return "official"
    n = len({site_of(s["url"]) for s in ok})
    return "multi" if n >= 2 else "single" if n == 1 else "check" if sources else "none"


# ---------------------------------------------------------------------- 그 시점에 알 수 있었나
def known_at(e: dict[str, Any]) -> tuple[int, str]:
    """(알 수 있게 된 시각, 근거). 공개시각을 모르면 발생 시각이 아니라 '그 현지 날짜가 끝난 때'로 늦게 잡는다."""
    if e.get("published_at") is not None:
        return int(e["published_at"]), "published"
    if e["status"] == "scheduled":
        return int(e["researched_at"]), "researched"
    d = date.fromisoformat(str(e["occurred_date"])[:10]) + timedelta(days=1)
    tz = e.get("tz") or tz_name(e["countries"] if isinstance(e["countries"], list) else str(e["countries"]).split(","))
    return int(datetime(d.year, d.month, d.day, tzinfo=ZoneInfo(tz)).timestamp()), "day_end"


KNOWN_KO = {"published": "공개시각 기준", "day_end": "공개시각을 몰라 발생일이 끝난 때로 봄", "researched": "조사한 때로 봄"}


class EventStore:
    def __init__(self, db: Any) -> None:
        self.db = db

    # ------------------------------------------------------------ 합치기
    @staticmethod
    def _grams(s: str) -> set[str]:
        t = re.sub(r"[^0-9a-z가-힣]", "", s.lower())
        return {t[i:i + 2] for i in range(len(t) - 1)} or {t}

    def find_same(self, e: dict[str, Any], urls: set[str]) -> dict[str, Any] | None:
        """같은 사건: 날짜가 하루 이내이고 (제목이 닮았거나, 분류가 같으면서 같은 문서를 근거로 든 것)."""
        d = date.fromisoformat(e["occurred_date"])
        g = self._grams(e["title"])
        best, score = None, 0.0
        for r in self.db.query("SELECT * FROM st_event WHERE occurred_date BETWEEN ? AND ? AND status=?",
                               ((d - timedelta(days=1)).isoformat(), (d + timedelta(days=1)).isoformat(), e["status"])):
            h = self._grams(r["title"])
            sim = len(g & h) / len(g | h)
            same_doc = r["category"] == e["category"] and r["occurred_date"] == e["occurred_date"] and bool(
                urls & {x[0] for x in self.db.rows("SELECT url FROM st_event_source WHERE event_id=?", (r["event_id"],))})
            need = 0.4 if r["category"] == e["category"] and r["occurred_date"] == e["occurred_date"] else 0.6
            s = max(sim, 0.9 if same_doc and sim >= 0.15 else 0)
            if s >= need and s > score:
                best, score = r, s
        return best

    def save(self, e: dict[str, Any], checks: dict[str, str], *, result_id: str, ref_date: str, now: int, into: str | None = None) -> str:
        """검증된 사건 저장. 이미 있으면 출처를 더하고, 새 근거가 더 나을 때만 본문을 바꾼다(이전 본문은 st_ai_result 에 남음)."""
        old = self.get(into) if into else self.find_same(e, {s["url"] for s in e["sources"]})
        eid = old["event_id"] if old else "ev" + sha([e["occurred_date"], e["title"], e["status"]], 22)
        srcs = {r["url"]: r for r in self.db.query("SELECT * FROM st_event_source WHERE event_id=?", (eid,))}
        for s in e["sources"]:
            p = srcs.get(s["url"])
            st = checks.get(s["url"], "unchecked")
            if p is not None and p["check_state"] in CHECK_OK:          # 이미 확인한 출처는 다시 확인하지 않는다
                st = p["check_state"]
            srcs[s["url"]] = {**(p or {}), **{k: s[k] or (p or {}).get(k) for k in ("url", "title", "publisher", "published_date")}, "event_id": eid, "url_hash": sha(s["url"], 40),
                              "source_rank": source_rank(s["url"]), "check_state": st, "checked_at": now if st != "unchecked" and (p is None or p["check_state"] != st) else (p or {}).get("checked_at")}
        lvl = evidence([s for s in srcs.values()])
        new_lvl = evidence([srcs[s["url"]] for s in e["sources"]])
        take = old is None or (old["review_state"] != "confirmed" and C.EVIDENCE_ORDER[new_lvl] >= C.EVIDENCE_ORDER[old["evidence_level"]])
        if take:
            row = {**{k: e[k] for k in TEXT_FIELDS}, "title_key": e["title"].lower()[:191], "category": e["category"], "countries": ",".join(e["countries"]), "importance": e["importance"],
                   "status": e["status"], "occurred_date": e["occurred_date"], "occurred_time": e["occurred_time"], "tz": e["tz"], "occurred_at": e["occurred_at"],
                   "published_at": e["published_at"], "published_basis": "ai_reported" if e["published_at"] is not None else "unknown",
                   "aftermath": json.dumps(e["aftermath"], ensure_ascii=False), "review_state": old["review_state"] if old else "none", "researched_at": now, "result_id": result_id}
        else:
            row = {k: old[k] for k in EV}                                                # type: ignore[index]
        row.update(event_id=eid, evidence_level=lvl, created_at=old["created_at"] if old else now)
        put(self.db, "event", row, now)
        for s in srcs.values():
            put(self.db, "event_source", s, now)
        put(self.db, "event_date", {"event_id": eid, "ref_date": e["occurred_date"], "relation": "occurred"}, now)
        put(self.db, "event_date", {"event_id": eid, "ref_date": ref_date, "relation": "researched"}, now)
        for m in e["markets"]:
            put(self.db, "event_market", {"event_id": eid, "market": m}, now)
        return eid

    # ------------------------------------------------------------ 읽기
    def view(self, r: dict[str, Any], *, as_of: int | None = None, hind_until: int | None = None, full: bool = True) -> dict[str, Any]:
        """화면용. as_of 가 있으면 그때 알 수 있던 사건인지 표시. hind_until 뒤의 사후 전개는 뺀다."""
        cs = [c for c in str(r["countries"]).split(",") if c]
        k, basis = known_at({**r, "countries": cs})
        out = {k2: r[k2] for k2 in ("event_id", "title", "category", "importance", "status", "occurred_date", "occurred_time", "tz", "published_at", "facts", "evidence_level", "review_state")}
        out.update(countries=cs, country_names=[C.COUNTRIES.get(c, c) for c in cs], category_name=C.CATEGORIES.get(r["category"], "기타"), evidence_label=C.EVIDENCE[r["evidence_level"]],
                   confirmed=r["evidence_level"] in C.CONFIRMED or r["review_state"] == "confirmed", known_at=k, known_basis=KNOWN_KO[basis],
                   known_then=None if as_of is None else k <= as_of,
                   markets=[{"id": m[0], "name": C.MARKETS.get(m[0], m[0])} for m in self.db.rows("SELECT market FROM st_event_market WHERE event_id=? ORDER BY market", (r["event_id"],))])
        if full:
            lim = None if hind_until is None else datetime.fromtimestamp(hind_until, ZoneInfo("Asia/Seoul")).date().isoformat()
            out.update({k2: r[k2] for k2 in ("background", "market_link", "interpretation", "uncertain", "researched_at")},
                       aftermath=[x for x in json.loads(r["aftermath"] or "[]") if lim is None or x["date"] < lim], sources=self.sources(r["event_id"]))
        return out

    def sources(self, eid: str) -> list[dict[str, Any]]:
        lab = {"opened": "주소 확인됨", "admin": "관리자 확인", "failed": "주소가 열리지 않음", "mismatch": "제목이 달라 확인 필요", "unchecked": "확인 전"}
        return [{**{k: s[k] for k in ("url_hash", "url", "title", "publisher", "published_date", "source_rank", "check_state")}, "host": host_of(s["url"]), "check_label": lab[s["check_state"]],
                 "official": int(s["source_rank"]) <= 3} for s in self.db.query("SELECT * FROM st_event_source WHERE event_id=? ORDER BY source_rank, url", (eid,))]

    def get(self, eid: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM st_event WHERE event_id=?", (eid,))
        if r is None:
            raise KeyError(eid)
        return r

    def between(self, a: str, z: str, *, as_of: int, known_only: bool, status: str = "occurred", confirmed_only: bool = False, hind_until: int | None = None) -> list[dict[str, Any]]:
        """기간 안 사건(중요한 순). known_only 면 as_of 에 공개돼 있던 것만 → 미래 정보가 섞이지 않는다. 숨긴 사건은 뺀다."""
        rows = self.db.query("SELECT * FROM st_event WHERE status=? AND occurred_date BETWEEN ? AND ? AND review_state<>'hidden' ORDER BY importance DESC, occurred_date DESC, event_id",
                             (status, a, z))
        v = [self.view(r, as_of=as_of, hind_until=hind_until) for r in rows]
        return [e for e in v if (e["known_then"] or not known_only) and (e["confirmed"] or not confirmed_only)]

    def search(self, *, year: int | None = None, country: str | None = None, category: str | None = None, market: str | None = None, importance: int | None = None, q: str | None = None,
               page: int = 1, size: int = 20, hidden: bool = False) -> dict[str, Any]:
        w, p = ["1=1"], []
        if not hidden:
            w.append("e.review_state<>'hidden'")
        if year:
            w.append("e.occurred_date BETWEEN ? AND ?")
            p += [f"{int(year):04d}-01-01", f"{int(year):04d}-12-31"]
        for v, table, sql in ((country, C.COUNTRIES, "(',' || e.countries || ',') LIKE ?"), (category, C.CATEGORIES, "e.category=?"),
                              (market, C.MARKETS, "EXISTS (SELECT 1 FROM st_event_market m WHERE m.event_id=e.event_id AND m.market=?)")):
            if v:
                if v not in table:
                    raise ValueError("목록에 없는 검색 조건입니다")
                w.append(sql)
                p.append(f"%,{v},%" if table is C.COUNTRIES else v)
        if importance:
            w.append("e.importance>=?")
            p.append(int(importance))
        if q and q.strip():
            k = "%" + re.sub(r"([\\%_])", r"\\\1", q.strip()[:60].lower()) + "%"
            w.append("(LOWER(e.title) LIKE ? ESCAPE '\\' OR LOWER(e.facts) LIKE ? ESCAPE '\\')")
            p += [k, k]
        cond = " AND ".join(w)
        n = int(self.db.scalar(f"SELECT COUNT(*) FROM st_event e WHERE {cond}", p))
        rows = self.db.query(f"SELECT e.* FROM st_event e WHERE {cond} ORDER BY e.occurred_date DESC, e.importance DESC, e.event_id LIMIT ? OFFSET ?", [*p, size, (max(1, page) - 1) * size])
        return {"total": n, "page": max(1, page), "size": size, "items": [self.view(r, full=False) for r in rows],
                "years": [int(x[0]) for x in self.db.rows("SELECT DISTINCT SUBSTR(occurred_date, 1, 4) AS y FROM st_event ORDER BY y DESC")]}

    # ------------------------------------------------------------ 관리자 재검토
    def review(self, eid: str, state: str, now: int) -> None:
        if state not in ("none", "confirmed", "hidden"):
            raise ValueError("상태는 none·confirmed·hidden")
        put(self.db, "event", {**self.get(eid), "review_state": state}, now)

    def confirm_source(self, eid: str, url_hash: str, ok: bool, now: int) -> None:
        s = self.db.one("SELECT * FROM st_event_source WHERE event_id=? AND url_hash=?", (eid, url_hash))
        if s is None:
            raise KeyError(url_hash)
        put(self.db, "event_source", {**s, "check_state": "admin" if ok else "failed", "checked_at": now}, now)
        put(self.db, "event", {**self.get(eid), "evidence_level": evidence(self.db.query("SELECT * FROM st_event_source WHERE event_id=?", (eid,)))}, now)
