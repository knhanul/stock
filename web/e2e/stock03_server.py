"""STOCK-03 화면 시험용 서버(시험 전용, 운영 코드 아님).

실시세 모드 + 누니 ID 로그인 + 관리자 설정으로 앱을 띄우되, 외부 공급처 호출은 모두 가짜 응답(FakeTransport)으로 바꾼다.
- 가짜 FRED: 키가 BAD 로 시작하면 400(api_key not registered), 아니면 관측값 2건.
- 호출 횟수는 <data_dir>/fake_calls.txt 에 기록(화면 진입·새로고침에 외부 호출이 없는지 브라우저 시험이 확인).
- 토스 워커·키움 수집기 기록은 가짜 값으로 미리 넣는다.
모든 값(회원 ID·키·세션 비밀)은 시험용 가짜 값이다.

사용: python web/e2e/stock03_server.py <data_dir> <port>
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse

from cryptography.fernet import Fernet

from stockp0.http import FakeTransport, HttpResponse
from stockapp.api import create_app
from stockapp.db import Database
from stockapp.live.store import HotStore
from stockapp.live.tossstore import TossStore
from stockapp.repo import Repo
from stockapp.settings import Settings

ADMIN = "0190f5a2-7c1e-7d3a-9b2f-1234567890ab"
MEMBER = "0190f5a2-7c1e-7d3a-9b2f-0000000000aa"


def main() -> None:
    data_dir, port = sys.argv[1], int(sys.argv[2])
    os.makedirs(data_dir, exist_ok=True)
    calls_path = os.path.join(data_dir, "fake_calls.txt")
    open(calls_path, "w").write("0")
    auth_env = {"STOCKAPP_AUTH_MODE": "nuni_id", "NUNI_ID_ISSUER": "https://id.example.test", "NUNI_ID_CLIENT_ID": "stock-e2e",
                "NUNI_ID_CLIENT_SECRET": "e2e-client-secret-not-real", "STOCKAPP_SESSION_SECRET": "e2e-session-secret-not-real",
                "STOCKAPP_ALLOWED_NUNI_SUBS": f"{ADMIN},{MEMBER}", "STOCKAPP_COOKIE_SECURE": "0"}
    provider_env = {**auth_env, "STOCKAPP_SECRETS_KEY": Fernet.generate_key().decode(), "STOCKAPP_OPS_ADMIN_SUBS": ADMIN,
                    "BOK_ECOS_API_KEY": "E2EFAKEECOSKEY", "DATA_GO_KR_SERVICE_KEY": "E2Efake+key/abc=", "KIS_APP_KEY": "E2E-FAKE-KIS-KEY"}
    # STOCK-04: 시험용 NAS(docker mysql:5.6 임시 DB 등) 접속값을 환경변수로 넘기면 그대로 쓴다(운영 NAS 주소를 넣지 않는다)
    provider_env.update({k: v for k, v in os.environ.items() if k.startswith("NAS_STOCK_DB_")})
    s = Settings(mode="live", data_dir=data_dir, port=port)
    db = Database("sqlite", path=os.path.join(data_dir, "stockapp.db"))
    Repo(db, origin="live").init_live()
    now = int(time.time())
    HotStore(db).set_status(state="idle", heartbeat_s=5, ws="closed", last_event_ts=now - 7200, cred={})
    ts = TossStore(os.path.join(data_dir, "toss.db"))
    ts.set_meta("toss_status", json.dumps({"state": "waiting", "updated_at": now - 120, "client": {"token_issued": 1},
                                           "last_fill": {"at": now - 600, "bars": 152000}, "recent_errors": []}))
    ts.close()

    def bump() -> None:
        n = int(open(calls_path).read() or 0) + 1
        open(calls_path, "w").write(str(n))

    def handler(method, url, headers, body):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.netloc == "api.stlouisfed.org":
            if q.get("api_key", "").startswith("bad"):
                return HttpResponse(400, {}, {"error_code": 400, "error_message": "Bad Request.  The value for variable api_key is not registered."})
            return HttpResponse(200, {}, {"observations": [{"date": "2026-12-18", "value": "4.20"}, {"date": "2026-12-17", "value": "."}]})
        if "ecos.bok.or.kr" in url:
            return HttpResponse(200, {}, {"StatisticSearch": {"row": [{"TIME": "20261218", "DATA_VALUE": "1450.1"}]}})
        if "apis.data.go.kr" in url:
            return HttpResponse(200, {}, "<OpenAPI_ServiceResponse><returnAuthMsg>SERVICE_ACCESS_DENIED_ERROR</returnAuthMsg>"
                                         "<returnReasonCode>20</returnReasonCode></OpenAPI_ServiceResponse>")
        return HttpResponse(503, {}, {"error": "e2e: 가짜 응답 없음"})

    app = create_app(s, db=db, auth_env=auth_env, provider_env=provider_env)
    fake = FakeTransport(handler, on_call=bump)
    app.state.hub.tr = fake
    app.state.macro.tr = fake
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
