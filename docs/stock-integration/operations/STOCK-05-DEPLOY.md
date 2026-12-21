# STOCK-05 배포·운영 검증 지시서(운영 담당: 그록봇)

- 작성: 2026-12-21. **이 문서는 절차만이다. 배포·main 병합은 사용자의 별도 지시 후에만.**
- 대상 브랜치: `claude/project-thread-t9084h`(STOCK-04 `7e03312` 위). 운영 웹은 2026-12-21 실측 `7e03312`, 수집기 `ca3aa76`, 토스 `e22a62b`.
- 근거: [소스] 저장소 확인, [예시] `deploy/*.example*`, [미확인] 운영 실제 설정.

## 0. 금지(지시 21절)

- 토스 워커·수집기 **재시작 금지**(토스 3년 백필 완료 예상 2026-12-27 전후). 웹 컨테이너만 바꾼다.
- 운영 `.env`·compose·다른 컨테이너 변경 금지. NAS `max_allowed_packet`·sql_mode 등 DB 설정 변경 금지.
- 운영 NAS 에 스키마 적용·쓰기 금지(이 문서 6절은 사용자 승인 후 별도).
- 실제 키를 출력·복사·문서에 기록 금지. 보고서에 키·회원 ID·DSN·서버 경로를 넣지 않는다.
- 자료 삭제·VACUUM·보관 기간 변경 금지. 새 자동 일정(n8n) 추가 금지.

## 1. 변경 범위 [소스]

| 구분 | 내용 | 영향 |
|---|---|---|
| 웹 코드 | `src/stockapp/extract/*` 신규, `api.py`·`provider_hub.py`·`sysdiag.py`·`mdnas.py`·`cli.py`·`settings.py` 수정, 화면 번들 교체 | 웹만 |
| 운영 DB | `006_extract_check.sql`(새 표 1개 + 색인 2개, 추가만). **웹 시작 시 자동 적용** | 기존 표 무변경 |
| 외부 호출 | 웹의 기존 매크로 조회·공급처 연결 확인도 이제 조회 전용 허용 목록을 거친다(같은 경로라 동작 같음) | 목록 밖 주소는 차단 |
| 환경변수 | 새 필수 없음. 선택 `STOCKAPP_EXTRACT_ENABLED`(기본 1) | — |
| 이미지 | 선택: 빌드 인자 `STOCKAPP_BUILD_COMMIT`·`STOCKAPP_BUILD_TIME`(진단에 배포 커밋 표시) | 넘기지 않아도 동작 같음 |
| 수집기·토스 워커 | 코드 경로(`live/`) 변경 없음 | 재시작 불필요 |

## 2. 배포 전 점검

1. `git log --oneline -1` 이 이 브랜치 최신 커밋인지, `git status` 가 깨끗한지.
2. 디스크 단계(저장공간 관리) 80% 미만. 이미지 빌드 여유 확인.
3. 운영 DB 백업(기존 절차, [ROLLBACK](ROLLBACK.md)): `stockapp backup` 또는 n8n 03:00 백업 결과 확인.
4. 토스 백필 쉬는 시간 확인(08:00~17:00 KST 는 장중 수집, 배포는 장 마감 뒤 권장).

## 3. 웹 배포 [예시 — 운영 compose 이름은 확인 후]

```bash
cd <저장소>
git fetch origin claude/project-thread-t9084h && git checkout <해당 커밋>
docker build -f deploy/Dockerfile.example \
  --build-arg STOCKAPP_BUILD_COMMIT=$(git rev-parse HEAD) \
  --build-arg STOCKAPP_BUILD_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ) \
  -t story-stock:stock05 .
# 운영 compose 에서 웹 서비스만 새 이미지로 다시 만든다(수집기·토스 워커는 건드리지 않음)
docker compose up -d --no-deps <웹 서비스 이름>
```

- 세 서비스가 같은 이미지 태그를 쓰는 구성이면 태그를 새로 붙여 **웹 서비스에만** 지정한다(D-053·워커 이미지 통일 금지 원칙).
- 운영 이미지 빌드 방식이 예시와 다르면 그 방식에 빌드 인자 두 개만 더한다.

## 4. 배포 직후 확인(외부 호출 없음)

1. `curl -s http://127.0.0.1:8765/api/health` 정상.
2. 웹 로그에 마이그레이션 오류 없음. `stockapp extract status` → `{"table": true, ...}`.
3. 관리자 로그인 → 데이터 관리 > 수집 관리 > **데이터 추출 검증** 열림. 상단 '외부 공급처 호출 막힘' 안내가 없어야 함(실시세·로그인 서버).
4. 시스템 진단(`/data/system`):
   - 토스 자료 기간이 `—~—` 대신 날짜(또는 '확인 불가(이유)')로 보임.
   - NAS 상태: 확인 기록이 없으면 '확인 전', 저장공간 관리에서 확인한 적이 있으면 그 결과(출처 'DB 저장').
   - 앱: 진단 프로세스 '웹', 가동 시간 기준 표시. 배포 커밋이 빌드 인자 값과 같음.
   - CLI 진단: `docker exec <웹> stockapp diag --out /tmp/diag.md` → 'CLI 진단(…)' + '웹 서버 가동 시간(초)'이 따로 보임.
5. 기존 화면 회귀: 데이터 공급처(공급처별 '실제 수신·저장 보유·수집 상태' 열 추가), 데이터 수집(매크로·야후), 저장공간 관리, 시장 화면.

## 5. 운영 추출 검증(관리자 실행, 소량 실호출 — 사용자 승인 범위 안)

[EXTRACTION-VERIFY](EXTRACTION-VERIFY.md) 2절 순서. 권장 1회:

1. `핵심 15개(주 공급처)` · 최근 20거래일 · 외부 추출 → 계획(예상 호출 약 20회 내외) → 실행.
2. `야후 원자재 9개` · 저장 자료 조회 → 외부 호출 0.
3. FRED 키가 등록돼 있으면 `RATE.US.UST10Y`(한투·FRED) 비교, `IDX.US.VIX` 비교.
4. 공공데이터포털 코스피 1건, ECOS 매매기준율 1건. ECOS '통계표·항목 찾기'로 국고채 3년 항목 확인(버튼마다 1회).
5. 과거 범위 탐색은 지표 2~3개만(지표당 최대 9회).
6. **보고서 MD** 내려받기(`stock-extraction-check-*.md`)를 사용자에게 전달.

보고에 적을 것: 항목별 상태·수신 기간·건수·단위 판정·품질 요약, 실패 항목의 오류 유형, 공공데이터 V3 주식·ETF 오퍼레이션 응답(확인 필요 여부), ECOS 국고채 3년 통계표·항목 코드, 한투 원자재·국채 응답, 호출 수 합계. 값은 보고서에 없으므로 필요하면 화면 캡처(키·회원 ID 가림).

## 6. (선택, 사용자 승인 후) 결과 메타데이터 NAS 보내기

선행: NAS md 스키마 적용([NAS-MIGRATION](NAS-MIGRATION.md) 3절). 백필 쉬는 시간에:

```bash
docker exec <웹> stockapp extract status
docker exec <웹> stockapp extract push-nas          # 건수만(쓰기 없음)
docker exec <웹> stockapp extract push-nas --yes    # md_collection(job_kind=extract_check) + md_series_source.verify_status
```

- 새 NAS 표 없음. 묶음 크기는 `max_allowed_packet`(1MiB) 안으로 자동 분할. 실패하면 로컬 `nas_state='전송 실패'` 로 남고 다시 실행하면 그것만 보낸다(중복 없음).

## 7. 되돌리기

- 웹 이미지를 이전 태그(`7e03312`)로 되돌리면 된다. `extract_check` 표는 남아도 이전 코드가 쓰지 않는다(삭제 불필요).
- NAS 에 보낸 경우: `md_collection` 의 `job_kind='extract_check'` 행과 `verify_status` 가 `검증:` 으로 시작하는 값만 해당(삭제는 사용자 승인 후, 작은 단위로).

## 8. 결과 보고 양식

| 항목 | 결과 | 근거(명령·화면) |
|---|---|---|
| 배포 커밋·이미지 태그 | | 시스템 진단 '배포 커밋' |
| 웹만 재시작했는지 | | `docker ps` 시작 시각 |
| 006 마이그레이션 | | `stockapp extract status` |
| 진단 16절 4항목 | | 진단 MD |
| 핵심 15개 실행 결과 | | 보고서 MD |
| 확인된 코드(ECOS·공공데이터·한투) | | 화면 |
| 외부 호출 합계 | | 결과 카드 |
| 이상·오류 | | |
