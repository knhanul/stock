-- STOCK-04 NAS 통합 금융데이터(md_*) 기본 표. 대상: NAS MySQL 5.6.30 nuni_stock(기존 20개 표와 같은 DB, 이름 앞에 md_).
-- 이 폴더(migrations/nas_md)는 기존 이관(archive-nas·tossdeep)이 자동 적용하는 migrations/mysql 과 분리돼 있다.
-- 적용은 운영자가 명시적으로 실행하는 `stockapp nas-md apply --yes` 로만 한다(웹 시작·이관 작업은 적용하지 않음).
-- MySQL 5.6 호환만: 네이티브 문서형 열·WITH·윈도우 함수·CHECK·utf8mb4_0900 정렬 금지, 키 한 열 767바이트 이하(utf8mb4 VARCHAR(191) 이하).
-- 모든 문장은 CREATE TABLE IF NOT EXISTS(추가만, 반복 실행 안전). DDL 은 자동 커밋되므로 중간 실패 시 다시 실행하면 남은 표만 만든다.
-- 시각은 epoch 초(UTC, BIGINT), 날짜는 DATE(시장 현지 거래일·통계 기준일), 값은 DOUBLE(NULL 허용, 0 으로 채우지 않음).

-- 공급처 기준정보(인증정보 없음. 원본 정의는 코드 provider_registry, 이용조건 원본은 OVH 운영 DB provider_terms)
CREATE TABLE IF NOT EXISTS md_provider (
  provider_id VARCHAR(32) NOT NULL,
  name_ko VARCHAR(100) NOT NULL,
  kind VARCHAR(32) NOT NULL,
  description VARCHAR(500) NULL,
  active TINYINT NOT NULL DEFAULT 1,
  terms_ref VARCHAR(200) NULL,
  created_at BIGINT NOT NULL,
  updated_at BIGINT NOT NULL,
  PRIMARY KEY (provider_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 금융상품·지표 마스터(표준 데이터 ID 는 공급처가 바뀌어도 유지)
CREATE TABLE IF NOT EXISTS md_series (
  series_id VARCHAR(64) NOT NULL,
  name_ko VARCHAR(100) NOT NULL,
  name_en VARCHAR(150) NULL,
  description VARCHAR(500) NULL,
  category VARCHAR(16) NOT NULL,
  country VARCHAR(8) NULL,
  market VARCHAR(32) NULL,
  currency VARCHAR(8) NULL,
  unit VARCHAR(64) NULL,
  unit_multiplier DOUBLE NULL,
  frequency VARCHAR(4) NOT NULL,
  tz VARCHAR(48) NULL,
  calendar_id VARCHAR(16) NULL,
  price_type VARCHAR(100) NULL,
  instrument VARCHAR(16) NULL,
  store_kind VARCHAR(16) NOT NULL,
  negative_allowed TINYINT NOT NULL DEFAULT 0,
  active TINYINT NOT NULL DEFAULT 1,
  purpose VARCHAR(300) NULL,
  priority TINYINT NOT NULL DEFAULT 2,
  recollectable VARCHAR(16) NOT NULL DEFAULT 'unknown',
  note VARCHAR(500) NULL,
  meta TEXT NULL,
  created_at BIGINT NOT NULL,
  updated_at BIGINT NOT NULL,
  PRIMARY KEY (series_id),
  KEY idx_md_series_cat (category, priority)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 표준 데이터 ↔ 공급처 코드(적용 기간별). 확인 안 된 코드는 NULL + verify_status='미확인'
CREATE TABLE IF NOT EXISTS md_series_source (
  series_id VARCHAR(64) NOT NULL,
  provider_id VARCHAR(32) NOT NULL,
  valid_from DATE NOT NULL,
  valid_to DATE NULL,
  provider_code VARCHAR(64) NULL,
  table_code VARCHAR(64) NULL,
  item_code VARCHAR(64) NULL,
  api_id VARCHAR(128) NULL,
  priority TINYINT NOT NULL DEFAULT 1,
  source_unit VARCHAR(64) NULL,
  granularity VARCHAR(16) NULL,
  supply_status VARCHAR(32) NOT NULL,
  verify_status VARCHAR(32) NOT NULL,
  registry_ref VARCHAR(64) NULL,
  basis VARCHAR(500) NULL,
  updated_at BIGINT NOT NULL,
  PRIMARY KEY (series_id, provider_id, valid_from),
  KEY idx_md_source_code (provider_id, provider_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 시장별 달력. 행이 없거나 is_open 이 NULL 이면 미확인(휴장으로 보지 않음). open_at·close_at 은 서머타임 반영한 UTC epoch
CREATE TABLE IF NOT EXISTS md_market_calendar (
  market_id VARCHAR(16) NOT NULL,
  trade_date DATE NOT NULL,
  is_open TINYINT NULL,
  open_local VARCHAR(5) NULL,
  close_local VARCHAR(5) NULL,
  open_at BIGINT NULL,
  close_at BIGINT NULL,
  early_close TINYINT NOT NULL DEFAULT 0,
  holiday_reason VARCHAR(200) NULL,
  tz VARCHAR(48) NOT NULL,
  source VARCHAR(100) NULL,
  verify_status VARCHAR(16) NOT NULL,
  updated_at BIGINT NOT NULL,
  PRIMARY KEY (market_id, trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 일별 시세(지수·원자재·환율 종가 등). 공급처별로 따로 둔다. 값이 바뀌면 md_value_revision 에 이전 값
CREATE TABLE IF NOT EXISTS md_daily (
  series_id VARCHAR(64) NOT NULL,
  provider_id VARCHAR(32) NOT NULL,
  trade_date DATE NOT NULL,
  adjust VARCHAR(16) NOT NULL,
  o DOUBLE NULL,
  h DOUBLE NULL,
  l DOUBLE NULL,
  c DOUBLE NULL,
  volume DOUBLE NULL,
  source_basis VARCHAR(100) NULL,
  quality VARCHAR(16) NOT NULL,
  is_final TINYINT NOT NULL DEFAULT 1,
  avail_at BIGINT NULL,
  fetched_at BIGINT NOT NULL,
  updated_at BIGINT NOT NULL,
  revision INT NOT NULL DEFAULT 0,
  row_hash VARCHAR(40) NOT NULL,
  run_id VARCHAR(40) NULL,
  PRIMARY KEY (series_id, provider_id, trade_date, adjust),
  KEY idx_md_daily_date (trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 단일 관측값(금리·단일 환율·변동성 지표 등)
CREATE TABLE IF NOT EXISTS md_observation (
  series_id VARCHAR(64) NOT NULL,
  provider_id VARCHAR(32) NOT NULL,
  obs_date DATE NOT NULL,
  value DOUBLE NULL,
  unit VARCHAR(64) NULL,
  quality VARCHAR(16) NOT NULL,
  avail_at BIGINT NULL,
  fetched_at BIGINT NOT NULL,
  updated_at BIGINT NOT NULL,
  revision INT NOT NULL DEFAULT 0,
  row_hash VARCHAR(40) NOT NULL,
  run_id VARCHAR(40) NULL,
  PRIMARY KEY (series_id, provider_id, obs_date),
  KEY idx_md_obs_date (obs_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 경제통계 발표판. 같은 기준기간의 발표판마다 한 행(realtime_start = 이 값이 최신 발표값이 된 날, ALFRED 와 같은 뜻)
CREATE TABLE IF NOT EXISTS md_economic (
  series_id VARCHAR(64) NOT NULL,
  provider_id VARCHAR(32) NOT NULL,
  period_start DATE NOT NULL,
  realtime_start DATE NOT NULL,
  realtime_end DATE NULL,
  period_end DATE NULL,
  period_label VARCHAR(16) NULL,
  value DOUBLE NULL,
  is_first_release TINYINT NOT NULL DEFAULT 0,
  vintage_seq INT NOT NULL DEFAULT 1,
  vintage_id VARCHAR(64) NULL,
  release_date DATE NULL,
  release_at BIGINT NULL,
  release_time_basis VARCHAR(16) NOT NULL,
  seasonal_adj VARCHAR(16) NULL,
  avail_at BIGINT NULL,
  source_vintage VARCHAR(16) NOT NULL,
  fetched_at BIGINT NOT NULL,
  updated_at BIGINT NOT NULL,
  revision INT NOT NULL DEFAULT 0,
  row_hash VARCHAR(40) NOT NULL,
  run_id VARCHAR(40) NULL,
  PRIMARY KEY (series_id, provider_id, period_start, realtime_start),
  KEY idx_md_eco_rt (series_id, realtime_start)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 값 변경 이력(md_daily·md_observation·md_economic 공통). old_values 는 열 이름=값 목록(TEXT, 앱이 검증)
CREATE TABLE IF NOT EXISTS md_value_revision (
  target VARCHAR(16) NOT NULL,
  series_id VARCHAR(64) NOT NULL,
  provider_id VARCHAR(32) NOT NULL,
  ref_date DATE NOT NULL,
  sub_key VARCHAR(16) NOT NULL,
  revision INT NOT NULL,
  old_values TEXT NOT NULL,
  old_hash VARCHAR(40) NOT NULL,
  changed_at BIGINT NOT NULL,
  run_id VARCHAR(40) NULL,
  PRIMARY KEY (target, series_id, provider_id, ref_date, sub_key, revision)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 수집 작업 실행(이어받기: 같은 작업 키의 미완료 실행을 cursor 부터)
CREATE TABLE IF NOT EXISTS md_collection (
  run_id VARCHAR(40) NOT NULL,
  job_kind VARCHAR(16) NOT NULL,
  provider_id VARCHAR(32) NOT NULL,
  series_id VARCHAR(64) NOT NULL,
  target_from DATE NULL,
  target_to DATE NULL,
  started_at BIGINT NOT NULL,
  finished_at BIGINT NULL,
  n_ok INT NOT NULL DEFAULT 0,
  n_fail INT NOT NULL DEFAULT 0,
  n_dup INT NOT NULL DEFAULT 0,
  n_changed INT NOT NULL DEFAULT 0,
  cursor_pos VARCHAR(64) NULL,
  error_summary VARCHAR(500) NULL,
  state VARCHAR(16) NOT NULL,
  updated_at BIGINT NOT NULL,
  PRIMARY KEY (run_id),
  KEY idx_md_coll_job (provider_id, series_id, job_kind, state),
  KEY idx_md_coll_started (started_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 누락 구간(휴장일·발표 주기와 구분). gap_kind: missing·calendar_unknown·provider_absent
CREATE TABLE IF NOT EXISTS md_gap (
  series_id VARCHAR(64) NOT NULL,
  provider_id VARCHAR(32) NOT NULL,
  gap_from DATE NOT NULL,
  gap_kind VARCHAR(24) NOT NULL,
  gap_to DATE NOT NULL,
  detected_at BIGINT NOT NULL,
  recollectable VARCHAR(16) NOT NULL,
  attempts INT NOT NULL DEFAULT 0,
  last_attempt_at BIGINT NULL,
  state VARCHAR(16) NOT NULL,
  reason VARCHAR(300) NULL,
  updated_at BIGINT NOT NULL,
  PRIMARY KEY (series_id, provider_id, gap_from, gap_kind),
  KEY idx_md_gap_state (state)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 데이터 저장 위치·보유 현황(기존 대용량 표도 복제 없이 등록). 같은 자료가 여러 곳에 있을 수 있어 합산하지 않는다
CREATE TABLE IF NOT EXISTS md_storage_catalog (
  dataset_key VARCHAR(96) NOT NULL,
  store_kind VARCHAR(16) NOT NULL,
  location VARCHAR(128) NOT NULL,
  category VARCHAR(32) NOT NULL,
  description VARCHAR(300) NULL,
  is_origin TINYINT NOT NULL DEFAULT 0,
  is_temp TINYINT NOT NULL DEFAULT 0,
  is_cache TINYINT NOT NULL DEFAULT 0,
  first_date DATE NULL,
  last_date DATE NULL,
  row_count BIGINT NULL,
  count_method VARCHAR(16) NOT NULL,
  bytes BIGINT NULL,
  checked_at BIGINT NULL,
  holding_state VARCHAR(24) NOT NULL,
  recollectable VARCHAR(16) NOT NULL,
  used_by VARCHAR(300) NULL,
  purpose VARCHAR(300) NULL,
  note VARCHAR(500) NULL,
  updated_at BIGINT NOT NULL,
  PRIMARY KEY (dataset_key, store_kind, location)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 보관정책. policy_kind: current(지금 실제 동작) · recommended(STOCK-04 권장안, 미적용). 자동 삭제 기본 0
CREATE TABLE IF NOT EXISTS md_retention (
  dataset_key VARCHAR(96) NOT NULL,
  policy_kind VARCHAR(16) NOT NULL,
  category VARCHAR(32) NOT NULL,
  local_rule VARCHAR(100) NULL,
  nas_rule VARCHAR(100) NULL,
  temp_max_bytes BIGINT NULL,
  cache_range VARCHAR(100) NULL,
  needs_nas_transfer TINYINT NOT NULL DEFAULT 0,
  needs_verify TINYINT NOT NULL DEFAULT 1,
  recollectable VARCHAR(16) NOT NULL,
  auto_delete TINYINT NOT NULL DEFAULT 0,
  apply_state VARCHAR(24) NOT NULL,
  basis VARCHAR(300) NULL,
  changed_at BIGINT NOT NULL,
  PRIMARY KEY (dataset_key, policy_kind)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
