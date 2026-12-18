-- 003: 토스 Open API 1분봉 수집(전 종목 장중 보완·과거 백필).
-- toss_state: 종목별 백필 체크포인트(과거 방향 커서). 중단돼도 cursor 부터 이어받는다.
-- bars_1m_ext: 정규장(09:00~15:30) 밖 넥스트레이드(NXT) 프리·애프터마켓 1분봉. 화면·분석에는 쓰지 않고 보관만 한다(hot_retention_days 동안).
CREATE TABLE IF NOT EXISTS toss_state (
  symbol TEXT PRIMARY KEY, cursor TEXT, reached_date TEXT, last_seen_date TEXT, target_from TEXT,
  exhausted INTEGER NOT NULL DEFAULT 0, pages INTEGER NOT NULL DEFAULT 0, errors INTEGER NOT NULL DEFAULT 0,
  cool_until INTEGER NOT NULL DEFAULT 0, last_error TEXT, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS bars_1m_ext (
  symbol TEXT NOT NULL, date TEXT NOT NULL, hhmm TEXT NOT NULL, ts INTEGER NOT NULL,
  o INTEGER NOT NULL, h INTEGER NOT NULL, l INTEGER NOT NULL, c INTEGER NOT NULL, volume INTEGER NOT NULL, src TEXT NOT NULL,
  PRIMARY KEY (symbol, date, hhmm));
CREATE INDEX IF NOT EXISTS bars_1m_ext_date_idx ON bars_1m_ext (date);
