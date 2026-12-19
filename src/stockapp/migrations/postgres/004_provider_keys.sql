-- 004: 운영·설정 > 데이터 공급처 연결. 화면에서 등록한 공급처 API 키(암호화 값)와 공급처별 개정 번호·마지막 연결 확인 결과.
-- provider_credentials.value: encrypted=1 이면 Fernet 암호문(서버 측 키 STOCKAPP_SECRETS_KEY 로만 풀림, 키는 DB에 저장하지 않음),
--   encrypted=0 은 비밀이 아닌 값(실전·모의 서버 선택)만.
-- provider_state.revision: 저장·삭제할 때마다 1 증가. 수집기는 시작할 때 읽은 개정 번호를 상태에 남기고, 화면은 이를 비교해 재시작 필요를 표시한다.
-- provider_state.check_json: 마지막 연결 확인 결과(비밀값 없음).
CREATE TABLE IF NOT EXISTS provider_credentials (
  provider TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL, encrypted INTEGER NOT NULL,
  updated_at BIGINT NOT NULL, PRIMARY KEY (provider, field));
CREATE TABLE IF NOT EXISTS provider_state (
  provider TEXT PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 0, updated_at BIGINT, updated_by TEXT,
  check_at BIGINT, check_json TEXT);
