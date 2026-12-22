-- STOCK-10 분석 특징값. 적용은 001 과 같이 `stockapp nas-md apply --yes` 로만. 원본 표는 바꾸지 않는다(추가만).
-- 분석 기준일·모드별로 복제하지 않는다: 한 행 = 지표·공급처·관측일이고, avail_at(알 수 있게 된 시각)으로 어느 기준시각·모드에서도 고른다.
-- 원본에서 다시 계산할 수 있는 자료다(백업 불필요). 계산식은 docs/stock-integration/design/11-MARKET-ANALYSIS.md

-- 지표별 하루 특징값. r1·r5·r20 = 1·5·20관측 변화(가격 %, 금리 bp, 수급 누적 원값), z_* = 직전 250관측 중앙값·MAD 표준화
CREATE TABLE IF NOT EXISTS md_feature_daily (
  series_id VARCHAR(64) NOT NULL,
  provider_id VARCHAR(32) NOT NULL,
  calc_ver VARCHAR(16) NOT NULL,
  obs_date DATE NOT NULL,
  value DOUBLE NULL,
  avail_at BIGINT NULL,
  r1 DOUBLE NULL,
  r5 DOUBLE NULL,
  r20 DOUBLE NULL,
  vol20 DOUBLE NULL,
  disp20 DOUBLE NULL,
  z_r1 DOUBLE NULL,
  z_r5 DOUBLE NULL,
  z_r20 DOUBLE NULL,
  z_vol20 DOUBLE NULL,
  z_disp20 DOUBLE NULL,
  vr20 DOUBLE NULL,
  src_revision INT NOT NULL DEFAULT 0,
  src_state VARCHAR(16) NOT NULL,
  built_at BIGINT NOT NULL,
  PRIMARY KEY (series_id, provider_id, calc_ver, obs_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 계산 상태: 원본이 바뀌었는지(행 수·마지막 갱신 시각) 비교해 영향 받는 기간만 다시 계산한다
CREATE TABLE IF NOT EXISTS md_feature_state (
  series_id VARCHAR(64) NOT NULL,
  provider_id VARCHAR(32) NOT NULL,
  calc_ver VARCHAR(16) NOT NULL,
  kind VARCHAR(8) NOT NULL,
  src_rows INT NOT NULL,
  src_updated_at BIGINT NOT NULL,
  first_date DATE NULL,
  last_date DATE NULL,
  n_rows INT NOT NULL,
  build_no INT NOT NULL,
  built_at BIGINT NOT NULL,
  PRIMARY KEY (series_id, provider_id, calc_ver)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
