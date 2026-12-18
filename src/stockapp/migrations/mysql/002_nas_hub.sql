-- NAS를 원본 저장소로: 토스 분봉·체결강도·추세 기록을 날짜 단위로 쌓는다(MySQL 5.6 호환, 키 767바이트 이하).
-- 분석은 (symbol, date) 로 많이 읽으므로 보조 인덱스를 둔다. 시각은 OVH와 같은 값(t·m = 그날 분, at·avail = epoch 초).
CREATE TABLE IF NOT EXISTS toss_bars_1m (
  date DATE NOT NULL,
  symbol VARCHAR(20) NOT NULL,
  t SMALLINT NOT NULL,
  o INT NOT NULL,
  h INT NOT NULL,
  l INT NOT NULL,
  c INT NOT NULL,
  volume BIGINT NOT NULL,
  value BIGINT NOT NULL,
  session VARCHAR(8) NOT NULL,
  avail BIGINT NOT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (date, symbol, t),
  KEY idx_toss1m_symbol (symbol, date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS toss_bars_5m (
  date DATE NOT NULL,
  symbol VARCHAR(20) NOT NULL,
  t SMALLINT NOT NULL,
  o INT NOT NULL,
  h INT NOT NULL,
  l INT NOT NULL,
  c INT NOT NULL,
  volume BIGINT NOT NULL,
  value BIGINT NOT NULL,
  bars SMALLINT NOT NULL,
  session VARCHAR(8) NOT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (date, symbol, t),
  KEY idx_toss5m_symbol (symbol, date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS trade_side_1m (
  date DATE NOT NULL,
  symbol VARCHAR(20) NOT NULL,
  m SMALLINT NOT NULL,
  buy_vol BIGINT NOT NULL,
  sell_vol BIGINT NOT NULL,
  buy_cnt INT NOT NULL,
  sell_cnt INT NOT NULL,
  buy_value BIGINT NOT NULL,
  sell_value BIGINT NOT NULL,
  strength DOUBLE NULL,
  strength_sec INT NULL,
  complete TINYINT NOT NULL,
  avail BIGINT NOT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (date, symbol, m),
  KEY idx_side_symbol (symbol, date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS trend_market (
  date DATE NOT NULL,
  at BIGINT NOT NULL,
  state VARCHAR(16) NOT NULL,
  raw VARCHAR(16) NOT NULL,
  up30 DOUBLE NULL,
  above_vwap DOUBLE NULL,
  near_high DOUBLE NULL,
  mkt_ret30 DOUBLE NULL,
  n_liquid INT NOT NULL,
  n_symbols INT NOT NULL,
  bars_asof INT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (date, at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS trend_theme (
  date DATE NOT NULL,
  at BIGINT NOT NULL,
  theme_id VARCHAR(32) NOT NULL,
  n INT NOT NULL,
  ret30 DOUBLE NULL,
  avg2 DOUBLE NULL,
  up30 DOUBLE NULL,
  above_vwap DOUBLE NULL,
  value30 BIGINT NULL,
  `rank` INT NOT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (date, at, theme_id),
  KEY idx_trend_theme (theme_id, date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS archive_table_log (
  date DATE NOT NULL,
  tbl VARCHAR(32) NOT NULL,
  status VARCHAR(16) NOT NULL,
  rows_n BIGINT NOT NULL,
  sum_a BIGINT NOT NULL,
  sum_b BIGINT NOT NULL,
  attempts INT NOT NULL,
  finished_at BIGINT NOT NULL,
  hot_purged_at BIGINT NULL,
  message VARCHAR(500) NULL,
  PRIMARY KEY (date, tbl)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
