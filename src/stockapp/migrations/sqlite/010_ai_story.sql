-- 010(STOCK-12·13): AI 작업 대기열과 시장 사건·이야기의 화면용 사본. 기존 표는 바꾸지 않고 표만 추가한다.
-- ai_task·ai_task_attempt: 누니맥 연동 프로그램이 가져가는 대기열과 시도 기록(운영 DB 에만). claim_hash 는 1회용 토큰의 해시.
-- st_*: NAS md_event·md_ai_result·md_story 등과 열이 같다. synced_hash = NAS 에 옮겨 확인한 행 해시(다르면 아직 옮기지 않은 행).
CREATE TABLE IF NOT EXISTS ai_task (
  task_id INTEGER PRIMARY KEY, kind TEXT NOT NULL, mode TEXT NOT NULL, state TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 5, dedupe_key TEXT NOT NULL,
  params_json TEXT NOT NULL, message TEXT NOT NULL, prompt_ver TEXT NOT NULL, origin TEXT NOT NULL, created_by TEXT, created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL,
  not_before BIGINT NOT NULL DEFAULT 0, expires_at BIGINT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL,
  lease_until BIGINT, claim_hash TEXT, client_id TEXT, finished_at BIGINT, error_kind TEXT, result_id TEXT);
CREATE INDEX IF NOT EXISTS ix_ai_task_state ON ai_task (state, priority, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS ux_ai_task_active ON ai_task (dedupe_key) WHERE state IN ('queued', 'running');
CREATE TABLE IF NOT EXISTS ai_task_attempt (
  task_id BIGINT NOT NULL, attempt_no INTEGER NOT NULL, client_id TEXT, claimed_at BIGINT NOT NULL, finished_at BIGINT, outcome TEXT, error_kind TEXT, latency_s INTEGER,
  PRIMARY KEY (task_id, attempt_no));
CREATE INDEX IF NOT EXISTS ix_ai_attempt_at ON ai_task_attempt (claimed_at);
CREATE TABLE IF NOT EXISTS st_event (
  event_id TEXT NOT NULL, title TEXT NOT NULL, title_key TEXT NOT NULL, category TEXT NOT NULL, countries TEXT NOT NULL, importance INTEGER NOT NULL, status TEXT NOT NULL, occurred_date TEXT NOT NULL, occurred_time TEXT, tz TEXT, occurred_at BIGINT, published_at BIGINT, published_basis TEXT NOT NULL, facts TEXT NOT NULL, background TEXT, market_link TEXT, interpretation TEXT, uncertain TEXT, aftermath TEXT, evidence_level TEXT NOT NULL, review_state TEXT NOT NULL, researched_at BIGINT NOT NULL, result_id TEXT, created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL, row_hash TEXT NOT NULL, synced_hash TEXT,
  PRIMARY KEY (event_id));
CREATE INDEX IF NOT EXISTS ix_st_event_date ON st_event (occurred_date);
CREATE INDEX IF NOT EXISTS ix_st_event_cat ON st_event (category, occurred_date);
CREATE TABLE IF NOT EXISTS st_event_source (
  event_id TEXT NOT NULL, url_hash TEXT NOT NULL, url TEXT NOT NULL, title TEXT, publisher TEXT, published_date TEXT, source_rank INTEGER NOT NULL, check_state TEXT NOT NULL, checked_at BIGINT, updated_at BIGINT NOT NULL, row_hash TEXT NOT NULL, synced_hash TEXT,
  PRIMARY KEY (event_id, url_hash));
CREATE TABLE IF NOT EXISTS st_event_date (
  event_id TEXT NOT NULL, ref_date TEXT NOT NULL, relation TEXT NOT NULL, updated_at BIGINT NOT NULL, row_hash TEXT NOT NULL, synced_hash TEXT,
  PRIMARY KEY (event_id, ref_date, relation));
CREATE INDEX IF NOT EXISTS ix_st_event_date_ref ON st_event_date (ref_date);
CREATE TABLE IF NOT EXISTS st_event_market (
  event_id TEXT NOT NULL, market TEXT NOT NULL, updated_at BIGINT NOT NULL, row_hash TEXT NOT NULL, synced_hash TEXT,
  PRIMARY KEY (event_id, market));
CREATE INDEX IF NOT EXISTS ix_st_event_market_mk ON st_event_market (market);
CREATE TABLE IF NOT EXISTS st_ai_result (
  result_id TEXT NOT NULL, task_id BIGINT, kind TEXT NOT NULL, dedupe_key TEXT NOT NULL, date_from TEXT, date_to TEXT, scope TEXT NOT NULL, state TEXT NOT NULL, event_ids TEXT NOT NULL, payload TEXT NOT NULL, dropped INTEGER NOT NULL, agent TEXT, prompt_ver TEXT NOT NULL, created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL, row_hash TEXT NOT NULL, synced_hash TEXT,
  PRIMARY KEY (result_id));
CREATE INDEX IF NOT EXISTS ix_st_ai_result_kind ON st_ai_result (kind, date_from);
CREATE TABLE IF NOT EXISTS st_story (
  story_id TEXT NOT NULL, story_date TEXT NOT NULL, phase TEXT NOT NULL, as_of BIGINT NOT NULL, version INTEGER NOT NULL, origin TEXT NOT NULL, title TEXT NOT NULL, input_hash TEXT NOT NULL, data_version TEXT, event_ids TEXT NOT NULL, ai_result_id TEXT, payload TEXT NOT NULL, created_at BIGINT NOT NULL, created_by TEXT, updated_at BIGINT NOT NULL, row_hash TEXT NOT NULL, synced_hash TEXT,
  PRIMARY KEY (story_id));
CREATE INDEX IF NOT EXISTS ix_st_story_date ON st_story (story_date, phase);
