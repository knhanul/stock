# 0차 실행 문서 (runbook)

0차 검증 도구 `stockp0`의 설치, 합성 시험, 실행 전 점검, 두 구간 실측, 비교, 종료·정리 방법이다.
모든 명령은 저장소 루트에서 실행한다. 이 도구는 1차 수집 시스템이 아니며 상시 실행하지 않는다.

명령과 옵션은 `stockp0 --help`, `stockp0 live --help`, `stockp0 preflight --help`, `stockp0 summarize --help` 출력과 대조했다(2026-12-17).
Bash 절차는 Linux(Python 3.13)에서 실행해 확인했다. **PowerShell 절차는 Windows 환경이 없어 실행 확인하지 못했다(미검증).**

## 1. 설치

Bash (Linux·macOS):

```bash
python3 --version                 # 3.11 이상
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'           # 합성 시험·테스트용 (표준 라이브러리 + pytest)
pip install -e '.[live]'          # 실서버 WebSocket 측정 시에만 (websockets)
```

PowerShell (Windows, 미검증):

```powershell
py -3 --version
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1      # 실행 정책 오류 시: Set-ExecutionPolicy -Scope Process RemoteSigned
pip install -e ".[dev]"
pip install -e ".[live]"
```

DB, Redis, NAS, 상시 작업은 설치·연결하지 않는다.

## 2. 합성 시험 (네트워크 없음, 기본 모드)

```bash
pytest                                   # 자동 테스트 전체 (86개)
stockp0 synthetic                        # 12개 시나리오 → runs/synthetic/<시각>/result.json
stockp0 synthetic --scenario baseline,candidate_reentry
stockp0 capabilities                     # 공급원별 기능표 (문서 기준)
stockp0 permissions                      # 이용 권한 정책 (기본: 미확인)
stockp0 summarize                        # runs/ 결과를 출처별 표로
```

PowerShell도 명령은 같다(`pytest`, `stockp0 synthetic` …).

시나리오: `baseline`(600초 정식 창), `duplicate_and_out_of_order`, `stale_previous_day`, `no_trade_symbol`, `disconnect_reconnect`,
`subscription_rejected`, `rate_limited`, `outage`, `theme_partial`, `candidate_reentry`(30초), `ack_never`, `same_second_trades`.
`baseline` 외에는 60초 이하의 짧은 시험이다. 합성 결과는 `origin: synthetic`과 '실측치가 아님' 경고가 붙고 `runs/synthetic/`에만 저장된다.

## 3. 인증정보 설정 (사용자가 직접)

1. `.env.example`을 `.env`로 복사하고 값을 채운다. `.env`는 Git 제외 대상이다. **키를 채팅·문서·이슈에 붙여 넣지 않는다.**
2. 셸에 올린다.

```bash
set -a; . ./.env; set +a
stockp0 env                       # 값은 출력하지 않고 '설정됨'만 보여 준다
```

```powershell
# 미검증
Get-Content .env | Where-Object { $_ -match '^\s*[^#].*=' } | ForEach-Object {
  $k, $v = $_ -split '=', 2; [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim(), 'Process') }
stockp0 env
```

| 변수 | 의미 |
|---|---|
| `KIWOOM_APP_KEY`, `KIWOOM_SECRET_KEY` | 키움 REST API 앱키·시크릿키 |
| `KIWOOM_ENV` | `mock`(모의, 기본) 또는 `real`(운영). **실측 표에는 `real`만 들어간다** |
| `KIS_APP_KEY`, `KIS_APP_SECRET` | KIS 앱키·앱시크릿 (`--compare-kis`의 분봉 비교에만 사용) |
| `KIS_ENV` | `mock`(기본) 또는 `real` |
| `STOCKP0_PERMISSIONS_FILE` | (선택) 근거가 확인된 권한 정책 JSON |
| `STOCKP0_HOLIDAYS_FILE` | (권장) 휴장일 목록, 한 줄에 YYYY-MM-DD. 없으면 개장일을 '미확인'으로 보고 실측을 막는다 |

실행 위치: KIS 포털은 이 개발 환경(해외 데이터센터)에서 열리지 않았다. API 호출 자체의 제한 여부는 미확인이므로 **첫 실측은 국내 PC**에서 한다.

## 4. 실행 전 점검 (아무 때나, 서버 호출 없음)

```bash
stockp0 session                                               # 지금이 정규장인지
stockp0 preflight --provider kiwoom --segment early           # 인증정보 유무·권한·세션·기간·종목 수
stockp0 preflight --provider kiwoom --segment regular --compare-kis
stockp0 live --provider kiwoom --auth-only                    # 토큰 발급만 확인(장외 가능)
stockp0 live --provider kis --auth-only
```

- `preflight` 종료 코드: 0 = 통과, 3 = 차단(사유는 `blocked`에 표시).
- 막히는 경우: 인증정보 없음, 개인 장중 조회 권한이 '금지·미확인', 장외(모의 + `--allow-off-session`만 예외), 휴장일 목록 없음(`--assume-trading-day`로 직접 확인했다고 표시하면 통과), 종목 수 5 초과.
- KIS 실시간은 공식 주소가 `ws://`(평문)이라 항상 '차단'으로 표시된다. 다른 작업은 막지 않는다.
- 장외에 기다리거나 예약 실행하지 않는다. 장중에 다시 실행한다.

## 5. 두 구간 실측 (정규장, 각 600초)

**한 번 성공한 실행은 예비 확인일 뿐이다.** 0차 실측 완료는 운영 서버(`KIWOOM_ENV=real`)에서 아래 두 구간을 각각 600초 끝까지 측정해야 한다.
순위 폴링(10초), 테마 순위 폴링(30초), 실시간 수신이 **같은 600초 창에서 병행**된다(예전처럼 관찰 600초 + 순위 120초를 따로 돌리지 않는다).

| 구간 | 시작 시각(KST) | 명령의 `--segment` |
|---|---|---|
| 장 초반 | 09:00~09:01 사이 시작 → 09:10 전후 종료 | `early` |
| 정규장 중간 | 예) 13:00 시작 → 13:10 종료 | `regular` |

Bash:

```bash
# (0) 휴장일 목록이 있으면 지정. 없으면 오늘 개장일임을 직접 확인한 뒤 --assume-trading-day 를 붙인다
export STOCKP0_HOLIDAYS_FILE=$PWD/holidays.txt

# (1) 장 초반
stockp0 preflight --provider kiwoom --segment early --compare-kis
stockp0 -v live --provider kiwoom --segment early --window 600 --top-n 3 \
  --rank-interval 10 --theme-interval 30 --location 집PC-유선 --compare-kis

# (2) 정규장 중간
stockp0 preflight --provider kiwoom --segment regular --compare-kis
stockp0 -v live --provider kiwoom --segment regular --window 600 --top-n 3 \
  --rank-interval 10 --theme-interval 30 --location 집PC-유선 --compare-kis

# (3) 출처별 구간 표
stockp0 summarize
```

PowerShell (미검증):

```powershell
$env:STOCKP0_HOLIDAYS_FILE = "$PWD\holidays.txt"
stockp0 preflight --provider kiwoom --segment early --compare-kis
stockp0 -v live --provider kiwoom --segment early --window 600 --top-n 3 `
  --rank-interval 10 --theme-interval 30 --location 집PC-유선 --compare-kis
stockp0 preflight --provider kiwoom --segment regular --compare-kis
stockp0 -v live --provider kiwoom --segment regular --window 600 --top-n 3 `
  --rank-interval 10 --theme-interval 30 --location 집PC-유선 --compare-kis
stockp0 summarize
```

- 결과 위치: 운영이면 `runs/live/<시각>_kiwoom_<구간>/result.json`, 모의면 `runs/mock_server/...`. 모의 결과는 실측 표(`two_segment_status`)에 들어가지 않는다.
- 결과 파일에는 단계별 시간·건수·간격·재접속 같은 **측정 통계만** 남고 가격·등락률·거래대금·종목명은 제거된다. 녹화는 OFF.
- 실패하면 `status: failed`와 사유만 남는다. 합성 결과로 채우지 않는다.
- 도중에 `Ctrl+C`로 멈추면 그때까지의 결과를 `partial: true`로 남긴다. 600초를 채우지 못한 실행은 구간 실측으로 세지 않는다.
- 시험용으로 짧게 돌릴 때는 `--window 60`처럼 600 미만을 주면 '짧은 시험(short_test)'으로 표시된다.
- `--flow sequential`은 테마 확인 후 구독하는 비교용 흐름이다. 기본은 `parallel`(발견 즉시 구독, 테마 확인 병행).
- 모의 서버에서 지원하지 않는 TR이면 오류 8104가 기록된다. 그 경우 운영 키로 다시 측정한다(주문 기능은 도구에 없다).

`--compare-kis`가 하는 일: 키움 측정이 끝난 뒤 첫 후보 1종목의 **완성된 1분봉**을 키움·KIS에서 각각 조회해 같은 분·±1분 OHLC 일치 수를 센다.
KIS 실시간은 평문 주소라 연결하지 않으므로 실시간 도착 시간 비교는 '비교 불가'로 남는다. KIS 인증정보가 없으면 분봉 비교도 '실패'로 기록되고 키움 결과는 그대로 보존된다.

측정 후 report.md 6절 표에 옮길 값(`stockp0 summarize` 출력에 있음): 구간, 시작·종료 KST, 장소, 출처, 종목 수, 이벤트 수, 순위·테마 요청 수와 성공 수, 첫·마지막 성공 시각, 최대 공백, 실패 사유.
종단 시간은 각 `result.json`의 `measurement.end_to_end_summary`와 `rounds[]`에 있다.

## 6. 제한 녹화 (기본 OFF)

녹화는 다음을 모두 만족할 때만 가능하다. 지금은 공급원 권한이 '미확인'이라 **차단된다**. `live` 명령은 녹화를 하지 않는다.

1. 증권사 약관·회신으로 `short_term_recording`과 `replay`가 허용 또는 조건부임을 확인
2. 근거를 적은 권한 JSON 작성 후 `STOCKP0_PERMISSIONS_FILE` 지정

```json
{
  "kiwoom": {
    "short_term_recording": {"status": "conditional", "basis": "오픈 API 서비스 이용약관 제N조(2026.06.01) / 확인일", "retention_days": 7},
    "replay": {"status": "conditional", "basis": "동일"}
  }
}
```

3. 0차는 합성 자료 녹화·재독출만 자동 시험으로 검증한다.

```bash
stockp0 verify-recording samples/synthetic/synthetic_recording.jsonl   # 건수·순서·공백 기록 점검
```

## 7. 종료·정리

Bash:

```bash
# 실행 중이면 Ctrl+C → 구독 해제 후 연결 종료, partial 결과 저장
rm -rf runs/                                         # 결과 정리 (Git 제외 대상)
rm -f .env
unset KIWOOM_APP_KEY KIWOOM_SECRET_KEY KIWOOM_ENV KIS_APP_KEY KIS_APP_SECRET KIS_ENV
deactivate
```

PowerShell (미검증):

```powershell
Remove-Item -Recurse -Force runs
Remove-Item .env
'KIWOOM_APP_KEY','KIWOOM_SECRET_KEY','KIWOOM_ENV','KIS_APP_KEY','KIS_APP_SECRET','KIS_ENV' |
  ForEach-Object { Remove-Item "Env:$_" -ErrorAction SilentlyContinue }
deactivate
```

토큰은 프로세스 메모리에만 있고 디스크에 쓰지 않는다. 키움 토큰 폐기 TR(au10002)은 0차에서 구현하지 않았다.
