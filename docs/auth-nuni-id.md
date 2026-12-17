# 로그인: 누니 ID(카카오) — stock.nuni.co.kr

rent.nuni.co.kr 와 같은 방식이다. 비밀번호 로그인은 없고 카카오 로그인은 id.nuni.co.kr(누니 ID)가 맡는다.

- 흐름: `/auth/nuni/login?next=<경로>` → id.nuni.co.kr `/oauth/authorize` (Authorization Code + PKCE S256, state, nonce, `idp_hint=kakao`)
  → `/auth/nuni/callback` → id_token(RS256)을 JWKS 로 검증(iss·aud·exp·nonce·brand_id) → 허용 목록 확인 → 서명 세션 쿠키(`stock_session`, 7일, HttpOnly·Secure·SameSite=Lax).
- 미로그인: 화면 요청은 로그인으로 303, `/api/*` 는 401 JSON(`login_url` 포함), 화면은 401 을 받으면 로그인으로 이동.
- `/api/health` 는 항상 열림(Docker 헬스체크). `/api/auth/me` 는 로그인 상태 조회.
- 로그아웃: 상단 "로그아웃" → `POST /api/auth/logout` → 누니 ID `end_session` 으로 이동(누니 ID 세션도 종료), 다음 로그인 1회는 `prompt=login`.
- 켜져 있는데 설정(클라이언트 시크릿·허용 목록)이 빠지면 503 으로 잠긴다(열어 두지 않음).
- 외부 패키지 없이 표준 라이브러리만 사용(RSA 서명 검증 포함). 코드: `src/stockapp/auth.py`, 시험: `tests/test_auth_nuni_id.py`.

## 환경변수

| 변수 | 설명 |
|---|---|
| `STOCKAPP_AUTH_MODE` | `none`(기본, 로그인 없음 — 로컬·테스트) / `nuni_id` |
| `NUNI_ID_ISSUER` | 기본 `https://id.nuni.co.kr` |
| `NUNI_ID_CLIENT_ID` | `nuni-stock-web` |
| `NUNI_ID_CLIENT_SECRET` | 누니 ID 클라이언트 시크릿(서버 .env 에만) |
| `NUNI_ID_REDIRECT_URI` | `https://stock.nuni.co.kr/auth/nuni/callback` |
| `NUNI_ID_POST_LOGOUT_URI` | `https://stock.nuni.co.kr/` |
| `NUNI_ID_BRAND` | `nuni` |
| `STOCKAPP_ALLOWED_NUNI_SUBS` | 접속 허용 누니 회원 ID(sub), 쉼표 구분. 목록에서 빼면 기존 세션도 바로 무효 |
| `STOCKAPP_SESSION_SECRET` | (선택) 세션 서명 키. 비우면 클라이언트 시크릿에서 파생 |
| `STOCKAPP_COOKIE_SECURE` | 기본 1. 로컬 http 시험 때만 0 |

허용되지 않은 계정으로 로그인하면 화면에 그 사람의 누니 회원 ID 가 표시된다. 추가하려면 `STOCKAPP_ALLOWED_NUNI_SUBS` 에 넣고 컨테이너를 다시 띄운다.

누니 ID 클라이언트 등록(OVH, 1회): `nuni-stock-web` (브랜드 `nuni`, first-party, redirect `https://stock.nuni.co.kr/auth/nuni/callback`, 로그아웃 후 `https://stock.nuni.co.kr/`).
