"""분석 결과 + 저장된 사건 → 여덟 장면. 순수 함수(DB·NAS·AI 접근 없음)라 같은 입력이면 같은 이야기가 나온다.

문장마다 kind(fact 데이터 사실 / event 출처 확인 사건 / interp 해석)와 근거(src: [지표, 공급처], obs: 기준일)를 붙인다.
사건과 시세 변화를 원인·결과로 잇지 않고 나란히 놓는다. 자료가 없으면 문장을 만들지 않고 빠진 이유를 남긴다.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from ..aistory.events import sha
from . import VERSION
from .words import FACTORS, THEMES, WATCH, WATCH_BASE, josa

US = ("IDX.US.DJI", "IDX.US.SPX", "IDX.US.COMP", "IDX.US.SOX", "IDX.US.VIX")
KR = ("IDX.KR.KOSPI", "IDX.KR.KOSDAQ")
FLOWS = ("FLOW.KR.KOSPI.FOREIGN_NET", "FLOW.KR.KOSPI.INSTITUTION_NET")
SITUATION = ("IDX.US.SPX", "IDX.KR.KOSPI", "FX.USDKRW", "FX.USDKRW.BOK_BASE", "CMD.WTI", "RATE.US.UST10Y")
SHORT = {"IDX.US.DJI": "다우", "IDX.US.SPX": "S&P500", "IDX.US.COMP": "나스닥", "IDX.US.SOX": "반도체지수(SOX)", "IDX.US.VIX": "변동성지수(VIX)", "IDX.KR.KOSPI": "코스피", "IDX.KR.KOSDAQ": "코스닥",
         "FX.USDKRW": "원·달러 환율", "FX.USDKRW.BOK_BASE": "원·달러 환율(매매기준율)", "FX.DXY": "달러지수", "CMD.WTI": "WTI 유가", "CMD.GOLD": "금", "CMD.COPPER": "구리", "CMD.BRENT": "브렌트유",
         "RATE.US.UST10Y": "미국 10년 금리", "RATE.US.UST2Y": "미국 2년 금리", "RATE.KR.KTB3Y": "국고채 3년 금리", "RATE.KR.KTB10Y": "국고채 10년 금리", "RATE.KR.BASE": "한국은행 기준금리"}
GROUP_KO = {"kr": "국내 지수", "us": "미국 지수", "world": "해외 지수", "cmd": "원자재", "fx": "환율", "rate": "금리", "flow": "국내 수급"}
LEVEL_KO = {"FULL": "주요 자료 모두 확보", "PARTIAL": "일부 자료 확보", "MACRO_ONLY": "환율·금리·원자재 자료만 확보", "DOMESTIC_ONLY": "국내 시장 자료만 확보", "OVERSEAS_ONLY": "해외 시장 자료만 확보",
            "NO_DATA": "이야기를 만들 자료 없음"}
HORIZON = (("prev_close", "당일"), ("d1", "1거래일"), ("d3", "3거래일"), ("d5", "5거래일"), ("d20", "20거래일"))
EVENT_KEYS = ("event_id", "title", "occurred_date", "occurred_time", "tz", "category_name", "country_names", "importance", "markets", "facts", "background", "market_link", "interpretation",
              "uncertain", "evidence_label", "confirmed", "known_at", "known_basis", "known_then", "aftermath")


def md(d: str) -> str:
    x = date.fromisoformat(d)
    return f"{x.month}월 {x.day}일"


def flat(v: float, unit: str) -> bool:
    return abs(v) < (0.5 if unit == "bp" else 0.05)


def moved(v: float, unit: str) -> str:
    if flat(v, unit):
        return "거의 그대로였습니다"
    n = f"{abs(v):.0f}bp" if unit == "bp" else f"{abs(v):.1f}%"
    return f"{n} {'올랐' if v > 0 else '내렸'}습니다"


def two(parts: list[tuple[str, float, str]]) -> str:
    """[(이름, 변화, 단위)] → '코스피는 1.0% 올랐고, 코스닥은 0.2% 내렸습니다'."""
    out = []
    for i, (n, v, u) in enumerate(parts):
        t = f"{josa(n, '은', '는')} {moved(v, u)}"
        if i < len(parts) - 1:
            w = parts[i + 1][1]
            t = t.removesuffix("습니다") + ("고" if flat(v, u) or flat(w, u) or (v > 0) == (w > 0) else "지만")
        out.append(t)
    return ", ".join(out)


def names(xs: list[str]) -> str:
    """['환율', '금리'] → '환율과 금리'. 셋 이상은 쉼표로 잇는다."""
    if len(xs) < 2:
        return "".join(xs)
    return f"{', '.join(xs[:-2] + [''])}{josa(xs[-2], '과', '와')} {xs[-1]}"


def data_level(ok: set[str], core: dict[str, bool]) -> str:
    """확보 수준(STOCK-FIX-02). ok = 유효한 값이 있는 묶음(kr·us·world·cmd·fx·rate·flow).
    FULL: 코스피·S&P500·미국 10년 금리·원·달러 환율·원자재가 모두 있음 / 한 갈래(국내·해외·거시)만 있으면 *_ONLY / 두 갈래 이상이면 PARTIAL / 없으면 NO_DATA."""
    if core and all(core.values()):
        return "FULL"
    side = [k for k, g in (("DOMESTIC_ONLY", {"kr", "flow"}), ("OVERSEAS_ONLY", {"us", "world"}), ("MACRO_ONLY", {"cmd", "fx", "rate"})) if ok & g]
    return "NO_DATA" if not side else side[0] if len(side) == 1 else "PARTIAL"


def slim_event(e: dict[str, Any]) -> dict[str, Any]:
    out = {k: e.get(k) for k in EVENT_KEYS}
    out["sources"] = [{k: s[k] for k in ("title", "publisher", "host", "url", "published_date", "check_label", "official")} for s in e.get("sources") or []]
    return out


class Builder:
    def __init__(self, state: dict[str, Any], sim: dict[str, Any], events: dict[str, Any], expect: dict[str, str]) -> None:
        self.st, self.sim, self.ev, self.expect = state, sim, events, expect
        self.ind = {x["series_id"]: x for g in state["groups"] for x in g["items"]}
        self.newer = {x["series_id"]: x for x in state.get("newer") or [] if x.get("ok")}
        # 유효 기간이 지난 값이 들어간 상태는 '지금의 변화'로 말하지 않는다
        self.axes = [a for a in state["axes"] if not any(self.old(self.ind.get(u["series_id"])) for u in a["inputs"])]
        self.ax = {a["axis"]: a for a in self.axes}
        self.sents: list[dict[str, Any]] = []
        self.phase = state["when"]["phase"]

    # ------------------------------------------------------------ 문장·숫자
    def say(self, scene: str, text: str, kind: str = "fact", *, cls: str = "calc", src: list[list[str]] | None = None, obs: str | None = None, event_id: str | None = None) -> dict[str, Any]:
        s = {"id": f"{scene}{sum(x['id'].startswith(scene) for x in self.sents) + 1}", "text": text, "kind": kind, "class": cls, "src": src or [], "obs": obs, "event_id": event_id}
        self.sents.append(s)
        return s

    @staticmethod
    def old(x: dict[str, Any] | None) -> bool:
        """이야기에 쓰기에는 너무 오래된 값인지(지표별 유효 거래일 수, 분석 설정 story_max_sessions)."""
        return bool(x and (x.get("fresh") or {}).get("old"))

    def ok(self, sid: str) -> dict[str, Any] | None:
        x = self.ind.get(sid)
        return x if x and x.get("ok") and not self.old(x) else None

    def when(self, x: dict[str, Any]) -> str:
        """최신이 아닌 값 앞에 붙이는 기준일('12월 18일 기준 '). 최신이면 빈 글자."""
        return "" if (x.get("fresh") or {}).get("status", "current") == "current" else f"{md(x['obs_date'])} 기준 "

    def ax_when(self, a: dict[str, Any]) -> str:
        late = [x["obs_date"] for u in a["inputs"] if (x := self.ind.get(u["series_id"])) and self.when(x)]
        return f"({md(min(late))} 기준) " if late else ""

    def src(self, *sids: str) -> list[list[str]]:
        return [[s, x["provider_id"]] for s in sids if (x := self.ok(s))]

    def row(self, sid: str, x: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """숫자 한 줄. 자료가 없으면 None(화면에서 숨기고 '빠진 자료'에만 적는다)."""
        x = x or self.ok(sid)
        if x is None:
            return None
        out = {"series_id": sid, "name": SHORT.get(sid, x["name"]), "kind": x["kind"], "unit": x["unit"], "change_unit": x["change_unit"], "obs_date": x["obs_date"], "provider_id": x["provider_id"],
               "known_at_kst": x["known_at_kst"], "estimated": x["known_estimated"], "suspect": x["suspect"],
               "method": x.get("method"), "method_ko": x.get("method_ko"), "fresh": x.get("fresh")}
        if x["kind"] == "flow":                    # 금액 단위를 확인하지 못해 방향과 연속일만 보인다
            return {**out, "direction": "순매수" if x["value"] > 0 else "순매도" if x["value"] < 0 else "0", "streak": abs(x["streak"] or 0)}
        return {**out, "value": x["value"], "d1": x["changes"].get("1"), "d5": x["changes"].get("5"), "d20": x["changes"].get("20")}

    def rows(self, ids: tuple[str, ...]) -> list[dict[str, Any]]:
        return [r for s in ids if (r := self.row(s))]

    def stale(self, obs: str | None, market: str) -> str | None:
        want = self.expect[market]
        return None if obs is None or obs >= want else f"{md(want)} 자료가 아직 없어 {md(obs)} 값을 보여 줍니다."

    # ------------------------------------------------------------ 장면 2 간밤에 무슨 일이 있었나
    def overnight(self) -> dict[str, Any]:
        rows = self.rows(US)
        lines, spx = [], next((r for r in rows if r["series_id"] == "IDX.US.SPX" and r["d1"] is not None), None)
        obs = max((r["obs_date"] for r in rows if r["kind"] == "price" and r["series_id"] != "IDX.US.VIX"), default=None)
        note = self.stale(obs, "us")
        if spx:
            when = "간밤 미국 시장에서" if note is None else f"가장 최근 미국 거래일({md(spx['obs_date'])})에"
            ps = [("S&P500", spx["d1"], "%")]
            comp = next((r for r in rows if r["series_id"] == "IDX.US.COMP" and r["obs_date"] == spx["obs_date"] and r["d1"] is not None), None)
            ids = ["IDX.US.SPX"]
            if comp:
                ps.append(("나스닥", comp["d1"], "%"))
                ids.append("IDX.US.COMP")
            lines.append(self.say("o", f"{when} {two(ps)}.", src=self.src(*ids), obs=spx["obs_date"]))
        sox = next((r for r in rows if r["series_id"] == "IDX.US.SOX" and r["d1"] is not None), None)
        if sox and spx and sox["obs_date"] == spx["obs_date"] and abs(sox["d1"] - spx["d1"]) >= 1:
            lines.append(self.say("o", f"반도체지수는 {moved(sox['d1'], '%')}. S&P500보다 {'나은' if sox['d1'] > spx['d1'] else '못한'} 성적입니다.", src=self.src("IDX.US.SOX", "IDX.US.SPX"), obs=sox["obs_date"]))
        vix = next((r for r in rows if r["series_id"] == "IDX.US.VIX"), None)
        if vix:
            lines.append(self.say("o", f"시장의 불안을 나타내는 변동성지수(VIX)는 {vix['value']:.1f}입니다.", cls="raw", src=self.src("IDX.US.VIX"), obs=vix["obs_date"]))
        ev = sorted((slim_event(e) for e in self.ev["recent"]), key=lambda e: (e["occurred_date"], e["occurred_time"] or "99"))
        for e in sorted(ev, key=lambda e: -e["importance"])[:3]:
            self.say("e", f"{md(e['occurred_date'])} {e['title']}({e['evidence_label']})", "event", cls="event", obs=e["occurred_date"], event_id=e["event_id"])
        return {"rows": rows, "lines": lines, "events": ev, "us_date": obs, "stale": note}

    # ------------------------------------------------------------ 장면 3 세계시장 이야기
    def world(self) -> list[dict[str, Any]]:
        out = []
        for t in THEMES:
            lead = next((r for s in t["lead"] if (r := self.row(s)) and r["d5"] is not None), None)      # type: ignore[union-attr]
            if lead is None:
                continue
            u = lead["change_unit"]
            d = "flat" if abs(lead["d5"]) < (3 if u == "bp" else 0.5) else "up" if lead["d5"] > 0 else "down"
            val = f"{lead['value']:.2f}%" if u == "bp" else f"{lead['value']:,.1f}"
            txt = f"{self.when(lead)}{josa(lead['name'], '은', '는')} {val}이고, 최근 5거래일 동안 {moved(lead['d5'], u)}."
            if lead["d20"] is not None and not flat(lead["d20"], u):
                txt += f" 20거래일로 보면 {moved(lead['d20'], u)}."
            sids = [lead["series_id"]]
            lines = [self.say("w", txt, src=self.src(*sids), obs=lead["obs_date"])]
            if t["key"] == "energy" and (cu := self.row("CMD.COPPER")) and cu["d5"] is not None:
                lines.append(self.say("w", f"{self.when(cu)}구리는 최근 5거래일 동안 {moved(cu['d5'], '%')}.", src=self.src("CMD.COPPER"), obs=cu["obs_date"]))
            krw = {"FX.USDKRW", "FX.USDKRW.BOK_BASE"}
            chart, paths = [], self.sim.get("current_paths") or {}
            for s in t["chart"]:                                                    # type: ignore[union-attr]
                if s in paths and not (s in krw and any(c["series_id"] in krw for c in chart)):
                    chart.append({"series_id": s, "name": SHORT.get(s, s), "mode": paths[s]["mode"], "from": paths[s]["from"], "y": paths[s]["y"], "date0": paths[s]["date0"]})
            out.append({"key": t["key"], "title": t["title"], "what": t["what"], "direction": d, "lines": lines, "path": self.say("p", str(t[d]), "interp", cls="derived", src=self.src(*sids)),
                        "chart": chart, "rows": self.rows(t["items"])})                 # type: ignore[arg-type]
        return out

    # ------------------------------------------------------------ 장면 4 우리 시장
    def korea(self) -> dict[str, Any]:
        rows = []
        for s in KR:                               # 고른 공급처보다 최근 거래일이 있는 다른 공급처가 있으면 그 공급처 값만으로 한 줄(이어 붙이지 않음)
            n = self.newer.get(s)
            if (r := self.row(s, n if n and not self.old(n) else None)) is not None:
                rows.append(r)
        obs = max((r["obs_date"] for r in rows), default=None)
        label = {"pre": "직전 거래일 종가", "intraday": "직전 거래일 종가(이날 값은 아직 확정 전)", "post": f"{md(self.st['when']['date'])} 종가"}[self.phase]
        note = self.stale(obs, "kr")
        if note:
            label = f"{md(obs)} 종가"                # type: ignore[arg-type]
        # 한 지수만 늦은 경우(예: 코스피는 그날 종가, 코스닥은 이전 거래일)는 위 안내에 안 나오므로 따로 알린다
        want = max(self.expect["kr"], obs or "") if note is None else obs
        late = " ".join(f"{josa(r['name'], '은', '는')} {md(want)} 종가가 아직 없어 {md(r['obs_date'])} 값입니다." for r in rows if r["obs_date"] < want) or None      # type: ignore[arg-type,operator]
        lines = []
        for d in sorted({r["obs_date"] for r in rows if r["d1"] is not None}, reverse=True):      # 기준일이 다른 지수를 한 문장에 섞지 않는다
            rs = [r for r in rows if r["d1"] is not None and r["obs_date"] == d]
            day = md(d)                            # '오늘'이라고 쓰지 않는다: 저장된 이야기는 휴장일·다음 날에도 다시 보인다
            how = " 1분봉을 하루로 모아 계산한 값입니다." if all(r["method"] == "minute" for r in rs) else ""
            lines.append(self.say("k", f"{day} {two([(r['name'], r['d1'], '%') for r in rs])}.{how}", src=[[r["series_id"], r["provider_id"]] for r in rs], obs=d))
        rel = next((x for x in self.st["relations"]["equity"] if x["id"] == "IDX.KR.KOSPI|IDX.US.SPX"), None)
        if rel and rel.get("ok") and rel["diff"].get("20") is not None and self.ok("IDX.KR.KOSPI") and self.ok("IDX.US.SPX"):
            g = rel["diff"]["20"]
            lines.append(self.say("k", f"최근 20거래일로 보면 코스피는 S&P500보다 {abs(g):.1f}%p {'더 나은' if g > 0 else '뒤처진'} 성적입니다." if abs(g) >= 1 else "최근 20거래일로 보면 코스피와 S&P500의 성적은 비슷합니다.",
                                  src=self.src("IDX.KR.KOSPI", "IDX.US.SPX"), obs=rel["a_date"]))
        flows = self.rows(FLOWS)
        for r in flows:
            r["name"] = "외국인" if "FOREIGN" in r["series_id"] else "기관"
            if r["streak"]:
                txt = f"{'외국인은' if r['name'] == '외국인' else '기관은'} 코스피에서 {r['streak']}거래일 연속 {r['direction']}했습니다." if r["streak"] > 1 else f"{'외국인은' if r['name'] == '외국인' else '기관은'} 코스피에서 {r['direction']}했습니다."
                lines.append(self.say("k", txt, src=self.src(r["series_id"]), obs=r["obs_date"]))
        good, bad = [], []
        for key, (sign, up, down) in FACTORS.items():
            a = self.ax.get(key)
            if not a or not a.get("level"):
                continue
            src = [[u["series_id"], u["provider_id"]] for u in a["inputs"]]
            f = {"title": a["label"], "fact": self.say("f", f"{a['label']}: {self.ax_when(a)}{a['basis']}.", cls="derived", src=src, obs=a["obs_date"]),
                 "why": self.say("p", up if a["level"] > 0 else down, "interp", cls="derived", src=src), "level": abs(a["level"])}
            (good if sign * a["level"] > 0 else bad).append(f)
        for x in (good, bad):
            x.sort(key=lambda f: -f["level"])
        missing = [m["what"] for m in self.st["not_available"]] + [SHORT.get(s, s) for s in KR if not any(r["series_id"] == s for r in rows)] + ([] if len(flows) == 2 else ["외국인·기관 수급 일부"])
        return {"rows": rows, "flows": flows, "basis": label, "stale": note, "late": late, "now": self.now(), "lines": lines, "good": good[:4], "bad": bad[:4], "events": [e["event_id"] for e in self.ev["recent"] if "한국" in (e.get("country_names") or [])],
                "missing": missing, "flow_note": "순매수 금액은 공급처 단위를 확인하기 전이라 방향과 연속일만 보여 줍니다." if flows else None}

    def now(self) -> dict[str, Any] | None:
        """장중 이야기에만: 그때까지의 지수 등락(확정 전). 일별 값·상태 축·유사 시장 계산에는 섞지 않는다."""
        x = self.st.get("intraday") if self.phase == "intraday" else None
        rows = [{**{k: i[k] for k in ("series_id", "name", "provider_id", "value", "at", "d1", "source")}, "obs_date": i["date"], "change_unit": "%"}
                for i in (x or {}).get("items") or [] if i.get("d1") is not None]
        if not rows:
            return None
        lines = [self.say("n", f"{md(r['obs_date'])} {r['at']}까지 {josa(r['name'], '은', '는')} 직전 거래일 종가보다 {moved(r['d1'], '%')}(장중 값, 확정 아님).".replace("직전 거래일 종가보다 거의", "직전 거래일 종가와 거의"),
                          src=[[r["series_id"], r["provider_id"]]], obs=r["obs_date"]) for r in rows]
        return {"rows": rows, "lines": lines}

    # ------------------------------------------------------------ 장면 5·6 비슷했던 과거와 그때의 사건
    def similar(self) -> dict[str, Any]:
        out = []
        for c in self.sim["cases"][:3]:
            it = {x["series_id"]: x for x in c["items"]}
            sit = [f"{SHORT[s]} {x['then']['r20']:+.0f}bp" if x["kind"] == "rate" else f"{SHORT[s]} {x['then']['r20']:+.1f}%" for s in SITUATION
                   if (x := it.get(s)) and x["mode"] == "move" and x["then"].get("r20") is not None][:3]
            ev = [slim_event(e) for e in self.ev["cases"].get(c["date"], [])]
            top = next((e for e in sorted(ev, key=lambda e: -e["importance"]) if e["known_then"] and e["importance"] >= 3), None)
            y, m, _ = c["date"].split("-")
            when = f"{y}년 {int(m)}월"
            o = c["outcome"].get("IDX.KR.KOSPI") or {}
            out.append({"date": c["date"], "rank": c["rank"], "title": f"{when} — {top['title']}" if top else f"{y}년 {md(c['date'])} 전후", "title_event": top["event_id"] if top else None,
                        "score": c["score"], "percentile": c["percentile"], "coverage": c["coverage"], "span": c["span"], "situation": f"그 전 20거래일: {', '.join(sit)}" if sit else None,
                        "alike": [x["name"] for x in c["alike"]], "unlike": [x["name"] for x in c["unlike"]], "after": {k: o.get(k) for k in ("d5", "d20")},
                        "then": [e for e in ev if e["known_then"]], "hindsight": [e for e in ev if not e["known_then"]]})
        pop, qc = self.sim["population"], self.sim.get("query_coverage")
        short = f"지금 자료의 충족률이 {qc:.0f}%로 비교 기준({self.sim['conditions']['min_coverage']:.0f}%)에 못 미쳐 닮은 때를 고르지 않았습니다." if self.sim.get("query_note") else None
        lines = []
        if out:
            p = out[0]["percentile"]
            rank = f"비교한 {pop['n']:,}일 가운데 상위 {max(0.1, 100 - p['value']):.1f}% 안에 드는 닮은 정도입니다" if p and p["reliable"] else "비교할 과거가 적어 순위는 참고만 해 주세요"
            src = sorted({(x["series_id"], x["provider_id"]) for x in self.sim["cases"][0]["items"]})
            lines.append(self.say("s", f"지금과 가장 닮은 때는 {out[0]['date'].split('-')[0]}년 {md(out[0]['date'])} 무렵이며, {rank}.", cls="derived", src=[list(x) for x in src], obs=out[0]["date"]))
        return {"cases": out, "lines": lines, "population": pop, "query_note": short, "period": self.sim["period"], "unavailable": self.sim.get("unavailable"),
                "note": "닮은 정도는 확률이 아닙니다. 과거와 비슷하다고 같은 결과가 나오는 것은 아닙니다."}

    # ------------------------------------------------------------ 장면 7 그 뒤 시장은
    def after(self) -> dict[str, Any]:
        n = "10" if len(self.sim["cases"]) >= 10 else "5"
        used = self.sim["cases"][:int(n)]
        merge = self.phase != "post"                       # 장전·장중 기준이면 1거래일 = 그날 종가까지라 '당일'과 같다
        markets = []
        for s, m in self.sim["markets"].items():
            top, rows = m["top"][n], []
            for k, l in HORIZON:
                if merge and k == "d1":
                    continue
                a, b = top[k], m["baseline"][k]
                rows.append({"key": k, "label": "당일(1거래일)" if merge and k == "prev_close" else l, **{q: a.get(q) for q in ("n", "valid", "up", "down", "flat", "mean", "median", "max", "min")},
                             "base": {q: b.get(q) for q in ("valid", "up_ratio", "median", "mean")}})
            ps = [c["paths"][s] for c in used if s in c["paths"] and c["paths"][s]["mode"] == "index"]
            full = [p["y"][-p["from"]:] for p in ps if len(p["y"]) + p["from"] >= 21]
            med = [round(sorted(y[k] for y in full)[len(full) // 2] if len(full) % 2 else sum(sorted(y[k] for y in full)[len(full) // 2 - 1:len(full) // 2 + 1]) / 2, 2) for k in range(21)] if len(full) >= 3 else []
            markets.append({"series_id": s, "name": m["name"], "provider_id": m.get("provider_id"), "rows": rows, "paths": [y[:21] for y in full], "median": med})
        lines = []
        if markets and used:
            r5 = next(r for r in markets[0]["rows"] if r["key"] == "d5")
            if r5["valid"]:
                src = [[markets[0]["series_id"], self.sim["markets"][markets[0]["series_id"]]["provider_id"]]]
                lines.append(self.say("a", f"닮았던 {r5['valid']}번 가운데 5거래일 뒤 {josa(markets[0]['name'], '이', '가')} 오른 것은 {r5['up']}번, 내린 것은 {r5['down']}번이었습니다."
                                      + (f" 닮지 않은 날까지 모두 세면 오른 비율은 {r5['base']['up_ratio']:.0f}%였습니다." if r5["base"]["up_ratio"] is not None else ""), cls="derived", src=src))
        self.after_sig = after_signal(markets) if used else None
        cov = [c["coverage"] for c in used]
        return {"n": len(used), "markets": markets, "signal": self.after_sig, "lines": lines, "coverage": round(sum(cov) / len(cov)) if cov else None, "measure": self.sim["measure"]["text"], "few": len(used) < 10,
                "note": "지난 기록을 센 것이며 앞으로 오를 확률이 아닙니다."}

    # ------------------------------------------------------------ 장면 8 오늘 주목할 것
    def watch(self) -> dict[str, Any]:
        items = []
        sg = getattr(self, "after_sig", None)
        if sg and sg["strong"]:                    # 장면 7의 결과가 한쪽으로 크게 기울었으면(표본이 충분할 때만) '주목할 것' 첫 줄로 잇는다
            items.append({"title": f"{josa(sg['name'], '이', '가')} 닮은 과거처럼 움직이는지",
                          "fact": sg["short"], "why": self.say("p", "닮은 정도는 확률이 아니지만, 비슷했던 때 뒤의 결과가 한쪽으로 크게 기울어 지수 방향을 먼저 확인할 만합니다.", "interp", cls="derived", src=sg["src"]),
                          "obs": None, "from": "after"})
        for a in sorted((a for a in self.axes if a.get("level") and a["axis"] in WATCH), key=lambda a: (-abs(a["level"]), a["axis"]))[:4]:
            w, why = WATCH[a["axis"]]
            src = [[u["series_id"], u["provider_id"]] for u in a["inputs"]]
            items.append({"title": w, "fact": f"{self.ax_when(a)}{a['basis']}", "why": self.say("p", why, "interp", cls="derived", src=src), "obs": a["obs_date"]})
        used = {u["series_id"] for a in self.axes if a.get("level") and a["axis"] in WATCH for u in a["inputs"]}
        for sid, why in WATCH_BASE:                # 크게 튀는 것이 없을 때: 가지고 있는 지표 가운데 우리 시장과 이어지는 것
            if len(items) >= (3 if sg else 2) or sid in used or (r := self.row(sid)) is None or r["d5"] is None:
                continue
            val = f"{r['value']:.2f}%" if r["change_unit"] == "bp" else f"{r['value']:,.1f}"
            items.append({"title": r["name"], "fact": f"{self.when(r)}{val}, 최근 5거래일 동안 {moved(r['d5'], r['change_unit'])}", "why": self.say("p", why, "interp", cls="derived", src=self.src(sid)),
                          "obs": r["obs_date"]})
            if sid.startswith("FX.USDKRW"):
                used |= {"FX.USDKRW", "FX.USDKRW.BOK_BASE"}
        sch = sorted((slim_event(e) for e in self.ev["upcoming"]), key=lambda e: (e["occurred_date"], e["occurred_time"] or "99"))[:8]
        for e in sch[:3]:
            self.say("e", f"{md(e['occurred_date'])} 예정: {e['title']}({e['evidence_label']})", "event", cls="event", obs=e["occurred_date"], event_id=e["event_id"])
        cal = self.ev.get("calendar") or []            # 시장 일정(만기·공식 발표). 문장(sents)에는 넣지 않아 외부 AI 로 나가지 않는다
        return {"items": items, "schedule": sch, "calendar": cal, "headline": self.ev.get("headline"), "expiry": self.ev.get("expiry"), "schedule_note": None if sch or cal else "출처가 확인된 예정 일정이 아직 없습니다.", "note": "무엇을 볼지 알려 드리는 것이며 사거나 팔라는 뜻이 아닙니다."}

    # ------------------------------------------------------------ 장면 1 오늘 시장을 한마디로
    def summary(self, over: dict[str, Any], kr: dict[str, Any], sim: dict[str, Any], watch: dict[str, Any], world: list[dict[str, Any]], have: list[str]) -> dict[str, Any]:
        """have = 유효한 값이 있는 묶음. 주식 지수가 없으면 시장 전체가 잔잔하다거나 올랐다고 말하지 않는다."""
        eq = [x for g in self.st["groups"] if g["key"] in ("kr", "us", "world") for x in g["items"] if x["series_id"] != "IDX.US.VIX" and self.ok(x["series_id"])] + list(self.newer.values())
        stocks = any((x.get("fresh") or {}).get("status") != "delayed" for x in eq)
        hot = sorted((a for a in self.axes if a.get("level") and a["axis"] not in ("equity", "coupling")), key=lambda a: (-abs(a["level"]), a["axis"]))
        vol = next((a["level"] for a in hot[:2] if a["axis"] == "volatility"), 0)
        rest = [a["label"] for a in hot if a["axis"] != "volatility"]
        mood = "크게 출렁이는 시장" if vol >= 2 else "출렁이는 시장" if vol > 0 else "잔잔한 시장"
        if vol:
            title = f"{rest[0]} 속 {mood}" if rest else mood
        elif len(rest) >= 2:
            title = f"{rest[0]} 속 {rest[1]}"
        elif not stocks:
            title = rest[0] if rest else f"{josa(names([GROUP_KO[g] for g in have]), '은', '는')} 큰 움직임 없는 편"
        else:
            title = f"{rest[0]}, 다른 곳은 잔잔" if rest else "크게 튀는 움직임 없는 잔잔한 시장"
        now = kr["now"]
        ks = next((r for r in now["rows"] if r["series_id"] == "IDX.KR.KOSPI"), None) if now else None
        if ks:                                     # 장중: 오늘 코스피가 먼저, 뒤에 최근 흐름. '다른 곳은 잔잔'처럼 오늘 장과 어긋날 수 있는 말은 쓰지 않는다
            v = "보합" if flat(ks["d1"], "%") else f"{abs(ks['d1']):.1f}% {'상승' if ks['d1'] > 0 else '하락'}"
            trend = rest[0] if rest else mood if vol else None
            title = f"코스피 {v}({ks['at']} 장중, 확정 아님)" + (f", 최근 흐름은 {trend}" if trend else "")
        lines = [*(kr["lines"][:1] if self.phase == "post" else over["lines"][:1]), *(over["lines"][:1] if self.phase == "post" else kr["lines"][:1])]
        sg = getattr(self, "after_sig", None)
        if sg and sg["strong"]:                    # 장면 7까지 내려가야 보이던 결과를 첫 줄에 둔다(표본이 적으면 장면 7에만 둔다)
            lines.insert(0, self.say("h", sg["text"], cls="derived", src=sg["src"]))
        if kr["bad"]:                              # 부담 조건이 있으면 헤드라인과 함께 보이게 한다
            src = [x for f in kr["bad"] for x in f["fact"]["src"]]
            lines.insert(1, self.say("h", f"국내 주식에 부담이 되는 조건: {names([f['title'] for f in kr['bad'][:3]])}.", cls="derived", src=src))
        if len(lines) < 2:                         # 지수 자료가 모자라면 환율·금리·원자재로 채운다
            lines += [t["lines"][0] for t in world][:3 - len(lines)]
        top = next((e for e in sorted(over["events"], key=lambda e: -e["importance"]) if e["importance"] >= 4), None)
        if top:
            lines.append(next(s for s in self.sents if s["event_id"] == top["event_id"]))
        if hot:
            src = [[u["series_id"], u["provider_id"]] for u in hot[0]["inputs"]]
            lines.append(self.say("h", f"가장 눈에 띄는 변화는 '{hot[0]['label']}'입니다. {self.ax_when(hot[0])}{hot[0]['basis']}.", cls="derived", src=src, obs=hot[0]["obs_date"]))
        lines += sim["lines"][:1]
        if watch["items"] and len(lines) < 5:
            src = watch["items"][0]["why"]["src"]
            lines.append(self.say("h", f"먼저 볼 것은 {watch['items'][0]['title']}입니다.", "interp", cls="derived", src=src))
        if ks:
            lines.insert(0, now["lines"][0])        # type: ignore[index]
        return {"title": title, "lines": lines[:5], "caution": bool(sg and sg["strong"] and sg["dir"] == "down") or len(kr["bad"]) >= 2}


# 장면 7 '그 뒤 시장'의 기울기 규칙. 화면(홈 '오늘의 결론')도 이 값을 이야기 응답의 after_rule 로 받아 같은 규칙을 쓴다.
# min_valid·lean: 한쪽으로 기울었다고 세는 최소 조건. strong_valid: 대표 문장·시장 온도 가점으로 쓸 만큼 표본이 충분한가(그 아래는 참고용).
AFTER_RULE: dict[str, Any] = {"min_valid": 4, "lean": 0.7, "strong_valid": 10}


def after_signal(markets: list[dict[str, Any]], *, min_valid: int = AFTER_RULE["min_valid"], lean: float = AFTER_RULE["lean"],
                 strong_valid: int = AFTER_RULE["strong_valid"]) -> dict[str, Any] | None:
    """장면 7의 5거래일 뒤 결과가 한쪽으로 기울었는가(유효 사례 min_valid 이상, 한쪽 비율 lean 이상). 확률이 아니라 지난 기록을 센 것.
    strong: 유효 사례가 strong_valid 이상일 때만 True. 아니면 대표 문장·가점에 쓰지 않고 '표본 N번이라 참고용'으로만 보인다."""
    if not markets:
        return None
    m = markets[0]
    r = next((x for x in m["rows"] if x["key"] == "d5"), None)
    if not r or not r.get("valid") or r["valid"] < min_valid:
        return None
    up, down = r.get("up") or 0, r.get("down") or 0
    k, d = (down, "down") if down >= up else (up, "up")
    if k / r["valid"] < lean:
        return None
    med, base = r.get("median"), (r.get("base") or {}).get("median")
    nums = ", ".join(x for x in (f"가운데 값 {med:+.1f}%" if med is not None else "", f"보통 날 {base:+.1f}%" if base is not None else "") if x)
    verb = "내렸" if d == "down" else "올랐"
    name = m["name"]
    strong = r["valid"] >= strong_valid
    return {"dir": d, "valid": r["valid"], "k": k, "strong": strong, "strong_valid": strong_valid, "note": None if strong else f"표본 {r['valid']}번이라 참고용", "median": med, "base_median": base, "name": name, "series_id": m["series_id"],
            "src": [[m["series_id"], m.get("provider_id") or ""]] if m.get("provider_id") else [],
            "text": f"닮았던 과거 {r['valid']}번 중 {k}번은 5거래일 뒤 {josa(name, '이', '가')} {verb}습니다{f'({nums})' if nums else ''}.",
            "short": f"닮았던 {r['valid']}번 중 {k}번 5거래일 뒤 {'하락' if d == 'down' else '상승'}{f'({nums})' if nums else ''}"}


def build(state: dict[str, Any], sim: dict[str, Any], *, events: dict[str, Any], expect: dict[str, str]) -> dict[str, Any]:
    """events: {recent, upcoming, cases: {날짜: [...]}, calendar?, headline?}(이미 '그때 알 수 있던 것'으로 거른 것). expect: {us, kr} 있어야 할 최신 거래일."""
    b = Builder(state, sim, events, expect)
    over, world, kr = b.overnight(), b.world(), b.korea()
    simi, aft, watch = b.similar(), b.after(), b.watch()
    have = [g["key"] for g in state["groups"] if any(b.ok(x["series_id"]) for x in g["items"] if x["series_id"] != "IDX.US.VIX") or (g["key"] == "kr" and kr["rows"])]
    lead = {"IDX.KR.KOSPI": any(r["series_id"] == "IDX.KR.KOSPI" for r in kr["rows"]), **{s: b.ok(s) is not None for s in ("IDX.US.SPX", "RATE.US.UST10Y")},
            "fx": bool(b.ok("FX.USDKRW") or b.ok("FX.USDKRW.BOK_BASE")), "cmd": "cmd" in have}
    level = data_level(set(have), lead)
    summ = b.summary(over, kr, simi, watch, world, have)
    w, cov = state["when"], state["coverage"]
    core = [x for x in (*US, *KR, "RATE.US.UST10Y", "CMD.WTI", "CMD.GOLD") if b.ok(x) is None and not any(r["series_id"] == x for r in kr["rows"])]
    ready = "ready" if not core and not over["stale"] and not kr["stale"] and not kr["late"] else "partial"
    ids = list(dict.fromkeys([e["event_id"] for e in over["events"]] + [e["event_id"] for e in watch["schedule"]] + [e["event_id"] for c in simi["cases"] for e in (*c["then"], *c["hindsight"])]))
    outdated = [{"name": SHORT.get(x["series_id"], x["name"]), "reason": f"마지막 값이 {md(x['obs_date'])}이라 오늘 이야기에 쓰기에는 오래됨"} for x in b.ind.values() if x.get("ok") and b.old(x)]
    live = {r["series_id"]: r for r in (kr["now"] or {}).get("rows") or []}      # 장중 등락이 있으면 목록 숫자는 그것으로(시각을 함께 적는다)
    heads = list({**{r["series_id"]: r for r in kr["rows"]}, **live}.values())
    body = {"version": VERSION, "title": summ["title"], "phase": w["phase"], "phase_ko": w["phase_ko"], "date": w["date"],
            "scenes": {"summary": summ, "overnight": over, "world": world, "korea": kr, "similar": simi, "after": aft, "watch": watch}, "sentences": b.sents,
            "scene_status": scene_status(over, world, kr, simi, aft, watch, sim),
            "readiness": {"state": ready, "label": "준비됨" if ready == "ready" else "일부 자료 없음", "level": level, "level_text": LEVEL_KO[level], "have": [GROUP_KO[g] for g in have],
                          "notice": None if level in ("FULL", "NO_DATA") else notice(have), "ok": cov["ok"], "total": cov["total"], "missing": [SHORT.get(s, b.ind.get(s, {}).get("name", s)) for s in core],
                          "excluded": [*outdated, *({"name": x["name"], "reason": x["reason"]} for x in state["excluded"])], "notes": state["notes"]},
            "basis": basis_rows(b, kr["rows"]), "sources": sorted({*state["sources"], *(r["provider_id"] for r in kr["rows"]), *(r["provider_id"] for r in live.values())}), "event_ids": ids,
            "digest": {"features": [a["label"] for a in b.axes if a.get("level")][:4], "events": [e["title"] for e in sorted(over["events"], key=lambda e: -e["importance"])[:3]],
                       "late": kr["late"],
                       "changes": [{**{k: r[k] for k in ("series_id", "name", "d1", "change_unit", "obs_date")}, **({"at": r["at"]} if r.get("at") else {})} for r in
                                   [*heads, *b.rows(("IDX.US.SPX", *(("FX.USDKRW",) if b.ok("FX.USDKRW") else ("FX.USDKRW.BOK_BASE",)), "RATE.US.UST10Y"))] if r["d1"] is not None]}}
    return {**body, "base_hash": sha(body, 40)}


def notice(have: list[str]) -> str:
    """일부 자료로 만든 이야기 위의 짧은 안내."""
    out = f"현재 확보된 {names([GROUP_KO[g] for g in have])} 자료를 중심으로 시장을 정리했습니다."
    no = [GROUP_KO[g] for g in ("kr", "us") if g not in have]
    return out + (f" {josa(names(no), '은', '는')} 아직 자료가 없어 다루지 않습니다." if no else "")


def basis_rows(b: Builder, kr: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """이 이야기에 쓴 지표마다 기준일·알 수 있게 된 시각·공급처·산출 방식. 이야기 날짜와 자료 날짜를 섞어 보지 않게 한다."""
    use = {r["series_id"]: r for r in kr}
    out = []
    for x in b.ind.values():
        r = use.get(x["series_id"]) or (b.row(x["series_id"]) if b.ok(x["series_id"]) else None)
        if r is not None:
            f = r["fresh"] or {}
            out.append({**{k: r[k] for k in ("series_id", "name", "provider_id", "obs_date", "known_at_kst", "estimated", "method", "method_ko")}, "status": f.get("status"), "status_ko": f.get("label"),
                        "holiday": bool(f.get("holiday_between")), "certainty": "종가만 확인(분봉 일부 부족)" if r["suspect"] and r["method"] == "minute" else "확인 필요 표시가 있는 값" if r["suspect"] else "확정"})
    return out


def scene_status(over: dict[str, Any], world: list[Any], kr: dict[str, Any], simi: dict[str, Any], aft: dict[str, Any], watch: dict[str, Any], sim: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """장면마다 따로 판단한다: ok(보여 줌) · limited(일부만) · no_data(자료 없음, 화면에서 접음) · error(계산 오류)."""
    def st(ok: bool, reason: str, *, part: str | None = None) -> dict[str, Any]:
        return {"state": "no_data", "reason": reason} if not ok else {"state": "limited", "reason": part} if part else {"state": "ok", "reason": None}
    un = sim.get("unavailable")
    if un:
        s = {"state": "error" if un["status"] == "error" else "no_data", "reason": un["reason"]}
    elif simi["cases"]:
        s = {"state": "ok", "reason": None}
    elif sim.get("limited") or simi["query_note"]:
        s = {"state": "limited", "reason": simi["query_note"] or "비교 조건을 채운 과거가 없습니다."}
    else:
        s = {"state": "no_data", "reason": "비교할 만큼 쌓인 과거 자료가 없습니다."}
    none = {"state": "error" if s["state"] == "error" else "no_data", "reason": s["reason"]}        # 닮은 때가 없으면 뒤이은 두 장면은 빈 카드로 되풀이하지 않는다
    past = any(c["then"] or c["hindsight"] for c in simi["cases"])
    return {"summary": {"state": "ok", "reason": None},
            "overnight": st(bool(over["rows"] or over["events"]), "미국 시장 지수 자료가 아직 없습니다.", part=None if over["rows"] else "미국 지수 자료가 없어 확인된 사건만 보여 줍니다."),
            "world": st(bool(world), "환율·금리·원자재 자료가 아직 없습니다."),
            "korea": st(bool(kr["rows"] or kr["flows"]), "코스피·코스닥·수급 자료가 아직 없습니다.", part=None if kr["rows"] else "지수 자료가 없어 수급만 보여 줍니다."),
            "similar": s,
            "then": none if not simi["cases"] else {"state": "ok", "reason": None} if past else {"state": "limited", "reason": "비슷했던 날에 연결된, 출처가 확인된 사건이 아직 없습니다."},
            "after": none if not simi["cases"] else st(any(r["valid"] for m in aft["markets"] for r in m["rows"]), "비슷했던 날 뒤의 국내 지수 기록이 모자랍니다."),
            "watch": st(bool(watch["items"] or watch["schedule"] or watch["calendar"]), "주목할 만한 움직임이나 확인된 일정이 없습니다.")}
