-- 007(STOCK-06): 과거 데이터 일괄 수집(백필) 작업 상태·이용조건 보조 정보. 기존 표는 바꾸지 않고 표만 추가한다.
-- 이 표들은 OVH 운영 DB 에 '작업 진행 상태·설정'만 둔다(작은 메타데이터). 시세 원본 값은 두지 않는다(NAS md_* 에 직접 적재).
-- provider_terms_detail: provider_terms 한 행(같은 id)의 제한 사항(조건부 허용의 조건)·적용 지표. provider_terms 는 그대로(추가만 하는 이력).
-- bf_job: 관리자가 만든 수집 요청 1건. bf_task: 공급처 연결(표준 지표 × 공급처) 1개의 수집 진행(이어받기 위치 cursor_from).
-- bf_event: 구간별 처리 결과(건수·오류 요약, 값 없음). bf_lock: 수집 워커 하나만 돌게 하는 잠금(심장 박동 시각).
CREATE TABLE IF NOT EXISTS provider_terms_detail (
  terms_id INTEGER PRIMARY KEY, restriction TEXT, series_id TEXT, source_ref TEXT, updated_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS bf_job (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, mode TEXT NOT NULL, label TEXT, params_json TEXT NOT NULL, state TEXT NOT NULL,
  created_at BIGINT NOT NULL, created_by TEXT, updated_at BIGINT NOT NULL, finished_at BIGINT, note TEXT);
CREATE INDEX IF NOT EXISTS ix_bf_job_state ON bf_job (state, created_at);
CREATE TABLE IF NOT EXISTS bf_task (
  id INTEGER PRIMARY KEY, job_id TEXT NOT NULL, series_id TEXT NOT NULL, provider_id TEXT NOT NULL, code TEXT, store_kind TEXT NOT NULL,
  frequency TEXT NOT NULL, mode TEXT NOT NULL, target_from TEXT NOT NULL, target_to TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 3,
  state TEXT NOT NULL, cursor_from TEXT, got_from TEXT, got_to TEXT, segments_done INTEGER NOT NULL DEFAULT 0, segments_est INTEGER,
  rows_new INTEGER NOT NULL DEFAULT 0, rows_same INTEGER NOT NULL DEFAULT 0, rows_changed INTEGER NOT NULL DEFAULT 0,
  rows_flagged INTEGER NOT NULL DEFAULT 0, calls INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
  empty_streak INTEGER NOT NULL DEFAULT 0, gaps_open INTEGER, run_id TEXT, error_kind TEXT, last_error TEXT, provider_end TEXT,
  created_at BIGINT NOT NULL, started_at BIGINT, updated_at BIGINT NOT NULL, finished_at BIGINT, last_ok_at BIGINT);
CREATE INDEX IF NOT EXISTS ix_bf_task_job ON bf_task (job_id, state);
CREATE INDEX IF NOT EXISTS ix_bf_task_link ON bf_task (series_id, provider_id, id);
CREATE INDEX IF NOT EXISTS ix_bf_task_state ON bf_task (state, priority, id);
CREATE TABLE IF NOT EXISTS bf_event (
  id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL, job_id TEXT NOT NULL, at BIGINT NOT NULL, kind TEXT NOT NULL,
  seg_from TEXT, seg_to TEXT, n INTEGER, detail TEXT);
CREATE INDEX IF NOT EXISTS ix_bf_event_task ON bf_event (task_id, id);
CREATE TABLE IF NOT EXISTS bf_lock (
  name TEXT PRIMARY KEY, owner TEXT NOT NULL, pid INTEGER, host TEXT, started_at BIGINT NOT NULL, heartbeat_at BIGINT NOT NULL, info TEXT);
