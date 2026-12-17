# 1A 실행 문서 (runbook)

1A는 **합성 입력 전용** 수집·저장·복구 검증 도구 `stockp1a`다. 증권사 호출, 실제 키, 실측 자료 저장은 하지 않는다.
결과는 `runs/phase1a/synthetic/`(Git 제외)에만 생긴다. 모든 명령은 저장소 루트에서 실행한다.
Bash 명령은 Linux(Python 3.13.18)에서 실행해 확인했다. **PowerShell 명령은 Windows가 없어 실행하지 못했다(미검증).**

## 1. 설치·시험

```bash
. .venv/bin/activate
pip install -e '.[dev]'          # stockp1a 명령이 새로 등록된다(추가 의존성 없음, 표준 sqlite3 사용)
pytest                           # 0차 86개 + 1A 27개
pytest tests/test_phase1a.py     # 1A만
```

```powershell
# 미검증
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
pytest tests\test_phase1a.py
```

`stockp1a`가 없다고 나오면 `python -m stockp0.phase1a`로 같은 명령을 쓸 수 있다.

## 2. 합성 수집·저장 1회

```bash
stockp1a run                                  # baseline, 가상 600초, 상위 3종목, 시드 7, 약 30건/초
stockp1a run --scenario disconnect_reconnect --window 60
stockp1a run --rate 60                        # 약 300건/초(스트레스 가정)
stockp1a run --full > run.json                # 전체 결과
```

```powershell
# 미검증
stockp1a run
stockp1a run --scenario disconnect_reconnect --window 60
stockp1a run --full | Out-File -Encoding utf8 run.json
```

- 종료 코드: 0 = `completed`(받은 것 전부 저장, 재독출 대조 일치), 4 = `incomplete`(사유는 `status_reasons`).
- 생성물: `runs/phase1a/synthetic/store.db`(SQLite, 실행마다 같은 파일에 누적), `runs/phase1a/synthetic/<run_id>/report.json`.
- 시나리오: 0차와 같은 12개(`baseline`, `duplicate_and_out_of_order`, `stale_previous_day`, `no_trade_symbol`, `disconnect_reconnect`, `subscription_rejected`, `rate_limited`, `outage`, `theme_partial`, `candidate_reentry`, `ack_never`, `same_second_trades`).
- 출력의 `virtual`은 가상 시계, `real`·`ingest.stage_ms`는 이 컴퓨터의 실제 실행시간이다.

## 3. 다시 읽기(시점 기준)

```bash
stockp1a reread --run-id <run_id>                                   # 전체
stockp1a reread --run-id <run_id> --as-of 2026-12-17T09:05:00       # KST 기준 시각까지 이용 가능했던 것만
stockp1a reread --run-id <run_id> --symbol 900001
```

```powershell
# 미검증
stockp1a reread --run-id <run_id> --as-of 2026-12-17T09:05:00
```

출력: 실행 상태, 이벤트 수(유형별), 첫·마지막 이벤트 ID, 마지막 저장 위치, 공백, 구독 회차.
직접 SQL로 보려면 `sqlite3 runs/phase1a/synthetic/store.db`(sqlite3 명령이 있을 때).

## 4. 부하 비교

```bash
stockp1a bench --multipliers 6 60 --window 600 --paced-window 30 > bench.json
```

- `flood`: 가상 600초 세션을 가능한 빠르게 밀어 넣는다. 실제 600초 부하 시험이 **아니다**.
- `paced`: 가상 수신 시각에 맞춰 실제 시간으로 흘려보낸다(위 예: 실제 약 30초씩).
- 배수 6 ≈ 3종목 합계 30건/초(0차 장중 1회 평균 29.9건/초를 흉내 낸 참고치), 60 = 그 10배(스트레스 가정). 합격선은 없다.
- 이 저장소의 표본 결과: `docs/phase1a/bench_sample.json`.

## 5. PostgreSQL 스키마

```bash
stockp1a schema > stock1a.sql      # 출력만 한다. DB 서버에 적용하지 않았다(미검증)
```

## 6. 정리

```bash
rm -rf runs/phase1a/                # 1A 합성 결과만 삭제(0차 runs/live 등은 건드리지 않음)
```

```powershell
# 미검증
Remove-Item -Recurse -Force runs\phase1a
```

## 7. 내일 장 초반 실측 (0차 명령 그대로 · 이번에 실행하지 않음)

1A는 0차 명령을 바꾸지 않았다. 아래 명령과 옵션은 2026-12-17 `stockp0 live --help`·`stockp0 preflight --help` 출력과 대조했다.

1. **개장일 확인**: 당일 KRX 휴장·개장 지연 공지를 확인한다. 휴장일 목록 파일이 있으면 `STOCKP0_HOLIDAYS_FILE`로 지정하고, 없으면 직접 확인한 뒤 `--assume-trading-day`를 붙인다. `stockp0 session`으로 정규장 여부를 본다.
2. **인증정보**: `.env`를 셸에 올린다(`KIWOOM_ENV=real`이어야 결과가 `runs/live/`에 들어가 실측으로 집계된다). KIS 분봉 비교에는 `KIS_APP_KEY`, `KIS_APP_SECRET`도 필요하다.
3. **사전 점검**: 09:00 전에 실행해 차단 사유가 인증정보·세션 외에 없는지 본다.
4. **측정**: 09:00~09:01 사이에 시작한다. 실행 위치는 `--location`에 개인정보 없이 적는다(예: `집PC-유선`).

```bash
set -a; . ./.env; set +a
export STOCKP0_HOLIDAYS_FILE=$PWD/holidays.txt        # 없으면 생략하고 아래 명령에 --assume-trading-day 추가
stockp0 session
stockp0 preflight --provider kiwoom --segment early --compare-kis
stockp0 -v live --provider kiwoom --segment early --window 600 --top-n 3 \
  --rank-interval 10 --theme-interval 30 --location 집PC-유선 --compare-kis
stockp0 summarize
```

```powershell
# 미검증
Get-Content .env | Where-Object { $_ -match '^\s*[^#].*=' } | ForEach-Object {
  $k, $v = $_ -split '=', 2; [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim(), 'Process') }
$env:STOCKP0_HOLIDAYS_FILE = "$PWD\holidays.txt"     # 없으면 생략하고 --assume-trading-day 추가
stockp0 session
stockp0 preflight --provider kiwoom --segment early --compare-kis
stockp0 -v live --provider kiwoom --segment early --window 600 --top-n 3 `
  --rank-interval 10 --theme-interval 30 --location 집PC-유선 --compare-kis
stockp0 summarize
```

- 결과 경로: `runs/live/<YYYYMMDDTHHMMSS>_kiwoom_early/result.json`(모의 키면 `runs/mock_server/...`). `stockp0 summarize`의 `two_segment_status.early`가 '충족'이면 장 초반 구간이 집계된 것이다.
- KIS 비교는 완성 1분봉만 한다(실시간은 평문 주소라 차단). KIS 키가 없으면 비교만 '실패'로 남고 키움 결과는 보존된다.
- 실측 `result.json`은 수신 통계뿐이다. 1A 저장소에 넣거나 시세 표본으로 쓰지 않는다.
