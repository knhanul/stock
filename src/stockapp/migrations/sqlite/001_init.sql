-- 이야기가 있는 스톡 제품 DB (SQLite, 합성). 시각: epoch 초(정수, UTC 기준), 화면에서 KST로 표시.
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS symbols (
  symbol TEXT PRIMARY KEY, name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('stock','etf','preferred','spac','unclassified')),
  market TEXT NOT NULL, listed_date TEXT NOT NULL, delisted_date TEXT, origin TEXT NOT NULL CHECK (origin='synthetic'));
CREATE TABLE IF NOT EXISTS themes (theme_id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS theme_membership (
  theme_id TEXT NOT NULL REFERENCES themes(theme_id), symbol TEXT NOT NULL REFERENCES symbols(symbol),
  valid_from TEXT NOT NULL, valid_to TEXT, known_at INTEGER NOT NULL,
  PRIMARY KEY (theme_id, symbol, valid_from));
CREATE TABLE IF NOT EXISTS trading_days (date TEXT PRIMARY KEY, prev_date TEXT, open_ts INTEGER NOT NULL, close_ts INTEGER NOT NULL, note TEXT);
CREATE TABLE IF NOT EXISTS bars_1m (
  symbol TEXT NOT NULL, date TEXT NOT NULL, m INTEGER NOT NULL, ts INTEGER NOT NULL,
  o INTEGER NOT NULL, h INTEGER NOT NULL, l INTEGER NOT NULL, c INTEGER NOT NULL,
  volume INTEGER NOT NULL, value INTEGER NOT NULL, avail INTEGER NOT NULL,
  PRIMARY KEY (symbol, date, m));
CREATE INDEX IF NOT EXISTS bars_date_idx ON bars_1m (date, m);
CREATE TABLE IF NOT EXISTS prev_close (symbol TEXT NOT NULL, date TEXT NOT NULL, close INTEGER NOT NULL, PRIMARY KEY (symbol, date));
CREATE TABLE IF NOT EXISTS index_1m (date TEXT NOT NULL, m INTEGER NOT NULL, ts INTEGER NOT NULL, value REAL NOT NULL, avail INTEGER NOT NULL, PRIMARY KEY (date, m));
CREATE TABLE IF NOT EXISTS feed_gaps (date TEXT NOT NULL, symbol TEXT, start_m INTEGER NOT NULL, end_m INTEGER NOT NULL, kind TEXT NOT NULL, note TEXT);
CREATE TABLE IF NOT EXISTS candidate_snapshots (
  snap_id INTEGER PRIMARY KEY, date TEXT NOT NULL, as_of INTEGER NOT NULL, filter_hash TEXT NOT NULL, data_version TEXT NOT NULL,
  payload TEXT NOT NULL, payload_hash TEXT NOT NULL, created_at INTEGER NOT NULL, UNIQUE (date, as_of, filter_hash, data_version));
CREATE TABLE IF NOT EXISTS strategies (strategy_id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS strategy_versions (
  strategy_id TEXT NOT NULL REFERENCES strategies(strategy_id), version INTEGER NOT NULL, spec TEXT NOT NULL, spec_hash TEXT NOT NULL,
  parent_version INTEGER, note TEXT, status TEXT NOT NULL, analysis TEXT NOT NULL, created_at INTEGER NOT NULL,
  PRIMARY KEY (strategy_id, version));
CREATE TABLE IF NOT EXISTS watchlist (
  watch_id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, strategy_id TEXT NOT NULL, version INTEGER NOT NULL, date TEXT NOT NULL,
  created_at INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS alerts (
  alert_key TEXT PRIMARY KEY, watch_id INTEGER NOT NULL, ts INTEGER NOT NULL, state TEXT NOT NULL, message TEXT NOT NULL,
  channel TEXT NOT NULL, delivered INTEGER NOT NULL, suppressed_repeats INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS experiments (exp_id INTEGER PRIMARY KEY, created_at INTEGER NOT NULL, params TEXT NOT NULL, result TEXT NOT NULL, result_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS batch_runs (run_id INTEGER PRIMARY KEY, created_at INTEGER NOT NULL, params TEXT NOT NULL, result TEXT NOT NULL, result_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recorded_signals (
  rec_id TEXT NOT NULL, date TEXT NOT NULL, seq INTEGER NOT NULL, ts INTEGER NOT NULL, symbol TEXT NOT NULL, strategy_id TEXT NOT NULL,
  version INTEGER NOT NULL, state TEXT NOT NULL, evidence_hash TEXT NOT NULL, PRIMARY KEY (rec_id, seq));
CREATE TABLE IF NOT EXISTS ai_logs (id INTEGER PRIMARY KEY, created_at INTEGER NOT NULL, kind TEXT NOT NULL, verdict TEXT NOT NULL, reason TEXT, request TEXT NOT NULL, response TEXT);
CREATE TABLE IF NOT EXISTS ops_log (id INTEGER PRIMARY KEY, created_at INTEGER NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
