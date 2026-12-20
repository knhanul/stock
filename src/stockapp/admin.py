"""데이터 관리 관리자 판정(STOCK-02, 사용자 확정 D-021).

- 관리자 = 서버 환경변수 STOCKAPP_OPS_ADMIN_SUBS 에 등록한 누니 회원 ID. 값 원문은 응답·로그에 싣지 않는다.
- 관리자 설정이 없으면 신규 데이터 관리 기능(/data/*, /api/data/*)은 기본 차단한다(허용 회원 전체를 관리자로 보지 않음).
- 로그인 없는 서버(STOCKAPP_AUTH_MODE=none)는 합성(시험) 모드일 때만 연다. 실시세 모드면 차단.
- 기존 운영 API(/api/ops/*, /api/settings)는 기본적으로 기존 판정을 그대로 둔다.
  STOCKAPP_OPS_ADMIN_STRICT=1 을 켜면 같은 관리자 판정을 기존 운영 API 에도 적용한다(기본 꺼짐, 끄면 즉시 원복).
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from . import auth

ADMIN_ENV = "STOCKAPP_OPS_ADMIN_SUBS"
STRICT_ENV = "STOCKAPP_OPS_ADMIN_STRICT"
AREA_ENV = "STOCKAPP_DATA_AREA"   # 0 이면 신규 데이터 관리 영역(/api/data/*·메뉴)을 끈다(기본 켜짐)
# 엄격 모드에서 관리자 판정을 함께 적용하는 기존 운영 경로
STRICT_PREFIXES = ("/api/ops/", "/api/settings")

REASONS = {
    "ok": "데이터 관리 관리자입니다.",
    "admin_not_configured": "데이터 관리 관리자 설정이 필요합니다. 서버 환경변수 STOCKAPP_OPS_ADMIN_SUBS 에 관리자 누니 회원 ID 를 넣고 웹 서버를 다시 시작하세요.",
    "not_admin": "데이터 관리는 관리자만 쓸 수 있습니다. 이 계정은 관리자로 등록되어 있지 않습니다.",
    "login_required": "로그인이 필요합니다.",
    "guest": "로그인 없이 보기에서는 데이터 관리를 쓸 수 없습니다. 로그인하세요.",
    "auth_required": "로그인(STOCKAPP_AUTH_MODE=nuni_id)이 켜진 서버에서만 실시세 데이터 관리를 열 수 있습니다.",
    "no_auth_synthetic": "로그인 없는 시험 서버(합성 모드)라 데이터 관리를 엽니다. 실시세 서버에서는 관리자 로그인이 필요합니다.",
}


def parse_subs(raw: Any) -> frozenset[str]:
    return frozenset(x.strip().lower() for x in re.split(r"[,\s]+", str(raw or "")) if x.strip())


def truthy(raw: Any) -> bool:
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


class AdminPolicy:
    """관리자 판정 한 곳. api.py 의 신규 데이터 관리 API 와 /api/auth/me 가 같이 쓴다."""

    def __init__(self, env: Mapping[str, Any], auth_cfg: dict[str, Any], app_mode: str) -> None:
        self.subs = parse_subs(env.get(ADMIN_ENV))
        self.strict = truthy(env.get(STRICT_ENV))
        self.area_on = str(env.get(AREA_ENV, "1") or "1").strip().lower() not in ("0", "false", "no", "off")
        self.auth_cfg = auth_cfg
        self.app_mode = app_mode

    @property
    def configured(self) -> bool:
        return bool(self.subs)

    def check(self, cookie: str | None) -> tuple[int, str, str | None]:
        """(HTTP 상태, 이유 코드, 회원 sub) — 상태 200 이면 관리자."""
        if not auth.enabled(self.auth_cfg):
            if self.app_mode == "live":
                return 403, "auth_required", None
            return 200, "no_auth_synthetic", None
        u = auth.session_user(cookie, self.auth_cfg)
        if not u:
            return (403, "guest", None) if self.auth_cfg.get("public_read") else (401, "login_required", None)
        if not self.subs:
            return 403, "admin_not_configured", u["sub"]
        if u["sub"] not in self.subs:
            return 403, "not_admin", u["sub"]
        return 200, "ok", u["sub"]

    def me_fields(self, cookie: str | None) -> dict[str, Any]:
        """/api/auth/me 에 덧붙일 필드. 관리자 ID 원문·개수는 싣지 않는다."""
        code, why, _ = self.check(cookie)
        return {"admin": code == 200, "admin_configured": self.configured or why == "no_auth_synthetic",
                "admin_reason": why, "admin_strict": self.strict, "data_area": self.area_on}

    def error_body(self, why: str) -> dict[str, Any]:
        return {"error": "데이터 관리 권한 없음" if why != "login_required" else "로그인 필요", "code": why, "reason": REASONS[why],
                **({"login_url": "/auth/nuni/login"} if why == "login_required" else {})}
