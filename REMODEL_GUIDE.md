# stock.nuni.co.kr 리모델링 가이드

이 저장소는 `stock.nuni.co.kr`의 프론트엔드 소스와 AI 의견 저장 서버 코드를 모아 둔 것입니다.
리모델링(화면 디자인·구조 변경)을 할 때 지켜야 할 구조와 제약을 정리했습니다.
서버 접속 정보, 비밀번호, API 키 같은 민감 정보는 일부러 넣지 않았습니다.

## 1. 저장소 구성

| 저장소 경로 | 서버 위치 | 설명 |
|---|---|---|
| `/` (루트의 `index.html`, `*.js`, `vendor/`) | `/srv/stock/` | 누니트레이더 대시보드 (탭 9개) |
| `story/` | `/srv/stock/story/` | 「이야기가 있는 주식」 정적 사이트 |
| `story-api/` | `/opt/story-api/story_api.py` | AI 의견 저장 서버 (Python 표준 라이브러리) |
| (저장소에 없음) `/data/` | `/srv/stock/data/` | nuni-trade가 자동 생성하는 대시보드 데이터 |
| (저장소에 없음) `story-data/` | `/srv/stock/story-data/` | 사용자가 직접 저장한 AI 의견 데이터 |

## 2. URL 라우팅

모든 경로는 HTTPS와 nginx Basic Auth 뒤에 있습니다.

| 경로 | 내용 | 구현 |
|---|---|---|
| `/` | 누니트레이더 대시보드 | 정적 파일 + `/api/` + `data/*.json` |
| `/story/` | 이야기가 있는 주식 | 정적 파일 + `story/data/*.json` + `/story-api/` |
| `/api/` | nuni-trade 백엔드 (Docker, Node) | `127.0.0.1:3210`으로 프록시 |
| `/story-api/` | story-api (systemd 서비스) | `127.0.0.1:3211`으로 프록시 |

- `/api/strategies`와 `/story-api/`는 GET·POST·PUT·DELETE를 허용하고, 나머지 `/api/`는 GET만 허용합니다.
- 알려진 점: 대시보드의 `collect.js`는 `api/collect/targets`에 쓰기를 보내지만, 현재 nginx `/api/` 규칙은 GET만 허용합니다.

## 3. `/` 누니트레이더 대시보드

- `index.html` 한 페이지 안에서 탭을 전환합니다.
- 탭 9개: 대시보드, 종목 분석, 선행·후행, 선행 스캐너, 조합 최적화, 전략, 경제지표, 승인 내역, 데이터 수집. 상단에 `/story/`로 가는 링크가 있습니다.
- 외부 CDN: Tailwind CSS, Chart.js. 차트 라이브러리 `vendor/lightweight-charts.standalone.production.js`는 저장소 안에 있습니다.
- JS 파일: `app.js`, `stats.js`, `analysis.js`, `leadlag.js`, `macro.js`, `scanner.js`, `scan-worker.js`, `opt.js`, `opt-worker.js`, `align.js`, `strategy.js`, `strat-worker.js`, `candle.js`, `rules.js`, `approvals.js`, `collect.js`
- 읽는 데이터 (`/data/`, 저장소에는 없음):
  - `data/market.json`: 시장 요약
  - `data/universe.json`: 종목 목록
  - `data/sym/<코드>.json`: 종목별 상세
- 호출하는 API: `/api/bars`, `/api/proposals`, `/api/strategies`, `/api/collect/targets` 등 (그 밖에 `/api/symbols`, `/api/events`, `/api/macro`, `/api/guard`)

## 4. `/story/` 이야기가 있는 주식

빌드 도구 없는 정적 사이트입니다. 프레임워크 없이 일반 `<script>` 태그로 불러옵니다.

### 페이지
- `index.html`: 코스피·코스닥 시장 배경, 3개월·1개월·보름 기간 전환, (A) 절대 기준 / (B) 지수 대비 상대강도 후보 목록, 전체 100종목 검색·정렬표
- `stock.html?code=028050`: 상세 종목 화면. 제목·배지·AI 요약, 캔들/거래량/20·60일선 차트, 지수 대비 초과수익선 차트, 이야기·회사 개요·분기 실적·오너리스크, **AI 의견 패널**, 중요 공시·뉴스
- `opinions.html`: 종목×AI 최신 의견 표, 전체 JSON 내려받기(`/story-api/export`), 시장 전체(`MARKET`) 프롬프트·입력·카드
- `guide.html`: 선별 기준 설명

### 스타일·스크립트
- `css/style.css` 한 파일. 모바일 우선 반응형(`@media (min-width: 760px)`), 다크 테마(`#0f1117` / `#1a1d27`). 한국식 색: 상승 빨강(`#f04452`), 하락 파랑(`#3182f6`)
- `js/common.js`, `js/main.js`, `js/stock.js`, `js/ai.js`, `js/ai-panel.js`, `js/opinions.js`
- `js/vendor/lightweight-charts.standalone.production.js` (v4.2.3, 외부 CDN 없음)
- 캐시 방지: 스크립트·스타일에 `?v=20261206b` 쿼리, 데이터 fetch는 `{cache:"no-cache"}`

### 데이터 파일 (`story/data/`)
이 저장소에는 2026-12-04 종가 기준으로 만든 스냅샷이 들어 있습니다(공개 시장 데이터·공시·뉴스·프롬프트만). 서버에서는 빌드 스크립트가 다시 만듭니다.

- `universe.json`
  - `market`: `asof`, `KOSPI`/`KOSDAQ`(기간별 수익률 `3M`/`1M`/`15D`, `last`), `built`, `nA_strict`, `nA_loose`, `nB`
  - `rows[]` (100종목): `sym`, `name`, `market`, `mcap`, `close`, `r3`, `r1`, `r15`, `mdd3`, `mdd1`, `mdd15`, `share3`, `r2`, `q3`, `conds`, `pass3`, `pass1`, `pass15`, `cls`, `passA`, `ex3`, `ex1`, `ex15`, `exq`, `exr2`, `exmdd`, `exshare`, `condsB`, `passB`, `spark`, `risk_checked`, `risk`, `detail`, `story`
- `stocks/<코드>.json` (상세 종목 18개)
  - `sym`, `name`, `market`, `asof`, `revlabel`, `fin_note`
  - `ohlc[260]`: `[날짜, 시가, 고가, 저가, 종가, 거래량]`
  - `index[260]`: `[날짜, 지수]`
  - `discs[]`: `{date, title, rcept_no, filer, important, routine, summary}`
  - `fin[]`: `{q, rev, op, ni}`
  - `news[]`: `{title, link, pub}`
  - `company{}`: `corp_name`, `ceo_nm`, `est_dt`, `hm_url`, `adres`, `induty_code`, `report`, `overview`
  - `risk[]`, `story` (마크다운 형식 글)
- `prompts/<코드>.txt`, `prompts/MARKET.txt`: AI에게 물어볼 프롬프트 원문
- `prompts/index.json`: `version`(현재 `p1`), `schema_version`, `as_of`, `stocks{코드: {name, close, chars}}`

## 5. `/story-api/` AI 의견 저장 API

코드: `story-api/story_api.py`. 설정 예시: `story-api/nginx-location.conf`, `story-api/story-api.service`.

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/story-api/health` | 상태 확인 |
| GET | `/story-api/opinions[?ticker=…&summary=1]` | 최신순 `{"records":[...]}`. `summary=1`이면 원문 제외 |
| GET | `/story-api/export` | 전체 JSON 파일 내려받기 |
| POST | `/story-api/opinions` | 새 의견 저장 (본문에 `ticker` 포함) |
| PUT | `/story-api/opinions/<종목>/<id>` | 수정 |
| DELETE | `/story-api/opinions/<종목>/<id>` | 삭제 (휴지통 파일로 이동) |

쓰기 보안 규칙 (프론트엔드를 바꿔도 그대로 지켜야 함):
- 쓰기 요청에 `X-Story-Request: 1` 헤더 필요 (`js/ai.js`가 붙임)
- `Origin` 헤더가 있으면 사이트 자신의 Origin만 허용
- 본문 최대 200KB (nginx 256KB)
- 종목코드 `^([0-9A-Z]{6}|MARKET)$`, 레코드 id `^\d{14}-[0-9a-f]{6}$`, 종목당 최대 500건

저장 레코드 필드:
`id`, `saved_at`, `updated_at`, `ticker`, `name`, `ai_name`, `raw_text`(AI 답변 원문), `json_text`(붙여 넣은 JSON 글), `parsed`(파싱된 JSON 객체), `parse_ok`, `warnings[]`, `prompt_version`, `as_of`, `stance`, `confidence`, `horizon_days`, `base_close`, `eval`

AI가 주는 JSON 틀(종목):
`schema_version`, `ticker`, `name`, `as_of`, `ai_model`, `stance`(관망|매수검토|비중축소검토|회피), `confidence`(0~1), `horizon_days`, `thesis`, `bull_points[]`, `bear_points[]`, `key_risks[]`, `catalysts[{date_or_window, event}]`, `entry_conditions[]`, `exit_conditions[]`, `invalidation`, `watch_next[]`, `data_gaps[]`

흐름: 사용자가 프롬프트를 복사해 AI 앱에 직접 질문하고, 답변 원문과 JSON을 사이트에 붙여 넣어 저장합니다. **외부 AI API 호출은 없습니다.**

## 6. 리모델링 시 반드시 지킬 것

1. **저장된 AI 의견 데이터 보존**: 서버의 `story-data/`는 사용자가 직접 저장한 데이터입니다. `/srv/stock` 전체를 덮어쓰거나 `rsync --delete`를 쓰지 말고, 바꿀 정적 파일만 교체하세요.
2. **데이터·API 계약 유지**: nuni-trade 백엔드가 `story/data/universe.json`과 저장된 의견을 읽기 전용으로 참조합니다. `data/` 아래 파일 이름·필드와 `/story-api/`의 경로·헤더·스키마는 바꾸지 마세요. HTML/CSS/JS의 디자인과 구조는 자유롭게 바꿔도 됩니다.
3. **링크 유지**: `/story/` 안의 상대 경로와 `/story-api/`, `../`(기존 대시보드) 링크가 깨지지 않게 하세요.
4. **안전·운영**: 거래 기능은 모의(PAPER) 전용입니다. 실매매 전환 기능이나 주문 기능을 추가하지 마세요. 모든 경로의 Basic Auth를 유지하세요. 같은 서버의 다른 서비스(모아, 구내식당, repo 등)를 멈추지 마세요. 서버 메모리가 작으므로 서버에서 무거운 빌드나 상주 프로세스를 추가하지 마세요.
5. **콘텐츠 원칙**: 사실만 표시하고, 주가 예측이나 매수·매도 추천 문구는 넣지 않습니다. AI 의견은 프롬프트 복사·결과 붙여넣기 방식을 유지합니다.
6. **시크릿**: 비밀번호, 키, 토큰, 서버 접속 정보는 저장소에 커밋하지 마세요. 이 저장소는 공개(public)입니다.
