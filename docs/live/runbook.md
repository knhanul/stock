# 실시세 적재·NAS 이관 운영 가이드 (OVH + NAS MySQL + n8n)

작성 2026-12-17 · 대상 `stockapp` 0.2.x · 이 문서의 모든 동작은 **모의 키움·한투·모의 NAS·임시 MariaDB** 로만 검증했다. 실제 키움·한투·NAS 연결은 이 개발 환경에서 하지 않았다(아래 7절 미검증 목록).

## 1. 구성

```
          08:40 sync-master   15:40 reconcile   16:00 archive-nas   03:00 backup
 n8n ───────────── POST /api/internal/jobs/<job>  (X-Internal-Token) ─────────────┐
                                                                                 ▼
 ┌──────── OVH ───────────────────────────────────────────────────────────────────────┐
 │ story-stock-collector  stockapp collect  ──키움 WS 0B·REST(ka10032/ka10080/ka20005)  │
 │        │  (한투 FHKST03010200: 키움 분봉 실패·누락 보완, 읽기 전용)                    │
 │        ▼  쓰기                                                                    │
 │   Hot DB (SQLite WAL 또는 PostgreSQL) ── 최근 30거래일 bars_1m·index_1m·prev_close·feed_gaps │
 │        ▲  읽기(화면·지표: OVH 로컬만)          + 서비스 상태 표(전략·관찰·알림·실험…)       │
 │ story-stock  stockapp serve  /api/*  (내부 배치 API 포함)                           │
 └────────────────────────────────────────────┬──────────────────────────────────────┘
                                              │ archive-nas (WireGuard 192.168.0.250:3306)
                                              ▼
                              NAS MySQL 5.6.30  nuni_stock (Cold, 장기 누적)
```

- 장중 화면과 지표 계산은 **OVH Hot DB 만** 읽는다. NAS·VPN 이 끊겨도 화면·수집은 영향 없다.
- NAS 로는 장 마감 후 `archive-nas` 만 접속한다. 실패하면 다음 실행이 '미이관 거래일'(OVH·NAS 일자별 대조값이 다른 날)부터 이어서 옮긴다.
- 주문·계좌 API·계좌번호는 코드에 없다(키움 au10001·ka10032·ka10080·ka10099·ka20005·ka90001·ka90002·WebSocket 0B, 한투 tokenP·FHKST03010200 만 호출).

## 2. 환경변수 (값은 컨테이너 env_file 로만, 로그·응답에 출력되지 않음)

| 이름 | 필수 | 설명 |
|---|---|---|
| `STOCKAPP_MODE` | ○ | `live`(실시세). 기본 `synthetic`(합성 데모·기존 테스트) |
| `STOCKAPP_DATA_DIR` | 권장 | SQLite DB·백업 폴더(예 `/data/stockapp`). 합성·실시세는 다른 폴더(출처가 다른 DB는 열지 않음) |
| `STOCKAPP_DB_BACKEND`, `STOCKAPP_PG_DSN` | 선택 | Hot DB 를 PostgreSQL 로 쓸 때 |
| `STOCKAPP_HOT_RETENTION_DAYS` | 선택 | OVH 보관 거래일 수(기본 30) |
| `STOCKAPP_BACKUP_KEEP` | 선택 | 백업 보관 개수(기본 14) |
| `STOCKAPP_INTERNAL_TOKEN` | ○ | n8n 내부 API 토큰. 비우면 내부 API 503(꺼짐). 32자 이상 임의 문자열 권장 |
| `STOCKAPP_HOLIDAYS_FILE` | 권장 | 휴장일 목록(`YYYY-MM-DD` 줄). 없으면 평일을 거래일로 보고 결과에 "공휴일 미확인" 표시 |
| `KIWOOM_APP_KEY`, `KIWOOM_SECRET_KEY`, `KIWOOM_ENV=real` | ○ | 키움 REST·WebSocket |
| `KIS_APP_KEY`, `KIS_APP_SECRET`, `KIS_ENV=real` | 선택 | 한투 읽기 전용 보조(없으면 보완 없이 동작) |
| `STOCKAPP_SECRETS_KEY` | 선택 | 운영·설정 > 데이터 공급처 연결에서 등록한 키를 DB에 암호화해 둘 서버 측 키(`stockapp provider-keys gen-key`). 웹·수집기 둘 다. 화면 등록 키가 위 증권사 환경변수보다 우선. 백업과 따로 보관 — `docs/ops/provider-keys.md` |
| `NAS_STOCK_DB_HOST/PORT/USER/PASSWORD/NAME` | ○(archive) | NAS MySQL. `NAME=nuni_stock` |
| `STOCKAPP_LIVE_UNIVERSE_TOP_N` | 선택 | 실시간 구독 종목 수(기본 100, 키움 세션당 200 한도 안. 관찰 목록 종목은 추가) |
| `STOCKAPP_LIVE_QUOTE_WRITE_S` | 선택 | 구독 종목의 마지막 체결가를 화면용 표에 덮어쓰는 간격(초, 기본 2, 0 이면 끔) |
| `STOCKAPP_ALERT_EVAL_S` | 선택 | 웹 서버가 관찰 알림을 스스로 판정하는 간격(초, 기본 20, 0 이면 끔) |
| `STOCKAPP_WATCH_CARRY` | 선택 | 관찰을 해제할 때까지 다음 거래일에도 이어서 봄(기본 1) |
| `STOCKAPP_LIVE_VIEW_MAX` | 선택 | 종목 화면을 열어 둔 종목을 빈자리에서 잠깐 실시간 구독하는 최대 수(기본 10, 0 이면 끔, 최대 50). 웹과 수집기에 같은 값 |
| `STOCKAPP_LIVE_VIEW_TTL_S` | 선택 | 화면을 닫은 뒤 임시 구독을 유지하는 시간(초, 기본 180, 90~3600) |
| `STOCKAPP_TOSS_EXT_INTERVAL_S` | 선택 | 장전(08:00~08:50)·장후(15:40~20:00) 전 종목 현재가를 받는 간격(초, 기본 120, 30~1800, 0=끔). 토스 워커가 쓴다 |
| `STOCKAPP_TREND_PAST` | 선택 | 과거 같은 시각 비교용 하루 요약을 장이 끝난 뒤 NAS 에서 읽어 `quotes.db` 에 둔다(기본 1, 0=끔). 토스 워커가 쓴다 |
| `STOCKAPP_LIVE_BOOK_MAX` | 선택 | 호가를 받을 관찰 종목 수(기본 0=끔, 최대 30). 호가가 키움 구독 한도에 함께 세어지는지 확인하기 전에는 켜지 않는다. 웹과 수집기에 같은 값을 넣는다 |
| `STOCKAPP_KIWOOM_BAR_LABEL`, `STOCKAPP_KIS_BAR_LABEL` | 선택 | 분봉 시각 해석 `end`(기본)·`start` — 첫 실측일에 6절로 확정 |
| `STOCKAPP_KIS_FALLBACK` | 선택 | 한투 보완 사용(기본 true) |

그 밖의 조정값(`STOCKAPP_LIVE_*`)은 `stockapp settings` 로 확인한다. `.env.example` 참고.

## 3. 처음 설치 순서 (OVH)

1. 이미지: 기존 `story-stock` 이미지에 `pip install ".[ops]"`(fastapi·uvicorn·websockets·PyMySQL) — 예시 `deploy/Dockerfile.example`.
2. compose: `deploy/docker-compose.live.example.yml` 처럼 `story-stock`(serve)와 `story-stock-collector`(collect)를 **같은 자료 볼륨**으로 띄운다.
3. 컨테이너 안에서 한 번씩:
   ```
   stockapp init           # 실시세 Hot DB 준비(출처=live 표시, 마이그레이션 001·002)
   stockapp nas-migrate    # NAS nuni_stock 에 표 생성, 서버 버전 출력(5.6.30 확인)
   stockapp sync-master    # 거래일·종목·테마·전일종가
   stockapp settings       # mode=live, 차단 목록에 '실제 증권사 연결: 사용(시세 조회 전용)' 확인
   ```
4. `curl -s localhost:8765/api/health` → `"mode":"live"`, `collector.state`(`waiting_open`·`collecting`·`closed`·`idle`), `last_bar_ts`.

## 4. n8n 워크플로 (호출·실패 알림만)

각 워크플로: **Schedule Trigger(Cron, Asia/Seoul)** → **HTTP Request** → (실패 시) 알림 노드.

| 작업 | Cron | URL | HTTP 타임아웃 권장 |
|---|---|---|---|
| sync-master | `40 8 * * 1-5` | `POST http://story-stock:8765/api/internal/jobs/sync-master` | 300초 (테마 수에 비례) |
| reconcile | `40 15 * * 1-5` | `POST …/api/internal/jobs/reconcile` | 600초 (구독 종목 수×REST 1~2회) |
| archive-nas | `0 16 * * 1-5` | `POST …/api/internal/jobs/archive-nas` | 1800초 (첫 실행은 더 김) |
| backup | `0 3 * * *` | `POST …/api/internal/jobs/backup` | 300초 |

- 헤더 `X-Internal-Token: {{$env.STOCKAPP_INTERNAL_TOKEN}}`(n8n 자격증명/환경변수에 저장, 워크플로 본문에 평문 금지).
- 응답: 성공 200 + JSON(`ok:true`), 실패 500 + JSON(`ok:false`, `error`), 같은 작업 실행 중 409, 토큰 없음/불일치 401, 토큰 미설정 503.
  → HTTP Request 노드의 "Never Error" 를 끄면 2xx 가 아닐 때 노드가 실패하고 Error Trigger/알림으로 이어진다.
- 휴장일·주말에도 호출해도 된다(sync-master 는 `trading_day:false` 로 200, reconcile 은 `skipped`, collect 는 쉰다).
- 같은 처리를 CLI 로도 할 수 있다: `docker exec story-stock stockapp archive-nas` (종료코드 0/1).
- 실행 이력: `GET /api/internal/jobs`(토큰 필요) 또는 `stockapp jobs`.

## 5. 동작 규칙 요약

**수집(collect)** — 08:59 에 시작, 15:30 장 마감 후 남은 분봉 저장·지수 갱신·REST 보완을 마치고 다음 거래일까지 쉰다(컨테이너는 계속 실행).
구독 대상 = 거래대금 상위 N(ka10032) ∪ 관찰 목록, 5분마다 순위로 확장. 체결(0B)을 1분봉으로 모아 분이 바뀌고 3초 뒤 확정 저장(`src=kiwoom_ws`, 거래대금 = 체결가×수량 합).
구독 직후·재접속 직후처럼 일부만 받은 분과 끊긴 분은 WebSocket 봉을 버리고 REST 분봉(`kiwoom_rest`, 실패·누락 시 `kis_rest`)으로 채운다. REST 봉의 거래대금은 종가×거래량 **추정**이다.
끊기면 세션 안 재시도 3회(1·2·4초) 뒤 바깥에서 1·2·4…최대 60초 지수 백오프로 무기한 재접속하고, 끊긴 구간을 `feed_gaps`(kind `ws_disconnect`/`ws_reconnect`, symbol 없음 = 전체)에 남긴다.
`avail`(이용 가능 시각)은 실제 저장 시각이다. 늦게 보완한 봉은 늦게 이용 가능했던 것으로 남아 재생·검증에서 미래 참조가 생기지 않는다.

**reconcile** — 당일 분봉이 있는 종목·관찰 종목을 REST 로 다시 받아 빈 분은 채우고, WebSocket 봉 거래량이 REST 보다 적은 분(체결 누락)은 REST 봉으로 바꾼다(`src=…:reconcile`). 지수 분봉도 다시 받는다. 이어서 실시세 품질 대조(`stockapp quality --date`)를 실행해 함께 돌려준다.

**archive-nas** —
1. NAS 스키마 적용(이미 적용된 것은 건너뜀) → 기준 표(symbols·themes·theme_membership·trading_days) 전체 UPSERT.
2. OVH 에 시세가 있는 거래일마다 OVH·NAS **대조값**(분봉 건수·거래량 합·종가 합, 지수 건수, 공백 건수, 전일종가 건수)을 비교해 다른 날만 `INSERT … ON DUPLICATE KEY UPDATE`(1000행 묶음), 거래일 단위 커밋, 재대조 후 `archive_log` 에 `verified`/`mismatch`.
3. 당일은 15:35 이후 실행일 때만 포함. NAS 연결이 끊기면 남은 날을 멈추고(`aborted`) **삭제하지 않는다**.
4. OVH 롤링 삭제: 최근 `STOCKAPP_HOT_RETENTION_DAYS` 거래일 밖의 날 중 **삭제 직전 다시 잰 대조값이 NAS 와 같은 날만** `bars_1m·index_1m·feed_gaps·prev_close` 를 지우고 `archive_log.hot_purged_at` 기록. 거래일·종목·테마·서비스 상태 표는 OVH 에 남는다.

**backup** — SQLite Hot DB 를 온라인 백업(`backups/stockapp-YYYYMMDDTHHMMSS.db` + 체크섬 manifest) 후 최신 `STOCKAPP_BACKUP_KEEP` 개만 남긴다. PostgreSQL Hot DB 는 앱 백업 대신 `pg_dump` 를 별도 cron 으로 둔다(앱은 실패로 알린다).

## 6. 첫 실측일 확인 목록

1. 09:05 `GET /api/health` → `collector.state=collecting`, `ws=connected`, `last_bar_ts` 가 1~2분 전.
2. 장중 화면(시장·테마·종목)이 `origin: live`, 맥락 "실시세(키움 주력·한투 보조, 조회 전용)" 로 표시되는지.
3. 15:40 reconcile 결과의 `filled_minutes`·`replaced_minutes` 가 작고(구독 전·끊김 구간 수준) `quality.ok=true` 인지.
4. **분봉 시각 표기 확정**: `stockapp check-bar-label` → `kiwoom.suggest`·`kis.suggest` 가 `end` 이면 그대로, `start` 이면 `.env` 에 `STOCKAPP_KIWOOM_BAR_LABEL=start`(또는 KIS) 후 재시작. 공식 문서에 표기 기준이 없어 기본값(end)은 **미검증 가정**이다.
5. 16:00 archive-nas 결과 `days[].verified=true`, NAS 에서 `SELECT * FROM archive_log ORDER BY date DESC LIMIT 5`.
6. 다음 날 03:00 backup 후 `backups/` 개수.

## 7. 미검증·주의

- 실제 키움·한투·NAS 연결과 장중 부하(구독 100~200종목, 1일 연속 실행)는 검증하지 않았다. 모의 서버·임시 MariaDB 10.11·임시 PostgreSQL 16 으로만 시험.
- NAS 는 MySQL 5.6.30 인데 시험 서버는 MariaDB 10.11 이다. 5.6 호환은 정적 검사(JSON·WITH·윈도우 함수·CHECK·0900 정렬 금지, 키 767바이트)로 보완했다. 첫 `stockapp nas-migrate` 결과를 확인할 것.
- 분봉 시각 표기(end/start), ka10032 페이지당 건수, ka10080 한 페이지가 하루치를 덮는지, 키움 세션당 200종목·조회 1초 5회 한도는 0차 문서 기준이며 실측 전이다.
- 종목 분류(우선주·스팩·ETF)는 종목코드 끝자리·이름 기반 추정이다.
- 휴장일 파일이 없으면 공휴일 평일을 거래일로 본다(수집은 체결이 없어 빈 날로 남고 품질 대조에서 드러남). `STOCKAPP_HOLIDAYS_FILE` 설정 권장.
- 이용 권한(원천 자료 장기 보관·재생·제3자 제공·AI 전송)은 CLAUDE.md 기준 아직 '미확인'이다. NAS 장기 보관은 사용자 지시로 구현했으며 권한 확인은 사람 몫으로 남긴다.
