# STOCK-05A 운영 검증 결과 반영 및 금융데이터 수집 대상 확대

- 기간: 2026-12-21. 기준: 운영 STOCK-05 `80836f9`(브랜치 `claude/project-thread-t9084h`) 위에서 개발. 작업 브랜치 `claude/project-thread-b709a5`.
- 입력: 사용자 STOCK-05A 지시서 + 운영 결과 보고서 6종(STOCK-05-OPERATIONS-RESULT, DATA-COVERAGE, STORAGE-REVIEW, NEXT-ACTIONS, SYSTEM-DIAGNOSTICS, EXTRACT-REPORT). **보고서 원본은 저장소에 커밋하지 않았다**(필요한 사실만 이 문서와 관련 문서에 요약).
- 구현 상태: **합성 검증**(가짜 응답·가짜 키·시험용 MySQL 5.6.51). 운영 서버·운영 NAS·실제 인증정보 사용 없음. 대량 수집·자동 일정 등록 없음.
- 표기: [구현] 소스 구현·시험 있음 / [조사] 문서 조사만(구현 없음) / [확인 필요] 운영 또는 공식 문서로 확정 필요.

## 1. 운영 결과에서 가져온 사실(보고서 요약, 2026-12-21)

| 항목 | 사실 | 반영 |
|---|---|---|
| NAS verify_status | push-nas 82행 중 '검증:실패' 14건이 실제로는 인증정보 미등록·구현 확인 필요·워커 연동 필요 | 3-1 상태 분류·재구성 명령 |
| ECOS | 국고채3년·10년·회사채3년 AA-·기준금리·CPI·수출입·M2 코드 수신 확인. PPI `404Y014/*AA` 는 코드 정규식에 막힘 | 3-2·4절 |
| 단위 | '원' vs '원(1달러당)', 'USd/부셸' vs 'USd/부셸(센트)' 가 단위 불일치로 잘못 판정 | 3-3 |
| 한투 | 17개 수신. SPX·SOX·FX@KRW·Y0202 표본 2006-12-11 까지, 2000년 표본 없음. VIX 1년. Y0202 4.98%·Y0201 5.37% 관측 → 수익률 | 8절 |
| 공공데이터 | 지수 V3 표본 2021-12-13 까지(10년 전 없음). 주식 V3 `getStockPriceInfo_V3` 수신. ETF V3 `SERVICE_KEY_IS_NOT_REGISTERED_ERROR`. KRX 상장종목 미구현 | 8절 |
| FRED | 키 미등록 | 7절(정의만 확장) |
| 야후 | 원자재 9종 2000~ 저장 | 신규 호출 계속 비활성 |

## 2. 구현 내용 [구현]

### 2.1 검증 상태 분류·성공 보존(3-1)
- 새 모듈 `extract/verify_state.py`: 상태 11종 — 실제 수신 성공 · 기존 자료 보유 · 인증정보 미등록 · 활용 신청 필요 · 구현 확인 필요 · 워커 연동 필요 · 공급처 미확보 · 인증 실패 · 일시적 호출 실패 · 데이터 없음 · 검증 전.
- `fold()`: 연결별 이력에서 **마지막 성공**과 **최근 시도**를 따로 보관. 미등록·미구현·미실행은 성공을 덮지 않음. 성공 뒤 실제 호출 실패면 '일시적 호출 실패 + 마지막 성공일'.
- NAS `verify_status`(VARCHAR 32) 새 형식 `검증:<상태>[ 성공YYMMDD][ 시도YYMMDD]`. 옛 형식도 읽음(`parse_nas_text`).
- `md_collection.state`: 성공 done · 데이터 없음 empty · 실제 호출 실패 failed · 미시도 skipped(STOCK-05 는 모두 failed).
- `mdnas.push_extract_checks`: NAS 의 전체 원본 이력(`md_collection` job_kind `extract_check`)으로 verify_status 를 다시 계산(새 행만 보고 덮어쓰지 않음).
- 보정 명령 `stockapp extract rebuild-verify`: 기본 dry-run(계획만), `--execute` 일 때만 UPDATE. 이력 행 삭제 없음, 반복 실행해도 변경 0. 후보 ID(`~ECOS:817Y002/010200000:D` 등)는 지금 등록된 표준 ID 로 이어 붙임(`sources.canonical`), 등록 안 된 후보는 `not_registered` 로만 표시.
- 화면·API: 각 연결에 `verify`(마지막 성공·최근 시도·보존 여부·메모). 요약 칸 '최근 실제 호출 실패'는 실제 호출 실패만 셈.

### 2.2 ECOS `*AA`(3-2)
- `ecos_item` 정규식 `^(?:\*[0-9A-Z]{1,19}|[0-9A-Z]{1,20})$`, `fullmatch`. 허용: `*AA`·`AA`·`0`·`T002`·`BBHA00`. 차단: `**AA`·`A*A`·`*`·`*aa`·`../x`·`*AA/`·`AA%2F`·줄바꿈·21자 이상.

### 2.3 단위 정규화(3-3)
- 새 모듈 `extract/units.py`: 통화(USD·USd 센트 구분, 대소문자 보존), 척도(%·bp·지수 기준연도·포인트·개수), 단위당(배럴·부셸·트로이온스), 배수(십억·백만·천), 환율 방향(원/달러 vs 달러/원), 실질(chained). `compare()` = same/different/unknown + 이유.
- 정의 꼬리표 `definition_tags`·`definition_conflict`: 시장환율 vs 매매기준율, 현물 vs 선물, 국채 가격 vs 수익률(미확인 포함), 수익률 산출(CMT vs 시장 호가), 정책(실효 EFFR vs 목표 범위).
- 품질 검사 단위 항목·공급처 비교가 이 계층을 사용(소문자 변환 제거).

### 2.4 집계 분리(3-4)
- `readiness.counts()`: 표준 지표 수 · 공급처 연결 수 · 실제 수신 지표 · 기존 자료 보유 지표 · 복수 공급처 확인 지표 · 사용 가능 고유 지표 · 미확보 지표. 각 산정 기준 문장(`count_rules`)을 화면 툴팁·보고서에 표시. 시험 DB 기준 62 지표 / 77 연결.

### 2.5 ECOS 확장(4절)
- 등록(코드·단위·주기·공식 시작·표본 기간·발표 시점·수정 여부·설명·시장 해석은 `mdcatalog.INDICATOR_META`):

| 표준 ID | 이름 | 코드 | 주기 | 공식 시작(ECOS) | 운영 표본 |
|---|---|---|---|---|---|
| RATE.KR.KTB3Y | 국고채 3년 | 817Y002/010200000 | D | 1998-11-13 | 2000-01-05~ |
| RATE.KR.KTB10Y | 국고채 10년 | 817Y002/010210000 | D | 2000-12-18 | 확인 |
| RATE.KR.CORP3Y_AAM | 회사채 3년 AA- | 817Y002/010300000 | D | 1995-01-03 | 확인 |
| RATE.KR.BASE | 한국은행 기준금리 | 722Y001/0101000 | D | 1999-05-06 | 확인 |
| ECO.KR.CPI | 소비자물가지수 | 901Y009/0 | M | 1965-01 | 확인 |
| ECO.KR.PPI | 생산자물가지수 | 404Y014/*AA | M | [확인 필요] | 운영에서 정규식 차단 → 이번에 허용 |
| ECO.KR.EXPORT / IMPORT | 수출·수입 | 901Y118/T002·T004 | M | 2000-01(표본) | 확인 |
| ECO.KR.M2_AVG | M2 평잔 | 161Y006/BBHA00 | M | 2003-10(표본) | 확인 |

- 기준월과 실제 발표일 구분: ECOS 응답에는 발표일이 없다. `indicator_meta().pit_usable=False`(월간 ECOS) → 과거 시점 분석 제외. `mdnas.snapshot_guard`: 발표일·발표 시각·제공 시각이 모두 없는 스냅샷은 `realtime_start` 를 수신일보다 앞당겨 넣을 수 없음(`UnknownReleaseDate`).

### 2.6 국내 장기 이력(5절)
- 한투 국내 업종 일별 `inquire-daily-indexchartprice`(TR FHKUP03500100, 공식 GitHub 예제)를 허용 목록·어댑터에 추가. 코스피 `0001`(예제 표기 '0001 종합')만 등록. 코스닥·코스피200·코스닥150 업종코드는 **추측 등록 안 함** — 화면 '한투 국내 업종코드 후보'(4자리 숫자만)로 관리자가 마스터에서 확인한 코드를 표본 조회(`~KISIDX:<코드>`).
- 응답의 거래량 `acml_vol`·거래대금 `acml_tr_pbmn`·변경 여부 `mod_yn` 을 함께 받음(단위는 예제에 없어 [확인 필요]).
- 위기 구간 표본 세트 `probe_set=crisis|all`: 2008-10-15, 2011-08-10, 2015-08-24, 2018-10-15, 2020-03-16 앞뒤. 위기 표본은 '빈 구간 2번이면 멈춤' 규칙에서 제외.
- 확인 기간(실제 표본으로 받은 범위)과 추정 기간(공식 시작~표본 최초, 받지 않은 구간)을 `range_view` 로 분리 표시.
- 야후 신규 외부 호출은 계속 비활성. 조사 결과: [KOREA-LONG-HISTORY](../operations/KOREA-LONG-HISTORY.md).

### 2.7 투자자 수급·유동성·시장 폭(6절)
- 한투 `inquire-investor-daily-by-market`(TR FHPTJ04040000) 표본 조회 구현: 코스피(`0001`/`KSP`) 외국인·기관·개인·기금 순매수 거래대금(FLOW.KR.KOSPI.*).
- 공공데이터 KRX 상장종목정보 표본(`~DATAGO:listed`, 기준일 종목 수, 오퍼레이션 이름 `getItemInfo` **추정**, `confirmed=False`).
- 조사 목록 `extract/supply.py`(6분류): [MARKET-SUPPLY-DEMAND](../operations/MARKET-SUPPLY-DEMAND.md). 자체 계산 가능 항목(상승·하락 종목 수, 상하한가, 52주 신고·신저)은 외부 수집하지 않음.

### 2.8 FRED(7절)
- 필수 18개 모두 등록: DGS2·DGS10·DGS30·DFF·T10Y2Y·T10Y3M·VIXCLS·DTWEXBGS·CPIAUCSL·PCEPI·PCEPILFE·UNRATE·PAYEMS·GDP·GDPC1·M2SL·ICSA·BAMLH0A0HYM2. 정책 목표 범위 DFEDTARU·DFEDTARL 별도 등록(EFFR=DFF 와 구분). 나머지 후보 CPILFESL·INDPRO·RSAFS·WALCL·T10YIE 유지.
- 광의 달러지수(DTWEXBGS, FX.USD_BROAD)와 ICE DXY(FX.DXY, 공급처 미확보)는 계속 별개.
- BAMLH0A0HYM2 는 ICE 저작권·최근 3년만 제공(FRED 페이지, 2026-12-21 확인) → 장기 저장은 이용조건 확인 전 STORAGE_REVIEW.

### 2.9 한투·공공데이터(8절)
- 한투 Y0202/Y0201: `kind=rate`, `price_basis="한투 해외채권 시장 수익률(운영 관측 %, 공식 정의 미확인)"`, `definition_confirmed=False`. FRED CMT 와 비교하면 '기준 다름'(정의 다름) — 교차 검증 전 병합 금지.
- 공공데이터 주식 V3(`getStockPriceInfo_V3`)는 운영 수신으로 `confirmed=True`. ETF V3 는 활용 신청 필요.
- `SERVICE_KEY_IS_NOT_REGISTERED_ERROR`·`SERVICE_ACCESS_DENIED_ERROR` → 새 상태 '활용 신청 필요'(데이터 없음과 구분).

### 2.10 `/data/extract` 확장(9절, 새 화면 없음)
- 집계 7칸(지표·연결 기준 표시). '수집 대상 현황 · NAS 적재 준비' 카드(버튼으로 열기, 외부·NAS 호출 없음): 지표·분류·주/보조 공급처·수신 상태·첫 성공/최근 확인·DB 보유 기간·표본 기간·장기 저장·NAS 적재·미확인 사유. 필터: 분류 8종(국내 시장·해외 시장·원자재·환율·금리·경제통계·투자자 수급·자체 계산), 핵심만, 미확보만, READY 만. 후보 MD/JSON 내려받기.
- 추출 대상 표: '검증 상태'(verify 라벨)와 '마지막 성공 · 최근 시도' 열. 검증 기록이 없으면 '정의 기준'으로 표시하고 성공으로 보이지 않음.
- 범위 탐색일 때 '탐색 표본'(기본·위기·전체) 선택, 한투 업종코드 후보 입력.

### 2.11 NAS 적재 준비(10절)
- `extract/readiness.py`: READY · NEED_CREDENTIAL · NEED_PERMISSION · NEED_IMPLEMENTATION · NEED_VERIFICATION · STORAGE_REVIEW · UNAVAILABLE.
- READY 5조건: ①실제 수신 또는 이관할 기존 자료 ②공급처·코드 확인(후보 아님) ③단위·정의 확인(`definition_confirmed`) ④장기 저장 허용(이용조건 `long_term` 이 '허용 확인') ⑤NAS 대상 표·키 매핑. 수신만으로 READY 아님.
- API `GET /api/data/extract/candidates`, `GET /api/data/extract/candidates/export?format=md|json`(관리자, 파일명 `stock-06-candidates-YYYYMMDD-HHMMSS`), CLI `stockapp extract candidates --format md|json [--out]`.

### 2.12 NAS 호환(11절)
- NAS 스키마 변경 없음(새 표·열 없음). UPDATE 는 `verify_status`·`updated_at`, `md_collection.state` 만. 1MiB 묶음(`mdnas.executemany`), 세션 엄격 모드, 길이 검사(`check_lengths`). 삭제 없음.

## 3. 조사만 한 항목 [조사]
- 국내 지수 장기 이력 공급처 비교: [KOREA-LONG-HISTORY](../operations/KOREA-LONG-HISTORY.md).
- 수급·유동성·시장 폭 분류: [MARKET-SUPPLY-DEMAND](../operations/MARKET-SUPPLY-DEMAND.md).
- 전체 후보와 준비 상태: [DATA-COLLECTION-CANDIDATES](../operations/DATA-COLLECTION-CANDIDATES.md), [STOCK-06-READINESS](../operations/STOCK-06-READINESS.md).
- 미구현: 프로그램 매매(FHPPG04600001)·공매도(FHPST04830000)·코스닥 수급·금융투자협회 통계(예탁금·신용) 어댑터.

## 4. 시험

- 신규 `tests/test_stock05a.py`(65개, MySQL 지정 시 5.6 판 포함): 성공 보존, 미등록 vs 실제 실패, 상태 재구성(dry-run·execute·반복·이력 보존·seed 비덮어쓰기), push 후 성공 유지, ECOS `*AA` 허용/차단, 임의 코드·URL·주문 경로 차단, 한투 국내 지수·투자자 표본, 활용 신청 필요, 단위 같음/다름, 시장환율 vs 매매기준율, FRED vs 한투 금리 정의, EFFR vs 목표, DXY vs 광의, FRED 필수 18개, ECOS 9개·메타, 발표일 미상 스냅샷 거부, 확인/추정 기간, 위기 표본, 집계 중복 방지, READY 판정 11경우, 수급 분류, 후보 API 권한·내려받기, `/data/extract` 회귀, seed 반복 중복 없음.
- 기존 시험 갱신: `test_stock05_extract`(지표 34→62, 연결 46→77, 상태 이름, 한투 Y0202 비교 '기준 다름', NAS 문구), `test_stock04_md`(KTB3Y 코드 확정, ECO.US.CPI 사전 등록).
- e2e: 신규 `web/e2e/stock05a.mjs` 33개, `stock05.mjs` 갱신 32개.
- 결과 수치는 [HANDOFF](../HANDOFF.md) 5절.

## 5. 변경 파일

- 신규: `src/stockapp/extract/{verify_state,units,readiness,supply}.py`, `tests/test_stock05a.py`, `web/e2e/stock05a.mjs`, 문서 6종(이 문서, operations/STOCK-05A-DEPLOY·DATA-COLLECTION-CANDIDATES·KOREA-LONG-HISTORY·MARKET-SUPPLY-DEMAND·STOCK-06-READINESS).
- 수정: `extract/{adapters,allowlist,compare,model,quality,service,sources}.py`, `mdcatalog.py`, `mdnas.py`, `provider_registry.py`, `api.py`, `cli.py`, `web/src/pages/DataExtract.tsx`, `web/src/ui.tsx`, 화면 번들, `tests/test_stock05_extract.py`, `tests/test_stock04_md.py`, `web/e2e/stock05.mjs`, 문서(HANDOFF·PROGRESS·ROADMAP·DECISIONS·PROVIDER-COVERAGE·design/10).
- 운영 DB 마이그레이션: 없음. NAS 스키마: 없음.

## 6. 결정·미확인

- 결정 D-074~D-086(개발자 제안, [DECISIONS](../DECISIONS.md)).
- 미확인 U26~U30 추가([design/10](../design/10-OPEN-ISSUES.md)).
