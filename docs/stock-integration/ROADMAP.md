# 개발 로드맵 (STOCK-01 ~ STOCK-15)

- 작성: STOCK-01 (2026-12-20). 갱신: STOCK-04 (2026-12-21, 저장 구조 변경에 따른 STOCK-04~15 목적 재정의 — 사용자 확정). 상태는 [PROGRESS.md](PROGRESS.md) 에서 관리한다.
- 공통 배포·복구 원칙: 단계마다 별도 브랜치·PR, 마이그레이션은 추가만(기존 표 변경·삭제 없음), 새 기능은 설정 스위치로 끌 수 있게, 배포 전 Hot DB 백업(재수집 가능한 금융데이터는 별도 대규모 백업 없이 재수집 복구, D-055), 되돌리기 = 이전 이미지 + 새 표 무시(NAS `md_` 표는 비어 있거나 무시해도 기존 기능 영향 없음)(기존 provider-keys 적용 순서와 같은 방식).

## 순서 (사용자 확정 D-031, 2026-12-20)

STOCK-01~15 순서를 유지한다.
- STOCK-02 는 **통합 메뉴와 공통 UI/UX 기반**(영역 탭·화면 틀·관리자 권한 틀)에 집중한다. 신규 상세 기능은 해당 단계에서 구현한다.
- STOCK-03 부터 데이터 공급처·데이터 관리 기능을 우선한다.
- STOCK-04 에 표준 데이터 모델과 함께 **국가별 거래일·휴장일·시간대·서머타임·경제통계 수정 이력(발표판) 기본 구조**를 포함한다.
- (개발자 제안, 순서 변경 아님) STOCK-06 은 6a(야후 이전)·6b(1차 백필)로 나누고, STOCK-09 의 수집 이력 표 일부는 STOCK-05 부터 화면에 붙여 운영 확인을 빨리 한다.

```mermaid
flowchart LR
  S01[01 분석·설계] --> S02[02 메뉴·권한 틀] --> S03[03 공급처·인증정보] --> S03A[03A 운영 점검] --> S04[04 NAS 중심 저장체계] --> S05[05 추출 검증] --> S06[06 과거 NAS 직접 적재] --> S07[07 자동 수집·누락 재수집] --> S08[08 실시간 NAS 이관·로컬 정리] --> S09[09 데이터 사전·도움말]
  S09 --> S10[10 파생지표] --> S11[11 유사 시장] --> S12[12 사건·AI] --> S13[13 시장 이야기]
  S10 --> S14[14 기법 연계] --> S15[15 통합 시뮬레이션]
```

## 단계별 계획

### STOCK-01 기존 시스템 분석 및 통합 설계
- 목적: 현 구조 파악, 통합 설계, 문서·인수인계 체계. 산출: 이 폴더 전체 + `CLAUDE.md`.
- 완료 기준: 분석 5·설계 10·공통 문서·HANDOFF 작성, 소스·DB 무변경. 상태: [PROGRESS.md](PROGRESS.md).

### STOCK-02 통합 메뉴 및 공통 UI/UX 구축
- 상태: **개발 완료(합성 검증)** 2026-12-20. 결과·시험: [stages/STOCK-02.md](stages/STOCK-02.md).
- 구현: 상단 대분류 3개, 좌측 접이식 메뉴(`menu.ts` 중앙 정의, D-034), 기존 경로 11개 유지·재배치(D-035), `/stories` 안내, `/data` 대시보드·공급처·수집·조회(기존 운영·설정 구역 재사용), 관리자 공통 판정(`admin.py`, D-037)과 `/api/data/overview`, 데이터 관리 운영 시각 줄(D-036), 반응형 오버레이 메뉴.
- 남긴 것: 운영 서버 반영·실제 관리자 로그인 확인(운영 환경 확인 필요), 엄격 모드 적용 여부(사용자 결정).

### STOCK-03 데이터 공급처 및 인증정보 통합 관리
- 상태: **개발 완료(합성 검증)** 2026-12-20. 결과·시험: [stages/STOCK-03.md](stages/STOCK-03.md). 구현: 공통 등록부 `provider_registry.py`·상태 계산 `provider_hub.py`·FRED 연결 확인 `fred.py`, 표 `provider_check_log`·`provider_terms`(이용조건은 Hot DB 에 먼저, STOCK-04 `md_usage_policy` 로 이전). 미룬 것: `ProviderAdapter` 인터페이스·조회 경로 허용 목록은 STOCK-05 추출 계층에서(D-046).
- 목적: 공급처 레지스트리와 인증정보·연결 테스트 일원화.
- 재사용: `provider_keys.py`(암호화·우선순위·개정), `macro.MacroService.check`, `Providers.tsx`.
- 신규: `ProviderAdapter` 인터페이스·레지스트리(`src/stockapp/data/providers/`), 공급처별 데이터 이용 범위 메타데이터(`md_usage_policy`, D-029 — 표는 STOCK-04 PG 에 만들고 STOCK-03 에서는 코드 상수·화면 표시로 시작), 관리자 진단 화면 틀(공급처 항목, [design/01](design/01-MENU-DESIGN.md) 8절), 토스·FRED·야후 상태 추가(토스 키는 환경변수 유지 + 상태만 표시 or 화면 등록 — 토큰 소유 프로세스 문제 검토), 조회 경로 허용 목록(주문 경로 차단), 공급처 상태 화면.
- DB: `provider_credentials/state` 재사용(행 추가만).
- 테스트: 비밀값 미노출(응답·로그·DB 보기), 허용 경로 밖 호출 차단, 연결 확인 분류.
- 완료 기준: 7개 공급처 상태가 한 화면, 키 원문 비노출.
- 위험: 토스 토큰 재발급 충돌 → 웹에서 토스 토큰 발급 금지.

### STOCK-03A 운영환경 사전 점검 및 중간 배포 준비 (STOCK-03 과 STOCK-04 사이)
- 상태: **개발 완료(합성 검증)** 2026-12-20. 결과·시험: [stages/STOCK-03A.md](stages/STOCK-03A.md). STOCK-04~15 번호는 그대로.
- 구현: 데이터 관리 > 시스템 관리 > 시스템 진단(`/data/system`, `sysdiag.py`, 조회 전용·외부 호출 없음·NAS 는 버튼으로만), 진단 결과 Markdown/JSON 내려받기(허용 목록), 호스트 읽기 전용 점검 `deploy/diag/host-precheck.sh`.
- 문서: [operations/PRECHECK](operations/PRECHECK.md), [DEPLOY-STOCK-03](operations/DEPLOY-STOCK-03.md), [ROLLBACK](operations/ROLLBACK.md), [PROVIDER-VERIFY](operations/PROVIDER-VERIFY.md).
- 실제 배포·main 병합·운영 DB/환경변수 변경은 별도 지시 후. STOCK-04 착수 전 진단 화면·스크립트 결과로 U1·U14·U18·U19 확인.

## STOCK-04 이후 목적 재정의(사용자 확정 2026-12-21, D-054)

신규 PostgreSQL 은 보류하고 NAS MySQL `nuni_stock` 을 금융데이터 통합·장기 원본으로 쓴다. 순서는 그대로 두고 목적만 바꾼다.

| 단계 | 목적 |
|---|---|
| STOCK-04 | NAS 중심 통합 금융데이터 저장체계(`md_` 표·공통 접근 모듈·기준정보·저장공간 관리) — **완료(합성 검증)** |
| STOCK-05 | 공급처별 데이터 추출·수신 검증(소량 실호출, 코드·단위·범위 확정, `md_series_source.verify_status` 갱신) |
| STOCK-06 | 과거 데이터 NAS 직접 적재(일별·관측·경제통계 발표판, 야후 이관 검토) |
| STOCK-07 | 자동 수집·누락 검사·재수집(데이터 수집 워커, `md_collection`·`md_gap`, 디스크 단계·임시 상한 준수) |
| STOCK-08 | 실시간 데이터 NAS 이관·로컬 정리(권장 보관 기간 적용 검토, 통합 조회를 기존 화면에 연결) |
| STOCK-09 | 데이터 사전·도움말(지표 설명·단위·출처·보유 현황) |
| STOCK-10 | 파생지표 계산(`md_feature_daily`, 미래 참조 없음) |
| STOCK-11 | 과거 유사 시장 검색(`md_similarity`) |
| STOCK-12 | 경제사건·AI 이야기(`md_event`·`md_story`, Pull 대기열) |
| STOCK-13 | 시장 이야기 서비스(`/stories/*`) |
| STOCK-14 | 기존 투자 분석·투자기법 연계(`md_strategy_feature`) |
| STOCK-15 | 통합 시뮬레이션·성과 검증 |

### STOCK-04 NAS 중심 통합 금융데이터 저장체계 구축
- 상태: **개발 완료(합성 검증 + 시험용 MySQL 5.6.51)** 2026-12-21. 결과·시험: [stages/STOCK-04.md](stages/STOCK-04.md).
- 구현: NAS `md_` 표 12개(`migrations/nas_md/`, `stockapp nas-md` 로 명시 적용), 기준정보(지표 34개·핵심 15개·야후 9종), `mdnas`(제한시간·재시도·오류 분류·쉬는 시간·멱등 UPSERT·수정 이력·발표판·이어받기·누락), `mdquery`(실시간·과거 병합), `storage`(OVH 저장공간·단계·정리 후보), 관리자 화면 `/data/storage`·`/data/retention`, 진단 확장.
- 운영 적용(사용자 지시 후): [operations/NAS-MIGRATION](operations/NAS-MIGRATION.md). 기존 PostgreSQL 안(D-022)은 대체됨.

### STOCK-05 공급처별 데이터 추출 및 수신 검증
- 목적: 핵심 15개 + 야후 9종의 주 공급처별 소량 실호출(사용자 승인 후)로 코드·단위·조회 범위 확정. 결과를 NAS `md_series_source.verify_status`·`supply_status` 에 기록.
- 재사용: `macro.py` 파서·오류 분류, `yahoo.py`, `live/toss.py`, `fred.py`. 신규: `ProviderAdapter`·조회 경로 허용 목록(D-046).
- 완료 기준: 각 지표 "실제 수신 확인" 또는 "미지원 확인". 위험: 한도 위반 → 호출 상한·간격.
- 상태: **개발 완료(합성 검증)** 2026-12-21. 결과·시험: [stages/STOCK-05.md](stages/STOCK-05.md). 화면 `/data/extract`, `src/stockapp/extract/`. 운영 실제 수신 확정은 관리자 실행 후([operations/STOCK-05-DEPLOY](operations/STOCK-05-DEPLOY.md) 5절). NAS 기록은 새 표 없이 `md_collection`·`verify_status`(CLI).

### STOCK-05A 운영 검증 결과 반영 및 수집 대상 확대(STOCK-05 와 06 사이, 번호 유지)
- 목적: 운영 STOCK-05 결과 반영(검증 상태 분류·성공 보존·verify_status 재구성, ECOS `*AA`, 단위 정규화, 집계 분리), ECOS 9개·FRED 18개·국내 지수·투자자 수급 확대, NAS 적재 준비 판정.
- 상태: **개발 완료(합성 검증)** 2026-12-21. 결과: [stages/STOCK-05A.md](stages/STOCK-05A.md). 배포: [operations/STOCK-05A-DEPLOY](operations/STOCK-05A-DEPLOY.md). 착수 준비: [operations/STOCK-06-READINESS](operations/STOCK-06-READINESS.md).

### STOCK-06 과거 데이터 NAS 직접 적재
- 상태: **개발 완료(합성 검증)** 2026-12-21. 결과: [stages/STOCK-06.md](stages/STOCK-06.md). 배포: [operations/STOCK-06-DEPLOY](operations/STOCK-06-DEPLOY.md). 운영: [STOCK-06-OPERATIONS](operations/STOCK-06-OPERATIONS.md)·[BACKFILL-GUIDE](operations/BACKFILL-GUIDE.md).
- 구현: 이용조건 관리 보완(조건부 허용·지표별 예외·미리보기), `/data/backfill`, 별도 워커 `stockapp md-backfill worker`(운영 DB `bf_*` 큐, 구간 이어받기·NAS 대기·하루 상한), NAS 기존 md_ 표 직접 적재(스키마 변경 없음), FRED ALFRED 발표판, 누락 구간(KRX 달력), 야후 `yahoo.db` 이관(장기 저장 허용 시).
- 대상: 이용조건 자동 수집·장기 저장이 허용(또는 조건부)인 연결. 토스·키움은 제외(각 워커 몫).
- 남김: 운영 표본 수집·장기 수집 실행(사용자), U31~U34.

### STOCK-07 자동 수집, 누락 검사 및 재수집
- 상태: **개발 완료(합성 검증 + 시험용 MySQL 5.6.51)** 2026-12-21. 결과·시험: [stages/STOCK-07.md](stages/STOCK-07.md). 실제 구현은 아래 계획과 다음이 다르다: 워커는 STOCK-06 엔진을 상속한 `stockapp md-auto worker` 하나(D-101), NAS 장애 때는 공급처 호출을 멈춰 OVH 임시 적재 0(D-104), 공식 휴장일은 관리자 CSV 가져오기(D-110).
- 신규: 데이터 수집 워커 컨테이너(D-023), lane 별 우선순위·동시 실행 상한, 일정 주체 하나(U10), 토스 작업 위임, 증분·겹침 재수집, `md_gap` 누락·지연 검사와 재수집, NAS 장애 시 임시 상한(`STOCKAPP_MD_TEMP_MAX_MB`) 안에서 로컬 보관 후 재전송.
- 완료 기준: 2주 무인 운영 중 누락 0 또는 원인 표시.

### STOCK-08 실시간 데이터 NAS 이관 및 로컬 정리
- 상태: **개발 완료(합성 검증)** 2026-12-22. 결과는 PROGRESS·HANDOFF, 결정은 DECISIONS D-130~D-137.
- 재사용: `archive.py` 대조·롤링 삭제, `storage.cleanup_candidates`.
- 신규: 권장 로컬 보관(토스 21·키움 20거래일) 적용 검토(사용자 결정), 추세 기준표를 NAS 에서 읽는 방안, `mdquery` 를 기존 화면(시장 다시보기 등)에 연결, VACUUM 운영 절차(수동), `toss_deep.db` 백필 후 처리.
- 선행: U9(NAS 백업). 자동 삭제 기본 꺼짐 유지.

### STOCK-09 데이터 사전 및 도움말
- 상태: **개발 완료(합성 검증)** 2026-12-22. 결과는 PROGRESS·HANDOFF, 결정은 DECISIONS D-130~D-137.
- 신규: 데이터 사전 화면(`md_series`·보유 현황·출처·단위·기준 시각), 화면별 도움말, 데이터 조회 내보내기(이용조건 확인 후).

### STOCK-10 파생지표 생성
- **개발 완료(2026-12-22, [design/11](design/11-MARKET-ANALYSIS.md))**
- 신규: 파생지표 계산(`md_feature_daily`, `calc` 공급처), 재현 한계 표시. 시험: 잘린 자료 계산 = 전체 자료 계산(미래 참조 없음).

### STOCK-11 과거 유사 시장 검색
- **개발 완료(2026-12-22)**. 결과는 NAS 표 대신 운영 DB `an_result` 캐시(D-115)
- 신규: 거리 계산·중복 제거·결과 분리 표시(`md_similarity`). 선정에 미래 자료 미사용 검증.

### STOCK-12 경제사건 및 AI 이야기
- **개발 완료(2026-12-22)**. 화면은 운영 DB 사본을 읽고 NAS `md_event`·`md_ai_result`·`md_story` 가 장기 원본(D-121)
- 선행: D-025(Pull 대기열), U17, U8b. 신규: 사건(`md_event`·`md_event_source`), AI 작업 대기열·검증, 이야기 저장(`md_story`·`md_story_source`). 야후 원본은 AI 입력에서 제외.

### STOCK-13 시장 이야기 서비스
- **개발 완료(2026-12-22)**. 메뉴는 사용자 지시대로 네 개(오늘·유사 시장·사건 기록·지난 이야기)
- 신규: `/stories/*` 화면, 문장 배지, 보관함. 완료 전까지 `/` 유지(D-028).

### STOCK-14 투자분석·투자기법 연계
- 신규: 매크로 지표 엔진 연결(`md_strategy_feature`), 수급(`md_flow`). 기존 저장 기법 결과 불변(해시).

### STOCK-15 통합 시뮬레이션 및 성과 검증
- 신규: 매크로 조건 포함 일괄 검증, 성과 분석, 생존 편향·자료 한계 표시.

STOCK-07 까지의 상세 결과는 `stages/STOCK-NN.md` 에 있다. 이후 단계는 `PROGRESS.md`·`HANDOFF.md`·`FINAL-TEST-CHECKLIST.md` 에 간략히 기록한다.
