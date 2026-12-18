-- 003: 키움 실시간 체결(0B) 매수·매도 구분 1분 집계와 체결강도(FID 228). bars_1m 은 그대로 둔다.
-- buy_*/sell_*: FID 15 부호(+매수 체결, -매도 체결)로 나눈 체결량·건수·대금. strength: 그 분 마지막 체결의 228(당일 누적 체결강도, %).
-- strength_sec: strength 를 준 체결의 시각(당일 0시부터 초). complete=0: 구독 직후·재접속 직후처럼 그 분 일부만 받은 분.
CREATE TABLE IF NOT EXISTS trade_side_1m (
  date TEXT NOT NULL, symbol TEXT NOT NULL, m INTEGER NOT NULL,
  buy_vol BIGINT NOT NULL DEFAULT 0, sell_vol BIGINT NOT NULL DEFAULT 0,
  buy_cnt BIGINT NOT NULL DEFAULT 0, sell_cnt BIGINT NOT NULL DEFAULT 0,
  buy_value BIGINT NOT NULL DEFAULT 0, sell_value BIGINT NOT NULL DEFAULT 0,
  strength DOUBLE PRECISION, strength_sec INTEGER, complete INTEGER NOT NULL DEFAULT 1, avail BIGINT NOT NULL,
  PRIMARY KEY (date, symbol, m));
