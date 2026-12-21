# 인수인계 (최신)

- 갱신: 2026-12-21, STOCK-05A 종료 시점
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계·운영 문서 순서로 읽는다. 이전 대화 기억에 의존하지 않는다.

## 1. 현재 개발 단계

STOCK-05A(운영 검증 결과 반영 및 금융데이터 수집 대상 확대) **개발 완료(합성 검증)**. 운영 서버·운영 NAS·실제 인증정보 사용 없음, 대량 수집·자동 일정 등록 없음. STOCK-06 은 사용자 요청 후 시작.

- 브랜치: `claude/project-thread-b709a5`(운영 STOCK-05 `80836f9` 위). PR·main 병합·배포 없음. 최종 커밋은 이 문서를 포함한 브랜치 최신 커밋(`git log -1`).
- 운영(2026-12-21 보고): 웹 STOCK-05 `80836f9` 배포, push-nas 82행 전송, 토스 3년 백필 진행 중(완료 예상 12/27 전후), NAS MySQL 5.6.30 `max_allowed_packet` 1MiB.
- 운영 결과 보고서 6종 원본은 저장소에 커밋하지 않았다. 필요한 사실은 [stages/STOCK-05A](stages/STOCK-05A.md) 1절에 요약.

## 2. 마지막 완료 작업

- 검증 상태 11종·마지막 성공/최근 시도 분리·성공 보존(`extract/verify_state.py`), NAS verify_status 재계산(원본 이력 기준)과 보정 CLI `stockapp extract rebuild-verify`(dry-run 기본, `--execute`).
- ECOS `*AA` 정밀 허용, 단위 정규화·정의 꼬리표(`extract/units.py`), 집계 지표/연결 기준 분리.
- 지표 34 → 62(연결 46 → 77): ECOS 9, FRED 필수 18 + 목표 범위 2, 코스피200·코스닥150(코드 미확인), 코스피 투자자 4종. 한투 국내 업종 일별(FHKUP03500100)·시장별 투자자(FHPTJ04040000), 공공데이터 KRX 상장종목 표본, 활용 신청 필요 상태, 위기 구간 표본, 확인/추정 기간 분리, 발표일 미상 스냅샷 차단.
- NAS 적재 준비 7상태(`extract/readiness.py`), 수급 조사 목록(`extract/supply.py`), 후보 API·MD/JSON 내려받기·CLI `stockapp extract candidates`.
- `/data/extract` 확장(집계 7칸, 수집 대상 현황 카드·필터·내려받기, 검증 상태·마지막 성공/최근 시도 열, 탐색 표본, 한투 업종코드 후보).
- 문서: [stages/STOCK-05A](stages/STOCK-05A.md), [STOCK-05A-DEPLOY](operations/STOCK-05A-DEPLOY.md)(그록봇 명령·관리자 점검표), [DATA-COLLECTION-CANDIDATES](operations/DATA-COLLECTION-CANDIDATES.md), [KOREA-LONG-HISTORY](operations/KOREA-LONG-HISTORY.md), [MARKET-SUPPLY-DEMAND](operations/MARKET-SUPPLY-DEMAND.md), [STOCK-06-READINESS](operations/STOCK-06-READINESS.md), [PROVIDER-COVERAGE](operations/PROVIDER-COVERAGE.md) 갱신. 결정 D-074~D-086, 미확인 U26~U30.

## 3. 변경된 파일

[stages/STOCK-05A.md](stages/STOCK-05A.md) 5절.

## 4. DB 변경 사항

- OVH 운영 DB: 없음.
- NAS: 스키마 변경 없음. 운영 반영은 명시 실행만 — `stockapp nas-md seed --yes`(새 지표 28개 사전 행), `stockapp extract rebuild-verify --execute`(verify_status·md_collection.state UPDATE, 삭제 없음).

## 5. 테스트 결과(2026-12-21, Python 3.13 `/tmp/v`, Node 22, Chromium, docker `mysql:5.6.51`)

- `pytest`(STOCKAPP_TEST_MYSQL56 지정, 전체): 580 통과·6 건너뜀. 전체 실행 중 `tests/test_wide.py::test_quote_round_batches_and_change` 1회 실패 → 단독 재실행 통과(이전 단계부터 알려진 일시 실패, 이번 변경과 무관).
- 신규 `tests/test_stock05a.py` 65개 통과(MySQL 5.6 판 포함).
- `npm run typecheck`·`npm run build` 통과.
- e2e: 신규 `stock05a` 33/33, `stock05` 32/32(기대값 갱신), `run` 32/32, `ux` 138/138, `stock02` 44/44(첫 세 번 '관리자 미설정 /ops 오류 상자' 일시 실패 → 네 번째 통과, 알려진 일시 실패), `stock03` 35/35, `stock03a` 29/29, `stock04` 36/36(MySQL 지정, 지표 수 62 로 갱신).

## 6. 알려진 문제

- 시험 DB 기준 READY 0: 장기 저장 허용(이용조건 long_term '허용 확인') 기록이 없으면 READY 가 될 수 없다(의도된 규칙, U8a).
- 한투 국내 업종의 과거 범위·단위(U26), KRX 상장종목 오퍼레이션 이름(U27), 협회 통계(U28), Y0202 정의(U29), HY OAS 저장(U30) 미확인.
- 추출 결과 값은 서버 메모리(재시작 시 사라짐, 메타데이터 이력만).
- 이전 단계 알려진 문제(U21~U23, 워커 이미지 버전 불일치 유지 등)는 그대로.

## 7. 미완료 작업(사용자)

1. 웹 배포 판단([STOCK-05A-DEPLOY](operations/STOCK-05A-DEPLOY.md)): 웹만 교체, 수집기·토스 워커 재시작 금지.
2. 승인 시 NAS: `nas-md seed` → `extract rebuild-verify`(dry-run 확인 후 `--execute`).
3. 관리자 소량 검증(배포 문서 6절): PPI `*AA`, 한투 코스피·투자자, 위기 구간 표본, KRX 상장종목, FRED 키 등록 후 4개.
4. 공급처별 장기 저장 허용(U8a)을 데이터 공급처 > 이용조건에 기록 → READY 후보 확정.

## 8. 다음 작업: STOCK-06 과거 데이터 NAS 직접 적재(요청 받은 뒤)

1. 대상은 `/data/extract` '수집 대상 현황' READY 만(후보 JSON). [STOCK-06-READINESS](operations/STOCK-06-READINESS.md) 3절 체크리스트.
2. 추출 어댑터(`extract/adapters.py`) 페이지·오류 분류와 `mdnas.upsert_*`(1MiB 묶음·발표판·snapshot_guard)를 재사용.
3. 토스 백필 완료 뒤, 장중 정지·디스크 단계 확인.

## 9. 다음 작업자 주의사항

- 검증 상태는 `verify_state.fold` 한 곳에서 계산한다. 미등록·미구현을 실패로 기록하지 말 것. NAS verify_status 는 원본 이력에서 다시 계산(새 행만으로 덮어쓰지 않음).
- 단위는 `extract/units.py` 로 비교(소문자 변환 금지). 정의가 다른 공급처 값은 병합하지 않는다(D-082).
- 외부 호출은 `extract/allowlist.py` 목록 경로만, 코드 형식은 `fullmatch`. 업종코드·오퍼레이션 이름을 짐작해 `confirmed=True` 로 두지 않는다.
- 발표일 모르는 경제통계를 과거 시점 값으로 넣지 않는다(`snapshot_guard`).
- 화면 열기·현황 보기에 외부·NAS 호출을 넣지 않는다(e2e 가 호출 0 확인). 토스·키움 토큰 웹 발급 금지, 야후 원본 외부 공개·AI 전송 금지.

## 10. 확인해야 할 설계 문서

STOCK-06: [design/07](design/07-COLLECTION-PLAN.md), [operations/STOCK-06-READINESS](operations/STOCK-06-READINESS.md), [operations/DATA-COLLECTION-CANDIDATES](operations/DATA-COLLECTION-CANDIDATES.md), [operations/KOREA-LONG-HISTORY](operations/KOREA-LONG-HISTORY.md), [operations/NAS-MARKET-DB](operations/NAS-MARKET-DB.md), [design/10](design/10-OPEN-ISSUES.md) U8a·U15·U21·U26~U30, [DECISIONS](DECISIONS.md) D-054~D-086.

## 11. 사용자 결정 상태

D-054·D-055 사용자 확정. D-056~D-086 은 개발자 제안(사용자 확인 전). 남은 사용자 결정: 웹 배포·main 병합 시점, 운영 NAS seed·rebuild-verify 실행, 공급처별 장기 저장 허용(U8a), FRED 키 등록, 공공데이터 ETF·협회 통계 활용 신청, 권장 보관 기간(U23).
