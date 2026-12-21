"""STOCK-07 자동 수집 관리·누락 데이터 관리 화면 시험용 서버(시험 전용, 운영 코드 아님). stock06_server 를 바탕으로 한다.

stock05_server 와 같은 가짜 공급처(World) 위에, NAS 는 <data_dir>/nas_mock.db(sqlite 모의 NAS, md_* 표 적용·기준정보 등록)를 쓴다.
운영에서는 웹과 다른 프로세스인 수집 워커(stockapp md-auto worker)를, 여기서는 같은 프로세스의 배경 스레드로 돌린다(시험 편의).
시작할 때 FRED·한투 몇 개를 가짜 응답으로 '실제 수신 검증'하고 FRED·한투 이용조건(장기 저장·자동 수집)을 시험 값으로 등록한다.
자동 수집은 모두 꺼진 상태로 시작한다(화면에서 켜는 흐름을 시험). 워커의 처리 시각은 실제 시각.
모든 값(회원 ID·키·세션 비밀)은 시험용 가짜 값이다. 호출 횟수는 <data_dir>/fake_calls.txt.

사용: python web/e2e/stock07_server.py <data_dir> <port>
"""

from __future__ import annotations

import os
import sqlite3
import sys
import threading
import time
from datetime import date, timedelta

from cryptography.fernet import Fernet

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from test_stock05_extract import World  # noqa: E402
from test_stock06_backfill import allow  # noqa: E402

from stockapp import auth, mdnas  # noqa: E402
from stockapp.api import create_app  # noqa: E402
from stockapp.archive import NasStore  # noqa: E402
from stockapp.autocollect.worker import AutoWorker  # noqa: E402
from stockapp.db import Database  # noqa: E402
from stockapp.extract import allowlist as AL  # noqa: E402
from stockapp.extract.adapters import Ctx  # noqa: E402
from stockapp.repo import Repo  # noqa: E402
from stockapp.settings import Settings  # noqa: E402
from stockapp.yahoo import COMMODITIES, YahooStore  # noqa: E402
from stockp0.http import FakeTransport  # noqa: E402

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
                    "BOK_ECOS_API_KEY": "E2EFAKEECOSKEY", "DATA_GO_KR_SERVICE_KEY": "E2Efake+key/abc=", "KIS_APP_KEY": "E2E-FAKE-KIS-KEY",
                    "KIS_APP_SECRET": "E2E-FAKE-KIS-SECRET", "KIS_ENV": "mock", "FRED_API_KEY": "e2efake0123456789abcdef012345678"}
    s = Settings(mode="live", data_dir=data_dir, port=port)
    db = Database("sqlite", path=os.path.join(data_dir, "stockapp.db"))
    Repo(db, origin="live").init_live()
    y = YahooStore(os.path.join(data_dir, "yahoo.db"))
    today = date.today()
    for i, c in enumerate(COMMODITIES):
        sym = c[0]
        rows = [{"date": (today - timedelta(days=k)).isoformat(), "open": 50 + i, "high": 52 + i, "low": 49 + i, "close": 50 + i + (k % 5) * 0.3,
                 "volume": 1000 + k} for k in range(1, 400) if (today - timedelta(days=k)).weekday() < 5]
        y.save(sym, rows, {"currency": "USD"}, "1y", int(time.time()))
    # 모의 NAS(sqlite 파일)
    nas_path = os.path.join(data_dir, "nas_mock.db")
    base = NasStore(sqlite3.connect(nas_path, check_same_thread=False, timeout=30), "sqlite")
    base.migrate()
    mdnas.apply(base)
    mdnas.seed(base, dry_run=False)
    base.close()

    def bump() -> None:
        n = int(open(calls_path).read() or 0) + 1
        open(calls_path, "w").write(str(n))

    app = create_app(s, db=db, auth_env=auth_env, provider_env=provider_env)
    world = World(datago="noop")
    fake = AL.GuardedTransport(FakeTransport(world, on_call=bump))
    x = app.state.extract
    x.tr = fake
    x.sleep = lambda _s: time.sleep(0.01)
    app.state.macro.tr = fake
    app.state.macro._kis = None
    app.state.hub.tr = fake
    md = app.state.mdnas
    md.configured, md.dialect = True, "sqlite"
    md.connect = lambda: sqlite3.connect(nas_path, check_same_thread=False, timeout=30)

    # 미리 '실제 수신 검증'(가짜 응답) — 웹 실행 버튼과 같은 경로
    from fastapi.testclient import TestClient

    c = TestClient(app)
    c.cookies.set(auth.SESSION_COOKIE, auth.new_session(ADMIN, "관리자", auth.config(auth_env)))
    r = c.post("/api/data/extract/run", json={"keys": ["RATE.US.UST10Y|fred|DGS10", "RATE.US.UST2Y|fred|DGS2", "IDX.US.VIX|kis|VIX"], "period": "5d"})
    jid = r.json()["data"]["id"]
    for _ in range(200):
        if c.get(f"/api/data/extract/jobs/{jid}").json()["data"]["state"] != "running":
            break
        time.sleep(0.05)
    for pid in ("fred", "kis"):
        allow(c, pid)
    x._hold_cache = None
    open(calls_path, "w").write("0")      # 화면 시험은 여기서부터 센다

    # 수집 워커(운영은 별도 프로세스) — 배경 스레드
    def ctx_factory(b):
        return Ctx(budget=b, transport=fake, today=date.today(), external_ok=True, key=x._key, cred=x._cred, macro_svc=app.state.macro, db=db)

    class _Y:
        path = os.path.join(data_dir, "yahoo.db")

    w = AutoWorker(db=db, connect_nas=lambda: NasStore(sqlite3.connect(nas_path, check_same_thread=False, timeout=30), "sqlite"), ctx_factory=ctx_factory,
               hub=app.state.hub, external_allowed=lambda: (True, ""), poll_s=0.5, yahoo_store=_Y(),
                   after_task=app.state.autocollect.reconcile)
    threading.Thread(target=w.run, daemon=True).start()
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
