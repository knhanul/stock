-- 011(STOCK-08): 저장공간 관리 상태. 기존 표는 바꾸지 않고 표만 추가한다. 시세 값은 두지 않는다(건수·용량·판정만).
-- storage_task: 관리자가 실행한 검증·재전송·정리 작업(한 번에 하나). 웹이 다시 시작되면 실행 중이던 행은 '중단됨'이 된다.
-- storage_verify: 날짜별 OVH ↔ NAS 상세 대조의 마지막 결과(detail_json = 차이 유형별 건수·표본·다시 보낼 종목).
-- storage_cleanup: 로컬 정리 이력(NAS 는 지우지 않음). storage_measure: 하루 한 번의 용량 기록(추세·예상 소진 계산용).
CREATE TABLE IF NOT EXISTS storage_task (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, state TEXT NOT NULL, params_json TEXT NOT NULL, progress TEXT, result_json TEXT, error TEXT,
  created_by TEXT, created_at BIGINT NOT NULL, finished_at BIGINT);
CREATE TABLE IF NOT EXISTS storage_verify (
  tbl TEXT NOT NULL, date TEXT NOT NULL, state TEXT NOT NULL, local_rows BIGINT, nas_rows BIGINT, detail_json TEXT NOT NULL, verified_at BIGINT NOT NULL,
  PRIMARY KEY (tbl, date));
CREATE TABLE IF NOT EXISTS storage_cleanup (
  id INTEGER PRIMARY KEY, tbl TEXT NOT NULL, date TEXT NOT NULL, rows BIGINT NOT NULL, est_bytes BIGINT, keep_days INTEGER NOT NULL, state TEXT NOT NULL,
  task_id BIGINT, done_by TEXT, started_at BIGINT NOT NULL, finished_at BIGINT, note TEXT);
CREATE TABLE IF NOT EXISTS storage_measure (
  day TEXT NOT NULL, name TEXT NOT NULL, bytes BIGINT NOT NULL, at BIGINT NOT NULL, PRIMARY KEY (day, name));
