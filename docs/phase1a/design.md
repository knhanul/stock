# 1A 설계 — 합성 시세 수집·저장·복구

작성 2026-12-17 (KST). 범위: STOCK-01A. **합성 입력만** 다룬다. 증권사·모의 서버 호출, 실제 키, 실측 자료 저장·재생, 운영 DB·NAS, 상시 실행은 없다.

## 1. 구성과 재사용

```
SyntheticMarket ─(WebSocket 흉내)→ RealtimeSession.on_event ─→ _Collector ─→ Ingest(용량 제한 큐) ─→ writer 스레드 ─→ SqliteStore.write_batch
   │                                  (0차 그대로)            정규화·회차 귀속    put: 실제 시각 기록      묶음·재시도        이벤트+회차+마지막 저장 위치
   └─ REST(순위·테마) ─→ _RestRecorder(감싸기) ─→ MeasurementRun(0차 그대로) ─→ 순위 스냅샷·테마 구성 버전 저장
종료: 새 입력 중단 → 잔여 큐 처리(시간 상한) → 회차·공백 기록 → 재독출 대조(verify) → 실행 상태 확정
```

| 0차 구성요소 | 1A에서의 쓰임 | 변경 |
|---|---|---|
| `MarketEvent`, `EventQuality` | 수신·품질 표시 그대로 정규화 입력으로 사용 | 없음 |
| `RealtimeSession` | 기존 `on_event` 연결점에 수집기를 연결 | 없음 |
| `MeasurementRun`, `Round` | 600초 공통 창, 순위·테마 폴링, 후보 회차를 그대로 사용 | 없음 |
| `SyntheticMarket` | 1A 진입점이 유일하게 만드는 공급원 | `rate_multiplier`(기본 1.0) 추가. 기본값에서는 0차 결과가 바이트 단위로 동일 |
| `Recorder`(0차 JSONL 녹화) | 권한 게이트가 붙은 실측 녹화용이라 1A 저장에는 쓰지 않음 | 없음 |

새 코드는 `src/stockp0/phase1a/`에 격리했다. 0차 `stockp0` 명령·인자·기본값·출력·저장 경로는 바뀌지 않았다. 1A 명령은 `stockp1a`(또는 `python -m stockp0.phase1a`)다.

## 2. 출처 차단

- 진입점 `run_session`은 시나리오 **이름**만 받는다. 공급원·세션·이벤트 목록·외부 파일을 넘겨받는 인자가 없다. 모든 객체를 `build_synthetic`으로 만들고 서버가 `SyntheticKiwoomWs`인지 확인한다.
- 실행(`runs.origin`)과 이벤트(`events.origin`)는 모두 `'synthetic'`만 허용한다. 애플리케이션 검사(`validate_event`)와 DB CHECK 제약이 이중으로 막는다.
- 묶음에 하나라도 잘못된 이벤트(출처 위반, ID 형식, 내용 해시 불일치)가 있으면 **묶음 전체를 쓰기 전에** 거부한다. 오류 문구에는 값이 들어가지 않는다.
- 저장 경로는 `.../phase1a/synthetic/` 아래만 허용한다. 기본 `runs/phase1a/synthetic/`(Git 제외 `runs/`).
- 실제 인증정보 환경변수를 읽지 않는다(시험으로 확인). 0차 실측 `result.json`은 수신 통계라 틱을 복원할 수 없으므로 입력으로 쓰지 않는다.

## 3. 저장 구조

목표 DB는 PostgreSQL(`src/stockp0/phase1a/schema_postgres.sql`, 스키마 `stock1a`). 오프라인 검증은 같은 테이블·열·키를 가진 SQLite 임시 파일(`store.py`)로 했다. 두 정의의 테이블·열 목록이 같은지 시험이 확인한다.

| 테이블 | 키 | 담는 것 |
|---|---|---|
| `runs` | run_id | 출처(합성만), 시나리오, 시드, 설정, 상태(running·completed·incomplete·failed)와 사유 |
| `run_epochs` | (run_id, epoch) | 같은 실행의 재시작 단위. 끝나지 않은 epoch는 재시작 때 비정상 종료로 표시 |
| `subscription_rounds` | (run_id, round_id='종목#회차') | 신규·기존·재진입, 발견·승인·해제 시각(승인 없으면 NULL) |
| `events` | (run_id, event_id='epoch:로컬순번'), UNIQUE(run_id, epoch, local_seq) | 공급원·거래소·시장·장구분·거래일·종목·유형, 원천 시각 원문·정밀도·UTC, 수신 시각, 최초 이용 가능 시각, 가격·수량, 공급원 순번(NULL), 회차, 품질 표시, 형식 버전, 내용 해시 |
| `event_conflicts` | (run_id, event_id, incoming_hash) | 같은 ID에 다른 내용이 온 기록 |
| `gaps` | (run_id, gap_id) | 종류: connection·unsubscribed·storage·queue_overflow·shutdown·abnormal_end. 재접속·재구독·첫 유효 수신, 미저장 범위(첫·마지막 이벤트 ID, 건수), 시장 누락 수(독립 근거 없으면 NULL), 복구 여부 |
| `ranking_snapshots`, `ranking_rows` | (run_id, snapshot_id[, rank]) | 순위 응답 단위, 페이지 수·완전성, 원천 기준 시각(없음 → NULL) |
| `theme_versions`, `theme_members` | (run_id, theme_id, version_no[, symbol]) | 구성 내용이 바뀔 때만 새 버전. 공급원 기준일 NULL 유지, 조회 완전성 |
| `checkpoints` | run_id | 마지막 저장 위치(epoch, 로컬 순번, 이벤트 ID), 커밋 묶음·건수 |

시각 규칙: 모든 시각은 **UTC 정수 나노초**로 저장하고 표시할 때 KST로 바꾼다. 미제공 시각은 NULL이다. 원천 시각(HHmmss, 초 단위)은 원문을 그대로 두고, 거래일과 합쳐 만든 UTC를 별도 열에 둔다(원문이 없으면 NULL). 합성에서 수신·이용 가능 시각은 **가상 시계** 값이다.

인덱스: 시점 기준 재조회용 `(run_id, first_available_utc_ns, epoch, local_seq)`, 종목별 `(run_id, symbol, event_type, first_available_utc_ns)`, 테마 `(run_id, theme_id, first_available_utc_ns)`.

## 4. 멱등 저장과 마지막 저장 위치

- 이벤트 ID는 수신 순간 `epoch:local_seq`로 고정되며 재시도에도 그대로다.
- `INSERT … ON CONFLICT DO NOTHING`(SQLite `INSERT OR IGNORE`) 후 기존 행의 내용 해시와 비교한다. 같으면 '재시도 중복'으로 세고 반영하지 않는다. 다르면 `event_conflicts`에 남기고 원래 값을 유지한다.
- 시각·가격·수량이 같은 독립 체결은 로컬 순번이 달라 각각 저장된다(발행 순번이 없으므로 합치지 않는다).
- 이벤트 묶음, 그 묶음이 참조하는 회차, `checkpoints` 갱신을 **한 트랜잭션**으로 커밋한다. 쓰는 도중 실패하면 전부 롤백된다.
- 재시작하면 epoch가 1 늘어난다. 로컬 순번이 1부터 다시 시작해도 ID가 겹치지 않는다.

## 5. 큐·종료·자원 한도

| 설정(`IngestConfig`) | 기본값 | 뜻 |
|---|---|---|
| `queue_capacity` | 20,000건 | 메모리 상한. 넘으면 아래 대기 후 미저장 기록 |
| `put_timeout_s` | 2.0초 | 큐가 가득 찼을 때 수신 쪽이 기다리는 최대 실제 시간 |
| `batch_size` | 500건 | 한 트랜잭션 최대 건수 |
| `flush_interval_s` | 0.2초 | 묶음이 덜 차도 이 간격마다 쓰기. **낮은 부하에서 지연의 대부분이 이 값**이다 |
| `write_attempts` / `retry_backoff_s` | 3회 / 0.05초×회차 | 같은 묶음 재시도 상한 |
| `drain_timeout_s` | 30초 | 종료 시 잔여 큐 처리 상한 |

- 큐 포화: 기다려도 자리가 없으면 그 이벤트를 `queue_overflow` 미저장 범위(첫·마지막 이벤트 ID, 건수, 사유)에 넣는다. 조용히 버리지 않는다.
- 저장 실패: 3회 실패한 묶음은 `storage` 미저장 범위가 되고 실행은 `incomplete`가 된다.
- 종료: 새 입력을 막고(이후 도착분은 `shutdown`으로 기록) 잔여 큐를 처리한다. 상한 안에 못 끝내거나 강제 종료(`abort`)면 남은 범위를 `shutdown`으로 기록한다.
- 실행 상태는 `completed`일 때만 "받은 것을 모두 저장했고 재독출 대조가 일치"를 뜻한다. 미저장·충돌·대조 불일치·이전 비정상 종료가 있으면 `incomplete`다. 수신 공백(연결 끊김)은 저장 무손실과 별개로 사유에 적는다.

## 6. 시점 분리와 계측

| 지점 | 시계 | 기록 |
|---|---|---|
| 수신(원천·수신·이용 가능 시각) | 가상 시계(합성 서버의 예정 도착 시각) | DB에 저장 |
| 수신 처리 시작 → 큐 진입 → 큐 이탈 → 커밋 확인 | 실제 `time.perf_counter_ns` (Linux `CLOCK_MONOTONIC`, 해상도 1ns 보고) | 보고서에만. DB 내용 해시에 넣지 않음 |

단계: `handler`(수신 처리 시작→큐 진입, 동기 조회와 큐 포화 대기 포함), `queue_wait`(큐 진입→이탈), `write`(큐 이탈→커밋 확인), `total`. 각 단계의 표본 수·중앙값·p95·최대와 큐 최대 깊이를 낸다. 느린 저장은 `queue_wait`·`write`를, 수신 경로의 동기 조회는 `handler`를 키운다(시험으로 구분 확인). **0차 실측의 처리시간 최댓값 1,407ms의 원인으로 해석하지 않는다.** 그 실행은 단조시계 해상도가 15.625ms로 기록된 환경이라 0ms를 무지연으로 볼 수 없다.

## 7. 재조회와 대조

- `iter_events(as_of)`: `first_available_utc_ns ≤ 기준 시각`인 이벤트만, `(first_available, epoch, local_seq)` 순서. 원천 시각이 과거여도 늦게 도착한 이벤트는 도착 전 기준 시각에 보이지 않는다.
- `theme_as_of`: 기준 시각까지 알 수 있었던 마지막 구성. 그 버전이 부분 조회면 직전 완전 조회에만 있던 종목을 '미확인'으로 따로 표시하고 탈퇴로 보지 않는다. 첫 기록 이전 시각은 '이력 없음'이며 현재 구성으로 채우지 않는다.
- `verify_run`: 큐에 들어간 순서의 `(event_id|content_hash)` SHA-256과 재독출 순서의 같은 값을 비교하고, 건수·순서·행별 내용 해시 재계산·ID 중복을 확인한다.

## 8. 복구 한계

- 연결이 끊긴 동안 시장에서 생긴 체결·호가 수는 독립 근거(발행 순번·다른 원천)가 없으므로 **미상(NULL)** 이다. 재접속·재구독·첫 유효 수신 시각만 기록한다.
- 분봉 보완은 틱·호가 복구가 아니다. 1A에는 분봉 보완 기능이 없고, `gaps.recovered`는 항상 false다.
- 프로세스가 비정상 종료되면 큐에 있던 것은 사라진다. 재시작 시 마지막 저장 위치 이후 수신분 수는 알 수 없으므로 `abnormal_end` 공백(건수 NULL)으로 남기고 실행은 `incomplete`다.
- 구독 이탈 후 재진입 사이에는 관측이 없다(`unsubscribed` 공백). 이전 회차 이벤트를 새 회차로 옮기지 않는다.
- PostgreSQL에서는 SQLite와 달리 `ON CONFLICT DO NOTHING RETURNING` 등으로 같은 규칙을 구현해야 한다. 이 이식과 동시 쓰기 성능은 **미검증**이다.
