# 1B 수집·저장 결과 (합성 검증)

상태: **합성 검증**. PostgreSQL은 격리 임시 클러스터(유닉스 소켓 전용, 임시 폴더, 종료 시 삭제)에서 **서버를 실제로 띄워** 검증했다. 운영 DB·운영망·NAS는 건드리지 않았다. 실제 장중 안정성은 미검증이다.

## 구현

| 항목 | 위치 | 내용 |
|---|---|---|
| PostgreSQL 저장소 | `src/stockp0/phase1b/store_pg.py` | SQLite 저장소와 같은 인터페이스. 묶음 쓰기, 멱등 삽입(같은 이벤트 재전송 무시), 값이 다른 중복은 충돌표에 기록, 체크포인트 원자 갱신, 접속 끊김 시 재접속·재시도, 외래 스키마 거부 |
| 임시 클러스터 | `src/stockp0/phase1b/pgtemp.py` | initdb → 임의 포트·유닉스 소켓만 → 시험 후 삭제 |
| 수집 설정 분리 | `src/stockp0/phase1b/settings.py` | `STOCK_COLLECT_SETTINGS`(JSON) 또는 `STOCK_COLLECT_*` 환경변수. 기본값은 모두 임시값(`measured=false`) |
| 계측 메모리 상한 | `src/stockp0/diagnostics.BoundedHistogram` | 단계별 표본 2만 개까지 정확, 이후 로그 구간 집계 |
| 부하 비교 | `stockp1b bench` | normal·burst·slow_store·saturation 프로필 |

## 부하 비교(합성, 20초 실시간 진행)

| 저장소 | 프로필 | 상태 | 입력 | 저장 | 손실 | 최대 큐 | 지연 p95(ms) |
|---|---|---|---|---|---|---|---|
| SQLite | normal | 완료 | 583 | 583 | 0 | 10 | 190.7 |
| SQLite | burst | 완료 | 3,389 | 3,389 | 0 | 131 | 193.4 |
| SQLite | slow_store | 완료 | 583 | 583 | 0 | 14 | 587.9 |
| SQLite | saturation | 미완료(의도) | 5,890 | 5,450 | 440 | 200/200 | 1,524.9 |
| PostgreSQL | normal | 완료 | 583 | 583 | 0 | 9 | 192.4 |
| PostgreSQL | burst | 완료 | 3,389 | 3,389 | 0 | 134 | 197.9 |
| PostgreSQL | slow_store | 완료 | 583 | 583 | 0 | 13 | 593.3 |
| PostgreSQL | saturation | 미완료(의도) | 5,890 | 5,409 | 481 | 200/200 | 1,546.9 |

- saturation은 큐를 일부러 작게(200) 잡아 손실이 생기는 경우를 확인한 것이다. 손실은 `queue_overflow`로 구간과 함께 기록되고 실행 상태가 `incomplete`로 남는다(완료로 위장하지 않음).
- 지연 p95 약 190ms는 묶음 쓰기 간격(0.2초) 때문이다. 배수·간격·큐 크기는 실측 전 가정이며 합격선이 아니다.
- 원자료: `bench_sqlite.json`, `bench_postgres.json`.

## 시험 (`tests/test_phase1b.py`, 12개)

PG 세션 저장·재조회 일치, PG와 SQLite가 같은 행·같은 as-of 결과, 중복·충돌, 체크포인트 원자성(쓰기 실패 시 이전 값 유지), 백엔드 강제 종료 후 재접속·재시도(손실 0), 비정상 종료 후 재개(`abnormal_end` 기록), 테마 as-of 부분 구성, 외래 스키마 거부·CHECK 위반, 계측 메모리 상한, 부하 프로필, `burst` 기본 None, 설정 우선순위.

## 남은 조건

- 운영 PostgreSQL 위치·계정·백업 정책: 미정(사용자 결정).
- 실제 장중 부하에서 묶음 크기·큐 용량: 실측 후 사람 검토로 확정.
