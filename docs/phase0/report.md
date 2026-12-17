# 0차 결과 보고서 — 데이터 검증 (0차 보완 STOCK-00-R1 반영)

작성 2026-12-17 (KST) · 범위: STOCK-00 0A~0D + STOCK-00-R1 · **1차 개발은 시작하지 않음** · CLAUDE.md 수정 없음

## 0. 판정 (세 가지를 따로 판정한다)

| 구분 | 판정 | 근거 |
|---|---|---|
| **도구 검증** | **완료** | R1 §5 수용 시험을 포함한 자동 테스트 86개 전부 통과(보완 전 53개). 합성 12개 시나리오 실행. 네트워크·실제 키 없이 가짜 시계로 검증 |
| **장중 실측(실시간성)** | **미확인 — 실측 표본 0건** | 인증정보 없음, 개발 컨테이너에서 증권사 API 호스트 접속 불가. 두 구간(장 초반·정규장) 600초 측정이 각각 필요하며 둘 다 미측정. 실시간성 확보를 선언하지 않는다 |
| **저장·재생 이용 권한** | **미확인 → 보류** | 키움 약관 본문 미검토, KIS 포털 미열람. 녹화는 기본 OFF이고 권한 미확인 상태에서 도구가 막는다 |

표본 수: 합성 12개 시나리오(이벤트 합계 5,372건, 그중 600초 정식 창 1개) · 모의 서버 0건 · 운영 서버(실측) 0건.

질문 "순위에서 종목 발견 → 테마 확인 → 동반 상승 판단 → 첫 체결·호가 수신까지 얼마나 걸리는가"에 대한 **실제 답은 아직 없다**. 이를 재는 도구는 완성됐고, 사용자가 국내 PC에서 `runbook.md` 5절 명령으로 두 구간을 측정하면 같은 형식의 답이 나온다.

## 1. 보완 전 상태 재현과 분류 (R1 §1)

재현 기준: 커밋 `25577ab`(PR #1 병합본). `pytest` → **53 passed**. `stockp0 synthetic` 9개 시나리오 결과가 저장된 표본과 같았다(baseline 이벤트 307, 재접속 1회 시나리오 278 등).

| 분류 | 항목 | 처리 |
|---|---|---|
| **결함** | `live`가 관찰 600초를 먼저 돌리고 순위 폴링 120초를 그 뒤에 따로 실행 → 총 720초, 순위는 120초만 관측 | 하나의 600초 창에서 순위·테마 폴링과 실시간 수신을 병행하는 `MeasurementRun`으로 교체. `--observe`/`--poll-duration` 삭제 |
| **결함** | 동반 상승을 응답 `flu_rt`가 '+'인 행 수로 셈 → 후보 자신·중복 포함, 미관측·오래된 값·비교 불가 구분 없음, 부분 조회도 그대로 집계 | `corise.py`: 후보·중복 제외, 상승·보합·하락·미관측·오래됨·비교 불가 분리, 전체 수 모르면 null, 부분이면 partial, 유효 관측 0이면 판단 불가 |
| **결함(보안)** | `compare` 명령이 KIS 실시간에 `ws://`(평문)로 접속키를 보냄 | KIS 실시간 연결 차단(`wss://`가 아니면 연결 자체를 거부). 비교는 완성 1분봉으로 대체 |
| **결함** | 호출 간격 제한이 클라이언트 객체마다 따로였고 1초 창 개수 제한·대기 상한이 없음 | 공급원·환경·주소별 공통 예산(1초 4회·최소 0.25s, 모의 1회), 스레드 안전, 대기 10초 초과 시 즉시 종료 |
| **결함** | 휴장일 목록이 없어도 평일이면 실측을 진행 | 개장일 미확인이면 차단(사용자가 `--assume-trading-day`로 확인 표시할 때만 진행) |
| **결함(합성)** | 합성 서버의 '같은 초 동일 체결' 생성이 실제로는 다른 초를 만들던 문제, 순위가 10초마다 무작위로 크게 바뀌던 문제 | 수정. 순위는 종목별 증가 속도 + 작은 흔들림으로 천천히 바뀜 |
| **누락** | 후보의 회차(신규·기존 구독·재진입) 구분, 이탈 후 관측 중단, 재진입 간 공백 | 회차(`Round`)마다 새 구독 기록, 이전 회차 이벤트 재사용 금지 |
| **누락** | 테마 순위(ka90001) 주기 폴링과 10~30초 목표 판정 | 추가. 테마 등락률 산식이 명세에 없어 목표 판정은 '미확인' |
| **누락** | 실행 전 점검 명령, 구간·장소 기록, 출처별 구간 요약 | `stockp0 preflight`, `--segment`, `--location`, `stockp0 summarize` 추가 |
| **문서 누락·오류** | 보고서 9-4절 '10분×2'와 10절 '장중 실측 1회'가 서로 다름. runbook이 보고서 '9절 표'를 가리켰으나 표는 8절에 있었음 | 두 구간 600초 측정으로 통일(1회 성공은 예비 확인). 절 번호 재정리(실측 표 = 이 문서 6절, 명령 = runbook 5절) |
| **구현 확인**(회귀 시험만 추가) | 출처 분리, 실서버 실패 시 합성 대체 금지, 비밀값 가림, 재접속·재구독·첫 유효 데이터 분리 측정, 중복·역순 보존, 전일 자료 표시, 제한된 재시도, 테마 부분 조회를 탈퇴로 보지 않음, 녹화 기본 OFF | 동작 유지, 새 흐름에서도 같은 시험 통과 |
| **외부 확인 필요** | 키움 이용안내 수치의 현재 유효성(K7), TR별 한도, 순위·테마 갱신 주기, KIS `wss` 제공 여부, 약관 본문(저장·재생·제3자·AI), 국내에서 KIS 포털 열람 | evidence.md 5절 문의 문안(미발송) |

## 2. 변경 파일

- 신규: `src/stockp0/corise.py`(동반 상승 판정), `src/stockp0/measurement.py`(600초 공통 창·회차·종단 시간), `src/stockp0/preflight.py`(실행 전 점검), `tests/test_r1_acceptance.py`(R1 §5 수용 시험 28개), `samples/synthetic/synthetic_summary.json`
- 수정: `cli.py`(preflight·summarize, live 옵션 교체, compare 삭제), `runner.py`(사전 점검 연결, 출처는 자격증명 환경으로만 결정, 결과에서 시세 값 제거, KIS 분봉 비교, 출처별 요약), `pipeline.py`(순차 발견 흐름 삭제, 유일 매칭 비교, 완성 분봉 비교), `realtime.py`(수신 시각을 도착 시점에 기록, 승인 전 이벤트 미귀속, 구독 해제·이력, 평문 주소 거부), `ratelimit.py`(공통 예산), `providers/kiwoom.py`·`kis.py`(공통 예산 사용), `synthetic.py`(재진입·승인 없음·같은 초 체결·표식 가격·도착 일정 시나리오), `market_calendar.py`(개장일 확인 여부), `capabilities.py`(K7 반영)
- 테스트 수정: `test_synthetic_flow.py`, `test_origin_and_live_guard.py`, `test_reconnect.py`, `test_quality.py`, `test_providers.py`(삭제된 함수 대신 새 흐름 사용)
- 문서: `docs/phase0/runbook.md`(Bash·PowerShell 절차), `evidence.md`(K7, 한도 구분표, 실행 전 확인 근거), `report.md`(이 문서), `samples/synthetic/*`
- 제외(요청대로): DB, 상시 수집, UI, 전략, 주문, 계좌, AI, 배포

## 3. 실행한 명령과 결과

| 명령 | 결과 | 데이터 종류 |
|---|---|---|
| `pytest` (보완 전, 커밋 25577ab) | 53 passed | 합성 |
| `pytest` (보완 후) | **86 passed** (약 0.7초) | 합성 |
| `stockp0 synthetic` | 12개 시나리오 완료 → `samples/synthetic/` | 합성 |
| `stockp0 verify-recording samples/synthetic/synthetic_recording.jsonl` | 63건, 순서 단조, 공백 0 | 합성 |
| `stockp0 preflight` (14:19 KST, 평일 정규장 시간) | 차단: 인증정보 미설정, 휴장일 목록 없음(개장일 미확인) | 서버 호출 없음 |
| `stockp0 live --provider kiwoom ...` | `failed`: 사전 점검 차단(위와 같음). `runs/mock_server/`에 실패 기록만 | 실서버 호출 없음 |
| `stockp0 live --provider kis --auth-only` | `failed`: 인증정보 미설정 | 같음 |
| `stockp0 summarize` | live 0건 → `two_segment_status` 장 초반·정규장 모두 '미측정' | — |

## 4. 항목별 구현 근거

| R1 요구 | 구현 위치 | 검증 시험 |
|---|---|---|
| 시작점 = 후보가 순위 응답에 처음 나타난 시각, 단계 시각을 같은 실행·후보·회차로 연결 | `measurement.Round`, `MeasurementRun._poll_rank` | `test_full_flow_records_each_step_for_each_round` |
| 병렬 단계는 실제 발생 순서대로 기록, 승인 없으면 추정 안 함 | `Round.to_dict`의 `ordered_steps`, `realtime._send_and_wait_ack` | `test_parallel_flow_subscribes_before_theme_lookup...`, `test_ack_never_is_not_estimated` |
| 동반 상승 정의·집계 분리·부분/판단 불가·시장 단위 중복 제거 | `corise.evaluate_corise`, `market_dedup` | A/B/C/D 시험 외 4개 |
| 발견→첫 체결·첫 호가·판단 가능, 세 조건 모두 충족 시각, 무거래는 null+사유 | `Round.to_dict` | `test_end_to_end_quote_first`(0.7/1.2/2.5s → 2.5s), `trade_first`, `normal_no_trade`, `scripted_server_arrivals` |
| 원천→발견 미측정 | `source_to_discovery: 미측정` | 같은 시험 |
| 신규·기존 구독·재진입 분리, 이전 회차 이벤트 재사용 금지, 이탈 후 관측 공백 | `Round.subscription_kind`, `unobserved_gap_since_prev_exit_ms`, 승인 이후 이벤트만 귀속 | `test_exit_and_reentry...`, `test_events_after_unsubscribe...`, `test_existing_subscription...` |
| 순위 페이지 범위·완전성, 독립 기준 없으면 누락률 미산출 | `ranking_scope`, `missing_rate: 미측정` | `test_full_flow...` |
| 600초 공통 창 병행, 짧은 시험 모드 구분, 조기 종료는 partial | `MeasurementRun.run` | `test_600s_window_runs_polling_and_receiving_in_parallel`(순위 60회·마지막 성공 590초 이후·수신 590초 이후), `short_window`, `early_end`, `keyboard_interrupt` |
| 요청 간격·RTT·값 변경 간격·데이터 나이·도착 간격 분리, 값 불변만으로 실패 판단 안 함 | `PollStats`, `summarize_session` | `test_unchanged_values...`, `test_missing_source_time...` |
| KIS 비교: 유일 매칭만, 모호·미일치 분리, 도착 차이는 추정. 불가 시 사유와 완성 분봉 비교 | `pipeline.compare_providers`, `compare_bars`, `runner._compare_kis` | `test_same_second_trades...`, `test_compare_providers...` |
| 공통 조회 예산(페이지·재시도·동시 호출), 초과 시 유한 대기·종료 | `ratelimit.RateLimiter`, `shared_limiter` | 공통 예산 시험 4개 |
| 실행 전 점검, 불명확한 작업만 차단 | `preflight.preflight` | `test_origin_and_live_guard.py`의 사전 점검 시험 7개, `test_unconfirmed_session_blocks_only_that_task` |
| 원천 값이 결과·로그·예외·파일로 새지 않음 | `runner._strip_values`, `REDACTOR`, 오류 300자 제한 | `test_raw_values_and_keys_do_not_leak...`(표식 가격·표식 키), `test_exception_text_is_redacted` |
| 모의 결과를 실측으로 승격 불가 | 출처는 `KIWOOM_ENV`로만 결정, 요약 시 폴더·표기 불일치 제외 | `test_mock_results_cannot_be_promoted_to_live` |

## 5. 합성 시험 결과 (실측 아님)

합성 서버의 왕복 40ms·승인 20ms 등은 **설정값**이다. 의미가 있는 것은 "도구가 각 상황을 올바르게 나누어 기록하는가"이다.

| 시나리오 | 창 | 이벤트 | 순위 요청/성공 | 회차 | 확인한 동작 |
|---|---|---|---|---|---|
| baseline | 600s 정식 | 2,995 | 60/60 | 신규 6 | 순위 10초·테마 30초 폴링과 수신이 창 끝까지 병행. 이탈 3종목은 구독 해제 후 관측 중단 |
| duplicate_and_out_of_order | 60s 시험 | 298 | 6/6 | 신규 3 | 중복·역순 체결을 버리지 않고 표시만 |
| stale_previous_day | 60s | 298 | 6/6 | 3 | 전일 체결 1건 `stale`, 첫 체결로 세지 않음 |
| no_trade_symbol | 60s | 197 | 6/6 | 3 | 무거래 종목은 첫 체결·전체 시간 null, `no_trade_likely` |
| disconnect_reconnect | 60s | 284 | 6/6 | 3 | 재접속·재구독·첫 유효 데이터 분리, 같은 구독 기록 유지 |
| subscription_rejected | 60s | 202 | 6/6 | 3 | 거절 1종목만 `rejected`, 나머지 정상 |
| rate_limited | 60s | 284 | 6/6 | 3 | 제한 응답 2회 → 1s·2s 대기 후 성공 |
| outage | 600s 요청 → 23.4s 종료 | 76 | 2/2 | 3 | 재접속 3회 실패 → `partial: true`, 사유 기록 |
| theme_partial | 60s | 297 | 6/6 | 3 | 구성 조회 부분 실패 → 전체 수 null, 탈퇴로 기록 안 함 |
| candidate_reentry | 30s | 144 | 3/3 | 신규 4·재진입 1 | 900001 이탈 → 10.0초 공백 → 재진입, 새 구독 기록 |
| ack_never | 60s | 0 | 6/6 | 3 | 승인 없음 → `timeout`, 승인 시각 추정 안 함 |
| same_second_trades | 60s | 297 | 6/6 | 3 | 같은 초·가격·수량 체결 2건 보존, 표시 1 |

**종단 시간 (baseline 600초, 합성 6회차):** 발견→첫 호가 중앙값 249ms(최대 553), 발견→첫 체결 1,660ms(최대 2,246), 발견→동반 상승 판단 가능 500ms(최대 1,500), 세 조건 모두 충족 1,660ms(최대 2,246). 판단 가능 시각이 회차마다 500→1,000→1,500ms로 늘어나는 것은 같은 순위 응답에서 동시에 발견된 후보들의 테마 조회가 공통 조회 예산 때문에 차례로 처리되기 때문이다(실서버에서도 같은 구조적 대기가 생긴다).

**동반 상승 범위 (baseline):** 회차별로 타 구성 종목 3~5개 중 유효 관측 100%(부분 관측 없음). 시장 단위로 9종목을 한 번씩만 집계(상승 8, 하락 1), 시점에 따라 분류가 바뀐 종목 3개는 따로 표시. 합성 테마가 겹치지 않아 여러 테마 소속 종목은 없음.

## 6. 두 구간 실측 표 (R1 §3)

0차 실측 완료 조건: 운영 서버 출처의 **600초 완전 측정을 장 초반과 정규장 중간 각각 1회 이상**. 한 번의 성공은 예비 확인이다.

| 구간 | 시작~종료 KST | 장소 | 출처 | 시장·세션 | 종목/이벤트 | 순위 요청/성공 | 테마 요청/성공 | 첫·마지막 성공 | 최대 공백 | 실패 사유 |
|---|---|---|---|---|---|---|---|---|---|---|
| 장 초반(early) | 미측정 | | | | | | | | | 인증정보 없음 |
| 정규장(regular) | 미측정 | | | | | | | | | 인증정보 없음 |

값은 `stockp0 summarize` 출력에서 옮긴다. 이어서 채울 값: 순위 RTT·값 변경 간격(목표 5~15초), 테마 값 변경 간격(목표 10~30초, 산식 미확인이라 판정은 '미확인'), 발견→첫 호가·첫 체결·판단 가능·세 조건 충족(중앙값·p95·최대·표본 수), 도착 간격 p50/p95/최대, 데이터 나이(초 단위 원천 시각, ±1초).

## 7. 비교 품질 (키움 ↔ KIS)

| 항목 | 상태 |
|---|---|
| 실시간 체결 도착 비교 | **비교 불가**: KIS 공식 실시간 주소가 `ws://`(평문). 공식 보안 접속 확인 전에는 접속키를 보내지 않는다 |
| 완성 1분봉 비교 | 구현 완료(`--compare-kis`), 미측정. 같은 분·±1분 OHLC 일치 수를 함께 보고(분봉 시각이 시작·종료 기준인지 미확인). 거래량은 정의 차이 가능성으로 제외 |
| 매칭 규칙 | 공통 체결 식별자가 없어 (종목·초·가격·수량)이 양쪽에 정확히 1건씩인 경우만 유일 매칭. 같은 키 여러 건은 '모호'로 제외하되 원본 이벤트는 보존. 도착 차이는 추정치로 표시. 미일치·모호 건을 누락률로 해석하지 않음 |
| 호출 충돌 | KIS는 키움과 별도 공통 예산(1초 2회). 비교는 키움 측정이 끝난 뒤 실행되어 키움 결과를 덮어쓰지 않음 |

## 8. 미완료 항목과 사용자 준비물

| 미완료 | 원인 | 사용자가 할 일 |
|---|---|---|
| 두 구간 실측 | 인증정보 없음, 이 개발 환경에서 증권사 API 접속 불가 | 키움 REST API 운영 앱키·시크릿키 발급(모의 키는 점검용). 국내 PC에서 runbook 5절 실행 |
| 개장일 확인 | 공식 캘린더 미연동 | KRX 휴장일을 `holidays.txt`(한 줄에 YYYY-MM-DD)로 만들어 `STOCKP0_HOLIDAYS_FILE` 지정. 또는 당일 직접 확인 후 `--assume-trading-day` |
| KIS 분봉 비교 | 인증정보 없음 | (선택) KIS 앱키·앱시크릿 발급 |
| KIS 실시간 비교 | 평문 주소 | KIS에 `wss` 제공 여부 문의(evidence 5-2 ②) |
| 이용 권한 판정 | 약관 본문 미검토, KIS 포털 미열람 | 두 증권사 약관의 저장·재생·제3자·AI 조항 확인, 필요하면 evidence 5절 문안으로 문의(초안만 있음, 발송하지 않음) |
| 호출·구독 한도 수치 | K7은 저장본(2026-09-20)만 확인 | 국내 PC에서 https://openapi.kiwoom.com/m/intro 재확인 |
| PowerShell 절차 | Windows 미보유 | Windows에서 runbook 1·3·5·7절 실행해 보고 결과 알려 주기 |

필요한 설정 이름: `KIWOOM_APP_KEY`, `KIWOOM_SECRET_KEY`, `KIWOOM_ENV=real`, (선택) `KIS_APP_KEY`, `KIS_APP_SECRET`, `KIS_ENV`, `STOCKP0_HOLIDAYS_FILE`, `STOCKP0_PERMISSIONS_FILE`. 실제 값은 채팅·코드·문서에 넣지 않는다.

## 9. 다음 실행 명령 (국내 PC, 인증정보 설정 후)

```bash
set -a; . ./.env; set +a
stockp0 env && stockp0 session
stockp0 live --provider kiwoom --auth-only
stockp0 preflight --provider kiwoom --segment early --compare-kis
# 장 초반: 09:00~09:01 사이 시작
stockp0 -v live --provider kiwoom --segment early --window 600 --top-n 3 --location 집PC-유선 --compare-kis
# 정규장 중간: 예) 13:00 시작
stockp0 -v live --provider kiwoom --segment regular --window 600 --top-n 3 --location 집PC-유선 --compare-kis
stockp0 summarize     # 6절 표로 옮김
```

## 10. 1차 인수인계 (변경 없음 + 보완분)

### 10-1. 다음 단계에서 쓸 인터페이스

- `KiwoomRest.trade_value_ranking / themes_of_symbol / theme_groups / theme_members / minute_bars` — 연속조회 상한·완전성 플래그, 공통 조회 예산
- `RealtimeSession` — `open / subscribe / unsubscribe / pump_until / run / close`, 재접속 시 같은 기록으로 재구독, 승인 이후 이벤트만 귀속
- `MeasurementRun`, `Round`, `evaluate_corise`, `market_dedup` — 발견 회차·동반 상승 판정
- `MarketEvent`, `EventQuality`, `evaluate`, `AlertGate`, `classify_silence` — 판단 보류와 반복 알림 차단
- `preflight` — 실행 조건 점검. `Recorder` / `read_recording` — 권한 확인 후에만 기록
- `SyntheticMarket` — 실서버 없이 같은 클라이언트 코드를 통과시키는 시험대

### 10-2. 테마 소속 스냅샷 초안 (1차 저장 구조 후보, 아직 DB 없음)

| 필드 | 의미 | 비고 |
|---|---|---|
| provider | 공급원 | kiwoom 등 |
| theme_id | 공급원 테마 ID | ka90001 thema_grp_cd |
| symbol | 종목 ID | 거래소 접미사 없는 6자리 |
| observed_at | 관측(수신) 시각 | UTC 저장, KST 표시 |
| provider_basis_date | 공급원 기준일 | **ka90002에 없음 → NULL 유지** |
| first_available_at | 이 시스템이 처음 이용 가능해진 시각 | 재생 시 미래 참조 차단 기준 |
| composition_version | 구성 종목 집합 해시 | 변화 감지 |
| query_complete | 조회 완전성 | false면 빠진 종목을 '탈퇴'로 기록하지 않음 |

규칙: 부분 조회 실패를 탈퇴로 처리하지 않는다. 현재 구성으로 과거를 채우지 않는다. 여러 테마 소속 종목은 시장 합계에 한 번만 반영한다. 저장은 이용 권한 확인 후에만 한다.

### 10-3. 2~3차와 병행 가능한 순수 로직 테스트 후보 (AST·상태 머신은 4차)

- 시간 구간 교집합·경계 포함 여부, 같은 기준 AND 통합, 공집합 차단
- 주기가 다른 같은 지표를 별개로 취급하는 노드 식별 키
- 필수 입력 누락·지연 시 판단 불가 전파, 같은 상태 반복 알림 차단
- 분봉에서 손절·목표가 동시 관측 시 '순서 불명' 처리

### 10-4. 남은 선행 조건 (6절·11절과 같은 기준)

1. 운영 서버에서 두 구간(장 초반·정규장) 600초 실측 각 1회 이상
2. 이용 권한(저장·재생) 확인 — 1차 '연속 수신·저장'의 전제
3. 실시간 동시 구독 한도와 REST 호출 한도의 현재 수치 확인(K7 재확인 또는 문의 회신)

## 11. 기능별 1차 진행 판단

| 기능 | 판단 | 근거 |
|---|---|---|
| 키움 인증·토큰 관리 | 조건부 진행 | 명세·구현·시험 완료. 실서버 토큰 발급 확인 필요 |
| 거래대금 순위 주기 조회 | 조건부 | 600초 병행 측정 도구 완료. 실제 값 변경 간격(5~15초 목표) 미측정 |
| 테마 순위 주기 조회 | 조건부(목표 판정 미확인) | 폴링·측정 구현. 테마 등락률 산식 미확인 |
| 테마 구성 조회·동반 상승 판정 | 조건부 | 정의·집계·부분 관측 처리 구현. 실서버에서 구성 조회 완전성·소요 시간 미측정 |
| 실시간 체결·호가 수신·재접속 | 조건부 | 합성 장애 시험 통과. 실제 지연·동시 구독 한도 미측정 |
| 분봉 보완 조회 | 조건부 | 최대 조회 기간 미측정 |
| KIS 교차 확인 | 분봉만 조건부, 실시간 보류 | 실시간 주소 평문 |
| 원천 시세 연속 저장·녹화, 과거 재생 | **보류** | 이용 권한 미확인 |
| 조건검색 기반 전 시장 탐색, 장중 투자자 수급 | 보류 | 사용자 조건식 필요, 잠정 여부·주기 미확인 |
| 제3자 화면 제공·외부 AI 전송 | 보류 | 권한 미확인, 현재 범위 밖 |

**결론:** 도구 검증은 끝났지만 실시간 능력은 실측 표본이 없어 **미확인**이다. 1차 착수 전에 10-4의 세 조건이 필요하다. 1차 개발은 별도 지시가 있을 때까지 시작하지 않았다.
