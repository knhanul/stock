-- 009(STOCK-10·11): 시장 분석 결과 캐시. 기존 표는 바꾸지 않고 표만 추가한다. 원본 시계열은 두지 않는다(NAS md_feature_daily 에서 다시 계산 가능).
-- an_result: cache_key = 기준시각·자료 버전·설정·알고리즘 버전 해시. 오래된 행은 보관 개수를 넘으면 이 표 자신만 정리한다.
CREATE TABLE IF NOT EXISTS an_result (
  cache_key TEXT PRIMARY KEY, kind TEXT NOT NULL, as_of BIGINT NOT NULL, phase TEXT NOT NULL, created_at BIGINT NOT NULL,
  params_json TEXT NOT NULL, payload_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_an_result_kind ON an_result (kind, created_at);
