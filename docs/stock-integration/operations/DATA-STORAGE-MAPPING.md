# 공급처 응답 → NAS 저장 위치(STOCK-06)

- 기준: `mdcatalog.SERIES.store_kind`, `backfill/standardize.to_md`. NAS 스키마는 STOCK-04 `migrations/nas_md/001_md_core.sql` 그대로(새 표 없음).

## 1. 표별

| NAS 표 | 기본키 | 들어가는 지표(예) | 값 열 |
|---|---|---|---|
| `md_daily` | series_id, provider_id, trade_date, adjust | 지수(코스피·S&P500·VIX 한투 등), 환율(원/달러 한투), 원자재(야후 9종 이관) | o·h·l·c(종가)·volume, adjust='none'(원가격) |
| `md_observation` | series_id, provider_id, obs_date | 금리(FRED DGS·ECOS 국고채), 장단기차, 정책금리, 한국은행 매매기준율, 광의 달러지수, 투자자별 순매수 | value, unit(등록 단위, 변환 없음) |
| `md_economic` | series_id, provider_id, period_start, realtime_start | CPI·PCE·고용·GDP·M2(FRED 발표판), 한국 CPI·PPI·수출입·M2(ECOS 스냅샷) | value, vintage_seq·is_first_release·realtime_end(앱 계산), release_date·release_time_basis·source_vintage |
| `md_value_revision` | target, series_id, provider_id, ref_date, sub_key, revision | 위 세 표에서 값이 바뀐 행의 이전 값 | old_values(TEXT), old_hash |
| `md_collection` | run_id | 수집 실행(job_kind `backfill`·`yahoo_migrate`) | cursor_pos(이어받기), n_ok·n_dup·n_changed·n_fail, state |
| `md_gap` | series_id, provider_id, gap_from, gap_kind | 누락(`missing`)·달력 확인 불가(`calendar_unknown`) | gap_to, state(open·filled·provider_absent), attempts |
| `md_market_calendar` | market_id, trade_date | (읽기만) KRX 개장일 | is_open |

## 2. 공급처를 나눠 저장하는 예(덮어쓰지 않음)

| 지표 | 공급처 A | 공급처 B | 이유 |
|---|---|---|---|
| 미국 국채 10년 | FRED `DGS10`(CMT) | 한투 `Y0202`(시장 수익률, 정의 미확인) | 산출 기준 다름(D-082) |
| 미국 국채 30년 | FRED `DGS30` | 한투 `Y0201` | 같음 |
| VIX | FRED `VIXCLS`(CBOE 저작권, 개별 검토) | 한투 `VIX` | 공급처·이용조건 다름 |
| 달러 | ICE DXY(공급처 미확보) | FRED `DTWEXBGS` 광의 달러지수 `FX.USD_BROAD` | 다른 지표(D-026) |
| 코스피 | 한투 `0001`·공공데이터 `코스피` | 키움·토스 저장(수집기·토스 워커 소관, 이번 대상 아님) | 기준 시각·산출 다름 |

## 3. 열 기준

- `fetched_at` = 수집 시각(UTC epoch), `updated_at` = NAS 반영 시각, `run_id` = `md_collection` 실행.
- `avail_at`(일별·관측) = 그 값을 알 수 있게 된 시각(보수적 추정, [DATA-QUALITY](DATA-QUALITY.md) 6절).
- `source_basis`: 야후 이관은 `yahoo.db 이관`.
- 묶음 쓰기는 행 500개·바이트(`max_allowed_packet` 1MiB − 64KiB − SQL 길이) 두 한도로 나눈다(D-071).

## 4. OVH 에 남는 것

운영 DB `bf_job`·`bf_task`·`bf_event`·`bf_lock`(작업 메타데이터), `provider_terms_detail`(이용조건 제한 사항), `meta` 의 `bf.nas.snapshot`(NAS 보유 요약)·`bf.calls.day`(오늘 호출 수). 시세 값 없음.
