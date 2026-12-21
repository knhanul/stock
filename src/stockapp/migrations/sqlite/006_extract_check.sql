-- 006(STOCK-05): 데이터 추출 검증 결과 메타데이터. 기존 표는 바꾸지 않고 한 표만 추가한다.
-- 시세 원본 값은 저장하지 않는다(건수·기간·단위·품질 요약·오류 분류·소요시간만). 원본은 실행 중 메모리에만 두고 버린다.
-- 같은 (series_id, provider_id) 의 가장 큰 id 가 최근 결과. source·revision·server 는 검증 당시 인증정보 출처·개정 번호·실전/모의.
-- nas_state: NAS 전송 상태(미전송·전송됨·전송 실패). 외부 API 실패와 NAS 저장 실패를 따로 기록한다.
CREATE TABLE IF NOT EXISTS extract_check (
  id INTEGER PRIMARY KEY, job_id TEXT NOT NULL, series_id TEXT NOT NULL, provider_id TEXT NOT NULL, provider_code TEXT,
  mode TEXT NOT NULL, status TEXT NOT NULL, error_type TEXT, req_from TEXT, req_to TEXT, got_from TEXT, got_to TEXT, n_rows INTEGER,
  range_json TEXT, unit_state TEXT, quality_json TEXT, duration_ms INTEGER, calls INTEGER, checked_at BIGINT NOT NULL,
  source TEXT, revision INTEGER, server TEXT, by_sub TEXT, nas_state TEXT NOT NULL DEFAULT '미전송', nas_at BIGINT, nas_error TEXT);
CREATE INDEX IF NOT EXISTS ix_extract_check ON extract_check (series_id, provider_id, id);
CREATE INDEX IF NOT EXISTS ix_extract_check_job ON extract_check (job_id);
