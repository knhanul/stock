-- 005(STOCK-03): 데이터 공급처 통합 관리. 기존 표는 바꾸지 않고 두 표만 추가한다.
-- provider_check_log: 연결 확인 이력(비밀값 없음). service 는 공공데이터포털 서비스 구분('' = 공급처 전체).
--   source·revision·server 는 확인 당시 인증정보 출처·개정 번호·실전/모의 — 현재 설정과 다르면 이전 결과로 표시.
-- provider_terms: 이용조건 메타데이터(추가만 하는 이력 표). 같은 (provider, dataset, item)의 가장 큰 id 가 현재 값, 이전 값은 그대로 남는다.
--   dataset '' = 공급처 전체, 그 밖 = 데이터 항목별 예외.
CREATE TABLE IF NOT EXISTS provider_check_log (
  id INTEGER PRIMARY KEY, provider TEXT NOT NULL, service TEXT NOT NULL DEFAULT '', checked_at BIGINT NOT NULL,
  duration_ms INTEGER, outcome TEXT NOT NULL, source TEXT, revision INTEGER, server TEXT, by_sub TEXT, result_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_provider_check_log ON provider_check_log (provider, service, id);
CREATE TABLE IF NOT EXISTS provider_terms (
  id INTEGER PRIMARY KEY, provider TEXT NOT NULL, dataset TEXT NOT NULL DEFAULT '', item TEXT NOT NULL, status TEXT NOT NULL,
  url TEXT, checked_on TEXT, basis TEXT, note TEXT, updated_at BIGINT NOT NULL, updated_by TEXT);
CREATE INDEX IF NOT EXISTS ix_provider_terms ON provider_terms (provider, dataset, item, id);
