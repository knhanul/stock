"""11차: AI 해설. 검증된 기본 문장(근거 ID 포함)을 먼저 만들고, 선택적으로 OpenClaw 어댑터로 다듬는다.

이번 실행은 외부 통신 OFF: 어댑터는 구현돼 있지만 실제 전송은 차단되고, 시험은 모의 전송(MockTransport)으로만 한다.
AI 응답은 다음 중 하나라도 해당하면 버리고 기본 문장을 유지한다.
- 근거에 없는 숫자(수치 변경)        - 근거에 없는 원인 단정('때문', '영향으로', '덕분' 등)
- 유효시간(ttl) 초과(지연)            - 오류·시간 초과·서비스 중단, 빈 응답
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol

CAUSAL = ["때문", "영향으로", "덕분", "탓에", "여파로", "호재", "악재", "수혜", "세력", "매집"]
NUM_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")


class Transport(Protocol):
    def post(self, url: str, payload: dict[str, Any], timeout_s: float) -> dict[str, Any]: ...


class BlockedTransport:
    """외부 통신 OFF. 호출되면 예외."""

    def post(self, url: str, payload: dict[str, Any], timeout_s: float) -> dict[str, Any]:
        raise PermissionError("외부 AI 전송 차단(권한 미확인·이번 실행 외부 통신 OFF)")


@dataclass
class MockTransport:
    """시험용 모의 응답. mode: echo | change_number | add_cause | slow | error | down | empty"""
    mode: str = "echo"
    delay_s: float = 0.0
    clock: Callable[[], float] = time.time
    calls: int = 0

    def post(self, url: str, payload: dict[str, Any], timeout_s: float) -> dict[str, Any]:
        self.calls += 1
        delay = self.delay_s or (3600.0 if self.mode in ("slow", "late") else 0.0)  # 기본: 시간 초과·유효시간 초과가 나도록
        if self.mode == "down":
            raise ConnectionError("서비스 중단(모의)")
        if self.mode == "error":
            return {"error": "internal"}
        if self.mode == "slow" and delay > timeout_s:
            raise TimeoutError("응답 시간 초과(모의)")
        text = " ".join(s["text"] for s in payload["sentences"])
        if self.mode == "change_number":
            text = NUM_RE.sub(lambda m: f"{float(m.group().replace(',', '')) * 3 + 0.73:g}", text, count=1)
        elif self.mode == "add_cause":
            text = text + " 이는 외국인 매수 때문입니다."
        elif self.mode == "empty":
            text = ""
        else:
            text = "쉽게 말하면, " + text
        return {"text": text, "generated_at": payload["created_at"] + (delay if self.mode == "late" else 0)}


def _numbers(text: str) -> set[str]:
    out = set()
    for m in NUM_RE.findall(text):
        v = m.replace(",", "").lstrip("+")
        try:
            out.add(f"{float(v):.4g}")
        except ValueError:
            pass
    return out


def allowed_numbers(sentences: list[dict], evidence: dict[str, dict]) -> set[str]:
    nums = set()
    for s in sentences:
        nums |= _numbers(s["text"])
    for e in evidence.values():
        v = e.get("value")
        if isinstance(v, (int, float)):
            nums |= {f"{float(v):.4g}", f"{float(v) * 100:.4g}"}
    return nums


def validate(ai_text: str, sentences: list[dict], evidence: dict[str, dict], *, created_at: float, now: float, ttl_s: float) -> tuple[bool, str]:
    if not ai_text or not ai_text.strip():
        return False, "빈 응답"
    if now - created_at > ttl_s:
        return False, f"유효시간 {ttl_s:.0f}초 초과(지연 응답)"
    extra = _numbers(ai_text) - allowed_numbers(sentences, evidence)
    if extra:
        return False, f"근거에 없는 수치: {sorted(extra)[:3]}"
    base = " ".join(s["text"] for s in sentences)
    for w in CAUSAL:
        if w in ai_text and w not in base:
            return False, f"근거 없는 원인 표현('{w}')"
    return True, "통과"


class OpenClawAdapter:
    """OpenClaw 연동 어댑터. enabled=False(기본)면 전송하지 않고 기본 문장을 돌려준다."""

    def __init__(self, *, endpoint: str = "", enabled: bool = False, transport: Transport | None = None, timeout_s: float = 5.0,
                 ttl_s: float = 120.0, clock: Callable[[], float] = time.time, log: Callable[[dict], None] | None = None) -> None:
        self.endpoint = endpoint or "https://openclaw.invalid/v1/explain"
        self.enabled = enabled
        self.transport = transport or BlockedTransport()
        self.timeout_s, self.ttl_s, self.clock = timeout_s, ttl_s, clock
        self.log = log or (lambda r: None)

    def refine(self, sentences: list[dict], evidence: dict[str, dict], *, as_of_kst: str) -> dict[str, Any]:
        base = " ".join(s["text"] for s in sentences)
        created = self.clock()
        out = {"text": base, "source": "기본 문장", "ai_used": False, "evidence_ids": sorted({e for s in sentences for e in s.get("evidence", [])})}
        if not self.enabled:
            out["ai_status"] = "꺼짐(외부 통신 OFF·권한 미확인)"
            self.log({"verdict": "skipped", "reason": out["ai_status"]})
            return out
        payload = {"as_of_kst": as_of_kst, "created_at": created, "sentences": sentences,
                   "evidence": [{"id": k, "label": v["label"], "value": v["value"], "unit": v["unit"], "basis": v.get("basis")} for k, v in evidence.items()],
                   "rules": "수치를 바꾸지 말 것. 근거에 없는 원인을 덧붙이지 말 것. 한국어 일상어로 다듬기만 할 것."}
        try:
            resp = self.transport.post(self.endpoint, payload, self.timeout_s)
        except (PermissionError, ConnectionError, TimeoutError, OSError) as e:
            out["ai_status"] = f"실패 → 기본 문장 유지({type(e).__name__})"
            self.log({"verdict": "fallback", "reason": str(e)[:120]})
            return out
        if "error" in resp or "text" not in resp:
            out["ai_status"] = "오류 응답 → 기본 문장 유지"
            self.log({"verdict": "fallback", "reason": "error"})
            return out
        now = max(self.clock(), resp.get("generated_at", created))
        ok, why = validate(resp["text"], sentences, evidence, created_at=created, now=now, ttl_s=self.ttl_s)
        if not ok:
            out["ai_status"] = f"폐기({why}) → 기본 문장 유지"
            out["rejected_text"] = resp["text"][:500]
            self.log({"verdict": "rejected", "reason": why})
            return out
        out.update({"text": resp["text"], "source": "AI 다듬음(검증 통과)", "ai_used": True, "ai_status": "검증 통과"})
        self.log({"verdict": "accepted", "reason": "통과"})
        return out


def explain_market(repo, ctx, settings, *, transport: Transport | None = None, clock: Callable[[], float] = time.time) -> dict[str, Any]:
    from .market import market_snapshot

    snap = market_snapshot(repo, ctx, settings.observation_scope)  # /api/market 과 같은 계산 결과를 재사용

    def log(r: dict) -> None:
        repo.db.execute("INSERT INTO ai_logs (created_at, kind, verdict, reason, request, response) VALUES (?,?,?,?,?,?)",
                        (int(time.time()), "market", r["verdict"], r.get("reason"), json.dumps({"as_of": ctx.as_of}), None))

    enabled = bool(settings.ai_enabled and transport is not None)  # 실제 전송 수단은 이번 실행에서 주입하지 않는다
    ad = OpenClawAdapter(endpoint=settings.ai_endpoint, enabled=enabled, transport=transport, timeout_s=settings.ai_timeout_s,
                         ttl_s=settings.ai_ttl_s, clock=clock, log=log)
    r = ad.refine(snap["commentary"], snap["evidence"], as_of_kst=snap["evidence"].get("E-idx", {}).get("as_of_kst", ""))
    return r | {"base_sentences": snap["commentary"], "evidence": snap["evidence"]}
