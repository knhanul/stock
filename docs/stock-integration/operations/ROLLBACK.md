# 백업·복구·되돌리기(STOCK-02·03·03A 배포용)

- 작성: 2026-12-20, STOCK-03A. 실제 운영 DB 는 이 단계에서 바꾸지 않았다. 아래 명령은 **배포 지시 후 운영자가** 실행한다.
- 근거: [소스] 저장소 확인(`ops.backup`·`ops.restore`·`jobs.backup`), [예시] compose 예시, [미확인] 운영 실제 경로.
- 원칙: 지우지 않는다(옆으로 옮겨 보존), 덮어쓰기 전에 사본, 체크섬 기록.

## 1. 되돌리기 요약

| 상황 | 방법 | DB 복원 필요 |
|---|---|---|
| 데이터 관리 화면만 문제 | `.env` 에 `STOCKAPP_DATA_AREA=0` → 웹 재시작 | 아니오 |
| 엄격 모드로 기존 기능이 막힘 | `STOCKAPP_OPS_ADMIN_STRICT` 제거 → 웹 재시작 | 아니오 |
| 새 코드 전체 문제 | 이전 이미지로: `docker tag story-stock:before-stock03 story-stock:latest && docker compose up -d story-stock story-stock-collector story-stock-toss` | 아니오(추가된 표 2개는 남아도 이전 코드가 읽지 않음) |
| DB 파일 손상(드묾) | 2절 백업에서 3절 절차로 복원 | 예 |

- 이번 변경은 마이그레이션이 **표 추가만**(`provider_check_log`, `provider_terms`)이라, 이전 코드로 돌아가도 DB 를 되돌릴 필요가 없다 [소스].
- 인증정보 표·`STOCKAPP_SECRETS_KEY` 는 바꾸지 않는다. 키 재등록·재암호화 없음.

## 2. 배포 전 백업

배포 직전, 장 마감 뒤에. 백업 크기만큼 디스크 여유를 먼저 본다(`host-precheck.sh` 3절, 진단 화면 "기존 SQLite 데이터" 용량).

### 2.1 이전 이미지 보존

```bash
docker tag story-stock:latest story-stock:before-stock03
docker images story-stock          # before-stock03 태그 확인
```

### 2.2 기존 운영 DB(stockapp.db) — 앱 백업 기능 [소스]

```bash
docker exec story-stock stockapp backup          # 실시세 모드: backup 작업과 같음(온라인 백업 + manifest + 오래된 것 정리)
```

- 결과: `<데이터 폴더>/backups/stockapp-YYYYMMDDTHHMMSS.db` + `.manifest.json`(sha256·표별 행 수·출처). SQLite 온라인 백업 API 라 수집기가 쓰는 중에도 일관된 사본.
- **주의**: 실시세 모드에서는 `backup_keep`(기본 14)개만 남기고 오래된 백업을 정리한다. 배포 전 사본을 오래 보존하려면 아래처럼 다른 이름 폴더로 복사한다.

```bash
docker exec story-stock sh -c 'd="$STOCKAPP_DATA_DIR"; mkdir -p "$d/backups-keep"; f=$(ls -1t "$d/backups"/stockapp-*.db | head -1); cp "$f" "$f.manifest.json" "$d/backups-keep/"; ls -l "$d/backups-keep"'
```

### 2.3 다른 SQLite 파일(toss.db·quotes.db·yahoo.db) — 앱 백업에 포함되지 않음 [소스]

읽기 전용으로 열어 SQLite 백업 API 로 사본을 만든다(원본 변경 없음). `toss.db` 는 수 GB 일 수 있어 디스크 여유를 먼저 확인한다.

```bash
docker exec story-stock python -c "
import os, sqlite3, time, hashlib
d = os.environ['STOCKAPP_DATA_DIR']; out = os.path.join(d, 'backups-keep', 'pre-stock03-' + time.strftime('%Y%m%d%H%M'))
os.makedirs(out, exist_ok=True)
for f in ('yahoo.db', 'quotes.db', 'toss.db'):
    p = os.path.join(d, f)
    if not os.path.exists(p): print(f, '없음'); continue
    src = sqlite3.connect(f'file:{p}?mode=ro', uri=True); dst = sqlite3.connect(os.path.join(out, f))
    src.backup(dst); dst.close(); src.close()
    h = hashlib.sha256(open(os.path.join(out, f), 'rb').read()).hexdigest()[:16]
    print(f, os.path.getsize(os.path.join(out, f)), 'bytes sha256', h)
"
```

- `toss_deep.db` 는 3년 백필 작업 임시 파일이라 필수는 아니다(필요하면 목록에 추가).
- 토스 워커 컨테이너가 다른 볼륨 위치를 쓰고 있다면([PRECHECK](PRECHECK.md) 4절 1) 토스 파일은 토스 컨테이너에서 같은 방식으로(`docker exec story-stock-toss ...`).
- 야후 원자재는 진단 화면 "야후 원자재 저장 현황" 의 **Markdown 내려받기**도 함께 남긴다(이전 전 기준값: 종목별 건수·기간·NULL·중복).

### 2.4 PostgreSQL Hot DB 인 경우 [소스·미확인]

앱 백업은 SQLite 만 지원한다. 운영이 PostgreSQL 이면 `pg_dump -Fc` 를 별도로(진단 화면 운영 DB 종류로 확인, U1).

### 2.5 NAS

NAS MySQL 은 이번 배포에서 표·데이터를 바꾸지 않는다. NAS 자체 백업 여부 **[미확인]**(U9).

## 3. 복원 절차(DB 파일 손상 시에만)

1. 백업 검증(기존 파일 덮어쓰지 않음 — 빈 새 폴더로 복원해 체크섬·표 건수·무결성 대조) [소스: `ops.restore`]:
   ```bash
   docker exec story-stock sh -c 'stockapp restore "$STOCKAPP_DATA_DIR/backups-keep/<파일>.db" /tmp/restore-check'
   ```
2. 세 컨테이너 정지: `docker compose stop story-stock-toss story-stock-collector story-stock`.
3. 현재 파일을 **지우지 않고** 옆으로 옮긴다(볼륨 안에서): `stockapp.db` → `stockapp.db.broken-<시각>`, 같은 이름의 `-wal`·`-shm` 도 함께 옮긴다.
4. 백업 파일을 `stockapp.db` 이름으로 복사.
5. 웹 먼저 시작 → 진단 화면에서 표·마이그레이션 확인 → 수집기·토스 워커 시작.
6. 백업 시각 이후 수집분은 빠진다 → 장중이었다면 다음 `backfill`·토스 채우기로 보완(기존 기능).

볼륨 안 파일을 옮길 때는 정지된 컨테이너 대신 임시 컨테이너를 쓴다(예: `docker run --rm -v stockapp-data:/v alpine sh -c 'cd /v/stockapp && mv stockapp.db stockapp.db.broken-$(date +%Y%m%d%H%M)'`). 볼륨 이름·하위 폴더는 운영 compose 기준으로 바꾼다 **[미확인]**.

## 4. 되돌린 뒤 확인

- `/api/health` 200, 오늘의 시장 화면, 수집기 하트비트(이전 코드는 기존 운영·설정 > 진단에서).
- 되돌린 이유와 시각을 HANDOFF 에 기록.
