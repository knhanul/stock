-- 이야기가 있는 스톡 1A 저장 구조 (PostgreSQL 대상, 스키마 stock1a)
-- 상태: 오프라인 SQLite로 같은 구조·규칙을 검증했다. PostgreSQL 서버에서의 실행은 미검증.
-- 규칙
--  * 시각은 UTC 기준 정수 나노초(*_utc_ns)로 저장하고 화면에서 KST로 바꾼다. 미제공 시각은 NULL 그대로 둔다.
--  * 1A는 합성 출처만 저장한다(runs.origin, events.origin CHECK).
--  * 이벤트 ID는 수신 시 고정(run_id, epoch, local_seq). 같은 ID 재저장은 한 건만 반영하고,
--    같은 ID에 다른 내용 해시가 오면 event_conflicts에 남긴다(애플리케이션이 트랜잭션 안에서 처리).
--  * 이벤트 묶음과 checkpoints(마지막 저장 위치)는 같은 트랜잭션으로 확정한다.

CREATE SCHEMA IF NOT EXISTS stock1a;
SET search_path TO stock1a;

CREATE TABLE runs (
    run_id            TEXT PRIMARY KEY,
    origin            TEXT NOT NULL CHECK (origin = 'synthetic'),
    provider          TEXT NOT NULL,
    scenario          TEXT NOT NULL,
    seed              INTEGER,
    format_version    TEXT NOT NULL,
    config_json       JSONB NOT NULL,
    started_utc_ns    BIGINT NOT NULL,
    ended_utc_ns      BIGINT,
    status            TEXT NOT NULL CHECK (status IN ('running', 'completed', 'incomplete', 'failed')),
    status_reason     TEXT
);

-- 같은 실행을 재시작할 때마다 epoch를 올려 로컬 순번 충돌을 막는다
CREATE TABLE run_epochs (
    run_id            TEXT NOT NULL REFERENCES runs(run_id),
    epoch             INTEGER NOT NULL CHECK (epoch >= 1),
    started_utc_ns    BIGINT NOT NULL,
    ended_utc_ns      BIGINT,
    end_reason        TEXT,
    PRIMARY KEY (run_id, epoch)
);

CREATE TABLE subscription_rounds (
    run_id            TEXT NOT NULL REFERENCES runs(run_id),
    round_id          TEXT NOT NULL,              -- 종목#회차
    symbol            TEXT NOT NULL,
    round_no          INTEGER NOT NULL CHECK (round_no >= 1),
    kind              TEXT NOT NULL CHECK (kind IN ('new', 'existing', 'reentry')),
    discovered_utc_ns BIGINT NOT NULL,
    ack_utc_ns        BIGINT,                     -- 승인 없음이면 NULL(추정하지 않음)
    removed_utc_ns    BIGINT,
    status            TEXT NOT NULL,
    reason            TEXT,
    PRIMARY KEY (run_id, round_id),
    UNIQUE (run_id, symbol, round_no)
);

CREATE TABLE events (
    run_id                  TEXT NOT NULL REFERENCES runs(run_id),
    event_id                TEXT NOT NULL,        -- '{epoch}:{local_seq}'
    epoch                   INTEGER NOT NULL,
    local_seq               BIGINT NOT NULL CHECK (local_seq >= 1),
    origin                  TEXT NOT NULL CHECK (origin = 'synthetic'),
    provider                TEXT NOT NULL,
    exchange                TEXT NOT NULL,
    market                  TEXT NOT NULL,
    session                 TEXT,                 -- 공급원 장구분 코드 그대로, 없으면 NULL
    trading_date            DATE NOT NULL,        -- KST 거래일
    symbol                  TEXT NOT NULL,
    event_type              TEXT NOT NULL CHECK (event_type IN ('trade', 'quote')),
    source_time_raw         TEXT,                 -- 공급원 표기 그대로(HHmmss)
    source_time_precision   TEXT NOT NULL,        -- 's' 또는 'unknown'
    source_utc_ns           BIGINT,               -- 거래일과 원천 시각으로 만든 UTC. 원천 시각이 없으면 NULL
    recv_utc_ns             BIGINT NOT NULL,      -- 수신 시각(가상 시계 기준, 합성)
    first_available_utc_ns  BIGINT NOT NULL,      -- 시스템이 처음 이용 가능해진 시각. 재조회 기준
    price                   BIGINT,
    qty                     BIGINT,
    provider_seq            TEXT,                 -- 키움 0B/0D 미제공 → NULL
    round_id                TEXT,                 -- 승인 전·해제 후 이벤트는 NULL(회차 미귀속)
    flags                   TEXT NOT NULL DEFAULT '',
    payload_version         TEXT NOT NULL,
    content_hash            CHAR(64) NOT NULL,
    PRIMARY KEY (run_id, event_id),
    UNIQUE (run_id, epoch, local_seq),
    FOREIGN KEY (run_id, epoch) REFERENCES run_epochs(run_id, epoch),
    FOREIGN KEY (run_id, round_id) REFERENCES subscription_rounds(run_id, round_id)
);
-- 시점 기준 재조회: first_available ≤ 기준 시각, 동률은 epoch·local_seq
CREATE INDEX events_asof_idx ON events (run_id, first_available_utc_ns, epoch, local_seq);
CREATE INDEX events_symbol_idx ON events (run_id, symbol, event_type, first_available_utc_ns);

CREATE TABLE event_conflicts (
    run_id            TEXT NOT NULL REFERENCES runs(run_id),
    event_id          TEXT NOT NULL,
    existing_hash     CHAR(64) NOT NULL,
    incoming_hash     CHAR(64) NOT NULL,
    detected_utc_ns   BIGINT NOT NULL,
    PRIMARY KEY (run_id, event_id, incoming_hash)
);

-- 공백: 연결 중단·구독 이탈·저장 실패·큐 포화·종료 미처리를 구별한다
CREATE TABLE gaps (
    run_id               TEXT NOT NULL REFERENCES runs(run_id),
    gap_id               INTEGER NOT NULL,
    kind                 TEXT NOT NULL CHECK (kind IN ('connection', 'unsubscribed', 'storage', 'queue_overflow', 'shutdown', 'abnormal_end')),
    symbol               TEXT,
    start_utc_ns         BIGINT,
    end_utc_ns           BIGINT,                   -- 복귀 못 했으면 NULL
    reconnected_utc_ns   BIGINT,
    resubscribed_utc_ns  BIGINT,
    first_valid_utc_ns   BIGINT,
    first_lost_event_id  TEXT,                     -- 미저장 범위(알 때만)
    last_lost_event_id   TEXT,
    lost_event_count     BIGINT,                   -- 이 시스템이 받았지만 저장 못 한 수(알 때만)
    market_events_missed BIGINT,                   -- 끊긴 동안 시장에서 발생한 수. 독립 근거 없으면 NULL(미상)
    recovered            BOOLEAN NOT NULL DEFAULT FALSE,  -- 분봉 보완은 틱·호가 복구가 아님
    note                 TEXT,
    PRIMARY KEY (run_id, gap_id)
);

CREATE TABLE ranking_snapshots (
    run_id                  TEXT NOT NULL REFERENCES runs(run_id),
    snapshot_id             INTEGER NOT NULL,
    exchange                TEXT NOT NULL,
    market                  TEXT NOT NULL,
    observed_utc_ns         BIGINT NOT NULL,
    first_available_utc_ns  BIGINT NOT NULL,
    pages                   INTEGER NOT NULL,
    complete                BOOLEAN NOT NULL,
    source_basis_utc_ns     BIGINT,                -- 응답에 기준 시각 없음 → NULL
    PRIMARY KEY (run_id, snapshot_id)
);

CREATE TABLE ranking_rows (
    run_id            TEXT NOT NULL,
    snapshot_id       INTEGER NOT NULL,
    rank              INTEGER NOT NULL,
    symbol            TEXT NOT NULL,
    trade_value       BIGINT,
    change_rate       NUMERIC(9, 4),
    PRIMARY KEY (run_id, snapshot_id, rank),
    FOREIGN KEY (run_id, snapshot_id) REFERENCES ranking_snapshots(run_id, snapshot_id)
);

CREATE TABLE theme_versions (
    run_id                  TEXT NOT NULL REFERENCES runs(run_id),
    theme_id                TEXT NOT NULL,
    version_no              INTEGER NOT NULL,
    composition_hash        CHAR(64) NOT NULL,
    observed_utc_ns         BIGINT NOT NULL,
    first_available_utc_ns  BIGINT NOT NULL,
    provider_basis_date     DATE,                  -- 공급원 기준일 미제공 → NULL 유지
    provider_member_count   INTEGER,
    query_complete          BOOLEAN NOT NULL,      -- false면 빠진 종목을 탈퇴로 보지 않음
    PRIMARY KEY (run_id, theme_id, version_no)
);
CREATE INDEX theme_versions_asof_idx ON theme_versions (run_id, theme_id, first_available_utc_ns);

CREATE TABLE theme_members (
    run_id       TEXT NOT NULL,
    theme_id     TEXT NOT NULL,
    version_no   INTEGER NOT NULL,
    symbol       TEXT NOT NULL,
    PRIMARY KEY (run_id, theme_id, version_no, symbol),
    FOREIGN KEY (run_id, theme_id, version_no) REFERENCES theme_versions(run_id, theme_id, version_no)
);

-- 마지막 저장 위치. 이벤트 묶음과 같은 트랜잭션에서 갱신한다
CREATE TABLE checkpoints (
    run_id            TEXT PRIMARY KEY REFERENCES runs(run_id),
    epoch             INTEGER NOT NULL,
    last_local_seq    BIGINT NOT NULL,
    last_event_id     TEXT NOT NULL,
    batches_committed BIGINT NOT NULL,
    events_committed  BIGINT NOT NULL,
    committed_utc_ns  BIGINT NOT NULL
);
