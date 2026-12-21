# STOCK-06 착수 준비 상태(STOCK-05A, 2026-12-21)

STOCK-06(과거 데이터 NAS 직접 적재)은 **NAS 적재 준비 상태가 READY 인 연결만** 대상으로 한다. 이번 단계에서는 대량 수집을 실행하지 않았다.

## 1. 준비 상태 정의(`src/stockapp/extract/readiness.py`)

| 상태 | 뜻 | 해소 방법 |
|---|---|---|
| READY | 5조건 충족 — STOCK-06 대상 | — |
| NEED_CREDENTIAL | 인증정보 미등록(또는 인증 실패) | 데이터 공급처 화면에서 키 등록 → 추출 검증 실행 |
| NEED_PERMISSION | 공공데이터 서비스 활용 신청 필요 | 포털 활용 신청·승인 → 재검증 |
| NEED_IMPLEMENTATION | 코드 미확인·워커 연동·어댑터 없음·NAS 매핑 없음 | 코드 확인·구현(후속) |
| NEED_VERIFICATION | 실제 수신 전, 최근 실패, 단위·정의 미확인, 후보 코드 | 추출 검증 실행, 정의 교차 검증 |
| STORAGE_REVIEW | 수신·정의는 됐으나 장기 저장 허용 미확인 | 이용조건 '장기 데이터 보관'을 근거와 함께 '허용 확인'으로 기록 |
| UNAVAILABLE | 공급처 미확보(예: ICE DXY) | 공급처 확보 |

READY 5조건: ①실제 수신 성공 또는 이관할 기존 자료 확인 ②공급처·코드 확인(후보 아님) ③단위·정의 확인 ④장기 저장 허용(이용조건 `long_term`=허용 확인) ⑤NAS 대상 표·키 매핑. **API 수신만으로 READY 가 되지 않는다.**

## 2. 현재 상태

- 시험 DB(검증 기록·키 없음): READY 0 · NEED_CREDENTIAL 48 · NEED_PERMISSION 2 · NEED_IMPLEMENTATION 10 · NEED_VERIFICATION 13 · STORAGE_REVIEW 0 · UNAVAILABLE 1(조사 항목 포함 76행).
- 운영 예상(보고서 기준, 확정은 배포 후 화면): 한투 17개·ECOS 9개·공공데이터 지수/주식은 수신 성공 → 이용조건 '장기 데이터 보관'이 아직 '허용 확인'이 아니면 **STORAGE_REVIEW**. 한투 Y0202/Y0201 은 정의 미확인으로 NEED_VERIFICATION. FRED 전부 NEED_CREDENTIAL. ETF V3 는 NEED_PERMISSION. 야후는 장기 저장·외부 공개 정책(D-029, U15) 결정 전 READY 불가.
- 따라서 STOCK-06 착수 전 사용자 결정이 필요한 것: **공급처별 장기 저장 허용(U8a)** 확인·기록. 이것 없이는 READY 가 0 이다.

## 3. STOCK-06 착수 체크리스트

1. 웹에 STOCK-05A 배포([STOCK-05A-DEPLOY](STOCK-05A-DEPLOY.md)), `nas-md seed --yes`(새 지표 28개 사전 등록), `extract rebuild-verify` dry-run → 확인 → `--execute`.
2. FRED 키 등록 후 FRED 필수 18개 추출 검증.
3. 한투 위기 구간 표본(코스피 0001, 후보 업종코드)으로 장기 이력 확인([KOREA-LONG-HISTORY](KOREA-LONG-HISTORY.md)).
4. 데이터 공급처 > 이용조건에서 장기 보관 허용을 근거와 함께 기록(U8a).
5. `/data/extract` '수집 대상 현황' READY 만 필터 → 후보 JSON 내려받기 → STOCK-06 백필 대상 확정.
6. 백필 호출 수 재계산(design/07 6절), 토스 백필 완료(12/27 전후) 뒤 시작.

## 4. 내려받기

- 화면: '수집 대상 현황' → 후보 MD / 후보 JSON(`stock-06-candidates-YYYYMMDD-HHMMSS.md|json`).
- CLI: `stockapp extract candidates --format json --out /tmp/stock-06-candidates.json`(운영 DB 검증 이력만 읽음).
