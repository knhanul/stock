-- @foreign_keys_off
-- 002: 실시세(live) 모드 허용. symbols.origin 을 'synthetic'|'live' 로 넓히고, 분봉 공급원(src)·배치 실행 이력(job_runs)을 추가한다.
-- SQLite는 CHECK 제약을 바꿀 수 없어 표를 다시 만든다(외래키 검사를 끈 상태에서 같은 트랜잭션으로, 끝에 foreign_key_check).
CREATE TABLE symbols_new (
  symbol TEXT PRIMARY KEY, name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('stock','etf','preferred','spac','unclassified')),
  market TEXT NOT NULL, listed_date TEXT NOT NULL, delisted_date TEXT, origin TEXT NOT NULL CHECK (origin IN ('synthetic','live')));
INSERT INTO symbols_new SELECT symbol, name, kind, market, listed_date, delisted_date, origin FROM symbols;
DROP TABLE symbols;
ALTER TABLE symbols_new RENAME TO symbols;
ALTER TABLE bars_1m ADD COLUMN src TEXT;
CREATE INDEX IF NOT EXISTS feed_gaps_date_idx ON feed_gaps (date);
CREATE TABLE IF NOT EXISTS job_runs (
  run_id INTEGER PRIMARY KEY, job TEXT NOT NULL, triggered_by TEXT NOT NULL, started_at INTEGER NOT NULL, finished_at INTEGER,
  status TEXT NOT NULL, detail TEXT);
CREATE INDEX IF NOT EXISTS job_runs_job_idx ON job_runs (job, started_at);
