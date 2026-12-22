-- STOCK-12·13 시장 사건·AI 조사 결과·시장 이야기 장기 보관. 적용은 001·002 와 같이 `stockapp nas-md apply --yes` 로만. 추가만 한다.
-- 원본은 여기(NAS)이고 OVH 운영 DB 의 st_* 표는 화면용 사본이다. 옮기기는 `stockapp market-story sync --yes`.

-- 시장 사건. 사실(facts)과 해석(interpretation)·사후 전개(aftermath)는 다른 열이다
CREATE TABLE IF NOT EXISTS md_event (
  event_id VARCHAR(40) NOT NULL,
  title VARCHAR(300) NOT NULL,
  title_key VARCHAR(191) NOT NULL,
  category VARCHAR(24) NOT NULL,
  countries VARCHAR(64) NOT NULL,
  importance TINYINT NOT NULL,
  status VARCHAR(16) NOT NULL,
  occurred_date DATE NOT NULL,
  occurred_time VARCHAR(5) NULL,
  tz VARCHAR(48) NULL,
  occurred_at BIGINT NULL,
  published_at BIGINT NULL,
  published_basis VARCHAR(16) NOT NULL,
  facts TEXT NOT NULL,
  background TEXT NULL,
  market_link TEXT NULL,
  interpretation TEXT NULL,
  uncertain TEXT NULL,
  aftermath TEXT NULL,
  evidence_level VARCHAR(16) NOT NULL,
  review_state VARCHAR(16) NOT NULL,
  researched_at BIGINT NOT NULL,
  result_id VARCHAR(40) NULL,
  created_at BIGINT NOT NULL,
  updated_at BIGINT NOT NULL,
  row_hash VARCHAR(40) NOT NULL,
  PRIMARY KEY (event_id),
  KEY idx_md_event_date (occurred_date),
  KEY idx_md_event_cat (category, occurred_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 사건별 출처(기사 전문은 저장하지 않고 제목·기관·주소만). check_state 는 주소를 실제로 열어 본 결과
CREATE TABLE IF NOT EXISTS md_event_source (
  event_id VARCHAR(40) NOT NULL,
  url_hash VARCHAR(40) NOT NULL,
  url VARCHAR(1000) NOT NULL,
  title VARCHAR(300) NULL,
  publisher VARCHAR(150) NULL,
  published_date DATE NULL,
  source_rank TINYINT NOT NULL,
  check_state VARCHAR(16) NOT NULL,
  checked_at BIGINT NULL,
  updated_at BIGINT NOT NULL,
  row_hash VARCHAR(40) NOT NULL,
  PRIMARY KEY (event_id, url_hash)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 사건과 날짜의 연결(occurred 발생일 · researched 그 날짜 조사에서 나온 사건)
CREATE TABLE IF NOT EXISTS md_event_date (
  event_id VARCHAR(40) NOT NULL,
  ref_date DATE NOT NULL,
  relation VARCHAR(16) NOT NULL,
  updated_at BIGINT NOT NULL,
  row_hash VARCHAR(40) NOT NULL,
  PRIMARY KEY (event_id, ref_date, relation),
  KEY idx_md_event_date_ref (ref_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 사건과 시장의 연결
CREATE TABLE IF NOT EXISTS md_event_market (
  event_id VARCHAR(40) NOT NULL,
  market VARCHAR(24) NOT NULL,
  updated_at BIGINT NOT NULL,
  row_hash VARCHAR(40) NOT NULL,
  PRIMARY KEY (event_id, market),
  KEY idx_md_event_market_mk (market)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- AI 조사·해설 결과 원본(검증을 통과한 JSON). 다시 조사해도 이전 결과는 남는다
CREATE TABLE IF NOT EXISTS md_ai_result (
  result_id VARCHAR(40) NOT NULL,
  task_id BIGINT NULL,
  kind VARCHAR(24) NOT NULL,
  dedupe_key VARCHAR(40) NOT NULL,
  date_from DATE NULL,
  date_to DATE NULL,
  scope TEXT NOT NULL,
  state VARCHAR(16) NOT NULL,
  event_ids TEXT NOT NULL,
  payload MEDIUMTEXT NOT NULL,
  dropped INT NOT NULL,
  agent VARCHAR(64) NULL,
  prompt_ver VARCHAR(24) NOT NULL,
  created_at BIGINT NOT NULL,
  updated_at BIGINT NOT NULL,
  row_hash VARCHAR(40) NOT NULL,
  PRIMARY KEY (result_id),
  KEY idx_md_ai_result_kind (kind, date_from)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 시장 이야기 버전. 같은 날짜를 다시 만들면 새 버전으로 쌓고 덮어쓰지 않는다
CREATE TABLE IF NOT EXISTS md_story (
  story_id VARCHAR(40) NOT NULL,
  story_date DATE NOT NULL,
  phase VARCHAR(16) NOT NULL,
  as_of BIGINT NOT NULL,
  version INT NOT NULL,
  origin VARCHAR(16) NOT NULL,
  title VARCHAR(300) NOT NULL,
  input_hash VARCHAR(40) NOT NULL,
  data_version VARCHAR(40) NULL,
  event_ids TEXT NOT NULL,
  ai_result_id VARCHAR(40) NULL,
  payload MEDIUMTEXT NOT NULL,
  created_at BIGINT NOT NULL,
  created_by VARCHAR(64) NULL,
  updated_at BIGINT NOT NULL,
  row_hash VARCHAR(40) NOT NULL,
  PRIMARY KEY (story_id),
  KEY idx_md_story_date (story_date, phase)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
