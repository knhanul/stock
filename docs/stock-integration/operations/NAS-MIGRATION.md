# NAS 금융데이터 스키마 적용 절차(STOCK-04)

- 작성: STOCK-04 (2026-12-21). 이 문서는 운영자가 **직접** 실행하는 절차다. 개발 단계에서는 운영 NAS 에 아무것도 실행하지 않았다.
- 대상: 운영 NAS MySQL 5.6.30 `nuni_stock`. 기존 20개 표는 건드리지 않는다. 새로 만드는 것은 `md_` 표 12개뿐.

## 1. 무엇이 바뀌나

| 항목 | 내용 |
|---|---|
| 새 표 | `md_provider` … `md_retention` 12개([NAS-MARKET-DB](NAS-MARKET-DB.md) 2절) |
| 기존 표 | 변경·삭제·재생성 없음. `schema_migrations` 에 행 1개 추가(`nas_md/001_md_core.sql`) |
| 자동 적용 | **없음**. 웹 시작·`archive-nas`·토스 백필은 md 스키마를 적용하지 않는다(`NasStore.migrate()` 는 기존 `migrations/mysql` 만) |
| 되돌리기 | 표가 비어 있으면 그대로 두어도 기존 기능에 영향 없음. 지워야 하면 운영자가 `DROP TABLE md_…` 를 직접(자동 도구 없음, D-056) |

## 2. 명령(`stockapp nas-md`)

접속은 기존 `NAS_STOCK_DB_HOST/PORT/USER/PASSWORD/NAME` 을 그대로 쓴다. 비밀번호는 화면·로그에 나오지 않는다.

| 명령 | 하는 일 | 쓰기 |
|---|---|---|
| `stockapp nas-md status` | 버전·문자셋·sql_mode·버퍼 풀·표 현황(추정 행 수)·md 스키마 버전 | 없음 |
| `stockapp nas-md plan [--show-sql]` | 적용 전 파일·만들 표·5.6 호환 문제 미리 보기 | 없음 |
| `stockapp nas-md apply --yes` | 적용 전 파일만 순서대로 적용, 파일마다 `schema_migrations` 기록. `CREATE TABLE IF NOT EXISTS md_` 가 아닌 문장이 있으면 거부 | DDL |
| `stockapp nas-md seed` | 기준정보(공급처·지표 34개·매핑·저장 위치·보관정책·KRX 달력) **미리 보기**(바뀔 행 수) | 없음 |
| `stockapp nas-md seed --yes` | 위 기준정보 멱등 UPSERT. 사용자가 바꾼 `md_retention.auto_delete`·`apply_state` 는 덮어쓰지 않음 | 작은 행 수백 개 |
| `stockapp nas-md verify` | 엔진·문자셋·PK 대조, 기존 표 존재, 기준정보 차이 | 없음 |

`--yes` 없이 쓰기 명령을 실행하면 아무것도 하지 않고 안내만 한다.

## 3. 운영 적용 순서

선행: 토스 3년 백필 완료(2026-12-27 예상) 뒤 또는 평일 장중 휴지 시간(08:00~17:00 KST)이 아닌, **백필이 쉬는 시간**. md 표 생성은 빈 표라 수 초면 끝나지만 NAS 버퍼 풀이 128 MiB 라 큰 백필 적재와 겹치지 않게 한다.

1. 웹 이미지 배포(이 브랜치 포함)는 선택. CLI 는 같은 이미지의 `story-stock` 컨테이너에서 실행한다.
2. `docker exec story-stock stockapp nas-md status` → 버전 5.6.30, `md_tables` 0, 기존 20개 표 확인. 결과 보관.
3. `docker exec story-stock stockapp nas-md plan --show-sql` → `mysql56_problems: []` 확인.
4. `docker exec story-stock stockapp nas-md apply --yes` → `applied: ["001_md_core.sql"]`.
5. `docker exec story-stock stockapp nas-md seed` (미리 보기) → 바뀔 행 수 확인.
6. `docker exec story-stock stockapp nas-md seed --yes`.
7. `docker exec story-stock stockapp nas-md verify` → `ok: true`, `problems: []`.
8. 웹 관리자 화면 데이터 관리 > 시스템 관리 > 저장공간 관리 > NAS 연결 상태 > 지금 확인 → 스키마 1/1, 지표 34개.
9. 재실행 확인: 4·6 을 한 번 더 실행 → `applied: []`, 바뀐 행 0.

중간에 끊기면 같은 명령을 다시 실행한다(파일 단위 기록 + `IF NOT EXISTS` 라 안전).

## 4. 확인 항목

- `SHOW TABLE STATUS LIKE 'md\_%'` → Engine InnoDB, Collation utf8mb4_unicode_ci.
- `SELECT * FROM schema_migrations WHERE name LIKE 'nas_md/%'` → 1행.
- 기존 `archive-nas`·토스 백필 다음 실행이 정상(`archive_log`, `archive_table_log` 새 행).

## 5. 그록봇 작업 지시서(운영자 대행용)

> 아래는 운영 서버에서 명령을 대신 실행할 때 그대로 전달하는 지시서다. 비밀번호·키를 출력하거나 파일로 남기지 말 것.

```
작업: 이야기가 있는 스톡 STOCK-04 NAS 금융데이터 스키마 적용(운영 NAS nuni_stock)
전제: story-stock 컨테이너가 STOCK-04 이미지로 떠 있음. 토스 3년 백필이 끝났거나 지금 적재 중이 아님(docker logs story-stock-toss 마지막 줄 확인).
금지: 기존 표 ALTER/DROP/TRUNCATE, 컨테이너 재시작, .env 수정, 토스 백필 중단, 비밀값 출력.
순서:
 1) docker exec story-stock stockapp nas-md status        → 결과 JSON 전체 보고
 2) docker exec story-stock stockapp nas-md plan           → mysql56_problems 가 [] 인지 보고. 아니면 중단
 3) docker exec story-stock stockapp nas-md apply --yes    → applied 목록 보고
 4) docker exec story-stock stockapp nas-md seed           → 미리 보기 결과 보고
 5) docker exec story-stock stockapp nas-md seed --yes     → 결과 보고
 6) docker exec story-stock stockapp nas-md verify         → ok/problems 보고
 7) 3)과 5)를 한 번 더 실행해 applied: [] 와 바뀐 행 0 확인
보고 형식: 단계별 명령, 종료 코드, 결과 요약(실측/추정 구분), 이상 시 중단 지점.
```

## 6. 문제 대응

| 증상 | 원인 후보 | 대응 |
|---|---|---|
| `error_kind: auth` | 계정·권한 | `CREATE` 권한 확인(기존 이관 계정이 표를 만들어 왔으므로 보통 있음) |
| `timeout` | NAS 부하(백필 적재 중) | 백필 쉬는 시간에 재실행 |
| `mysql56_problems` 비어 있지 않음 | 개발 오류 | 적용하지 말고 보고 |
| verify `reference_drift` | 기준정보 코드가 바뀐 이미지 | `seed` 미리 보기 → `seed --yes` |
