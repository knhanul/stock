-- 016(STOCK-UX-REVIEW-01): 날짜별 한 줄 메모(내 기록). 회원마다 하루 한 줄. 로그인 없는 서버는 owner 가 'local'.
CREATE TABLE IF NOT EXISTS day_notes (
  owner TEXT NOT NULL, date TEXT NOT NULL, body TEXT NOT NULL, updated_at INTEGER NOT NULL, PRIMARY KEY (owner, date));
