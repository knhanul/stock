# 운영·설정 > 데이터 공급처 연결 (API 키 등록·관리)

경로: `/ops#ops-providers` (운영·설정 화면 맨 위 구역 목록의 "데이터 공급처 연결").
코드: `src/stockapp/provider_keys.py`(저장·우선순위), `src/stockapp/macro.py`(`MacroService.check` 연결 확인), `src/stockapp/api.py`(`/api/ops/providers*`),
화면 `web/src/pages/Providers.tsx`. 마이그레이션 `migrations/{sqlite,postgres}/004_provider_keys.sql`. 시험 `tests/test_provider_keys.py`.

## 1. 공급처와 항목 (기존 환경변수 이름은 그대로)

| 공급처 | 화면 항목 | 기존 환경변수 | 연결 확인에 쓰는 조회(주문·계좌 없음) |
|---|---|---|---|
| 한국투자증권 | App Key, App Secret, 실전·모의 | `KIS_APP_KEY`, `KIS_APP_SECRET`, `KIS_ENV` | 토큰(`/oauth2/tokenP`) → 해외지수 일별 `FHKST03030100` S&P500 최근 10일 |
| 키움증권 | App Key, Secret Key, 실전·모의 | `KIWOOM_APP_KEY`, `KIWOOM_SECRET_KEY`, `KIWOOM_ENV` | 토큰(`au10001`) → 업종 일봉 `ka20006` 001(코스피) 1페이지 |
| 한국은행 ECOS | API 인증키 | `BOK_ECOS_API_KEY` | `StatisticSearch 731Y001/0000001` 최근 14일 |
| 공공데이터포털 | 일반 인증키 | `DATA_GO_KR_SERVICE_KEY` | 금융위원회_지수시세정보 `getStockMarketIndex_V3` 코스피 최근 14일 |

공공데이터포털 키: 앱은 요청 주소를 만들 때 키를 **한 번 인코딩**(`urlencode`)한다. 그래서 **디코딩 키**를 쓴다.
인코딩 키(`%2B`·`%2F`·`%3D` 처럼 `%XX` 가 들어간 값)를 넣으면 저장할 때(환경변수는 읽을 때) 디코딩 키로 바꾼다. 디코딩 키에는 `%` 가 없으므로 오인하지 않는다.
최근 발급 키처럼 영숫자만 있으면 인코딩·디코딩 키가 같다. 키가 유효해도 **서비스별 활용 신청 승인**이 있어야 조회된다.

## 2. 우선순위와 상태 표시

1. 화면에서 등록한 키(공급처 단위로 완전한 묶음일 때)
2. 기존 서버 환경변수
3. 키 미설정

- 화면 표시: "화면에서 등록됨" / "서버 환경변수 사용 중" / "키 미설정". 키 원문은 화면·API·로그 어디에도 다시 나오지 않는다(항목별 '화면 등록값 있음·환경변수 있음' 여부만).
- 화면 등록값이 있는데 서버 측 암호화 키가 없거나 바뀌어 풀 수 없으면 **환경변수로 동작**하고 경고를 띄운다(조용히 바꾸지 않음). 이때 다시 저장하려면 모든 항목을 새로 입력한다.
- 증권사 서버 선택: 화면 등록 묶음이면 화면 선택, 환경변수 묶음이면 `KIS_ENV`·`KIWOOM_ENV`(없으면 기존과 같이 `mock`).
- 저장: 빈 칸은 기존 값 유지, 새 값을 넣은 항목만 바꾼다. 처음 등록할 때는 비밀 항목을 모두 넣어야 한다.
- 삭제: "설정 삭제" → 확인 상자(환경변수가 있으면 "서버 환경변수 설정으로 돌아갑니다", 없으면 "키 미설정이 됩니다") → 삭제. API 도 `?confirm=<공급처 id>` 없이는 거절.
- `.env` 같은 환경변수 파일은 웹에서 읽기만 하고 고치지 않는다.

## 3. 저장·암호화·백업

- 위치: Hot DB(`<STOCKAPP_DATA_DIR>/stockapp.db`, 기존 자료 볼륨 `stockapp-data`) 의 `provider_credentials`(암호문)·`provider_state`(개정 번호·마지막 연결 확인 결과).
  컨테이너를 바꾸거나 웹을 재시작해도 유지된다. PostgreSQL Hot DB 면 같은 표가 그 DB 에 생긴다. NAS 이관(archive-nas) 대상이 아니다.
- 암호화: `cryptography` 의 Fernet(AES-128-CBC + HMAC-SHA256). 암호문 안에 `공급처:항목` 표지를 넣어 다른 칸에 옮겨 붙인 암호문은 풀지 않는다.
- 서버 측 키: 환경변수 `STOCKAPP_SECRETS_KEY`(DB·백업에 없음). **없으면 화면 등록을 막고 임시 키를 만들지 않는다.**
  - 만들기: `stockapp provider-keys gen-key` (출력값을 `.env` 에 넣고, 비밀번호 관리자 등 DB 백업과 **다른 곳**에 따로 보관)
  - 교체: `STOCKAPP_SECRETS_KEY=새키,옛키` 로 웹·수집기 재시작 → `stockapp provider-keys reencrypt` → 옛키 제거 → 재시작
- 백업: 기존 `backup`(03:00 n8n·`stockapp backup`)이 `stockapp.db` 를 통째로 복사하므로 암호문도 함께 들어간다. 백업 파일만으로는 키를 풀 수 없다.
  - **복원할 때는 같은 `STOCKAPP_SECRETS_KEY` 가 필요**하다. 키를 잃으면 화면 등록값은 못 쓰고(환경변수로 동작) 화면에서 다시 등록해야 한다.
  - 백업 파일과 `STOCKAPP_SECRETS_KEY` 를 같은 곳에 두지 않는다(둘 다 있으면 키를 풀 수 있음).
- 상태 확인(원문 없음): `stockapp provider-keys status`.

## 4. 접근 권한

- 누니 ID 로그인(`STOCKAPP_AUTH_MODE=nuni_id`) 서버: 허용 목록(`STOCKAPP_ALLOWED_NUNI_SUBS`)의 로그인 회원.
  `STOCKAPP_OPS_ADMIN_SUBS` 를 넣으면 그 회원만(선택). 로그인 없이 보기(게스트)·미로그인은 조회·저장·삭제·연결 확인 모두 403/401.
- 로그인 없는 서버(`STOCKAPP_AUTH_MODE=none`): 기본으로 막힘(403). 로컬 개발만 `STOCKAPP_PROVIDER_KEYS_ALLOW_NO_AUTH=1`.
- 운영 기록(`ops_log`)에는 "kis 저장: app_key, server" 처럼 항목 이름만 남는다.

## 5. 설정 반영 방식 (프로세스별)

| 프로세스 | 쓰는 공급처 | 반영 |
|---|---|---|
| 웹 `story-stock` (`stockapp serve`) | 4곳 모두: 매크로 데이터·연결 확인, 내부 배치 `sync-master`·`reconcile`·`backfill`(키움·한투) | **즉시**(다음 호출부터). 매크로·연결 확인은 키가 바뀐 경우에만 토큰 캐시를 버리고, 같은 키면 받은 토큰을 재사용. 한 번의 조회·배치는 시작 때 읽은 키로 끝까지 |
| 수집기 `story-stock-collector` (`stockapp collect`) | 키움(주력)·한투(보조) | **재시작 필요**. 시작할 때 읽은 키를 계속 쓴다(실행 중 교체 안 함 — 토큰·실시간 세션 보호). 시작 때 읽은 출처·개정 번호를 상태에 남기고, 화면이 지금 설정과 다르면 "재시작 필요" 표시 |
| 토스 워커 `story-stock-toss` | 없음(토스 키만) | 해당 없음 |
| 명령줄(`stockapp sync-master`·`check-bar-label` 등) | 키움·한투 | 실행할 때마다 읽음 |

키를 저장해도 어떤 서비스도 자동으로 재시작하지 않는다. 수집기는 장 마감 뒤 등 적절할 때 `docker compose restart story-stock-collector` 로 직접 다시 시작한다.

## 6. 연결 확인

- 버튼을 누를 때만 호출(자동 호출 없음). **저장된 설정**으로 확인한다(입력 중인 값은 먼저 저장).
- 결과는 인증과 자료 수신을 따로 표시하고, 분류: 인증·자료 수신 성공 / 인증 성공·응답 자료 없음 / 인증 실패 / 권한 부족·서비스 신청 필요 / 호출 제한 / 통신 오류 / 공급처 응답 오류 / 키 미설정.
- 마지막 확인 시각·결과는 `provider_state` 에 남고, 그 뒤 키를 바꾸면 "지금 설정 이전에 확인한 결과"로 표시.
- 토큰 발급 제한 보호: 같은 공급처 확인은 10초에 한 번, 토큰 발급이 실패하면 60초 동안 다시 발급하지 않음(한투 공식 안내: 발급 1분 1회). 매크로 조회와 동시에 돌지 않음.
- 키움: 웹에서 토큰을 새로 발급할 수 있어 버튼을 누르면 한 번 더 확인을 받는다(같은 키로 도는 수집기 토큰·실시간 세션에 주는 영향은 공식 문서로 확인되지 않음, 미검증). 매크로 화면의 키움 직접 호출 스위치(`STOCKAPP_MACRO_KIWOOM_LIVE`)는 그대로다.
- 공공데이터포털: 포털 공통 오류 코드(30 미등록 키, 20 접근 거부·활용 신청 필요, 22 호출 한도, 31 기간 만료, 32 미등록 IP 등)와 HTTP 401 을 구분한다. 401 만으로는 '키 미등록·디코딩 키 아님·활용 신청 미승인'을 가를 수 없어 셋을 함께 안내한다.
- 합성 모드(`STOCKAPP_MODE=synthetic`)에서는 실제 호출을 막는다.
- 매크로 데이터 화면의 '구현 확인 필요' 지표(원자재 6·미국 2년물)는 키 설정과 무관하며, 경로·코드가 확인되기 전까지 성공으로 표시하지 않는다.

## 7. API (모두 비밀값 원문 없음, `Cache-Control: no-store`)

- `GET /api/ops/providers` — 상태(출처·항목별 설정 여부·서버 선택·개정 번호·마지막 확인·프로세스별 반영 상태·재시작 필요)
- `POST /api/ops/providers/{kis|kiwoom|ecos|datago}` `{"values": {"app_key": "...", "app_secret": "", "server": "real"}}` — 빈 값은 유지
- `DELETE /api/ops/providers/{id}?confirm={id}` — 화면 등록값 삭제
- `POST /api/ops/providers/{id}/check` — 연결 확인

## 8. 운영 적용 순서

1. 이미지 다시 빌드: `pip install ".[ops]"` 에 `cryptography` 가 추가됐다.
2. `stockapp provider-keys gen-key` 로 키를 만들어 `.env` 에 `STOCKAPP_SECRETS_KEY=…` 추가(웹·수집기 둘 다 같은 env_file 이면 한 번). 키 사본은 따로 보관.
3. 웹·수집기 컨테이너 교체(`docker compose up -d story-stock story-stock-collector`). 첫 시작 때 마이그레이션 004 가 자동 적용된다.
4. 기존 환경변수는 그대로 두면 지금처럼 동작한다("서버 환경변수 사용 중"). 화면에서 키를 등록하면 웹은 바로, 수집기는 다음 재시작부터 화면 키를 쓴다.
5. 되돌리기: 이전 이미지로 바꾸면 새 표는 쓰이지 않고 환경변수만으로 동작한다(표는 남아도 무해).

## 9. 미검증

- 실제 4개 공급처에 대한 연결 확인(모의 응답으로만 시험). 특히 한투 모의 서버의 해외지수 조회 지원 여부, 키움 토큰 재발급이 수집기 세션에 주는 영향, 공공데이터포털 새 게이트웨이의 오류 본문 형태.
- 브라우저 비밀번호 관리자의 자동 채움 동작(`autocomplete=new-password` 로 막도록 했지만 브라우저마다 다를 수 있음).
