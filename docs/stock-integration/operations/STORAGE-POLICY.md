# 데이터별 보관정책(STOCK-04)

- 작성: STOCK-04 (2026-12-21). **현재 정책은 바꾸지 않았다.** 아래 "권장"은 설계 제안이며 적용하려면 사용자 확인 후 설정 변경(`STOCKAPP_TOSS_KEEP_1M_DAYS`, `STOCKAPP_HOT_RETENTION_DAYS`)이 필요하다.
- 원칙(사용자 확정 2026-12-21): OVH 는 실시간·임시·캐시만, NAS MySQL 이 장기 원본, 재수집 가능한 자료는 별도 대규모 백업 없이 재수집·재계산으로 복구(D-055). 삭제는 NAS 대조 일치 후 작은 단위로만, 자동 삭제 기본 꺼짐.
- 같은 표가 코드(`src/stockapp/mdcatalog.py` `RETENTION`·`LOCAL_DEPENDENCIES`)·NAS `md_retention`·화면(데이터 관리 > 저장공간 관리 > 데이터별 보관정책, `/data/retention`)에 나온다. 표를 바꿀 때는 코드 한 곳만 고친다.

## 1. 데이터별 현재·권장 정책

| 데이터 | 현재 로컬 | 현재 NAS | 권장 로컬 | 권장 NAS | 재수집 | 현재 상태 | 근거 |
|---|---|---|---|---|---|---|---|
| 실시간 체결 (`realtime.trade`) | 저장 안 함(메모리) | trade_side_1m(체결 강도 집계)만 | 당일 | 필요시 선별 | 재수집 어려움 | 현재 적용 중(기존 로직) | 체결 원본은 저장하지 않고 분 단위 집계만 둠 |
| 실시간 호가 (`realtime.orderbook`) | 저장 안 함 | 저장 안 함 | 당일 또는 메모리 | 기본 미보관 | 재수집 어려움 | 현재 적용 중(기존 로직) | 호가 수집 없음 |
| 종목 1분봉(토스) (`kr.stock.toss_bars_1m.recent`) | 최근 30거래일(toss_keep_1m_days) | 전체(archive-nas 이관) | 최근 21~25거래일(추세 기준표 20일+당일) | 전체 | 일부 재수집 가능 | 현재 적용 중(기존 로직) | 5거래일로 줄이면 추세 기준표(20일)·추세 백테스트가 동작하지 않음(STORAGE-POLICY 3절) |
| 종목 1분봉(키움 실시간) (`kr.stock.bars_1m.kiwoom`) | 최근 30거래일(hot_retention_days) | 전체(archive-nas 이관) | 최근 10~20거래일 | 전체 | 일부 재수집 가능 | 현재 적용 중(기존 로직) | 기법 평가 상대 거래량에 직전 5거래일 필요 + 시뮬레이션 기간 |
| 종목 5분봉 (`kr.stock.bars_5m`) | 만들지 않음(toss_compact_5m=False) | toss_bars_5m(예전 자료) | 필요시 계산 | 필요시 계산 | 재수집 가능 | 현재 적용 중(기존 로직) | 1분봉에서 다시 계산 가능 |
| 종목 일봉 (`kr.stock.daily`) | toss_deep.db deep_daily(진행 상태) | toss_bars_1d 전체 | 최근 120~250거래일(필요 시 캐시) | 전체 | 재수집 가능 | 현재 적용 중(기존 로직) | 일봉은 NAS 직접 적재(tossdeep) |
| 국내지수 분봉 (`kr.index.minute`) | index_1m 30거래일 | toss_index_1m·index_1m 전체 | 최근 5거래일 | 전체 | 일부 재수집 가능 | 현재 적용 중(기존 로직) | 시장 다시보기는 보관 기간 안의 날만 재생 |
| 국내지수 일봉 (`kr.index.daily`) | 없음 | 없음(분봉만) | 최근 1년 | 전체(md_daily) | 재수집 가능 | 정책 없음 | STOCK-05~06 수집 |
| 해외지수 일봉 (`global.index.daily`) | 없음(버튼 조회만) | 없음 | 최근 1년 또는 캐시 | 전체(md_daily) | 재수집 가능 | 정책 없음 | STOCK-05~06 수집 |
| 투자자별 수급 (`flow.investor`) | 없음 | 없음 | 최근 20거래일 | 전체(md_flow, STOCK-07 이후) | 일부 재수집 가능 | 정책 없음 | 공급처 미확정(U5) |
| 원자재 (`cmd.yahoo_daily`) | yahoo.db 전체(2000~, 유일 원본) | 없음 | 최근 조회 캐시 | 전체(md_daily) | 재수집 가능 | 현재 적용 중(기존 로직) | 이관 전 이용조건 확인(U15). 이관 확인 전 yahoo.db 삭제 금지(D-014) |
| 환율 (`fx.daily`) | 없음(버튼 조회만) | 없음 | 최근 조회 캐시 | 전체(md_daily·md_observation) | 재수집 가능 | 정책 없음 |  |
| 금리 (`rate.daily`) | 없음(버튼 조회만) | 없음 | 최근 조회 캐시 | 전체(md_observation) | 재수집 가능 | 정책 없음 |  |
| 경제통계 (`eco.release`) | 없음 | 없음 | 필요시 캐시 | 전체 + 발표판(md_economic) | 일부 재수집 가능 | 정책 없음 | 발표 당시 값은 재수집이 어려울 수 있음 |
| 재무정보 (`corp.financial`) | 없음 | 없음 | 필요시 캐시 | 전체(md_corporate, 향후) | 재수집 가능 | 정책 없음 |  |
| 경제사건 (`event.economic`) | 없음 | 없음 | 최근 조회 캐시 | 전체(md_event, STOCK-12) | 일부 재수집 가능 | 정책 없음 |  |
| AI 이야기 (`ai.story`) | ai_logs(운영 DB) | 없음 | 최근 조회 캐시 | 전체(md_story, STOCK-12) | 재수집 어려움 | 현재 적용 중(기존 로직) | AI 생성물은 다시 만들면 내용이 달라짐(재수집 불가) |
| 파생지표 (`drv.features`) | quotes.db trend_* 5일 | trend_market·trend_theme·*_hist | 필요 범위 캐시 | 전체 또는 재계산 | 재수집 가능 | 현재 적용 중(기존 로직) | 원본이 있으면 재계산 |
| API 원본 응답 (`api.raw`) | 저장 안 함 | 저장 안 함 | 기본 미보관 | 필요시 선별 | 일부 재수집 가능 | 현재 적용 중(기존 로직) |  |
| 수집 로그 (`ops.collect_log`) | job_runs·ops_log(운영 DB) | archive_log·archive_table_log | 최근 7일 검토 | 실행 요약(md_collection) | 재수집 어려움 | 현재 적용 중(기존 로직) | 자동 삭제 없음 |

"현재 적용 중(기존 로직)" = 기존 코드가 실제로 하는 일. "정책 없음" = 아직 저장하지 않는 자료(향후 단계에서 수집 시작 시 적용).

## 2. 지금 동작 중인 기존 삭제·보호 로직(변경 없음, 소스 확인)

| 로직 | 내용 | 위치 |
|---|---|---|
| 키움 분봉 롤링 삭제 | `hot_retention_days`(기본 30) 밖 날짜를 NAS 이관·건수 대조 일치 뒤에만 삭제 | `archive.archive_to_nas` |
| 토스 1분봉 창 | `toss_keep_1m_days`(기본 30) 밖 날짜를 NAS 대조 일치 뒤 삭제 | `archive` EXTRA_TABLES, `tossstore.compact` |
| 토스 백필 디스크 보호 | 디스크 80% 이상이면 백필 일시정지(`toss_disk_max_pct`), 3년 백필 받기는 70%(`toss_deep_disk_max_pct`) | `live/toss.py`, `live/tossdeep.py` |
| 3년 백필 임시 파일 | 청크(20거래일) 단위로 받아 NAS 적재·대조 후 로컬 행 삭제 | `live/tossdeep.py` |
| 야후 | 삭제 없음(D-014) | `yahoo.py` |

## 3. 로컬 보관 기간을 5거래일로 줄일 때 영향(사용자 질문에 대한 분석, 소스 확인)

| 기능 | 자료 | 필요한 기간 | 로컬 5거래일이면 | 근거(소스) |
|---|---|---|---|---|
| 오늘의 시장 — 전 종목 추세(trend_ref) | `toss.db toss_bars_1m` | 직전 20거래일 + 당일(21거래일) | 평소 대비 거래량(5일 이상)만 겨우 계산, 20일 고점·같은 시각 평균 거래량 표본 부족 → 추세 점수 품질 저하 | src/stockapp/live/trend.py REF_DAYS=20, RV_MIN_DAYS=5 |
| 추세 백테스트(/trend-lab) | `toss.db toss_bars_1m` | 시험 기간 + 직전 20거래일(최대 30일 시험) | 시험 가능한 날이 거의 없음(기준표 20일 불가) → 기능 사실상 중지 | src/stockapp/trendbt.py MAX_DAYS=30, ref_days(…, 40) |
| 오늘의 시장 — 전일 같은 시각 거래대금 비교 | `toss.db toss_bars_1m` | 전 거래일 1일 | 영향 없음 | src/stockapp/wide.py |
| 기법 평가·관찰·일괄 검증(상대 거래량) | `stockapp.db bars_1m` | 직전 5거래일 + 평가일 | 당일 평가는 6거래일 필요 → 5거래일 보관이면 판정 보류 발생(stockapp.db 는 별도 설정) | src/stockapp/engine/indicators.py _hist_vol(n=5), batch.py prev_days(d, 5) |
| 시장 다시보기·종목 실험·일괄 검증 기간 | `stockapp.db bars_1m·index_1m` | 사용자가 고른 기간(보관 기간 안만 가능) | 재생·실험 가능한 날이 5거래일로 줄어듦 | src/stockapp/replay.py·experiment.py·batch.py |
| 추세 기록 재계산(trendhist) | `NAS toss_bars_1m(또는 로컬 파일)` | 그날 + 직전 20거래일 | 영향 없음(NAS 원본에서 읽음) | src/stockapp/trendhist.py |
| 3년 백필(tossdeep) | `toss_deep.db(임시)` | 받는 중인 구간(20거래일) | 영향 없음(toss.db 창 바로 앞부터 받으므로 창을 줄이면 그 사이 날짜는 NAS 에 이미 있음 — 확인 필요) | src/stockapp/live/tossdeep.py |

결론(설계 제안): **토스 1분봉 로컬 21거래일**(추세 기준표 20일 + 당일), **키움 분봉·지수 분봉 20거래일**이 기능을 해치지 않는 최소 근처다. 5거래일은 오늘의 시장 추세 점수와 추세 백테스트를 망가뜨리므로 권하지 않는다. 더 줄이려면 추세 기준표를 NAS 에서 읽도록 바꾸는 개발이 먼저 필요하다(STOCK-08 후보).

## 4. 디스크 단계(설정 `STOCKAPP_STORAGE_LEVELS`, 기본 `60,70,75,80`)

| 사용률 | 단계 | 신규 수집 워커 동작(`storage.allow_bulk`) |
|---|---|---|
| < 60% | 정상 | 모두 허용 |
| 60~70% | 주의 | 모두 허용, 화면 경고 |
| 70~75% | 신규 대량 수집 제한 검토 | 신규 대량 수집 불가, 백필·증분·실시간 허용 |
| 75~80% | 신규 백필 중지 검토 | 대량·백필 불가, 증분·실시간 허용 |
| ≥ 80% | 비필수 수집 중지 | 실시간만 허용 |
| 미확인 | — | 실시간·증분만 허용 |

기존 토스 수집기의 80%/70% 보호는 그대로 둔다(같은 값을 기본으로 맞춤). 신규 판단 함수는 아직 어떤 기존 프로세스도 쓰지 않는다(STOCK-07 수집 워커에서 사용).

## 5. 임시 저장 상한

`STOCKAPP_MD_TEMP_MAX_MB`(기본 512). 신규 수집 워커가 NAS 장애 때 로컬에 쌓아 둘 수 있는 상한. 넘으면 수집을 멈추고 기록만 남긴다(STOCK-07). 기존 `toss_deep.db` 에는 적용하지 않고 화면에 참고로만 보여 준다.

## 6. 하지 않는 것

자동 VACUUM, WAL 파일 직접 삭제, 다른 서비스 파일·Docker 이미지·`backups/` 정리, NAS 미대조 자료 삭제, 기존 보관 기간 변경. 정리는 화면의 "정리 후보"를 보고 운영자가 결정한다.
