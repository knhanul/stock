# 토스 1분봉 수집 (전 종목 채우기 · 과거 백필)

`stockapp toss-collect` 는 토스증권 Open API(`openapi.tossinvest.com`)로 코스피·코스닥 보통주·우선주 전 종목의 1분봉을 받는다.
키움 WebSocket 수집(`stockapp collect`, 최대 200종목)은 그대로 두고, 그 밖의 종목을 채운다. 예전 nuni-trade 수집기를 옮긴 것이다.

## 하는 일

| 때 | 작업 | 호출 |
|---|---|---|
| 거래일 09:01~15:45, `toss_fill_interval_s`(600초)마다 | 그날 키움·한투 봉이 없는 종목의 최근 분봉 채우기 | 종목당 1~3페이지 |
| 15:45, 20:10 | 정규장 마무리 / NXT 애프터마켓 마무리 채우기 | 〃 |
| 그 밖의 시간 | 최근 `toss_backfill_days`(30) 거래일 과거 백필, 최근 2거래일 빈 종목 보완 | 종목당 약 110페이지(30일) |

- 저장: `bars_1m`(정규장, `src='toss_rest'`), `bars_1m_ext`(정규장 밖 NXT 봉, 보관만), `prev_close`(백필한 날의 전일종가), `toss_state`(종목별 백필 커서).
- **키움 우선**: 토스는 빈 분만 채운다(`overwrite=False`). 키움 쓰기는 덮어쓰기라 겹치면 키움 값이 남는다. 이미 있던 전일종가도 바꾸지 않는다.
- **이어받기**: 페이지마다 커서를 `toss_state` 에 저장한다. 중단·재시작해도 이어서 받는다. 실패한 종목은 30분 쉬었다가 같은 커서로 다시 시도한다.
- **디스크**: 데이터 디스크 사용률이 `toss_disk_max_pct`(80%) 이상이면 백필만 멈춘다(장중 채우기는 계속).
- **보존**: `bars_1m` 은 기존 흐름(30거래일, `archive-nas`)을 따른다. `bars_1m_ext` 는 워커가 하루 한 번 30거래일만 남기고 지운다(NAS 이관 대상 아님).

## 봉 해석

- 토스 캔들 `timestamp` 는 **봉 끝 시각**으로 해석한다(`toss_bar_label=end`). 2026-12-18 08:26 조회에서 최신 봉이 08:27 로 왔다(시작 시각이면 나올 수 없음).
  장중에 `stockapp check-toss-label` 로 키움 WebSocket 봉과 한 번 대조한다.
- 09:00~15:30 시작 봉 → `m=0..389`. 15:30 시작 봉(마감 단일가) → `m=389` 에 합친다(키움과 같은 규칙).
- 토스 봉은 **KRX·NXT 통합 시세**로 보인다(거래량에 NXT 체결이 섞일 수 있음). 키움은 KRX 기준이다. `src` 로 구분하며, 거래대금은 다른 REST 공급원처럼 종가×거래량 추정이다.
- 진행 중인 분(아직 끝나지 않은 봉)은 저장하지 않는다. 가격은 수정주가가 아닌 원래 가격(`adjusted=false`)으로 받는다.

## 호출 한도와 토큰

- 응답 헤더 `X-RateLimit-Limit`(초당, 실측 20)·`Remaining`·`Reset`·`Retry-After` 를 읽어 요청 시작 간격을 `1/limit × toss_rate_margin(1.5)` 초로 맞춘다(약 초당 13회). 동시 조회 `toss_workers`(4)는 같은 문을 쓴다.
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
| `toss_workers` | 4 | 동시 조회 스레드 |
| `toss_rate_margin` | 1.5 | 한도 여유 배수 |
| `toss_disk_max_pct` | 80 | 백필 정지 디스크 사용률 |
| `toss_bar_label` | end | timestamp 해석 |
| `toss_store_ext` | true | NXT 봉 `bars_1m_ext` 보관 |
| `toss_kinds` | stock,preferred | 대상 종목 종류 |

비밀값은 `.env` 의 `TOSS_CLIENT_ID`, `TOSS_CLIENT_SECRET` 에만 둔다(출력·로그에 남기지 않음).

화면 서버는 전 종목 분봉을 메모리에 올리므로 날짜별 캐시를 최근 `STOCKAPP_DAY_CACHE_MAX`(3)일로 제한한다.

## 명령

```bash
docker exec story-stock-toss stockapp toss-status                 # 상태·백필 진행·날짜별 토스 분봉 수
docker exec story-stock stockapp check-toss-label --symbols 5     # 장중: 봉 끝/시작 해석 대조(토큰 새로 발급)
docker exec story-stock stockapp toss-backfill --symbols 005930 --days 2   # 1회 백필(시험용)
```

## 예상 규모

- 백필 30거래일 × 약 2,950종목 × 약 3.5페이지/일 ≈ 31만 호출 → 초당 약 13회로 7시간 안팎(장중 채우기 시간 제외).
- 장중 채우기 1회 ≈ 2,800호출 ≈ 3~4분.
- 저장: 정규장 하루 약 115만 행(전 종목) → SQLite 약 170MB/일, 30거래일 약 5GB. NXT 봉은 그 절반 정도 더.

## 배포 전 확인된 한계 (2026-12-18 부하 시험)

전 종목(2,947종목 × 390분 × 5거래일, 약 575만 행)을 `bars_1m` 에 넣은 DB 사본으로 이 브랜치의 화면 서버를 1GB 한도에서 돌렸다.

| 요청 | 응답 시간 | 메모리 |
|---|---|---|
| `/api/market?mode=fixed&date=…&t=15:00` (첫 요청) | 54초 | 969MB |
| 같은 요청 반복(캐시 있음) | 55초 | 968MB |
| 다른 날짜 `/api/market` | 90초 | 1GB(한도) |
| `/api/themes/{id}` | 62초 | 1GB(한도) |

화면 계산(SeriesEngine)이 요청마다 상장 종목 전체를 도는 구조라, 지금 그대로는 토스 봉을 `bars_1m` 에 전 종목으로 넣으면 화면이 쓸 수 없게 된다.
배포 전에 (가) 토스 봉을 화면이 읽지 않는 별도 표에 모으거나, (나) 화면 계산을 전 종목 규모로 고치는 작업이 필요하다.
