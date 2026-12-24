-- 013(D-174): 구독 종목의 마지막 실시간 체결가(화면 표시용). 종목마다 한 줄을 덮어쓰므로 쌓이지 않고, 지워도 다음 체결에서 다시 채워진다.
-- ts: 체결 시각(초). strength: 당일 누적 체결강도(FID 228, %). active: 1 = 지금 구독 중, 0 = 구독에서 빠져 더는 갱신되지 않음.
CREATE TABLE IF NOT EXISTS live_quotes (
  symbol TEXT PRIMARY KEY, date TEXT NOT NULL, price BIGINT NOT NULL, ts BIGINT NOT NULL, strength DOUBLE PRECISION, active BIGINT NOT NULL DEFAULT 1, updated_at BIGINT NOT NULL);
