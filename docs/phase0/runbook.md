# 0차 실행 문서 (runbook)

0차 검증 도구 `stockp0`의 설치, 합성 시험, 공급원별 장중 실행, 제한 녹화, 종료·정리 방법이다.
모든 명령은 저장소 루트에서 실행한다. 이 도구는 1차 수집 시스템이 아니며 상시 실행하지 않는다.

## 1. 설치

```bash
python3 --version            # 3.11 이상
python3 -m venv .venv
. .venv/bin/activate         # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e '.[dev]'      # 합성 시험·테스트용 (표준 라이브러리 + pytest)
pip install -e '.[live]'     # 실서버 WebSocket 측정 시에만 (websockets)
```

DB, Redis, NAS, 상시 작업은 설치·연결하지 않는다.

## 2. 합성 시험 (네트워크 없음, 기본 모드)

```bash
pytest                                   # 자동 테스트 전체
stockp0 synthetic                        # 9개 시나리오 전체 → runs/synthetic/<시각>/result.json
stockp0 synthetic --scenario baseline,disconnect_reconnect
stockp0 capabilities                     # 공급원별 기능표 (문서 기준)
stockp0 permissions                      # 이용 권한 정책 (기본: 미확인)
```

시나리오: `baseline`, `duplicate_and_out_of_order`, `stale_previous_day`, `no_trade_symbol`, `disconnect_reconnect`,
`subscription_rejected`, `rate_limited`, `outage`, `theme_partial`.
합성 결과는 `origin: synthetic`과 '실측치가 아님' 경고가 붙고 `runs/synthetic/`에만 저장된다.

## 3. 인증정보 설정 (사용자가 직접)

1. `.env.example`을 `.env`로 복사하고 값을 채운다. `.env`는 Git 제외 대상이다.
2. 셸에 올린다: `set -a; . ./.env; set +a`
3. 확인: `stockp0 env` (값은 출력하지 않고 '설정됨'만 보여 준다)

| 변수 | 의미 |
|---|---|
| `KIWOOM_APP_KEY`, `KIWOOM_SECRET_KEY` | 키움 REST API 앱키·시크릿키 |
| `KIWOOM_ENV` | `mock`(모의, 기본) 또는 `real`(운영) |
| `KIS_APP_KEY`, `KIS_APP_SECRET` | KIS 앱키·앱시크릿 |
| `KIS_ENV` | `mock`(기본) 또는 `real` |
| `STOCKP0_PERMISSIONS_FILE` | (선택) 근거가 확인된 권한 정책 JSON |
| `STOCKP0_HOLIDAYS_FILE` | (선택) 휴장일 목록, 한 줄에 YYYY-MM-DD |

실행 위치 주의: KIS 포털은 해외 IP를 차단한다. 해외 데이터센터(예: 해외 리전 클라우드)에서 API 호출이 되는지는 미확인이므로 **첫 실측은 국내 PC**에서 한다.

## 4. 장외 점검 (아무 때나)

```bash
stockp0 session                               # 지금이 정규장인지 (휴장일 목록 없으면 '미확인' 표시)
stockp0 live --provider kiwoom --auth-only    # 토큰 발급만 확인
stockp0 live --provider kis --auth-only
```

## 5. 공급원별 장중 실측 (정규장 09:00~15:30 KST)

장외에는 도구가 대기하지 않고 즉시 종료한다. 표본은 장 초반과 일반 장중 각 10분을 제안한다.

```bash
# (1) 장 초반 표본: 09:00 직후 시작
stockp0 -v live --provider kiwoom --top-n 3 --observe 600 --poll-interval 10 --poll-duration 120

# (2) 일반 장중 표본: 예) 13:00~13:10
stockp0 -v live --provider kiwoom --top-n 3 --observe 600 --poll-interval 10 --poll-duration 120

# (3) 키움·KIS 동일 종목 체결 비교 (KRX, 10분). 종목코드는 (1)의 후보 중 하나
stockp0 -v compare --symbol <종목코드> --observe 600
```

- 결과: 모의 서버면 `runs/mock_server/`, 운영이면 `runs/live/`. 합성 폴더와 섞이지 않는다.
- 결과 파일에는 단계별 소요시간·건수·간격·재접속 기록 같은 **측정 통계만** 남고 가격·거래대금 값은 제거된다.
- 실패하면 `status: failed`와 사유만 남는다. 합성 결과로 채우지 않는다.
- 종목 수 상한은 5. 구독 한도를 찾으려고 늘리지 않는다.
- 모의 서버에서 지원하지 않는 TR이면 오류 8104가 기록된다. 그 경우 운영 키로 다시 측정한다(주문 기능은 도구에 없다).

측정 후 기록할 것(report.md 9절 표에 옮긴다): 시작·종료 시각, 시장·거래소, 종목 수, 이벤트 수, 실행 위치(국내 PC/서버), 단계별 ms, 첫 체결·호가 대기, 수신 간격 중앙값·p95·최대 공백, 순위 값 변경 주기, 재접속 여부.

## 6. 제한 녹화 (기본 OFF)

녹화는 다음을 모두 만족할 때만 가능하다. 지금은 공급원 권한이 '미확인'이라 **차단된다**.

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

3. 허용 종목·시간·용량·보존기한을 지정해 녹화 (0차는 합성 자료 녹화·재독출만 자동 시험으로 검증됨)

```bash
stockp0 verify-recording runs/synthetic/<시각>/synthetic_recording.jsonl   # 건수·순서·공백 기록 점검
```

## 7. 종료·정리

- 실행 중 `Ctrl+C` → 세션은 구독 해제 후 연결을 닫는다.
- 결과 정리: `rm -rf runs/` (Git 제외 대상)
- 인증정보 제거: `.env` 삭제, 셸 변수 해제 `unset KIWOOM_APP_KEY KIWOOM_SECRET_KEY KIS_APP_KEY KIS_APP_SECRET`
- 토큰은 프로세스 메모리에만 있고 디스크에 쓰지 않는다. 키움 토큰 폐기 TR(au10002)은 0차에서 구현하지 않았다.
