# 인수인계 (최신)

- 갱신: 2026-12-23, STOCK-FIX-01 종료 시점
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계 순서로 읽는다.

## 1. 현재 개발 단계

STOCK-01~13 **개발 완료**. 이번 작업은 운영 커밋 `d439fc7` 을 포함한 브랜치 `claude/project-thread-4i8b33` 에서 했다. main 병합·배포·운영 NAS 변경·운영 자료 삭제는 하지 않았다.

| 커밋 | 내용 |
|---|---|
| `39d562e` | STOCK-12 보완: 조사 에이전트를 `stock-research` 로 고정(서버·브리지가 각각 확인) |
| `71cede5` | STOCK-08 저장공간 최적화 |
| `acef29c` | STOCK-09 데이터 사전·관리 도움말 |

### STOCK-FIX-01 공급처 이용조건 관리 간소화(2026-12-23, 브랜치 `claude/project-thread-whremr`, `6c0f5ad` 위)

- 기능: 공급처 기본 이용 정책(`src/stockapp/provider_policy.py`)을 프로그램이 적용. `provider_terms` 가 비어 있어도 확인된 공급처는 수집 가능. 이용조건 입력 탭 제거, '이용안내·도움말' 탭(읽기 전용). 막힌 이유를 지표마다 표시.
- 판정 함수: `backfill/policy.collect_permission`(이름·인자·반환 키 그대로) → `provider_hub.terms_effective`. 화면용 요약은 `provider_hub.collect_state`.
- DB·설정: 새 표·새 설정 없음. 기존 표와 기록은 그대로. 근거 없는 허용 기록은 적용하지 않음(D-140).
- 합성 자료 기준 수집 가능 연결 0 → 12(ECOS 10, 공공데이터포털 2). FRED 20(약관의 저장 금지)과 야후 9(제한)는 차단, 한투 32·키움·토스는 장기 저장 근거 확인 필요.
- 알려진 문제: 배포하면 운영에서 허용으로 적어 둔 FRED 신규 적재가 멈춘다(저장된 값은 유지). 공공데이터포털 값을 다른 로그인 회원에게 보이는 것이 제3자 제공인지 확인 필요. `STOCK-06-DEPLOY` 5절·`BACKFILL-GUIDE` 의 이용조건 등록 절차는 더 이상 필요 없음.
- 최소 검증: `tests/test_fix01_policy.py` 와 관련 시험 선별, 타입 검사·빌드. e2e 는 미실행(기대값 갱신 필요).

## 2. 구현 기능(STOCK-08·09)

- STOCK-08 `src/stockapp/storagemgr/`, `mdquery.py`, `pastdays.py`, `live/dayprofile.py`: 보관기간 미리보기, 날짜별 상세 대조와 차이 원인 분류, 다시 보내기, OVH 토스 1분봉 정리(기본 꺼짐), 정리 이력, 용량 추세, NAS·OVH 이어 읽기, 보관기간 밖 날짜의 다시보기·실험. 화면은 저장공간 관리의 '보관·검증·정리'.
- STOCK-09 `src/stockapp/datacatalog/`: 화면 `/data/catalog`(목록·상세·연도/월/일 보유·정책 도움말 14항목). 화면은 운영 DB 집계만 읽고, 집계는 관리자 버튼·`stockapp catalog refresh`·NAS 상태 확인(매일 이관 뒤 포함) 다음에 NAS 를 읽기만 한다.

## 3. DB·설정(STOCK-08·09)

- 운영 DB(웹 시작 때 자동 적용, 추가만): `011_storage_mgmt.sql`(`storage_task`·`storage_verify`·`storage_cleanup`·`storage_measure`), `012_data_catalog.sql`(`dc_coverage`·`dc_state`). `toss.db` 에 `toss_day_profile`·`toss_purged` 추가. NAS 스키마 변경 없음.
- 새 설정: `STOCKAPP_STORAGE_CLEANUP_ENABLED`(기본 0), `STOCKAPP_DATA_CATALOG_ENABLED`(기본 1), 누니맥 `STOCK_AI_AGENT=stock-research`(필수).

## 4. STOCK-01~13 기능과 통합 배포

| 단계 | 기능 |
|---|---|
| 01~03A | 설계, 통합 메뉴, 공급처 7곳·인증정보, 시스템 진단 |
| 04~05A | NAS 중심 저장(`md_*`), 저장공간·보관정책, 데이터 추출 검증 |
| 06~07 | 과거 일괄 수집, 자동 수집·누락 복구 |
| 08~09 | 대조·정리·통합 조회, 데이터 사전·도움말 |
| 10~11 | 시장 분석지표, 과거 유사 시장 |
| 12~13 | AI 사건 조사, 시장 이야기 |

`d439fc7` 이 운영에 있으면 이번에 필요한 일은 다음뿐이다(별도 요청 시 운영 담당자가 실행).

1. `stockapp.db` 백업 → 웹 교체(011·012 자동 적용) → `/data/storage`, `/data/catalog` 확인 → 데이터 사전에서 집계 1회
2. 누니맥 브리지 파일 교체와 `STOCK_AI_AGENT=stock-research` 설정 → `check` → `once`. 서버 `STOCKAPP_MD_AI_AGENT` 와 이름이 같아야 한다
3. 토스 워커를 이 브랜치 판으로 교체. **정리를 켜기 전에 반드시 먼저 한다**(예전 워커는 정리한 날을 다시 받는다). 백필 상태를 확인하고 진행
4. 상세 대조가 일치한 하루로 시험 정리 → 결과 확인 뒤 계속 사용. 수집 워커(`md-auto`)는 이번 변경과 무관
- 되돌리기: 추가 표만 있으므로 웹은 이전 이미지로 되돌릴 수 있다. 정리를 한 번이라도 실행했다면 토스 워커는 예전 판으로 되돌리지 않는다.

## 5. 최소 검증(2026-12-22)

- 신규 `test_stock08_storage.py`(14건)·`test_stock09_catalog.py`(10건)과 영향 받은 저장소·추세·토스·진단·자동 수집 시험 통과(시험용 MySQL 5.6.19 포함). `npm run typecheck`·`build` 통과. 합성 자료로 화면을 한 번 확인.
- 전체 pytest·e2e·회귀·성능·실제 자료는 하지 않음([FINAL-TEST-CHECKLIST](FINAL-TEST-CHECKLIST.md)).

## 6. 알려진 문제·제약

- 12-16·12-18 대조 불일치의 원인은 운영 자료가 있어야 확정된다. NAS 에만 있는 행은 지우지 않으므로 그 경우 불일치가 남고 그날은 정리 대상에서 빠진다.
- 휴장일이 적재되지 않은 시장은 다른 자료와 비교해 누락을 판정하거나 '확인 불가'로 둔다(U36). 중간 구간이 뒤늦게 채워지면 증분 집계에는 최대 일주일 뒤 반영되며 '처음부터 집계'로 바로 맞출 수 있다.
- 분봉은 그날 자료가 있는지만 본다. 하루 안의 빈 시간은 상세 대조에서 확인한다.
- 외부 AI 전달이 허용된 공급처가 없어(U8b) 이야기는 규칙 문장만 나온다. PDF 출처는 관리자가 직접 확인한다. 수급 금액 단위 미확인.
- `stock02` e2e 의 `/stories` 안내·준비 중 메뉴 기대값과 기존 `/ops` 1건은 최종 통합 테스트 때 고친다.

## 7. 다음 단계 의존성

- STOCK-14 는 상태 축·사건(`st_event`)·이야기와 `mdquery.read_minute_range` 를 그대로 쓰면 된다. 새 자료를 추가하면 `datacatalog/items.py` 또는 지표 등록부에 한 줄 추가한다.

## 8. 사용자 결정 상태

사용자 확정과 개발자 제안은 [DECISIONS](DECISIONS.md) D-129~D-137 에 나누어 적었다. 남은 결정: 배포·main 병합 시점, 토스 보관기간과 정리 켜기, 외부 AI 전송 이용조건, 자동 조사 켜기, 휴장일 적재(U36).
