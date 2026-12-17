# stockp0 live 진단 모드 실행 안내 (`--diagnostics`)

작성 2026-12-17 · 대상: 다음 거래일 장 초반 실측 · 진단 버전 `diag-1`

이 문서만 보고 실행할 수 있게 썼다. 기존 실측 절차는 `docs/phase0/runbook.md` 5절 그대로다.
진단 모드는 **선택**이다. 옵션을 빼면 이전과 완전히 같은 명령·결과다.

## 1. 왜 필요한가

기존 `result.json`에는 총 이벤트 수와 처리시간 분포(`session.processing_ms`)만 있어서
- 초당 최고 부하(순간 폭주)가 얼마였는지,
- 처리시간 최댓값 1,407ms가 어디서 생겼는지(주 루프가 REST 조회 중이라 메시지를 늦게 꺼냈는지, 파싱이 느렸는지)

를 알 수 없었다. 코드로 확인한 결과 1A(`stockp1a`)의 단계별 계측은 **`stockp0 live` 경로에 적용되지 않는다**(1A는 합성 전용 별도 명령). 그래서 live 경로에 선택적 진단을 추가했다.

## 2. 실행 명령

PowerShell (Windows, 명령 형태만 대조. Windows 실행은 미검증):

```powershell
# 0) 업데이트 후 한 번
pip install -e ".[live]"
stockp0 live --help        # 목록에 --diagnostics 가 보이면 새 버전

# 1) 장 초반 (기존 명령 + --diagnostics)
stockp0 preflight --provider kiwoom --segment early --compare-kis
stockp0 -v live --provider kiwoom --segment early --window 600 --top-n 3 `
  --rank-interval 10 --theme-interval 30 --location 집PC-유선 --compare-kis --diagnostics

# 2) 정규장 중간 (선택)
stockp0 -v live --provider kiwoom --segment regular --window 600 --top-n 3 `
  --rank-interval 10 --theme-interval 30 --location 집PC-유선 --compare-kis --diagnostics
```

Bash:

```bash
stockp0 -v live --provider kiwoom --segment early --window 600 --top-n 3 \
  --rank-interval 10 --theme-interval 30 --location 집PC-유선 --compare-kis --diagnostics
```

### 새 버전이 의심스러우면

`--diagnostics`만 빼면 기존과 같은 명령이다. 진단 모드가 오류를 내거나 `stockp0 live --help`에 옵션이 없으면 **옵션 없이** 실측하면 된다. 측정 자체(`result.json`)는 진단 여부와 관계없이 같은 방식으로 기록된다(합성 시험으로 측정 결과 동일성 확인).

## 3. 결과 파일

같은 폴더(`runs/live/<시각>_kiwoom_early/`)에 두 파일이 생긴다.

| 파일 | 내용 |
|---|---|
| `result.json` | 기존과 같다. 진단 모드일 때만 `"diagnostics_file": "diagnostics.json"` 한 줄이 추가된다 |
| `diagnostics.json` | 진단 집계(아래). 원문 메시지·종목별 가격·종목 코드·인증값 없음 |

`diagnostics.json` 주요 항목:

| 키 | 의미 |
|---|---|
| `counts.messages` / `counts.events` | 측정 창 안의 WebSocket 메시지 수, 체결·호가 이벤트 수(메시지 1건에 이벤트 여러 건 가능) |
| `messages_per_bin`, `events_per_bin` → `1s`, `100ms` | 수신 시각 기준 구간별 건수의 `max`, `p95`, `median`, 빈 구간 수, 상위 5개 구간 위치(`offset_s`=창 시작부터 초) |
| `stages_ms.reader_to_main` | 수신 스레드가 도착을 기록한 뒤 주 스레드가 꺼낼 때까지. **주 루프 정체가 여기에 나타난다** |
| `stages_ms.reader_to_main_perf` | 같은 구간을 고해상도 `perf_counter`로 잰 값(실서버 연결에서만) |
| `stages_ms.classify_parse` / `handle_event` | 메시지 파싱 / 이벤트당 처리 |
| `stages_ms.recv_to_processed` | 기존 `processing_ms`와 같은 정의 |
| `loop_stall_ms.rank_poll` / `theme_poll` / `total_s` | 순위·테마 REST 조회로 주 루프가 수신을 멈춘 시간(연속조회·재시도·한도 대기 포함) |
| `receive_handoff_queue` | 수신 스레드→주 스레드 전달 큐 길이(꺼낼 때 측정). 저장 큐가 아니다 |
| `storage_queue` | `해당 없음` — 0차 경로에는 저장 큐가 없어 수치를 만들지 않는다 |
| `unmeasured_stages` | 원천 발생→수신, OS 버퍼, 저장, 화면 반영은 미측정 |
| `clock.resolution_s` | 이 PC의 시계 해상도. 해상도보다 작은 값은 0으로 보일 수 있다 |

구간 규칙: 측정 창 시작 시각 기준 반열림 구간 `[시작+k·폭, 시작+(k+1)·폭)`. 빈 구간은 0으로 센다. 덜 찬 마지막 구간은 최대에는 포함하고 p95에서는 뺀다. 창 시작 전 메시지(로그인 응답)는 `pre_window_messages`로 따로 센다.

메모리 상한: 지연 표본은 계열당 2만 개까지 정확 백분위, 넘으면 고정 크기 로그 히스토그램(상대 오차 ≤12.2%)으로 계산하고 `percentile_method`에 적는다. 구간 수는 최대 2시간 분량. 600초 실행에서 상한에 닿지 않는다.

## 4. 1,407ms 원인 읽는 법

- `reader_to_main.max`가 크고 `loop_stall_ms.*.max`도 비슷하면 → 주 루프가 REST 조회 중이라 늦게 꺼낸 것(수신 자체는 제때 도착).
- `classify_parse`·`handle_event`가 크면 → 처리 코드 자체가 느린 것.
- 둘 다 작은데 `recv_to_processed`만 크면 → 측정하지 못한 다른 원인. 단정하지 말고 기록만 한다.

## 5. 비교 도구

실측 뒤 일반 장중 결과와 비교하려면 `stockapp compare-runs <장초반 폴더> <정규장 폴더>`(통합 문서 `docs/integration/runbook.md` 참조). 공통 지표만 비교하고 없는 필드는 미측정으로 표시한다. 한 번의 실측으로 운영 한도를 정하지 않는다.

## 6. 검증 범위

| 항목 | 상태 |
|---|---|
| 합성 서버·가짜 시계로 폭주(20배)·정체(REST 1.4초)·기본 모드 회귀 | 합성 검증(`tests/test_diagnostics.py`) |
| 로컬 평문 WebSocket(127.0.0.1)으로 실제 수신 스레드·전달 큐·perf 도착 시각 | 합성 검증(외부 접속 없음) |
| 진단 on/off에서 `measurement` 결과 동일 | 합성 검증 |
| `stockp0 live --help` 대조 | 옵션 1개 추가 외 동일(다른 9개 명령 도움말은 변경 없음) |
| 실제 증권사 서버에서 진단 모드 | **미검증**(내일 실측에서 처음 실행) |
| Windows PowerShell 실행 | **미검증** |

참고: websockets 17.x에서는 수신 스레드의 반복문에 `DeprecationWarning`이 한 줄 나올 수 있다. 동작에는 영향이 없다(로컬 시험에서 200건 모두 수신).
