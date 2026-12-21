-- 008(STOCK-07): 자동 수집·누락 복구 상태. 기존 표는 바꾸지 않고 표만 추가한다. 시세 값은 두지 않는다(작은 메타데이터만).
-- ac_schedule: 관리자가 바꾼 일정 항목만(기본값은 코드 rules.defaults, '기본 설정 복원' = 행 삭제). override_json 은 작은 JSON 문자열.
-- ac_link: 연결(지표 × 공급처)별 자동 수집 상태(마지막 정상 수집·연속 실패·재시도 예정·보류 사유). 실제 작업은 STOCK-06 bf_job·bf_task.
-- ac_run: 공통 실행 신호(n8n·CLI·워커)의 실행 기록(오래된 행은 보관 일수 뒤 정리 — 이 표 자신만).
-- ac_gap_note: 누락 무시·무시 해제 요청(웹은 NAS 에 쓰지 않으므로 워커가 NAS md_gap 에 반영).
CREATE TABLE IF NOT EXISTS ac_schedule (
  series_id TEXT NOT NULL, provider_id TEXT NOT NULL, override_json TEXT NOT NULL, updated_at BIGINT NOT NULL, updated_by TEXT,
  PRIMARY KEY (series_id, provider_id));
CREATE TABLE IF NOT EXISTS ac_link (
  series_id TEXT NOT NULL, provider_id TEXT NOT NULL, cur_task_id BIGINT, last_attempt_at BIGINT, last_ok_at BIGINT, last_data_date TEXT,
  last_rows_new INTEGER, last_rows_changed INTEGER, last_rows_same INTEGER, last_calls INTEGER, last_status TEXT,
  consec_fail INTEGER NOT NULL DEFAULT 0, last_error_class TEXT, last_error TEXT, next_retry_at BIGINT, hold_until BIGINT, hold_reason TEXT,
  cred_rev INTEGER, updated_at BIGINT NOT NULL, PRIMARY KEY (series_id, provider_id));
CREATE TABLE IF NOT EXISTS ac_run (
  id INTEGER PRIMARY KEY, at BIGINT NOT NULL, finished_at BIGINT, trigger_by TEXT NOT NULL, due INTEGER NOT NULL DEFAULT 0,
  enqueued INTEGER NOT NULL DEFAULT 0, skipped INTEGER NOT NULL DEFAULT 0, note TEXT);
CREATE INDEX IF NOT EXISTS ix_ac_run_at ON ac_run (at);
CREATE TABLE IF NOT EXISTS ac_gap_note (
  id INTEGER PRIMARY KEY, series_id TEXT NOT NULL, provider_id TEXT NOT NULL, gap_from TEXT NOT NULL, gap_kind TEXT NOT NULL,
  action TEXT NOT NULL, reason TEXT, created_at BIGINT NOT NULL, applied_at BIGINT);
CREATE INDEX IF NOT EXISTS ix_ac_gap_note_link ON ac_gap_note (series_id, provider_id, gap_from);
