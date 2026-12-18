-- 3년 과거 자료(2026-12-18): 토스 일봉·지수 1분봉·추세 기록 재계산. MySQL 5.6 호환, 키 767바이트 이하.
-- 토스 1분봉(toss_bars_1m)은 002 의 표에 그대로 쌓고, 월 단위 파티션 전환은 별도 명령(stockapp nas-partition)으로 한 번 한다.

-- 토스 일봉(수정주가 아님, 분봉과 같은 원가격). prev_c = 바로 앞 거래일 종가(전일 종가).
CREATE TABLE IF NOT EXISTS toss_bars_1d (
  symbol VARCHAR(20) NOT NULL,
  date DATE NOT NULL,
  o INT NOT NULL,
  h INT NOT NULL,
  l INT NOT NULL,
  c INT NOT NULL,
  volume BIGINT NOT NULL,
  prev_c INT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (symbol, date),
  KEY idx_toss1d_date (date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 토스 지수 1분봉(KOSPI·KOSDAQ). t = 봉 끝 시각(그날 0시부터 분), 종목 분봉과 같은 해석.
CREATE TABLE IF NOT EXISTS toss_index_1m (
  date DATE NOT NULL,
  code VARCHAR(16) NOT NULL,
  t SMALLINT NOT NULL,
  o DOUBLE NOT NULL,
  h DOUBLE NOT NULL,
  l DOUBLE NOT NULL,
  c DOUBLE NOT NULL,
  volume BIGINT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (date, code, t)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 추세 기록 재계산(과거 1분봉으로 다시 만든 시장 국면·테마 순위). 실시간 기록(trend_market·trend_theme)과 섞지 않는다.
-- params: 계산 조건(지연 0분, 1분 간격, 테마 구성은 계산 시점 기준 등).
CREATE TABLE IF NOT EXISTS trend_market_hist (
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
  params VARCHAR(64) NOT NULL,
  archived_at BIGINT NOT NULL,
  PRIMARY KEY (date, at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS trend_theme_hist (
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
  KEY idx_trend_theme_hist (theme_id, date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
