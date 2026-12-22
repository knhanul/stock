#!/usr/bin/env python3
"""누니맥 ↔ 이야기가 있는 스톡 AI 작업 연동(Pull). 파이썬 3.10 이상 표준 라이브러리만 쓴다.

하는 일: 서버에서 작업 하나를 가져와 → 로컬에서 허용한 OpenClaw 에이전트에 새 세션으로 묻고 → 출처 주소를 열어 확인하고 → 결과를 서버에 낸다.
이 프로그램은 밖에서 들어오는 연결을 받지 않는다(포트를 열지 않음). OpenClaw 설정과 다른 에이전트를 바꾸지 않는다.

OpenClaw 호출은 공식 CLI 만 쓴다(openclaw 2026.9.2 문서와 운영 2026.10.1 의 --help 확인, 2026-12-22):
  openclaw agent --agent <id> --session-key <key> --message-file <파일> --json --timeout <초>
설치된 버전이 이 옵션을 지원하는지는 `iyagitock_bridge.py check` 로 먼저 확인한다.

환경변수(파일은 README 대신 docs/stock-integration/operations/OPENCLAW-STORY-INTEGRATION.md 참고)
  STOCK_BASE_URL      https://… (서버 주소)
  STOCK_AI_TOKEN      서버 STOCKAPP_AI_CLIENT_TOKEN 과 같은 값
  STOCK_CLIENT_ID     기본 nunimac
  STOCK_POLL_S        기본 60
  OPENCLAW_BIN        기본 openclaw
  STOCK_AI_AGENT      실행을 허용하는 에이전트 하나(필수, 운영값 stock-research). 서버가 다른 이름을 보내면 실행하지 않는다.
                      비었거나 잘못됐거나 main·iyagitock 이면 시작하지 않는다(다른 에이전트로 바꾸지 않음)
명령: check(AI 호출 없이 준비 상태만) · once(작업 하나) · run(계속)
"""

from __future__ import annotations

import http.client
import html
import ipaddress
import json
import os
import re
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit

VERSION = "2"
AGENT_RESERVED = ("main", "iyagitock")      # 다른 용도의 에이전트: 이 프로그램은 부르지 않는다
MAX_PAGE = 262_144
stop = threading.Event()


def log(msg: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


class Rejected(Exception):
    """서버가 이 요청을 받지 않음(4xx) — 다시 보내도 같다."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # 토큰이 다른 주소로 따라가지 않게
        return None


class Server:
    def __init__(self, base: str, token: str, client: str) -> None:
        u = urlsplit(base)
        if u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost"):
            raise SystemExit("STOCK_BASE_URL 은 https 주소여야 합니다")
        self.base, self.token, self.client = base.rstrip("/"), token, client
        self.op = urllib.request.build_opener(NoRedirect)

    def post(self, path: str, body: dict, timeout: float = 30) -> dict:
        r = urllib.request.Request(self.base + path, data=json.dumps(body, ensure_ascii=False).encode(), method="POST",
                                   headers={"Content-Type": "application/json", "X-AI-Client-Token": self.token, "User-Agent": "stock-ai-bridge/" + VERSION})
        try:
            with self.op.open(r, timeout=timeout) as f:
                return json.load(f)["data"]
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500 and e.code != 429:
                raise Rejected(f"HTTP {e.code}") from None
            raise OSError(f"HTTP {e.code}") from None

    def deliver(self, path: str, body: dict, until: float) -> dict | None:
        """결과 제출: 통신이 끊기면 임대가 살아 있는 동안 다시 보낸다."""
        wait = 5.0
        while not stop.is_set():
            try:
                return self.post(path, body, 60)
            except Rejected as e:
                log(f"서버가 결과를 받지 않음: {e}")
                return None
            except (OSError, ValueError, KeyError) as e:
                if time.time() + wait > until:
                    log(f"제출 실패: {type(e).__name__}")
                    return None
                stop.wait(wait)
                wait = min(wait * 2, 60)
        return None


# ---------------------------------------------------------------------- OpenClaw
def reply_text(o: object) -> str:
    """--json 출력에서 답 글만. 게이트웨이 경유는 result.payloads, 직접 실행은 payloads 에 들어 있다."""
    if not isinstance(o, dict):
        return ""
    box = o["result"] if isinstance(o.get("result"), dict) else o
    ps = box.get("payloads")
    return "\n".join(p["text"] for p in ps if isinstance(p, dict) and isinstance(p.get("text"), str)) if isinstance(ps, list) else ""


class AgentError(Exception):
    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


def allowed_agent() -> str:
    """로컬 설정의 허용 에이전트. 쓸 수 없는 값이면 기본값으로 넘어가지 않고 멈춘다."""
    a = os.environ.get("STOCK_AI_AGENT", "").strip()
    if not a:
        raise SystemExit("STOCK_AI_AGENT 가 없습니다. 실행을 허용할 에이전트를 환경 파일에 적으세요")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", a) or a in AGENT_RESERVED:
        raise SystemExit("STOCK_AI_AGENT 값을 쓸 수 없습니다(형식 오류이거나 다른 용도의 에이전트)")
    return a


def ask(bin_: str, agent: str, session: str, message: str, timeout_s: int) -> str:
    """한 차례 묻는다. 요청문은 명령줄이 아니라 본인만 읽는 임시 파일로 넘긴다."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("STOCK_")}      # 서버 토큰을 에이전트 쪽에 넘기지 않음
    with tempfile.TemporaryDirectory(prefix="stock-ai-") as d:
        f = os.path.join(d, "task.md")
        with open(os.open(f, os.O_WRONLY | os.O_CREAT, 0o600), "w", encoding="utf-8") as h:
            h.write(message)
        cmd = [bin_, "agent", "--agent", agent, "--session-key", session, "--message-file", f, "--json", "--timeout", str(timeout_s)]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=env, start_new_session=True)
        try:
            out, err = p.communicate(timeout=timeout_s + 60)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGTERM)          # 공식 문서: SIGTERM 을 받으면 진행 중 실행도 취소 요청함
            try:
                p.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate()
            raise AgentError("timeout") from None
    if p.returncode != 0:
        low = (out[-4000:] + err[-4000:]).lower()
        kind = "limit" if any(x in low for x in ("rate limit", "rate_limit", "quota", "usage limit", " 429")) else "timeout" if "timeout" in low or "timed out" in low else "agent"
        log(f"openclaw 종료 코드 {p.returncode}({kind})")
        raise AgentError(kind)
    try:
        text = reply_text(json.loads(out))
    except ValueError:
        text = ""
    if not text.strip():
        raise AgentError("agent")
    return text


def json_in(text: str) -> dict | None:
    a, z = text.find("{"), text.rfind("}")
    try:
        o = json.loads(text[a:z + 1]) if 0 <= a < z else None
    except ValueError:
        return None
    return o if isinstance(o, dict) else None


# ---------------------------------------------------------------------- 출처 주소 확인
class PinnedHTTPS(http.client.HTTPSConnection):
    """이름을 한 번만 풀어 공인 주소인지 확인하고 그 주소로만 연결한다(집 안 공유기·다른 기기로 돌려지지 않게)."""

    def connect(self) -> None:
        infos = socket.getaddrinfo(self.host, 443, type=socket.SOCK_STREAM)
        if not infos or not all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos):
            raise PermissionError("공인 주소가 아님")
        s = socket.create_connection((infos[0][4][0], 443), self.timeout)
        self.sock = self._context.wrap_socket(s, server_hostname=self.host)


def words(s: str) -> set[str]:
    return {w for w in re.findall(r"[0-9a-z가-힣]{2,}", s.lower())}


def check_url(url: str, title: str | None) -> str:
    """opened(열리고 제목이 맞음) · mismatch(열리지만 제목이 다름) · failed. https 만, 이동은 세 번까지, 앞 256KB 만 읽는다."""
    try:
        for _ in range(4):
            u = urlsplit(url)
            if u.scheme == "http":
                u = u._replace(scheme="https")
            if u.scheme != "https" or not u.hostname or u.port not in (None, 80, 443) or u.username:
                return "failed"
            c = PinnedHTTPS(u.hostname, timeout=12, context=ssl.create_default_context())
            try:
                c.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""), headers={"User-Agent": "Mozilla/5.0 (compatible; source-check)", "Accept": "text/html,application/pdf,*/*"})
                r = c.getresponse()
                if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
                    url = urljoin(u.geturl(), r.getheader("Location"))
                    continue
                if r.status != 200:
                    return "failed"
                body = r.read(MAX_PAGE)
                if "html" not in (r.getheader("Content-Type") or "").lower():
                    return "mismatch"                      # PDF 등은 제목을 자동으로 견줄 수 없음 → 사람이 확인
                page = html.unescape(re.sub(r"<[^>]+>", " ", body.decode(r.headers.get_content_charset() or "utf-8", "replace")))
                want = words(title or "")
                return "opened" if want and len(want & words(page)) >= max(1, round(len(want) * 0.6)) else "mismatch"
            finally:
                c.close()
        return "failed"
    except Exception:  # noqa: BLE001 - 어떤 주소 문제도 '열리지 않음'일 뿐
        return "failed"


def check_sources(o: dict | None, budget_s: float = 240) -> list[dict]:
    out, seen, end = [], set(), time.time() + budget_s
    for e in (o or {}).get("events") or []:
        for s in (e.get("sources") or []) if isinstance(e, dict) else []:
            u = s.get("url") if isinstance(s, dict) else None
            if isinstance(u, str) and u not in seen and len(seen) < 60 and time.time() < end and not stop.is_set():
                seen.add(u)
                out.append({"url": u, "state": check_url(u, s.get("title") if isinstance(s.get("title"), str) else None)})
    return out


# ---------------------------------------------------------------------- 작업 하나
def work(sv: Server, bin_: str, allowed: str) -> bool:
    """작업이 있었으면 True. 서버가 요청한 에이전트가 allowed 와 다르면 AI 를 부르지 않는다."""
    r = sv.post("/api/internal/ai/tasks/claim", {"client_id": sv.client, "version": VERSION, "agent": allowed})
    t = r["task"]
    if t is None:
        if r.get("agent_error"):
            log(f"작업을 받지 않음: {r['agent_error']}")
        return False
    tid, tok = t["task_id"], t["claim_token"]
    lease = {"until": time.time() + t["lease_s"]}
    if t.get("agent") != allowed:                           # 에이전트를 확인하지 않는 이전 서버를 위한 두 번째 확인
        log(f"작업 {tid} 실행 안 함: 요청 에이전트 {str(t.get('agent'))[:64]!r} 는 로컬 허용값 {allowed!r} 과 다름")
        sv.deliver(f"/api/internal/ai/tasks/{tid}/fail", {"claim_token": tok, "error_kind": "agent_denied"}, lease["until"])
        return False
    log(f"작업 {tid} {t['kind']} 시작(시도 {t['attempt']})")
    done = threading.Event()

    def beat() -> None:
        while not done.wait(max(60, t["lease_s"] / 4)):
            try:
                r = sv.post(f"/api/internal/ai/tasks/{tid}/heartbeat", {"claim_token": tok})
                lease["until"] = float(r["lease_until"])
            except Rejected:
                return                                      # 취소됐거나 임대가 끝남
            except (OSError, ValueError, KeyError):
                pass
    threading.Thread(target=beat, daemon=True).start()
    try:
        try:
            text = ask(bin_, allowed, t["session"], t["message"], int(t["timeout_s"]))
            if json_in(text) is None:                       # 같은 작업 문맥에서 형식만 한 번 다시 부탁
                text = ask(bin_, allowed, t["session"], t["followup"], min(300, int(t["timeout_s"])))
        except AgentError as e:
            sv.deliver(f"/api/internal/ai/tasks/{tid}/fail", {"claim_token": tok, "error_kind": e.kind}, lease["until"])
            return True
        except OSError:
            log("openclaw 를 실행할 수 없음(OPENCLAW_BIN 확인)")
            sv.deliver(f"/api/internal/ai/tasks/{tid}/fail", {"claim_token": tok, "error_kind": "agent"}, lease["until"])
            return True
        r = sv.deliver(f"/api/internal/ai/tasks/{tid}/result", {"claim_token": tok, "output": text, "url_checks": check_sources(json_in(text))}, lease["until"])
        log(f"작업 {tid} 제출: {r}")
        return True
    finally:
        done.set()


def check(sv: Server, bin_: str, agent: str) -> int:
    """AI 를 부르지 않는 준비 점검. 서버 쪽은 형식이 틀린 client_id 를 보내 인증만 확인한다(400 = 토큰 통과, 작업은 가져가지 않음)."""
    ok = True
    try:
        h = subprocess.run([bin_, "agent", "--help"], capture_output=True, text=True, timeout=60)
        for o in ("--agent", "--session-key", "--message-file", "--json", "--timeout"):
            has = o in h.stdout + h.stderr
            ok = ok and has
            print(f"openclaw agent {o}: {'있음' if has else '없음 — 이 버전에서는 사용할 수 없음'}")
        a = subprocess.run([bin_, "agents", "list"], capture_output=True, text=True, timeout=60)
        has = re.search(rf"(?<![\w-]){re.escape(agent)}(?![\w-])", a.stdout) is not None
        ok = ok and has
        print(f"에이전트 {agent}: {'있음' if has else '목록에서 찾지 못함'}")
    except (OSError, subprocess.TimeoutExpired) as e:
        ok = False
        print(f"openclaw 실행 불가: {type(e).__name__}")
    try:
        sv.post("/api/internal/ai/tasks/claim", {"client_id": "?"})
        ok = False
        print("서버: 예상하지 않은 응답")
    except Rejected as e:
        good = str(e) == "HTTP 400"
        ok = ok and good
        print("서버 연결·토큰: " + ("정상" if good else f"거절({e})"))
    except (OSError, ValueError, KeyError) as e:
        ok = False
        print(f"서버 연결 실패: {e}")
    return 0 if ok else 1


def main() -> int:
    act = sys.argv[1] if len(sys.argv) > 1 else ""
    if act not in ("check", "once", "run"):
        print(__doc__)
        return 2
    base, token = os.environ.get("STOCK_BASE_URL", ""), os.environ.get("STOCK_AI_TOKEN", "")
    if not base or not token:
        print("STOCK_BASE_URL 과 STOCK_AI_TOKEN 이 필요합니다")
        return 2
    agent = allowed_agent()
    sv, bin_ = Server(base, token, os.environ.get("STOCK_CLIENT_ID") or "nunimac"), os.environ.get("OPENCLAW_BIN") or "openclaw"
    if act == "check":
        return check(sv, bin_, agent)
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.set())
    poll, bad = max(15, int(os.environ.get("STOCK_POLL_S") or 60)), 0
    while not stop.is_set():
        busy = False
        try:
            busy = work(sv, bin_, agent)
            bad = 0
        except (OSError, ValueError, KeyError, Rejected) as e:
            bad += 1
            log(f"서버 조회 실패: {type(e).__name__} {e}")
            if act == "once":
                return 1
        if act == "once":
            print("작업을 처리했습니다" if busy else "대기 중인 작업이 없습니다")
            return 0
        stop.wait(5 if busy else min(poll * 2 ** min(bad, 4), 900))
    return 0


if __name__ == "__main__":
    sys.exit(main())
