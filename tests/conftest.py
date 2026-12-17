import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch):
    # 개발자 셸의 실제 인증정보가 테스트에 섞이지 않도록 제거
    for k in ["KIWOOM_APP_KEY", "KIWOOM_SECRET_KEY", "KIWOOM_ENV", "KIS_APP_KEY", "KIS_APP_SECRET", "KIS_ENV",
              "STOCKP0_PERMISSIONS_FILE", "STOCKP0_HOLIDAYS_FILE"]:
        monkeypatch.delenv(k, raising=False)
