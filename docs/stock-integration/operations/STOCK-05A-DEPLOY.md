# STOCK-05A 배포·운영 검증 지시서(운영 담당: 그록봇)

- 작성: 2026-12-21. **이 문서는 절차만이다. 배포·main 병합·운영 NAS 쓰기는 사용자의 별도 지시 후에만.**
- 대상 브랜치: `claude/project-thread-b709a5`(운영 STOCK-05 `80836f9` 위). 최종 커밋은 [HANDOFF](../HANDOFF.md) 1절.
- 근거 표기: [소스] 저장소 확인, [예시] `deploy/*.example*`, [미확인] 운영 실제 설정.

## 0. 금지

- 토스 워커·수집기 **재시작 금지**(토스 3년 백필 완료 예상 2026-12-27 전후). 웹 컨테이너만 바꾼다.
- 운영 `.env`·compose·다른 컨테이너·수집기 운영 설정 변경 금지. NAS DB 설정(`max_allowed_packet`·sql_mode) 변경 금지.
- 새 자동 일정(n8n) 등록 금지, 전체 과거 데이터 수집 실행 금지.
- 실제 키·회원 ID·DSN·서버 경로를 출력·복사·보고서에 넣지 않는다.
- 자료 삭제·VACUUM 금지. `md_collection` 이력 행은 지우지 않는다.

## 1. 변경 범위 [소스]

| 구분 | 내용 | 영향 |
|---|---|---|
| 웹 코드 | `extract/verify_state·units·readiness·supply.py` 신규, `extract/*`·`mdcatalog`·`mdnas`·`provider_registry`·`api`·`cli` 수정, 화면 번들 교체 | 웹만 |
| 운영 DB(OVH) | **마이그레이션 없음** | — |
| NAS | **스키마 변경 없음**. 새 지표 28개는 `nas-md seed` 로 사전 행 추가(명시 실행), verify_status 보정은 `extract rebuild-verify --execute`(명시 실행) | 승인 후 |
| 외부 호출 | 허용 목록 추가: 한투 국내 업종 일별(FHKUP03500100)·시장별 투자자 일별(FHPTJ04040000), 공공데이터 KRX 상장종목(`confirmed=False`). ECOS 항목 `*AA` 허용 | 조회 전용 |
| 새 API | `GET /api/data/extract/candidates`, `GET /api/data/extract/candidates/export?format=md|json`(관리자) | 외부·NAS 호출 없음 |
| 새 CLI | `stockapp extract rebuild-verify [--execute] [--all-rows]`, `stockapp extract candidates [--format md|json] [--out 파일]` | — |
| 환경변수 | 새 것 없음 | — |

## 2. 웹 배포 [예시 — 운영 이름은 확인 후]

```bash
cd <저장소>
git fetch origin claude/project-thread-b709a5 && git checkout <최종 커밋>
docker build -f deploy/Dockerfile.example \
  --build-arg STOCKAPP_BUILD_COMMIT=$(git rev-parse HEAD) \
  --build-arg STOCKAPP_BUILD_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ) \
  -t story-stock:stock05a .
docker compose up -d --no-deps <웹 서비스 이름>     # 수집기·토스 워커는 건드리지 않음
```

장 마감 뒤 배포 권장. 세 서비스가 같은 이미지 태그를 쓰면 새 태그를 **웹에만** 지정한다.

## 3. 배포 직후 확인(외부 호출 없음)

```bash
curl -s http://127.0.0.1:8765/api/health
docker exec <웹> stockapp extract status
docker exec <웹> stockapp extract candidates --format md --out /tmp/stock-06-candidates.md && docker exec <웹> head -30 /tmp/stock-06-candidates.md
```

## 4. NAS 반영(사용자 승인 후, 백필 쉬는 시간, 순서대로)

```bash
# 4-1 새 지표 사전 행(28개) — 먼저 계획만
docker exec <웹> stockapp nas-md seed            # 추가·변경 예정 건수만(쓰기 없음)
docker exec <웹> stockapp nas-md seed --yes      # 멱등. '검증:' 으로 시작하는 verify_status 는 덮어쓰지 않음

# 4-2 verify_status 보정 — 기본 dry-run
docker exec <웹> stockapp extract rebuild-verify              # 바뀔 행만 표시(old → new, 상태, 마지막 성공·최근 시도)
docker exec <웹> stockapp extract rebuild-verify --all-rows   # 전체 행 보기(선택)
docker exec <웹> stockapp extract rebuild-verify --execute    # UPDATE 만(verify_status·md_collection.state). 삭제 없음
docker exec <웹> stockapp extract rebuild-verify              # 다시 실행 → changes 0 이어야 함

# 4-3 이후 새 검증 결과 보내기(기존 명령)
docker exec <웹> stockapp extract push-nas
docker exec <웹> stockapp extract push-nas --yes
```

확인할 것:
- 4-2 dry-run 의 `history_rows` 가 운영 82(그 뒤 추가분 포함)와 맞는지, `not_registered` 가 4-1 이후 비었는지(남으면 후보 그대로 두고 보고).
- 이전 '검증:실패' 14건이 '인증정보미등록'·'구현확인필요'·'워커연동필요'로 바뀌고, 실제 수신 성공 20건은 '실제수신 성공YYMMDD' 유지.
- `SELECT COUNT(*) FROM md_collection WHERE job_kind='extract_check'` 가 실행 전후 같음.

## 5. 관리자 화면 점검표(`/data/extract`)

| # | 확인 | 기대 |
|---|---|---|
| 1 | 화면 열기 | 외부 호출 없음, 위 요약 7칸 + 아래 집계 7칸(표준 지표 62·공급처 연결 77, 칸마다 '지표 기준/연결 기준') |
| 2 | '최근 실제 호출 실패' | 미등록·구현 확인 필요·워커 연동 필요는 포함 안 됨 |
| 3 | 추출 대상 표 '검증 상태' | 실제 수신했던 연결은 '실제 수신 성공', 키를 지운 경우에도 성공 유지 + '현재 인증정보 미등록' 메모 |
| 4 | '마지막 성공 · 최근 시도' 열 | 성공 시각과 이후 시도(상태)가 따로 보임 |
| 5 | '현황 보기' | 분류 8종·핵심만·미확보만·READY 만 필터, 열(주/보조·수신 상태·첫 성공/최근 확인·DB 보유 기간·장기 저장·NAS 적재·미확인 사유) |
| 6 | 후보 MD/JSON | 파일명 `stock-06-candidates-*`, 키·회원 ID 없음 |
| 7 | 조회 방식 '과거 조회 가능 범위 탐색' | '탐색 표본'(기본·위기 구간 5개·전체) 선택 가능 |
| 8 | 한투 국내 업종코드 후보 | 숫자 4자리만 추가됨 |
| 9 | 일반 회원 | 차단 / API 403 |

## 6. 운영 추출 검증(소량, 관리자 실행, 사용자 승인 범위 안)

1. ECOS 생산자물가 `ECO.KR.PPI|ecos|404Y014/*AA` 최근 1년 → 수신 확인.
2. 한투 코스피 `IDX.KR.KOSPI|kis|0001` 최근 20거래일 → 수신, 거래량·거래대금 단위 확인.
3. 한투 코스피 투자자 4종(`FLOW.KR.KOSPI.*`) 최근 5일 → 값·단위 확인.
4. 범위 탐색 + 위기 구간: 한투 코스피 0001(호출 약 5~10회).
5. 공공데이터 KRX 상장종목 `~DATAGO:listed`(오퍼레이션 이름 추정) 1회 → 응답 확인(U27).
6. FRED 키가 등록돼 있으면 필수 18개 중 DGS10·T10Y2Y·DFEDTARU·CPIAUCSL 4개만.
7. 보고서 MD + 후보 MD 를 사용자에게 전달. 그 뒤 `push-nas`(4-3).

## 7. 되돌리기

- 웹 이미지를 이전 태그(`80836f9`)로 되돌린다. OVH DB 변경 없음.
- `rebuild-verify --execute` 결과는 이전 코드에서도 읽힌다(값이 '검증:' 접두). 되돌릴 필요가 있으면 dry-run 출력(old 값)을 보관해 두었다가 사용자 승인 후 같은 키로 UPDATE.

## 8. 결과 보고 양식

| 항목 | 결과 | 근거 |
|---|---|---|
| 배포 커밋·이미지 태그, 웹만 재시작 | | 시스템 진단·`docker ps` |
| seed 추가 건수 | | 4-1 출력 |
| rebuild-verify dry-run 변경 수·not_registered | | 4-2 출력 |
| execute 후 재실행 changes | | 4-2 |
| md_collection 건수 전후 | | SQL |
| 점검표 1~9 | | 화면 |
| 6절 항목별 상태·수신 기간·단위 | | 보고서 MD |
| 외부 호출 합계 | | 결과 카드 |
