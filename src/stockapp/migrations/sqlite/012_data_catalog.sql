-- 012(STOCK-09): 데이터 사전의 보유 집계. 시세 값은 두지 않는다(월별 보유 날짜 표시·건수·기간만). NAS·원본 파일에서 언제든 다시 만들 수 있는 요약이다.
-- dc_coverage: 항목×공급처×저장 위치(nas·ovh)×월. days_mask = 1일이 첫 비트인 보유 날짜 표시. item_id '~CAL' 은 시장별 개장·휴장 달력(store open·closed).
-- dc_state: 항목×공급처×저장 위치의 마지막 집계 결과. rows_n NULL = 세지 않음(큰 표).
CREATE TABLE IF NOT EXISTS dc_coverage (
  item_id TEXT NOT NULL, provider_id TEXT NOT NULL, store TEXT NOT NULL, month TEXT NOT NULL, rows_n BIGINT, days_mask BIGINT NOT NULL,
  PRIMARY KEY (item_id, provider_id, store, month));
CREATE TABLE IF NOT EXISTS dc_state (
  item_id TEXT NOT NULL, provider_id TEXT NOT NULL, store TEXT NOT NULL, rows_n BIGINT, first_date TEXT, last_date TEXT, changed_at BIGINT,
  checked_at BIGINT NOT NULL, basis TEXT, PRIMARY KEY (item_id, provider_id, store));
