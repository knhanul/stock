# 토스 분봉 수집 (전 종목 · 분석 전용)

`stockapp toss-collect` 는 토스증권 Open API(`openapi.tossinvest.com`)로 코스피·코스닥 보통주·우선주·ETF(ETN 포함) 전 종목의 1분봉을 받아
**분석 전용 파일 `toss.db`** 에 모은다. 예전 nuni-trade 수집기를 옮긴 것이다.

- 화면용 Hot DB(`stockapp.db`)에는 **아무것도 쓰지 않는다**(종목 목록만 읽기 전용으로 연다). 웹 화면 경로(`/api/market` 등)는 `toss.db` 를 읽지 않는다.
  그래서 화면 성능·키움 수집기(`stockapp collect`, 최대 200종목, 화면용)와 서로 영향이 없다.
- 분석은 `stockapp toss-bars` 명령이나 `TossStore.bars()` 로 읽는다.

## 하는 일

| 때 | 작업 | 호출 |
|---|---|---|
| 거래일 09:01~15:45, `toss_fill_interval_s`(600초)마다 | 전 종목 최근 분봉 받기(마지막으로 받은 봉 이후만) | 종목당 1페이지 안팎 |
| 15:45, 20:10 | 정규장 마무리 / NXT 애프터마켓 마무리 | 〃 |
| 매일 장 마감 15분 뒤(휴장일은 아무 때나) 한 번 | `toss_keep_1m_days`(30) 거래일보다 오래된 1분봉을 5분봉으로 묶고 1분봉 삭제 | 없음 |
| 그 밖의 시간 | 최근 `toss_backfill_days`(30) 거래일 과거 백필, 최근 2거래일 빈 종목 보완 | 종목당 약 110페이지(30일) |

## 저장 (`<data_dir>/toss.db`, `toss_db_path` 로 바꿀 수 있음)

| 표 | 내용 |
|---|---|
| `toss_bars_1m` | 최근 30거래일 1분봉. 키 `(date, symbol, t)` |
| `toss_bars_5m` | 그보다 오래된 날의 5분봉(시가=첫 봉, 고가=최고, 저가=최저, 종가=마지막 봉, 거래량·거래대금 합, `bars`=묶인 1분봉 수) |
| `toss_state` | 종목별 백필 커서(이어받기) |
| `toss_meta` | 워커 상태(`toss_status`), 마지막 묶기 날짜 |

**봉 시각은 끝 기준이다.** `t` = 봉이 끝나는 시각을 그날 00:00(KST)부터 센 분. `toss-bars` 는 `hhmm` 도 함께 준다.

| 봉 | 1분봉 `t` | 5분봉 `t` |
|---|---|---|
| 09:00~09:01 | 541 (09:01) | 545 (09:05) — 끝 시각이 09:01~09:05 인 1분봉 5개 |
| 15:25~15:30 | 926~930 | 930 (15:30) |
| 장 마감 단일가(15:30 시작) | 931 (15:31) | 935 (15:35) — 혼자 |
| NXT 프리마켓 08:00~08:50 | 481~530 | 485~530 |
| NXT 애프터마켓 15:40~20:00 | 941~1200 | 945~1200 |

- 5분 구간 규칙: 1분봉 끝 시각 `t` 가 `(T-5, T]` 이면 끝 시각 `T`(5의 배수) 5분봉에 들어간다.
- `session`: `krx` = 정규장(1분봉 541~931, 5분봉 545~935), `nxt` = 그 밖. `toss-bars` 는 기본 `krx` 만 준다(`--session all|nxt`).
- 거래대금 `value` 는 토스가 주지 않아 **종가×거래량 추정**이다.
- **이어받기**: 페이지마다 커서를 `toss_state` 에 저장한다. 중단·재시작해도 이어서 받는다. 실패한 종목은 30분 쉬었다가 같은 커서로 다시 시도한다.
- **디스크**: 데이터 디스크 사용률이 `toss_disk_max_pct`(80%) 이상이면 백필만 멈춘다(장중 채우기는 계속).

## 봉 해석

- 토스 캔들 `timestamp` 는 **봉 끝 시각**으로 해석한다(`toss_bar_label=end`). 2026-12-18 키움 WebSocket 봉과 대조해 OHLC 가 끝 시각 해석으로만 맞았다.
  `stockapp check-toss-label` 로 다시 대조할 수 있다.
- 토스 봉은 **KRX·NXT 통합 시세**로 보인다(거래량에 NXT 체결이 섞일 수 있음). 키움 화면 자료는 KRX 기준이다.
- 진행 중인 분(아직 끝나지 않은 봉)과 거래 없는 봉은 저장하지 않는다. 가격은 수정주가가 아닌 원래 가격(`adjusted=false`)이다.

## 호출 한도와 토큰

- 응답 헤더 `X-RateLimit-Limit`(초당, 실측 20)·`Remaining`·`Reset`·`Retry-After` 를 읽어 요청 시작 간격을 `1/limit × toss_rate_margin(1.5)` 초로 맞춘다(약 초당 13회). 동시 조회 `toss_workers`(16)는 같은 문을 쓴다.
- 429·5xx·네트워크 오류는 최대 3번(1·2초 간격) 다시 시도한다. 401 이면 토큰을 한 번 다시 발급한다.
- 토스는 새 토큰을 발급하면 이전 토큰을 무효화할 수 있다. **같은 키로 도는 프로세스는 `story-stock-toss` 하나만** 둔다.
  `toss-backfill`·`toss-fill`·`check-toss-label` 을 따로 실행하면 워커의 토큰이 무효화될 수 있다(워커는 401 에서 다시 발급하므로 잠깐 실패 후 회복).

## 설정 (환경변수 `STOCKAPP_<이름 대문자>`)

| 이름 | 기본 | 뜻 |
|---|---|---|
| `toss_fill_interval_s` | 600 | 장중 채우기 주기 |
| `toss_fill_max_pages` | 3 | 채우기 종목당 최대 페이지 |
| `toss_backfill_days` | 30 | 과거 백필 거래일 수 |
| `toss_backfill_max_pages` | 400 | 종목당 백필 페이지 상한 |
| `toss_workers` | 16 | 동시 조회 스레드(1~32). 이 서버→토스 왕복이 약 1.6초라 16개에서 초당 약 9.4회(2026-12-18 실측, 429 없음) |
| `toss_rate_margin` | 1.5 | 한도 여유 배수 |
| `toss_disk_max_pct` | 80 | 백필 정지 디스크 사용률 |
| `toss_bar_label` | end | timestamp 해석 |
| `toss_store_ext` | true | NXT 봉도 `session='nxt'` 로 보관 |
| `toss_kinds` | stock,preferred,etf | 대상 종목 종류(etf 에 ETN 포함. 키움 실시간에서 뺀 ETF·ETN 도 여기서 채운다) |
| `toss_keep_1m_days` | 30 | 1분봉으로 남길 거래일 수(그 이전은 5분봉) |
| `toss_db_path` | (빈 값) | 토스 분봉 파일. 빈 값이면 `<data_dir>/toss.db` |

비밀값은 `.env` 의 `TOSS_CLIENT_ID`, `TOSS_CLIENT_SECRET` 에만 둔다(출력·로그에 남기지 않음).

## 명령

```bash
docker exec story-stock-toss stockapp toss-status                           # 상태·백필 진행·날짜별 분봉 수·파일 크기
docker exec story-stock-toss stockapp toss-bars 005930 2026-12-18            # 분석용 읽기(1분봉, 정규장)
docker exec story-stock-toss stockapp toss-bars 005930 2026-11-03 2026-12-18 --interval 5m --csv
docker exec story-stock-toss stockapp toss-compact                          # 5분봉 묶기 수동 실행(워커가 매일 자동)
```

`toss-backfill`·`toss-fill`·`check-toss-label` 은 토큰을 새로 발급하므로 워커가 도는 동안에는 되도록 쓰지 않는다.

## 예상 규모

- 백필 30거래일 × 약 4,270종목(보통주·우선주 약 2,950 + ETF·ETN 1,319) × 약 3.5페이지/일 ≈ 40만 호출 안팎(ETN 은 거래가 적어 페이지가 적음) → 실측 초당 약 9.4회로 12시간 안팎(장 마감 뒤·밤 시간에 이어받으며 진행).
- 장중 채우기 1회 ≈ 4,270호출 ≈ 7~8분(실측 200종목 21.6초). 2026-12-18 확인: ETF(069500·122630)·ETN(500029 등) 1분봉도 받음.
- 1분봉: 정규장 하루 약 115만 행 + NXT 봉. 30거래일분이 `toss.db` 에 남고, 그보다 오래된 날은 5분봉(약 1/5)으로 줄어든다.

## 키움 실시간 구독(화면용)과의 관계

키움 수집기는 거래대금 상위 종목을 실시간 구독해 화면용 `bars_1m` 에 쓴다. `live_universe_exclude_kinds`(기본 `etf`, ETN 포함)에
해당하는 종목은 구독에서 빼고 다음 순위 일반 종목으로 채운다. 빈 값으로 두면 예전처럼 ETF 도 구독한다.
뺀 ETF·ETN 은 토스 수집 대상(`toss_kinds` 의 etf)이라 장중 10분마다, 그리고 30거래일 백필로 `toss.db` 에 채워진다(화면용 `bars_1m` 에는 들어가지 않음).
