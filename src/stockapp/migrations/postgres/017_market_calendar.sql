-- 017(EVENT-01·03): 시장 일정 개정판과 지수 하루 요약. 추가만 한다.
-- mc_schedule: 공식 발표·직접 확인한 일정. 바뀔 때마다 revision 을 쌓고 앞의 것은 고치지 않는다(NAS md_schedule_revision 의 화면용 사본).
CREATE TABLE IF NOT EXISTS mc_schedule (
  sid TEXT NOT NULL, revision BIGINT NOT NULL, type TEXT NOT NULL, title TEXT, components TEXT NOT NULL, note TEXT, symbol TEXT,
  nominal_date TEXT, local_date TEXT NOT NULL, end_date TEXT, tz TEXT NOT NULL, scheduled_at BIGINT, time_precision TEXT NOT NULL,
  known_at BIGINT, fetched_at BIGINT NOT NULL, status TEXT NOT NULL, confidence TEXT NOT NULL,
  source TEXT NOT NULL, source_url TEXT, external_uid TEXT, rule_version TEXT, content_hash TEXT NOT NULL, supersedes BIGINT,
  updated_at BIGINT NOT NULL, row_hash TEXT NOT NULL, synced_hash TEXT, PRIMARY KEY (sid, revision));
CREATE INDEX IF NOT EXISTS idx_mc_schedule_date ON mc_schedule (local_date);

-- mc_day: 지수 하루 요약(만기일 비교용, NAS 일봉·1분봉에서 다시 계산할 수 있음). 비율은 %
CREATE TABLE IF NOT EXISTS mc_day (
  code TEXT NOT NULL, date TEXT NOT NULL, prev_close DOUBLE PRECISION, close DOUBLE PRECISION, ret DOUBLE PRECISION, rng DOUBLE PRECISION, last30 DOUBLE PRECISION, auction DOUBLE PRECISION,
  open_m BIGINT, close_m BIGINT, src_day TEXT, src_min TEXT, note TEXT, avail BIGINT NOT NULL, calc_ver TEXT NOT NULL, updated_at BIGINT NOT NULL,
  PRIMARY KEY (code, date));
