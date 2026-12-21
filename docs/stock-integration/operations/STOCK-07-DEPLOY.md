# STOCK-07 배포·자동 수집 활성화 지시서(운영 담당: 그록봇)

- 작성: 2026-12-21. **이 문서는 절차만이다. 배포·main 병합·운영 NAS 쓰기·n8n 등록·자동 수집 활성화는 사용자의 별도 지시 후에만.**
- 대상 브랜치: `claude/project-thread-s7bdbw`(STOCK-06 `9bf2d43` 위). 최종 커밋은 [HANDOFF](../HANDOFF.md) 1절.
- 근거 표기: [소스] 저장소 확인, [예시] `deploy/*.example*` 기준(운영 이름은 다를 수 있음), [미확인] 운영 실제 설정.
- 함께 읽기: [STOCK-07-OPERATIONS](STOCK-07-OPERATIONS.md), [AUTO-COLLECTION](AUTO-COLLECTION.md), [GAP-RECOVERY](GAP-RECOVERY.md), [N8N-AUTO-COLLECTION](N8N-AUTO-COLLECTION.md), [STOCK-06-DEPLOY](STOCK-06-DEPLOY.md).

## 0. 금지(이 문서 전체에 적용)

- 토스 워커·키움 수집기 **재시작·설정 변경 금지**. 토스 3년 백필(12/27 전후 완료 예상)을 건드리지 않는다.
- 운영 `.env`·compose·NAS DB 설정 변경 금지(아래 4절의 선택 환경변수는 사용자 승인 시에만). 보관 기간 변경·기존 데이터 삭제·VACUUM 금지.
- 기존 n8n 워크플로(backup·sync-master·reconcile·archive-nas) 변경 금지. 새 워크플로는 9절 하나만.
- 키·회원 ID·DSN·NAS 주소·서버 경로·토큰을 출력·보고서에 넣지 않는다.

## 1. 배포 전 점검 [소스]

| 구분 | 내용 | 영향 |
|---|---|---|
| 웹 코드 | `autocollect/` 패키지 신규, `backfill/engine`·`extract/adapters`·`extract/model`·`api`·`cli`·`settings` 소폭 수정, 화면 번들 교체(`/data/schedule`·`/data/gaps`) | 웹 이미지 |
| 운영 DB(OVH) | **마이그레이션 008**: 새 표 4개(`ac_schedule`·`ac_link`·`ac_run`·`ac_gap_note`). 추가만. 웹 시작 때 자동 적용 | 작은 표 |
| NAS | **스키마 변경 없음.** 쓰기는 워커 실행 때만(`md_*`, `md_collection` job_kind `auto`, `md_gap`). 달력 가져오기는 `--yes` 때만 | 승인 후 |
| 외부 호출 | 새 경로 없음(허용 목록 그대로). 공급처 `Retry-After` 헤더를 읽기만 추가 | 조회 전용 |
| 프로세스 | 수집 워커 `stockapp md-auto worker` 가 STOCK-06 `md-backfill worker` 를 **대체**(같은 잠금, 과거 수집 task 도 처리) | 7절 |
| 내부 API | 기존 `/api/internal/jobs/<job>` 에 `md-auto` 추가(같은 토큰) | n8n 9절 |

```bash
cd <저장소>
git fetch origin claude/project-thread-s7bdbw && git log --oneline -5 origin/claude/project-thread-s7bdbw
df -h / ; free -m
docker ps --format '{{.Names}} {{.Image}} {{.Status}}'     # 기록만
```

## 2. STOCK-06 선행 확인

- STOCK-06 이 운영에 배포되었는지 확인한다(시스템 진단 `/data/system` 의 빌드 커밋, `docker exec <웹> stockapp md-backfill status` 가 동작하면 007 적용됨). **이 작업에서는 STOCK-06 운영 배포 근거를 찾지 못했다.** 배포 전이면 STOCK-07 이 STOCK-06 을 포함하므로 [STOCK-06-DEPLOY](STOCK-06-DEPLOY.md) 5절(이용조건 등록)까지 같이 진행한다(007·008 이 함께 적용됨).
- 이용조건(장기 저장·자동 수집)이 하나도 허용되지 않았으면 자동 수집 대상은 0 이다(정상).

## 3. NAS 스키마 변경 여부

없음. `docker exec <웹> stockapp nas-md status` 의 `schema_version` 이 그대로인지만 확인(읽기 전용).

## 4. 환경변수(모두 선택, 기본값으로 동작)

| 변수 | 기본 | 언제 바꾸나 |
|---|---|---|
| `STOCKAPP_MD_AUTO_ENABLED` | 1 | 자동 수집 화면·신호를 통째로 끌 때 0 |
| `STOCKAPP_MD_AUTO_SCHEDULER` | n8n | n8n 을 쓰지 않을 때 `worker`(워커가 스스로 15분마다 판단). 둘 다 쓰지 않는다 |
| `STOCKAPP_MD_AUTO_TICK_MIN` | 15 | 판단 간격 |
| `STOCKAPP_MD_AUTO_LOG_DAYS` | 45 | 실행 신호 기록 보관 |

`STOCKAPP_INTERNAL_TOKEN` 은 기존 값을 그대로 쓴다(새 토큰 불필요).

## 5. 웹 배포 [예시]

```bash
git checkout <최종 커밋>
docker build -f deploy/Dockerfile.example \
  --build-arg STOCKAPP_BUILD_COMMIT=$(git rev-parse HEAD) --build-arg STOCKAPP_BUILD_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ) \
  -t story-stock:stock07 .
docker compose up -d --no-deps <웹 서비스 이름>          # 웹만 교체. 수집기·토스 워커는 그대로
curl -s http://127.0.0.1:8765/api/health
docker exec <웹> stockapp md-auto status | head -30      # 008 적용, 연결 수, 모두 '꺼짐'이 정상
```

장 마감 뒤 배포 권장. 되돌리기: 이전 태그로 웹만 교체(008 표는 남아도 이전 코드가 쓰지 않음). 화면 `/data/schedule` 이 열리고 요약 10칸이 보이는지, 회원 계정은 403 인지 확인.

## 6. 계획 확인(외부 호출 0)

```bash
docker exec <웹> stockapp md-auto plan > /tmp/s07-plan.json      # 연결별 판정 전체(외부·NAS 0)
docker exec <웹> stockapp md-auto due                             # 지금 수집 대상(켜진 것이 없으면 0)
docker exec <웹> stockapp md-auto calendar-show | head -40         # 시장별 마감 시각(한국 환산, 서머타임)
```

## 7. 수집 워커 실행 [예시, 미확인: 운영 이름·네트워크]

- STOCK-06 백필 워커가 돌고 있으면 **먼저 멈추고**(`docker stop story-stock-backfill`, 현재 구간 마친 뒤 종료) 같은 자리에 `md-auto worker` 를 띄운다. 워커는 하나만 돈다(둘째는 '다른 수집 워커가 실행 중'으로 끝남).
- 표본 단계: 웹 컨테이너 안에서 한 번만.

```bash
docker exec <웹> stockapp md-auto worker --once
```

- 상시 실행(사용자 승인 후): 같은 이미지로 별도 컨테이너(compose 파일 수정 없음).

```bash
docker run -d --name story-stock-mdworker --env-file <.env 경로> \
  -e STOCKAPP_MODE=live -e STOCKAPP_DATA_DIR=/data/stockapp -e TZ=Asia/Seoul \
  -v <웹과 같은 자료 볼륨>:/data --network <웹과 같은 네트워크> --restart unless-stopped --memory 512m \
  story-stock:stock07 stockapp md-auto worker --intensity low --quiet 08:30-16:00
docker logs --tail 50 story-stock-mdworker
```

`--quiet` 은 **과거 일괄 수집(백필)에만** 적용된다. 매일 자동 수집·누락 복구·탐색은 쉬는 시간에도 진행한다(장중 부담은 작음: 연결당 하루 몇 회).

## 8. 소수 지표 시험(사용자 승인 범위 안)

1. 화면 `/data/schedule` 에서 2~3개만 선택 → '선택 N개 활성화'(예: 미국 국채 10년 FRED, VIX 한투, S&P500 한투). 이용조건이 허용되지 않은 지표는 켜지지 않고 사유가 나온다(정상).
2. '실행 계획 미리보기'(외부 0) → '지금 자동 수집 판단 실행'(대기열만) → `docker exec <웹> stockapp md-auto worker --once`.
3. 확인: 목록의 최종 데이터 기준일·최종 정상 수집·최근 수집 건수, `stockapp md-auto status`, NAS 읽기 전용 SQL:

```sql
SELECT job_kind, state, COUNT(*) FROM md_collection WHERE job_kind='auto' GROUP BY 1,2;
SELECT series_id, provider_id, MAX(trade_date) FROM md_daily WHERE provider_id<>'toss' GROUP BY 1,2;
SELECT series_id, provider_id, MAX(obs_date) FROM md_observation GROUP BY 1,2;
```

4. 같은 판단을 다시 실행 → 등록 0(이미 최신), `md-auto status` 의 rows_new 0.

## 9. n8n 등록(사용자 승인 후)

1. [`deploy/n8n/md-auto.workflow.example.json`](../../../deploy/n8n/md-auto.workflow.example.json) 가져오기(가져오면 꺼진 상태).
2. n8n 환경변수 `STOCKAPP_BASE_URL`(웹 내부 주소, 기존 워크플로와 같은 값), `STOCKAPP_INTERNAL_TOKEN`(기존 값) 확인. 워크플로 본문에 평문으로 넣지 않는다.
3. 한 번 수동 실행 → 응답 200, `ok:true`. 응답의 `external_calls` 는 0 이어야 한다.
4. 활성화. 지표별 워크플로를 만들지 않는다. `STOCKAPP_MD_AUTO_SCHEDULER=worker` 로 운영한다면 이 워크플로는 켜지 않는다.

## 10. 활성화 순서(권장)

1. 8절 소수 지표로 1~2일 관찰(제공 지연·실패 여부).
2. 핵심 12지표 중 수집 가능한 것(화면 '오늘의 시장 이야기 준비 현황').
3. 공급처별 일괄(화면 '공급처별 일괄 켜기'): FRED → 한투 → ECOS → 공공데이터.
4. 경제통계(G 분류)는 마지막. 발표 주기 판정이 맞는지 하루 한 번 확인 기록을 본다.
5. 토스 3년 백필이 끝나기 전에는 과거 누락 복구 범위가 커지지 않게, 처음 일주일은 '누락 데이터 관리'에서 결과만 확인.

## 11. 중복 확인

- n8n 신호가 겹쳐도 판단은 잠금으로 하나만(`skipped:"busy"`), 같은 연결에 진행 중 작업이 있으면 새로 만들지 않는다.
- 확인: `/data/schedule` '최근 실행 신호'의 등록 수, `SELECT series_id, provider_id, COUNT(*) FROM md_daily GROUP BY series_id, provider_id, trade_date, adjust HAVING COUNT(*)>1 LIMIT 5;`(결과 없어야 함, NAS 읽기 전용).

## 12. 장애 복구

| 상황 | 표시 | 조치 |
|---|---|---|
| NAS 끊김 | 'NAS 연결 대기' | 자동 재연결. 공급처 호출을 멈추므로 OVH 에 쌓이지 않음. 복구 후 이어받기 |
| n8n 멈춤 | '신호 끊김' 경고 | n8n 확인. 돌아오면 빠진 기간 자동 따라잡기 |
| 워커 멈춤 | '수집 워커 꺼짐' | 컨테이너 재실행(이어받기) |
| 인증 만료 | '실패(관리자 확인 필요)' 인증 만료 | `/data/providers` 에서 인증정보 갱신 → 다음 판단에서 자동 재시도 |
| 이용조건 변경 | '수집 불가(조건 미충족)' | 의도된 동작 |
| 장기 누락 | '누락 데이터 관리' 확정 누락·관리자 확인 필요 | 원인 확인 후 선택 재수집 또는 사유 적고 무시 |

## 13. 중지

| 하고 싶은 것 | 방법 |
|---|---|
| 전체 잠깐 멈춤 | 화면 '전체 일시정지'(또는 `stockapp md-auto pause --reason …`) → '전체 재개'(`resume`) |
| 특정 지표·공급처 끄기 | 화면 선택 중지·공급처별 끄기(또는 `md-auto disable --links …`/`--provider …`) |
| 신호 끄기 | n8n 워크플로 비활성화 |
| 기능 전체 끄기 | `STOCKAPP_MD_AUTO_ENABLED=0` 후 웹 재시작(사용자 승인) |
| 워커 끄기 | `docker stop story-stock-mdworker` |

## 14. 운영 검증 보고서(결과 보고 양식)

| 항목 | 결과 | 근거 |
|---|---|---|
| 배포 커밋·이미지 태그, 웹만 교체 | | `docker ps`, 시스템 진단 |
| 마이그레이션 007·008 | | `md-auto status` |
| STOCK-06 백필 워커 → md-auto 워커 교체 여부 | | `docker ps` |
| 켠 지표 목록·제외 사유 | | 화면 |
| 8절 소수 지표 결과(건수·기준일·반복 0) | | 화면·SQL |
| n8n 등록·첫 응답 | | n8n 실행 기록(토큰 제외) |
| 하루 보고서(MD) 첨부 | | `stockapp md-auto report --period yesterday --format md` |
| 제공 지연이 반복된 연결(공개 시각 조정 필요) | | 화면 '현재 상태' |
| 누락 탐색 결과(확정·의심 수) | | `/data/gaps` |
| OVH·NAS 디스크 전후 | | `df`, `nas-md status` |

보고서에 키·회원 ID·NAS 주소·경로·토큰을 넣지 않는다. 보고서 원본은 저장소에 커밋하지 않는다.
