"""무거운 조회가 몰려 스레드풀(기본 40개)과 st.lock·공유 DB 연결이 모두 막혀도 /api/health·/api/context 는 바로 답해야 한다."""

import socket
import threading
import time

import pytest

pytest.importorskip("fastapi")
uvicorn = pytest.importorskip("uvicorn")
httpx = pytest.importorskip("httpx")

from stockapp.api import create_app  # noqa: E402
from stockapp.db import Database  # noqa: E402
from stockapp.repo import Repo  # noqa: E402
from stockapp.settings import Settings, load  # noqa: E402


def _serve(app):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", limit_concurrency=1000))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)
    assert srv.started
    return srv, th, f"http://127.0.0.1:{port}"


def _flood(base: str, path: str, n: int) -> list[threading.Thread]:
    def hit():
        try:
            httpx.get(base + path, timeout=60)
        except Exception:  # noqa: BLE001 - 서버 종료 시 끊겨도 무관
            pass
    ths = [threading.Thread(target=hit, daemon=True) for _ in range(n)]
    for t in ths:
        t.start()
    return ths


def _timed_get(base: str, path: str) -> tuple[float, httpx.Response]:
    t = time.perf_counter()
    r = httpx.get(base + path, timeout=5)
    return time.perf_counter() - t, r


def _check(app, heavy: str, *, hold_db: bool) -> None:
    st = app.state.st
    srv, th, base = _serve(app)
    try:
        assert _timed_get(base, "/api/health")[1].status_code == 200
        st.lock.acquire()  # 무거운 계산이 st.lock 을 오래 잡은 상황
        if hold_db:
            st.db._lock.acquire()  # 공유 DB 연결까지 잡힌 상황(오늘 분봉 적재 등)
        try:
            ths = _flood(base, heavy, 60)  # 스레드풀(40)보다 많이
            time.sleep(1.0)
            for _ in range(3):
                dt, r = _timed_get(base, "/api/health")
                assert r.status_code == 200 and r.json()["ok"] is True
                assert dt < 1.5, f"/api/health {dt:.2f}s"
            if not hold_db:
                dt, r = _timed_get(base, "/api/context?mode=live")
                assert r.status_code == 200 and dt < 1.5, f"/api/context {dt:.2f}s"
        finally:
            if hold_db:
                st.db._lock.release()
            st.lock.release()
        for t in ths:
            t.join(30)
    finally:
        srv.should_exit = True
        th.join(10)


def test_health_and_context_answer_while_heavy_requests_block_synthetic(tmp_path):
    s = load(env={}, data_dir=str(tmp_path), live_start_hhmm="10:30")
    _check(create_app(s, wall=lambda: 1_000_000.0), "/api/market?mode=live", hold_db=False)


def test_health_answers_while_shared_db_and_lock_held_live(tmp_path):
    s = Settings(mode="live", data_dir=str(tmp_path), live_universe_top_n=5)
    db = Database("sqlite", path=str(tmp_path / "stockapp.db"))
    Repo(db, origin="live").init_live()
    db.close()
    app = create_app(s)
    _check(app, "/api/market?mode=live", hold_db=True)
