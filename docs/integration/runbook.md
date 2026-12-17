# 실행 안내 (합성 데모·시험·내일 실측 비교)

모든 명령은 저장소 폴더에서 실행한다. **이번 판은 합성 자료로만 동작한다.** 실제 키를 넣지 않아도 되고, 넣어도 서비스(`stockapp`)는 실제 증권사·외부 AI·실제 알림에 연결하지 않는다.

## 0. 내일 장 초반 실측은 이 서비스와 무관

`stockp0 live` 경로는 서비스 실행이나 새 DB 설치가 필요 없다. 기존 실행법(`docs/phase0/runbook.md` 5절) 그대로 쓰고, 원하면 진단만 붙인다.

```powershell
# Windows PowerShell (국내 PC, 운영 서버 키는 기존 방식대로 환경변수에)
stockp0 live --segment early --window 600 --diagnostics
# 진단 옵션 때문에 문제가 생기면 옵션 없이 기존 명령 그대로:
stockp0 live --segment early --window 600
```

진단 항목 설명: `docs/diagnostics/runbook.md`.

## 1. 설치 (한 번)

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[app,dev]"          # 서비스 실행·시험용(fastapi, uvicorn, httpx, pytest)
pip install -e ".[pg]"               # 선택: PostgreSQL 저장소 시험
```

화면은 빌드된 파일(`src/stockapp/web/static`)이 저장소에 포함돼 있어 Node 없이 실행된다. 화면을 고칠 때만:

```powershell
cd web; npm ci; npm run typecheck; npm run build; cd ..
```

## 2. 합성 데모 실행

```powershell
stockapp init                      # 합성 DB 생성(runs\stockapp\stockapp.db, 약 2초)
stockapp serve                     # http://127.0.0.1:8765 를 브라우저로 연다
# 다른 창에서
stockapp status
stockapp stop
```

시연 흐름: 시장 → 테마 표에서 "조선" → 구성 종목 "합성조선B" → 관찰 추가 → 이야기 차트(장면 1~7) → 연구소(유지 시간 바꾸고 "새 전략으로 저장") → 가상 실험 → "첫 거래 시점 재생" → 일괄 검증. 위쪽 맥락 줄(기준 시각·수신 상태·관측 범위·선택한 테마/종목/전략 버전)이 화면을 옮겨도 유지된다.

- 시계: 위쪽 "기준"에서 실시간(합성 시계)·시각 고정·재생을 고른다. 합성 시계는 멈춤·배속·시각 이동이 된다.
- 수신 장면: 실시간일 때 "피드"에서 정상·지연·끊김·빈 데이터를 바꿔 화면 표시를 확인한다.

## 3. 설정 (실측이 필요한 값은 모두 여기로 분리)

우선순위: 기본값 < JSON 파일(`STOCKAPP_SETTINGS=경로`) < 환경변수 `STOCKAPP_<이름 대문자>`.

| 이름 | 기본 | 뜻 |
|---|---|---|
| `STOCKAPP_DATA_DIR` | `runs/stockapp` | 합성 DB·백업 폴더 |
| `STOCKAPP_PORT` / `STOCKAPP_HOST` | 8765 / 127.0.0.1 | 화면 주소(로컬만) |
| `STOCKAPP_DB_BACKEND` / `STOCKAPP_PG_DSN` | sqlite / 없음 | `postgres`는 격리된 시험 DB만 |
| `STOCKAPP_LIVE_DATE` / `STOCKAPP_LIVE_START_HHMM` / `STOCKAPP_LIVE_SPEED` | 2026-12-17 / 09:00 / 1 | 합성 '오늘'과 시계 |
| `STOCKAPP_BAR_LATENCY_S` | 2 | 분봉 완성 후 이용 가능까지(임시값) |
| `STOCKAPP_STALE_AFTER_S` / `STOCKAPP_DISCONNECTED_AFTER_S` | 90 / 300 | 지연·끊김 판단(임시값) |
| `STOCKAPP_OBSERVATION_SCOPE` | full | `top:N`이면 상위 N종목만 관측(화면에 "전체 시장 아님") |
| `STOCKAPP_RANK_REFRESH_S` / `THEME_REFRESH_S` / `MARKET_COMMENT_REFRESH_S` | 10 / 30 / 60 | 갱신 간격(임시값) |
| `STOCKAPP_ALERT_COOLDOWN_MIN` | 30 | 같은 알림 반복 억제(임시값) |
| `STOCKAPP_MEASURED` | false | 위 임시값이 실측으로 확정됐는지. 사람이 검토 후 바꾼다 |
| `STOCKAPP_REAL_PROVIDER_ENABLED` / `AI_ENABLED` / `NOTIFY_ENABLED` | false | 켜도 이번 판은 차단 유지(이유 표시) |
| `STOCK_COLLECT_*` | 1B 수집기 설정 | `stockp1b settings`로 확인 |

## 4. 시험

```powershell
pytest                              # 전체(188개). PostgreSQL 바이너리가 없으면 PG 시험은 '미검증'으로 건너뜀
cd web; npm run typecheck; cd ..
node web/e2e/run.mjs                # 브라우저 전체 흐름(Playwright·Chromium 필요). 화면 사진 → docs/integration/screens
stockp1b bench --backend sqlite     # 1B 부하 프로필
stockapp soak --minutes 10          # 장시간 합성 부하(수집기+화면 계산 동시)
```

## 5. 운영 점검(로컬 합성 DB)

```powershell
stockapp quality                    # 데이터 품질 대조(OHLC·거래대금·이용 시각·상장/폐지·공백 기록)
stockapp backup                     # runs\stockapp\backups\stockapp-<시각>.db + 체크섬 목록
stockapp restore runs\stockapp\backups\stockapp-<시각>.db $env:TEMP\stockapp-restore   # 새 빈 폴더로만 복원·대조
```

서버가 비정상 종료돼 `server.pid`가 남으면 다음 `serve`가 확인 후 정리한다.

## 6. 장 초반 vs 일반 장중 비교 (내일 실측 후)

```powershell
stockapp compare-runs runs\phase0\live\<장 초반 결과 폴더> runs\phase0\live\<일반 장중 결과 폴더> --out runs\compare
```

- 출처(live 여부)·공급원·거래소·구간·관찰 규모(top_n)·계측 버전(진단 유무)을 먼저 확인하고 다르면 경고한다.
- 양쪽에 있는 지표만 비교하고, 없는 값은 `미측정`으로 둔다(오늘 일반 장중 결과에는 진단 파일이 없어 구간별 최대는 미측정).
- 운영 한도(큐·묶음·조회 간격)는 자동으로 확정하지 않는다. 권한 검토와 PostgreSQL 운영 검증은 별도 항목이다.
