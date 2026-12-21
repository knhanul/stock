# 05. OVHCloud 및 NAS 저장과 동기화 설계

- 상태: 설계 제안 + 사용자 확정 반영(2026-12-20: 신규 금융데이터 PostgreSQL D-022, NAS 확인은 운영 중 D-024). 기존 `archive-nas`(키움·토스 분봉 이관)는 그대로 두고, 신규 금융데이터(OVH PostgreSQL)에 같은 원리를 적용한다.
- **STOCK-04 변경(2026-12-21, 사용자 확정 D-054)**: 신규 PostgreSQL 보류. 금융데이터 통합·장기 원본은 NAS MySQL `nuni_stock` 의 `md_` 표, OVH SQLite 는 실시간·임시·캐시. 이 문서의 PostgreSQL·`md_obs_daily`·`md_job`·`md_run`·`pg_dump` 언급은 이전 설계로 읽고, 현재 구현은 [operations/NAS-MARKET-DB](../operations/NAS-MARKET-DB.md)를 따른다.
- **STOCK-04 이후 동기화**: 신규 자료는 처음부터 NAS 원본이라 OVH→NAS 동기화 대기열(`md_sync_state`)은 만들지 않는다. 실시간 분봉은 기존 archive-nas 대조·롤링 삭제 그대로(STOCK-08 에서 보관 기간 조정 검토). 백업은 D-055(재수집 복구).

## 1. 현재 구현 [소스·문서]

- 방향: OVH → NAS 단방향. 전송 경로: WireGuard(NAS `192.168.0.250:3306`), MySQL 포트를 인터넷에 열지 않음.
- 방식: 장 마감 후 `archive-nas`(n8n 16:00)가 거래일 단위로 OVH·NAS 대조값을 비교 → 다른 날만 멱등 UPSERT(1,000~4,000행 묶음) → 재대조 → `archive_log`/`archive_table_log` 기록.
- OVH 삭제: 보관 기간 밖 + **삭제 직전 다시 잰 대조값이 NAS 와 같은 날만**, 표마다 회당 최대 3일.
- NAS 장애: `aborted`, 삭제 안 함, 다음 실행이 이어서. 화면·수집은 OVH 만 읽어 영향 없음.
- 토스 3년 백필: OVH 임시 파일 → NAS 직행 → 대조 일치한 날만 임시 파일 삭제.

## 2. 원본 관리 책임

| 데이터 | 원본(Source of truth) | 사본 | 근거 |
|---|---|---|---|
| 키움·토스 분봉, 체결 집계, 추세 기록 | NAS(기존 문서 정의) | OVH 최근 30거래일 | `docs/live/toss.md` |
| 신규 일별 지표·경제통계·달력 | **OVH 신규 금융데이터 PostgreSQL**(수집이 일어나는 곳) | NAS 전체 사본 | 규모가 작아 OVH 에 전체 보관 가능, 화면·분석이 OVH 만 읽도록 |
| 수집 이력·품질 결과 | OVH | NAS(선택) | 운영 정보 |
| 경제사건·AI 이야기 | OVH | NAS 사본 | 사람이 검증한 기록이므로 양쪽 보관 |
| 공급처 인증정보 | OVH Hot(암호문) | **NAS 로 보내지 않음** | 기존 규칙 유지 |

## 3. 신규 데이터 동기화 흐름

```mermaid
sequenceDiagram
  participant W as 수집 워커(OVH)
  participant M as 신규 PostgreSQL(OVH)
  participant Q as md_sync_state
  participant J as sync 작업(n8n 또는 워커 일정)
  participant N as NAS MySQL
  W->>M: UPSERT 관측값(멱등, row_hash, revision)
  Note over M: 같은 트랜잭션에서 변경된 (series, 연월) 묶음을 dirty 표시
  W->>Q: dirty=1, changed_at
  J->>Q: dirty 묶음 조회(오래된 순)
  J->>N: 묶음 단위 UPSERT(트랜잭션)
  J->>N: 대조값 조회(행 수, 해시 합, max(fetched_at))
  J->>M: 같은 대조값 계산
  alt 일치
    J->>Q: dirty=0, verified_at
  else 불일치·연결 실패
    J->>Q: attempts+1, last_error (dirty 유지 → 다음 실행 재전송)
  end
```

### 3.1 설계 요점

| 요구 | 방법 |
|---|---|
| 트랜잭션 기반 전송 대기열 | 관측값 쓰기와 `md_sync_state`(series_id, ym) dirty 표시를 **같은 PostgreSQL 트랜잭션**에서(`INSERT … ON CONFLICT … DO UPDATE` 로 dirty 표시) |
| 실패 시 재시도·장애 시 보존 | dirty 가 남아 있으면 다음 실행이 다시 보냄. OVH 는 원본이라 지우지 않음 |
| 연결 복구 후 자동 재전송 | 실행마다 dirty 전부 대상(시간 한도 `max_s` 넘으면 다음 실행에 이어서) |
| 중복 저장 방지 | NAS 도 같은 PK, `INSERT … ON DUPLICATE KEY UPDATE` |
| 전송 전후 검증 | 묶음 대조값: 행 수, `SUM(CRC32(row_hash))`(MySQL 5.6 지원 함수), `MAX(fetched_at)`. 건수만 비교하지 않는다 |
| 진행 상태 관리 | `md_sync_state`: dirty, attempts, last_error, verified_at, nas_rows, nas_hash |
| 불일치 재처리 | 불일치 묶음은 NAS 쪽 해당 묶음 행을 `DELETE` 후 다시 INSERT(묶음 단위 트랜잭션), 3회 실패 시 대시보드 경고 |
| 수정 데이터 버전 관리 | `md_obs_revision`, `md_econ_obs` vintage 도 같이 동기화 |
| 동시 쓰기 충돌 | NAS 쓰기 시간대를 기존 `archive-nas`(16:00 무렵)·토스 3년 백필 쉬는 시간과 겹치지 않게 일정 분리 |

### 3.2 무결성 검사(정기)

- 주 1회: 전체 묶음 대조(OVH vs NAS). 차이 목록을 대시보드 "데이터 동기화" 에 표시.
- 월 1회: 무작위 표본 행 값 비교(같은 PK 의 값·hash).

## 4. 동기화와 백업은 별개

| 구분 | 목적 | 방법 |
|---|---|---|
| 동기화 | 장기 보관·조회 분산 | 위 3절 |
| OVH 백업 | OVH 디스크·실수 복구 | 신규 PostgreSQL 은 `pg_dump -Fc`(사용자 지정 형식) + SHA-256 체크섬, N개 유지. 기존 `backup` 작업은 SQLite 온라인 백업만 지원하므로(실제 소스 확인: `ops.backup`) PG 백업 작업을 별도로 추가(STOCK-08). 복원 시험은 별도 임시 DB 에 `pg_restore` 후 표별 건수 대조 |
| NAS 백업 | NAS 장애 복구 | **현재 설계·구현 없음 [미확인]** — NAS 자체 스냅샷/외부 백업 여부 사용자 확인 필요 |
| 오프사이트 | 두 곳 동시 손실 | 선택(예: OVH 백업 파일 주기적 외부 복사). 결정 필요 |

동기화된 NAS 사본은 백업이 아니다(잘못된 값도 그대로 전파된다). 자동 삭제는 "NAS 대조 일치 + 독립 백업 확인" 두 조건을 모두 만족할 때만 허용([06](06-DATA-POLICY.md)).

## 5. 장애 시나리오

| 상황 | 동작 |
|---|---|
| NAS·WireGuard 끊김 | 수집·화면 정상(OVH), dirty 누적, 대시보드 "NAS 연결 끊김 · 대기 N건" |
| OVH 디스크 부족 | 기존 토스 백필 디스크 한도 규칙과 같게 신규 백필만 중단, 일일 증분은 유지 |
| NAS 버전 차이 | 첫 `nas-migrate` 때 서버 버전 출력(기존 기능), 5.6 호환 정적 검사 |
| 동기화 중 프로세스 종료 | 묶음 트랜잭션 단위라 부분 반영 없음, dirty 유지 |

## 6. NAS 용량·버전 확인 전 운영 원칙 (D-024)

- NAS 남은 용량·MySQL 실제 버전·NAS 자체 백업은 운영 중 확인한다(U9). 확인 전에는 보관·삭제 정책을 숫자로 확정하지 않고, 자동 삭제는 꺼 둔다.
- 신규 일별 지표·경제통계는 규모가 작아(수백 MB 이하, [06](06-DATA-POLICY.md)) NAS 용량 확인 전에도 동기화를 시작할 수 있다. 분봉 저장 범위 확대는 U9 확인과 시나리오 선택([06](06-DATA-POLICY.md) 1.4절) 후.

## 7. 확인 필요

- NAS MySQL 실제 버전(문서상 5.6.30), 남은 디스크, `max_allowed_packet`(기존 설정값 1MB 가정 기재), NAS 자체 백업 여부.
- WireGuard 연결 상태 감시 방법(현재 앱은 NAS 접속 시도 결과로만 판단).
