"""비밀정보 미노출: repr, 로그, 오류 본문, 결과 파일, 요청 URL."""

import json
import logging

import pytest

from stockp0.clock import FakeClock
from stockp0.config import env_status, load_credentials
from stockp0.http import FakeTransport, HttpResponse
from stockp0.providers.base import AuthError, ProviderError
from stockp0.providers.kis import KisRest
from stockp0.providers.kiwoom import KiwoomRest
from stockp0.secrets import MASK, REDACTOR, install_log_redaction

KEY = "AppKey-ZZ-1234567890"
SEC = "SecretKey-YY-0987654321"
ENV = {"KIWOOM_APP_KEY": KEY, "KIWOOM_SECRET_KEY": SEC, "KIWOOM_ENV": "mock", "KIS_APP_KEY": KEY, "KIS_APP_SECRET": SEC, "KIS_ENV": "mock"}


def test_credentials_repr_hides_values():
    c = load_credentials("kiwoom", ENV)
    assert KEY not in repr(c) and SEC not in repr(c) and KEY not in str(c.app_key)
    st = json.dumps(env_status(ENV), ensure_ascii=False)
    assert KEY not in st and SEC not in st and "설정됨" in st


def test_error_body_echoing_secret_is_redacted():
    c = load_credentials("kiwoom", ENV)

    def handler(method, url, headers, body):
        # 서버가 오류 본문에 요청값을 되돌려주는 최악의 경우
        return HttpResponse(401, {}, {"return_code": 8001, "return_msg": f"검증 실패 appkey={KEY} secretkey={SEC}"})

    rest = KiwoomRest(c, FakeTransport(handler), FakeClock(), min_interval_s=0)
    with pytest.raises(AuthError) as ei:
        rest.token()
    msg = str(ei.value)
    assert KEY not in msg and SEC not in msg


def test_token_never_appears_in_logs(caplog):
    install_log_redaction([logging.getLogger("stockp0")])
    c = load_credentials("kiwoom", ENV)
    token = "tok-ABCDEFGHIJKLMNOP-123"

    def handler(method, url, headers, body):
        if url.endswith("/oauth2/token"):
            return HttpResponse(200, {}, {"token": token, "expires_dt": "20991231000000", "return_code": 0})
        return HttpResponse(500, {}, {"return_code": 1999, "return_msg": f"내부오류 Bearer {token}"})

    rest = KiwoomRest(c, FakeTransport(handler), FakeClock(), min_interval_s=0)
    with caplog.at_level(logging.DEBUG, logger="stockp0"):
        logging.getLogger("stockp0.test").warning("헤더 덤프 authorization=Bearer %s appkey=%s", token, KEY)
        with pytest.raises(ProviderError) as ei:
            rest.trade_value_ranking()
    text = caplog.text + str(ei.value)
    assert token not in text and KEY not in text
    assert MASK in caplog.text


def test_kis_get_query_contains_no_secret():
    c = load_credentials("kis", ENV)
    calls = []

    def handler(method, url, headers, body):
        calls.append((method, url))
        if url.endswith("/oauth2/tokenP"):
            return HttpResponse(200, {}, {"access_token": "kis-token-XYZ123456"})
        return HttpResponse(200, {}, {"rt_cd": "0", "output2": [{"stck_bsop_date": "20261217", "stck_cntg_hour": "093000",
                                                              "stck_prpr": "1000", "stck_oprc": "990", "stck_hgpr": "1010",
                                                              "stck_lwpr": "980", "cntg_vol": "5"}]})

    rest = KisRest(c, FakeTransport(handler), FakeClock(), min_interval_s=0)
    bars, _ = rest.minute_bars("900001")
    assert len(bars) == 1 and bars[0].close == 1000
    get_url = [u for m, u in calls if m == "GET"][0]
    assert KEY not in get_url and SEC not in get_url and "kis-token" not in get_url


def test_result_file_is_redacted(tmp_path):
    from stockp0.runner import _write

    REDACTOR.register(KEY)
    _write(str(tmp_path), "r.json", {"headers": {"authorization": "Bearer abc", "appkey": KEY}, "msg": f"x {KEY}"})
    txt = (tmp_path / "r.json").read_text(encoding="utf-8")
    assert KEY not in txt and "Bearer abc" not in txt


def test_env_example_has_names_only():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    for line in (root / ".env.example").read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name.endswith(("_KEY", "_SECRET")):
            assert value == "", f"{name} 예제에 값이 있으면 안 됨"
    gi = (root / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gi and "runs/" in gi and "recordings/" in gi
