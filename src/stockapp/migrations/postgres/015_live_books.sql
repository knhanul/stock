-- 015(STOCK-FLOW-01): 관찰 종목의 마지막 호가(표시용). 종목마다 한 줄을 덮어쓴다. 이력을 쌓거나 NAS 로 옮기지 않는다.
CREATE TABLE IF NOT EXISTS live_books (
  symbol TEXT PRIMARY KEY, date TEXT NOT NULL, ts BIGINT NOT NULL, ask_total BIGINT, bid_total BIGINT, levels TEXT NOT NULL, updated_at BIGINT NOT NULL);
