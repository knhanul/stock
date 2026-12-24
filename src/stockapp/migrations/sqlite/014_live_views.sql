-- 014(STOCK-RT-02): 회원이 지금 열어 둔 종목(임시 실시간 구독 요청). 종목마다 한 줄을 덮어쓴다. 누가 보는지는 남기지 않는다.
CREATE TABLE IF NOT EXISTS live_views (symbol TEXT PRIMARY KEY, seen_at INTEGER NOT NULL);
