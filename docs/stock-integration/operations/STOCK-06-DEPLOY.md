# STOCK-06 배포·과거 데이터 적재 지시서(운영 담당: 그록봇)

- 작성: 2026-12-21. **이 문서는 절차만이다. 배포·main 병합·운영 NAS 쓰기·전체 수집 실행은 사용자의 별도 지시 후에만.**
- 대상 브랜치: `claude/project-thread-ozqchx`(운영 STOCK-05A `ded3152` 위). 최종 커밋은 [HANDOFF](../HANDOFF.md) 1절.
- 근거 표기: [소스] 저장소 확인, [예시] `deploy/*.example*` 기준(운영 이름은 다를 수 있음), [미확인] 운영 실제 설정.
- 함께 읽기: [STOCK-06-OPERATIONS](STOCK-06-OPERATIONS.md)(일상 운영), [BACKFILL-GUIDE](BACKFILL-GUIDE.md)(관리자 화면 사용법), [DATA-QUALITY](DATA-QUALITY.md), [DATA-STORAGE-MAPPING](DATA-STORAGE-MAPPING.md).

## 0. 금지(이 문서 전체에 적용)

- 토스 워커(`story-stock-toss`)·수집기(`story-stock-collector`) **재시작·설정 변경 금지**. 토스 3년 백필(완료 예상 12/27 전후)을 건드리지 않는다.
- 운영 `.env`·compose 파일·NAS DB 설정(`max_allowed_packet`·sql_mode) 변경 금지. 보관 기간 변경 금지.
- 기존 데이터 삭제·VACUUM 금지. `md_*`·토스 표·`yahoo.db` 의 행을 지우지 않는다.
- n8n 등 **새 자동 일정 등록 금지**(일별 자동 수집은 STOCK-07).
- 키·회원 ID·DSN·NAS 주소·서버 경로를 출력·복사·보고서에 넣지 않는다.
- 전체 수집(9절)은 사용자가 따로 승인한 뒤에만.

## 1. 배포 전 점검 [소스]

| 구분 | 내용 | 영향 |
|---|---|---|
| 웹 코드 | `backfill/` 패키지 신규, `provider_registry`·`provider_hub`·`extract/*`·`api`·`cli`·`settings` 수정, 화면 번들 교체 | 웹 이미지 |
| 운영 DB(OVH) | **마이그레이션 007**: 새 표 5개(`provider_terms_detail`·`bf_job`·`bf_task`·`bf_event`·`bf_lock`). 추가만, 기존 표 변경 없음. 웹 시작 때 자동 적용 | 작은 표 |
| NAS | **스키마 변경 없음, 새 표 없음.** 기존 `md_*` 에 값만 적재(9·10절 실행 때만) | 승인 후 |
| 외부 호출 | 새 경로 없음(STOCK-05A 허용 목록 그대로). FRED 경제통계는 같은 `series/observations` 경로에 발표판(realtime) 인자만 추가 | 조회 전용 |
| 새 프로세스 | 수집 워커 `stockapp md-backfill worker`(웹과 같은 이미지). 웹은 NAS 에 쓰지 않음 | 6절 |
| 환경변수 | 새 것 모두 선택: `STOCKAPP_MD_BACKFILL_ENABLED`(1)·`_INTENSITY`(normal)·`_QUIET`(빈 값)·`_POLL_S`(15) | 없어도 동작 |

점검 명령(외부·NAS 호출 없음):

```bash
cd <저장소>
git fetch origin claude/project-thread-ozqchx && git log --oneline -3 origin/claude/project-thread-ozqchx
df -h /                              # OVH 여유(보고 기준 약 33GB). 75% 넘으면 중단하고 보고
docker ps --format '{{.Names}} {{.Image}} {{.Status}}'     # 토스·수집기 상태만 기록(건드리지 않음)
free -m
```

## 2. NAS 스키마 변경 여부

- 없음. `stockapp nas-md status` 의 `schema_version` 이 그대로(1)인지만 확인.
- 기준정보(62 지표·77 연결)는 STOCK-05A 에서 이미 seed 됨(보고서 확인). 다시 확인만:

```bash
docker exec <웹> stockapp nas-md status | head -40     # 읽기 전용
```

## 3. 환경설정

- 필수 변경 없음. 장중 영향을 줄이려면 워커 실행 인자로 `--intensity low --quiet 08:30-16:00` 을 쓴다(`.env` 수정 불필요).
- 수집 요청 기능을 끄고 싶으면 `STOCKAPP_MD_BACKFILL_ENABLED=0`(화면 조회는 됨).

## 4. 웹 배포 [예시]

```bash
git checkout <최종 커밋>
docker build -f deploy/Dockerfile.example \
  --build-arg STOCKAPP_BUILD_COMMIT=$(git rev-parse HEAD) \
  --build-arg STOCKAPP_BUILD_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ) \
  -t story-stock:stock06 .
docker compose up -d --no-deps <웹 서비스 이름>        # 새 태그는 웹에만. 수집기·토스 워커는 그대로
curl -s http://127.0.0.1:8765/api/health
docker exec <웹> stockapp md-backfill status          # bf 표 생성 확인(마이그레이션 007), 워커 '꺼짐'이 정상
```

장 마감 뒤 배포 권장. 되돌리기: 이전 태그로 웹만 교체(007 표는 남아도 이전 코드가 쓰지 않음).

## 5. 이용조건 등록(관리자 화면, 사용자 판단)

> STOCK-FIX-01 부터 이 절은 필요 없다. 공급처 기본 정책이 자동 적용되고 입력 화면은 없어졌다. 아래는 예전 절차 기록이다.

1. `/data/providers` → 공급처 → '이용조건' 탭 → '정책 후보' 펼치기 → '후보로 미리보기'.
2. 미리보기 표(전/후·제한 사항·영향 지표)와 'NAS 적재 준비' 개수 전→후를 확인. 미확인 항목은 미확인으로 남는다.
3. '미리보기 내용대로 적용'. 이전 값은 이력으로 남는다.
4. FRED `VIXCLS`·`BAMLH0A0HYM2` 는 개별 검토(기본 정책 미적용). 사용자가 정하면 '여러 지표에 예외 한 번에 적용'으로 따로 기록.
5. 야후는 '장기 데이터 저장'만 사용자 결정 대상(이관용). 자동 수집은 허용할 수 없다.
6. 확인: `/data/backfill` 상단 '수집 가능' 숫자, CLI `docker exec <웹> stockapp md-backfill targets | grep -c '"collectable": true'`.

## 6. 수집 프로세스 실행 [예시, 미확인: 운영 이름·네트워크]

워커는 웹과 같은 이미지·같은 `.env`·같은 자료 볼륨(운영 DB `stockapp.db`)·NAS 에 닿는 네트워크(WireGuard 경로)가 필요하다.

- **표본 단계(권장)**: 웹 컨테이너 안에서 한 번만 실행하고 끝나게 한다(새 컨테이너·compose 변경 없음).

```bash
docker exec <웹> stockapp md-backfill worker --once --intensity low     # 대기 작업이 빌 때까지 돌고 종료
```

- **전체 수집 단계**(사용자 승인 후): 같은 이미지로 별도 컨테이너를 띄운다(compose 파일은 고치지 않음).

```bash
docker run -d --name story-stock-backfill --env-file <.env 경로> \
  -e STOCKAPP_MODE=live -e STOCKAPP_DATA_DIR=/data/stockapp -e TZ=Asia/Seoul \
  -v <웹과 같은 자료 볼륨>:/data --network <웹과 같은 네트워크> --restart unless-stopped --memory 512m \
  story-stock:stock06 stockapp md-backfill worker --intensity low --quiet 08:30-16:00
docker logs --tail 50 story-stock-backfill
```

- 워커는 하나만 돈다(두 번째는 '다른 수집 워커가 실행 중' 으로 끝남). 끄기: `docker stop story-stock-backfill`(SIGTERM → 현재 구간을 마치고 종료, 다음 실행에서 이어받기).
- [미확인] 웹 컨테이너가 NAS 에 닿는 경로를 워커 컨테이너도 쓰는지. 닿지 않으면 task 가 'NAS 연결 대기'로 남는다(데이터 손상 없음).
- [미확인] 한투 토큰: 워커는 자기 토큰을 발급한다(1분 1회 제한). 웹 매크로 조회와 같은 시각에 시작하지 않는다(U32).

## 7. 소량 표본 적재(사용자 승인 범위 안)

`/data/backfill` 에서(또는 CLI):

| # | 대상 | 기간 | 기대 |
|---|---|---|---|
| 1 | 미국 국채 10년 · FRED `DGS10` | 최근 1년 | 약 250행 `md_observation`, 결측('.')은 NULL |
| 2 | S&P500 · 한투 `SPX` | 최근 1년 | `md_daily` 약 250행, 4구간(120일씩) |
| 3 | 한국 국고채 3년 · ECOS | 최근 1년 | `md_observation`, 발표일 미상 → 수신일 기준 |
| 4 | 미국 CPI · FRED `CPIAUCSL` | 최근 3년 | `md_economic` 발표판 여러 행(alfred) |
| 5 | 코스피 외국인 순매수 · 한투 | 최근 1개월 | `md_observation`, 단위 변환 없음 |
| 6 | WTI · 야후(기존 자료) | 이관 | 이용조건 장기 저장 결정 후에만. 원본 건수 = NAS 건수 |

```bash
docker exec <웹> stockapp md-backfill plan --links RATE.US.UST10Y@fred,IDX.US.SPX@kis --period 1y          # 계획만(외부 0)
docker exec <웹> stockapp md-backfill enqueue --links RATE.US.UST10Y@fred,IDX.US.SPX@kis --period 1y --yes
docker exec <웹> stockapp md-backfill worker --once --intensity low
docker exec <웹> stockapp md-backfill status
```

NAS 확인(읽기 전용 SQL):

```sql
SELECT series_id, provider_id, COUNT(*), MIN(trade_date), MAX(trade_date) FROM md_daily WHERE provider_id<>'toss' GROUP BY 1,2;
SELECT series_id, provider_id, COUNT(*), MIN(obs_date), MAX(obs_date) FROM md_observation GROUP BY 1,2;
SELECT job_kind, state, COUNT(*) FROM md_collection GROUP BY 1,2;
```

## 8. 반복 적재 검증(중복 0 확인)

```bash
docker exec <웹> stockapp md-backfill enqueue --links RATE.US.UST10Y@fred,IDX.US.SPX@kis --period 1y --mode recollect --yes
docker exec <웹> stockapp md-backfill worker --once --intensity low
docker exec <웹> stockapp md-backfill status       # 새 작업 task 의 rows_new 0, rows_changed 0, rows_same = 첫 실행 건수
```

NAS 건수가 7절과 같고 `SELECT COUNT(*) FROM md_value_revision` 이 늘지 않아야 한다(공급처가 값을 고친 경우만 늘어남 — 그 경우 날짜를 보고서에 적는다).

## 9. 전체 수집 실행(사용자 승인 후, 토스 백필 완료 뒤 권장)

1. 화면 '수집 가능 전체 수집(계획)' → 예상 호출·구간·용량·소요·'하루 상한 때문에 N일' 확인 → 보고 → 승인 후 '이 계획으로 수집 요청'.
2. 우선순위 P1(핵심 지수·금리·환율·원자재) → P2 → P3 순으로 자동 정렬된다. 한 지표 실패가 다른 지표를 막지 않는다.
3. 워커는 6절 별도 컨테이너로, `--intensity low --quiet 08:30-16:00`.

## 10. 진행률 확인

- 화면 `/data/backfill`: 요약 10칸, 표의 진행률·상태, '수집 작업' 카드. 'NAS 요약 새로고침'(읽기 전용)으로 건수 갱신.
- CLI: `stockapp md-backfill status`(작업·워커 신호·오늘 공급처별 호출 수).

## 11. 중단·재개

| 하고 싶은 것 | 방법 |
|---|---|
| 잠깐 멈춤 | 화면 작업 '일시정지' 또는 `md-backfill control --job <id> --op pause` → '이어받기'(`--op resume`) |
| 작업 취소 | '중지'(`--op stop`). 이미 저장한 구간은 남음 |
| 워커 끄기 | `docker stop story-stock-backfill`(현재 구간 마친 뒤 종료) |
| 다시 시작 | 워커 재실행 → '진행 중'이던 task 는 마지막 성공 구간 다음부터 |

## 12. 오류 복구

| 상황 | 화면 표시 | 조치 |
|---|---|---|
| NAS 끊김 | 'NAS 연결 대기' | 자동 재연결(1분→최대 30분 간격). VPN·NAS 확인. 데이터는 마지막 성공 구간까지 저장됨 |
| 이용조건 | 오류 `terms` | 이용조건 확인 후 '실패 재시도' |
| 하루 상한 | '수집 대기' + 사건 '하루 호출 상한' | 다음 날(한국 날짜) 자동 이어받기 |
| 호출 제한·통신 | 재시도 후 오류 `rate_limited`·`network` | '실패 재시도' |
| 기간 밖·반복 응답 | 오류 `out_of_range`·`repeat`(저장 안 함) | 공급처 응답 확인, 보고 |
| 저장 검증 실패 | 오류 `verify` | 보고(재시도 전 NAS 행 확인) |
| 워커 신호 끊김 | '수집 워커 신호 끊김' | 컨테이너 상태 확인 후 재실행(180초 뒤 잠금 넘겨받음) |

## 13. 디스크·메모리 확인

- OVH: 워커는 시세 값을 OVH 에 저장하지 않는다(운영 DB 에 작업 메타데이터만, 구간당 수 KB). `df -h`, `du -sh <자료 볼륨>/stockapp.db*` 를 시작 전후 기록.
- 메모리: 한 구간(최대 수천 행)만 메모리에 둔다. `docker stats --no-stream story-stock-backfill`(권장 상한 512MB).
- NAS: 예상 용량은 계획 미리보기 'NAS 용량'(행 × 약 150~230바이트). `stockapp nas-md status` 의 md 표 크기로 전후 비교.

## 14. 운영 검증 보고서(결과 보고 양식)

| 항목 | 결과 | 근거 |
|---|---|---|
| 배포 커밋·이미지 태그, 웹만 교체 | | `docker ps`, 시스템 진단 |
| 마이그레이션 007 | | `md-backfill status` |
| 이용조건 적용 내역(공급처별, 미확인 남은 항목) | | 화면 미리보기 |
| 수집 가능 수 | | 화면 요약 |
| 7절 표본 6건 결과(건수·기간·NAS 표) | | SQL |
| 8절 반복 적재(rows_new·rows_changed·revision 증가) | | status·SQL |
| 워커 실행 방식·NAS 경로 | | U31 |
| 한투 토큰 동시 사용 영향 | | U32 |
| 공급처별 하루 호출 수·오류 | | status `calls_today` |
| OVH·NAS 디스크 전후 | | `df`, nas-md status |
| 화면 점검(외부 호출 0, 회원 403) | | 화면·API |
| 야후 이관 미리보기·검증 | | 화면·`yahoo-verify` |

보고서에 키·회원 ID·NAS 주소·경로를 넣지 않는다. 보고서 원본은 저장소에 커밋하지 않는다.
