# -*- coding: utf-8 -*-
"""
story_api.py — 'AI 의견' 저장 서비스 (파이썬 표준 라이브러리만, 메모리 약 10MB)

  · 127.0.0.1 에서만 열린다 (바깥은 nginx 가 basic auth 로 막은 뒤 /story-api/ 로 전달).
  · 저장: DATA_DIR/opinions/<종목코드>.json  (종목마다 파일 하나, 시장 전체는 MARKET.json)
          DATA_DIR/backups/YYYYMMDD/        (그날 첫 쓰기 직전에 opinions 폴더를 통째로 복사, 30일 보관)
          DATA_DIR/trash.jsonl              (삭제한 레코드 보관 → 실수로 지워도 복구 가능)
  · 엔드포인트
      GET    /story-api/health
      GET    /story-api/opinions[?ticker=005930][&summary=1]   목록 (summary=1 이면 원문 제외)
      GET    /story-api/export                                 전체 JSON 내려받기
      POST   /story-api/opinions                               새 레코드
      PUT    /story-api/opinions/<종목>/<id>                   수정
      DELETE /story-api/opinions/<종목>/<id>                   삭제(휴지통으로)
  · 안전장치: 요청 크기 200KB, 종목코드/아이디 정규식(경로 조작 차단), 쓰기는 X-Story-Request 헤더 +
              Origin 검사(다른 사이트가 브라우저로 몰래 쓰는 것 방지), 종목당 레코드 500개 상한.
  · 주문 기능 없음. 외부 API 호출 없음.
"""
import os, re, json, shutil, secrets, threading, datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

DATA_DIR = os.environ.get("STORY_DATA_DIR", "/srv/stock/story-data")
HOST, PORT = "127.0.0.1", int(os.environ.get("STORY_PORT", "3211"))
ALLOWED_ORIGIN = os.environ.get("STORY_ORIGIN", "https://stock.nuni.co.kr")   # 테스트 때는 환경변수로 바꿈
MAX_BODY = 200 * 1024            # 레코드(요청)당 최대 크기
MAX_PER_TICKER = 500
KST = dt.timezone(dt.timedelta(hours=9))
OP_DIR = os.path.join(DATA_DIR, "opinions"); BK_DIR = os.path.join(DATA_DIR, "backups")
RE_TICKER = re.compile(r"^([0-9A-Z]{6}|MARKET)$")            # 종목코드 6자리 또는 MARKET
RE_ID = re.compile(r"^\d{14}-[0-9a-f]{6}$")
LOCK = threading.Lock()                                       # 한 번에 하나만 쓰기

def now_kst(): return dt.datetime.now(KST).isoformat(timespec="seconds")

def read_ticker(t):
    f = os.path.join(OP_DIR, t + ".json")
    if not os.path.exists(f): return []
    with open(f, encoding="utf-8") as fh: return json.load(fh).get("records", [])

def write_ticker(t, recs):
    f = os.path.join(OP_DIR, t + ".json"); tmp = f + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh: json.dump({"ticker": t, "records": recs}, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, f)                                        # 쓰다 끊겨도 원본이 깨지지 않게 교체 방식

def daily_backup():
    """그날 첫 쓰기 직전: opinions 폴더를 backups/오늘/ 로 복사. 30일 지난 백업은 지움."""
    day = dt.datetime.now(KST).strftime("%Y%m%d"); dst = os.path.join(BK_DIR, day)
    if not os.path.exists(dst) and os.path.isdir(OP_DIR): shutil.copytree(OP_DIR, dst)
    cut = (dt.datetime.now(KST) - dt.timedelta(days=30)).strftime("%Y%m%d")
    for d in os.listdir(BK_DIR):
        if re.fullmatch(r"\d{8}", d) and d < cut: shutil.rmtree(os.path.join(BK_DIR, d), ignore_errors=True)

def all_tickers():
    return sorted(f[:-5] for f in os.listdir(OP_DIR) if f.endswith(".json") and RE_TICKER.match(f[:-5]))

def clean(body, old=None):
    """들어온 값을 검사해서 저장할 필드만 골라낸다 (모르는 필드는 버림)."""
    def s(k, mx):
        v = body.get(k, "" if old is None else old.get(k, ""))
        if v is None: v = ""
        if not isinstance(v, str): raise ValueError(f"{k} 는 글자여야 합니다")
        if len(v) > mx: raise ValueError(f"{k} 가 너무 깁니다")
        return v
    parsed = body.get("parsed", None if old is None else old.get("parsed"))
    if parsed is not None and not isinstance(parsed, dict): raise ValueError("parsed 는 JSON 객체여야 합니다")
    ev = body.get("eval", None if old is None else old.get("eval"))
    if ev is not None and not isinstance(ev, dict): raise ValueError("eval 은 객체여야 합니다")
    warn = body.get("warnings", [] if old is None else old.get("warnings", []))
    if not isinstance(warn, list) or any(not isinstance(w, str) for w in warn): raise ValueError("warnings 는 글자 목록")
    out = dict(ai_name=s("ai_name", 80), raw_text=s("raw_text", 190000), json_text=s("json_text", 190000), parsed=parsed,
               parse_ok=bool(body.get("parse_ok", parsed is not None)), warnings=warn[:50],
               prompt_version=s("prompt_version", 40), as_of=s("as_of", 20), name=s("name", 80),
               base_close=body.get("base_close", None if old is None else old.get("base_close")), eval=ev)
    if not out["ai_name"].strip(): raise ValueError("AI 이름이 필요합니다")
    if not isinstance(out["base_close"], (int, float, type(None))): raise ValueError("base_close 는 숫자")
    # 목록에서 바로 쓰는 요약 필드. 숫자 문자열("0.45")도 숫자로 정규화한다.
    # parsed 원본 객체와 raw_text, json_text 는 바꾸지 않는다.
    p = parsed or {}
    def as_num(v):
        if isinstance(v, bool) or v is None: return None
        if isinstance(v, int): return v
        if isinstance(v, float): return v
        if isinstance(v, str):
            t = v.strip()
            if not t: return None
            try:
                return int(t) if t.lstrip("+-").isdigit() else float(t)
            except ValueError:
                return None
        return None
    st = p.get("stance", out.get("stance", ""))
    out["stance"] = str(st)[:30] if isinstance(st, (str, int, float)) else ""
    out["confidence"] = as_num(p.get("confidence"))
    h = as_num(p.get("horizon_days"))
    out["horizon_days"] = int(h) if isinstance(h, float) and h == int(h) else h
    return out

class H(BaseHTTPRequestHandler):
    timeout = 15                                   # 느린 접속이 자리를 오래 차지하지 않게
    server_version = "story-api"
    def log_message(self, f, *a): pass             # 접근 로그에 내용이 남지 않게 (nginx 로그만 사용)

    def send(self, code, obj, extra=None):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)

    def route(self):
        u = urlparse(self.path); parts = [p for p in u.path.split("/") if p]
        if len(parts) < 2 or parts[0] != "story-api": return None, None, None
        return parts[1], parts[2:], parse_qs(u.query)

    def guard_write(self):
        if self.headers.get("X-Story-Request") != "1": self.send(403, {"error": "X-Story-Request 헤더 필요"}); return False
        o = self.headers.get("Origin")
        if o and o != ALLOWED_ORIGIN: self.send(403, {"error": "허용되지 않은 Origin"}); return False
        return True

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0: self.send(400, {"error": "본문이 없습니다"}); return None
        if n > MAX_BODY: self.send(413, {"error": f"너무 큽니다 (최대 {MAX_BODY // 1024}KB)"}); return None
        try:
            j = json.loads(self.rfile.read(n).decode("utf-8"))
            if not isinstance(j, dict): raise ValueError
            return j
        except Exception: self.send(400, {"error": "JSON 객체가 아닙니다"}); return None

    def do_GET(self):
        what, rest, q = self.route()
        try:
            if what == "health": return self.send(200, {"ok": True, "time": now_kst()})
            if what == "opinions":
                t = (q.get("ticker") or [None])[0]; summ = (q.get("summary") or ["0"])[0] == "1"
                ts = [t] if t else all_tickers()
                if t and not RE_TICKER.match(t): return self.send(400, {"error": "종목코드 형식 오류"})
                recs = [r for x in ts for r in read_ticker(x)]
                if summ: recs = [{k: v for k, v in r.items() if k not in ("raw_text", "json_text")} for r in recs]
                recs.sort(key=lambda r: r["saved_at"], reverse=True)
                return self.send(200, {"records": recs})
            if what == "export":
                recs = [r for x in all_tickers() for r in read_ticker(x)]; recs.sort(key=lambda r: r["saved_at"], reverse=True)
                fn = "ai-opinions-" + dt.datetime.now(KST).strftime("%Y%m%d-%H%M") + ".json"
                return self.send(200, {"exported_at": now_kst(), "count": len(recs), "records": recs},
                                 {"Content-Disposition": f'attachment; filename="{fn}"'})
            self.send(404, {"error": "없는 주소"})
        except Exception as e: self.send(500, {"error": "서버 오류: " + type(e).__name__})

    def do_POST(self):
        what, rest, _ = self.route()
        if what != "opinions" or rest: return self.send(404, {"error": "없는 주소"})
        if not self.guard_write(): return
        b = self.body()
        if b is None: return
        try:
            t = b.get("ticker", "")
            if not isinstance(t, str) or not RE_TICKER.match(t): raise ValueError("종목코드 형식 오류")
            rec = clean(b); n = dt.datetime.now(KST)
            rec.update(id=n.strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(3), saved_at=now_kst(), updated_at=None, ticker=t)
            with LOCK:
                os.makedirs(OP_DIR, exist_ok=True); os.makedirs(BK_DIR, exist_ok=True); daily_backup()
                recs = read_ticker(t)
                if len(recs) >= MAX_PER_TICKER: raise ValueError("이 종목의 레코드가 너무 많습니다")
                recs.append(rec); write_ticker(t, recs)
            self.send(201, {"record": rec})
        except ValueError as e: self.send(400, {"error": str(e)})
        except Exception as e: self.send(500, {"error": "서버 오류: " + type(e).__name__})

    def target(self):
        what, rest, _ = self.route()
        if what != "opinions" or len(rest) != 2 or not RE_TICKER.match(rest[0]) or not RE_ID.match(rest[1]):
            self.send(404, {"error": "없는 주소"}); return None
        return rest

    def do_PUT(self):
        r = self.target()
        if not r or not self.guard_write(): return
        b = self.body()
        if b is None: return
        t, i = r
        try:
            with LOCK:
                recs = read_ticker(t); k = next((x for x, v in enumerate(recs) if v["id"] == i), None)
                if k is None: return self.send(404, {"error": "레코드 없음"})
                os.makedirs(BK_DIR, exist_ok=True); daily_backup()
                old = recs[k]; new = clean(b, old)
                new.update(id=old["id"], saved_at=old["saved_at"], updated_at=now_kst(), ticker=t)   # 아이디·저장시각·종목은 고정
                recs[k] = new; write_ticker(t, recs)
            self.send(200, {"record": new})
        except ValueError as e: self.send(400, {"error": str(e)})
        except Exception as e: self.send(500, {"error": "서버 오류: " + type(e).__name__})

    def do_DELETE(self):
        r = self.target()
        if not r or not self.guard_write(): return
        t, i = r
        try:
            with LOCK:
                recs = read_ticker(t); old = next((v for v in recs if v["id"] == i), None)
                if old is None: return self.send(404, {"error": "레코드 없음"})
                os.makedirs(BK_DIR, exist_ok=True); daily_backup()
                with open(os.path.join(DATA_DIR, "trash.jsonl"), "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(dict(deleted_at=now_kst(), record=old), ensure_ascii=False) + "\n")
                write_ticker(t, [v for v in recs if v["id"] != i])
            self.send(200, {"deleted": i})
        except Exception as e: self.send(500, {"error": "서버 오류: " + type(e).__name__})

if __name__ == "__main__":
    os.makedirs(OP_DIR, exist_ok=True); os.makedirs(BK_DIR, exist_ok=True)
    print(f"story-api: {HOST}:{PORT} data={DATA_DIR}", flush=True)
    ThreadingHTTPServer((HOST, PORT), H).serve_forever()
