-- NAS MySQL(nuni_stock, 서버 5.6.30) 장기 누적 스키마. MySQL 5.6 호환만 사용한다:
--   JSON 열·WITH(CTE)·윈도우 함수·CHECK·utf8mb4_0900 정렬 사용 금지, 인덱스 키 767바이트 이하(utf8mb4 = 글자당 4바이트).
-- 시각(ts·avail 등)은 OVH와 같은 epoch 초(BIGINT), 날짜는 DATE(KST 거래일).
CREATE TABLE IF NOT EXISTS symbols (
  symbol VARCHAR(20) NOT NULL,
  name VARCHAR(100) NOT NULL,
  kind VARCHAR(16) NOT NULL,
  market VARCHAR(16) NOT NULL,
  listed_date DATE NULL,
  delisted_date DATE NULL,
  origin VARCHAR(16) NOT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (symbol)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS themes (
  theme_id VARCHAR(32) NOT NULL,
  name VARCHAR(200) NOT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (theme_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS theme_membership (
  theme_id VARCHAR(32) NOT NULL,
  symbol VARCHAR(20) NOT NULL,
  valid_from DATE NOT NULL,
  valid_to DATE NULL,
  known_at BIGINT NOT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (theme_id, symbol, valid_from),
  KEY idx_membership_symbol (symbol)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS trading_days (
  date DATE NOT NULL,
  prev_date DATE NULL,
  open_ts BIGINT NOT NULL,
  close_ts BIGINT NOT NULL,
  note VARCHAR(200) NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS bars_1m (
  symbol VARCHAR(20) NOT NULL,
  date DATE NOT NULL,
  m SMALLINT NOT NULL,
  ts BIGINT NOT NULL,
  o INT NOT NULL,
  h INT NOT NULL,
  l INT NOT NULL,
  c INT NOT NULL,
  volume BIGINT NOT NULL,
  value BIGINT NOT NULL,
  avail BIGINT NOT NULL,
  src VARCHAR(32) NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (symbol, date, m),
  KEY idx_bars_date (date, m)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS index_1m (
  date DATE NOT NULL,
  m SMALLINT NOT NULL,
  ts BIGINT NOT NULL,
  value DOUBLE NOT NULL,
  avail BIGINT NOT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (date, m)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS prev_close (
  symbol VARCHAR(20) NOT NULL,
  date DATE NOT NULL,
  close BIGINT NOT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (symbol, date),
  KEY idx_prev_close_date (date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS feed_gaps (
  date DATE NOT NULL,
  symbol VARCHAR(20) NOT NULL DEFAULT '',
  start_m SMALLINT NOT NULL,
  end_m SMALLINT NOT NULL,
  kind VARCHAR(32) NOT NULL,
  note VARCHAR(300) NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (date, symbol, start_m, end_m, kind)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS archive_log (
  date DATE NOT NULL,
  status VARCHAR(16) NOT NULL,
  bars INT NOT NULL,
  index_rows INT NOT NULL,
  gaps INT NOT NULL,
  prev_close INT NOT NULL,
  bars_volume BIGINT NOT NULL,
  bars_close_sum BIGINT NOT NULL,
  attempts INT NOT NULL DEFAULT 1,
  started_at BIGINT NOT NULL,
  finished_at BIGINT NULL,
  hot_purged_at BIGINT NULL,
  message VARCHAR(500) NULL,
  PRIMARY KEY (date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
