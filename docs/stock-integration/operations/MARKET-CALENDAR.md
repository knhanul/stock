# 시장 거래일 달력·시간대(STOCK-07)

- 작성: 2026-12-21. 근거: [구현] 소스·시험, [공식] 공식 문서(출처·확인일), [확인 필요].
- 저장: NAS `md_market_calendar`(STOCK-04 표). 워커가 최근 구간(−120일 ~ +40일)만 운영 DB meta(`ac.calendar`)로 옮기고, 화면·판단은 그것만 읽는다. 6시간마다 갱신, `stockapp md-auto calendar-refresh` 로 즉시.

## 1. 시장과 시간대 [구현]

| 시장 id | 이름 | 시간대 | 정규장(현지) | 쓰는 지표 |
|---|---|---|---|---|
| KRX | 한국거래소 | Asia/Seoul | 09:00–15:30 | 국내 지수·수급, 국내 금리·환율 |
| NYSE | 미국 증시 | America/New_York | 09:30–16:00 | 미국 지수(나스닥·SOX 포함) |
| USBOND | 미국 국채·자금시장 | America/New_York | 08:00–17:00 | FRED 금리·광의 달러, 미국 경제통계(표시용) |
| JPX | 도쿄증권거래소 | Asia/Tokyo | 09:00–15:30 | 일본 지수 |
| SSE | 상하이증권거래소 | Asia/Shanghai | 09:30–15:00 | 중국 지수 |
| HKEX | 홍콩거래소 | Asia/Hong_Kong | 09:30–16:00 | 홍콩 지수 |
| TWSE | 대만증권거래소 | Asia/Taipei | 09:00–13:30 | 대만 지수 |
| LSE | 런던증권거래소 | Europe/London | 08:00–16:30 | 영국 지수 |
| XETRA | 독일 Xetra | Europe/Berlin | 09:00–17:30 | 독일 지수 |
| CME | 미국 선물 | America/Chicago | 일 마감 16:00 | 원자재 |
| FXG | 외환시장 | America/New_York | 일 마감 17:00 | 해외 환율 |

- [공식] JPX 현물 종료 15:30(2024-11-05 연장): JPX 보도자료, jpx.co.jp, 확인 2026-12-21. NYSE 정규장 09:30–16:00·휴장일: nyse.com/markets/hours-calendars, 확인 2026-12-21. 나머지 시각은 [확인 필요](거래소 공지로 대조 권장).
- 서머타임: `zoneinfo` 로 날짜마다 계산(하드코딩 없음). 미국은 3월 둘째 일요일, 영국·독일은 3월 마지막 일요일 전환이라 그 사이 주간은 한국 기준 시각 차이가 달라진다(시험 `test_us_dst_and_market_timezones`).

## 2. 구분하는 시각 [구현]

| 시각 | 어디에 |
|---|---|
| 현지 거래일·관측일 | `md_daily.trade_date`, `md_observation.obs_date` |
| 마감 시각 | 달력 `close_local`(조기 폐장 `early_close`) → 한국 시각 환산은 화면·계획 |
| 발표 시각 | 경제통계 `md_economic` 발표판(FRED ALFRED `realtime_start`) |
| 수신·저장·검증 시각 | `md_collection`·`bf_event`·`md_*.updated_at` |
| 이용 가능 시각 | `avail_at`(STOCK-06 규칙 그대로) |

## 3. 판정 규칙 [구현]

- 달력 행 `is_open=1` → 개장, `0` → 휴장, 주말 → 휴장, **행이 없는 평일 → '확인 불가'(unknown)**. 확인 불가 날은 수집 판단에서는 "있을 수 있는 날"로 보고(받아 보고 없으면 기다림), 누락 탐색에서는 '누락 의심'(확정 아님)으로만 센다. 주말만으로 평일 거래일을 단정하지 않는다.
- 한국 휴장·미국 개장일(또는 반대)은 시장별로 따로 판단한다(시험 `test_different_holidays_kr_closed_us_open`). 국내 고정 확인 시각(08:10)은 그날이 한국 거래일일 때만 쓴다.

## 4. 현재 달력 자료 [구현·확인 필요]

- KRX: STOCK-04 `mdnas.seed_krx_calendar` 가 기존 NAS `trading_days`(실제 거래 기록)로 **개장일만** 넣었다. 휴장일 행은 없다 → 평일 공휴일은 '확인 불가'.
- 다른 시장: 행 없음. 서머타임·마감 시각 계산은 되지만 공휴일은 '확인 불가'.

## 5. 공식 휴장일 가져오기 [구현]

자동으로 외부 달력을 받지 않는다(허용 목록에 공식 API 경로가 없고, 확인하지 못한 경로를 만들지 않음). 관리자가 공식 공지를 보고 CSV 로 옮긴다:

```csv
trade_date,is_open,close_local,holiday_reason
2027-01-01,0,,New Year's Day
2027-11-26,1,13:00,조기 폐장
```

```bash
stockapp md-auto calendar-import --market NYSE --file nyse2027.csv --source "NYSE Holidays 2027, 확인 2026-12-21"        # 미리보기(쓰기 없음)
stockapp md-auto calendar-import --market NYSE --file nyse2027.csv --source "NYSE Holidays 2027, 확인 2026-12-21" --yes  # NAS 쓰기
stockapp md-auto calendar-refresh
```

- `verify_status='official'`, 출처 문자열 저장, 멱등 UPSERT(같은 날 다시 넣으면 덮어씀). 형식 오류가 한 줄이라도 있으면 쓰지 않는다.
- 공식 출처 후보 [확인 필요: 가져오기 전 페이지에서 직접 확인]: KRX 정보데이터시스템 휴장일 조회(data.krx.co.kr), NYSE hours-calendars, JPX 휴장일 안내, HKEX·TWSE·SSE·LSE·Deutsche Börse 거래 달력. 2026년 한국 임시 휴장(예: 지방선거일)은 언론 보도로 확인했으나 KRX 공지로 대조해야 한다.
