# 운영·설정 > 매크로 데이터 연결·추출

경로: `/ops#ops-macro`(로그인 사용자만. 로그인 없이 보기 게스트·미로그인은 API 403/401).
API: `GET /api/ops/macro/catalog`(외부 호출 없음), `POST /api/ops/macro/run {ids, days:7|30|90}`(버튼을 누를 때만 외부 호출),
`POST /api/ops/macro/csv`(화면 결과를 CSV(UTF-8 BOM)로, 외부 호출 없음). JSON 다운로드는 화면에서 만든다. 저장·배치 없음.

| 공급처 | 환경변수 | 경로·코드 근거 | 상태 |
|---|---|---|---|
| 한국투자증권 | KIS_APP_KEY, KIS_APP_SECRET, KIS_ENV | 공식 GitHub open-trading-api(f098dc7) inquire_daily_chartprice: GET /uapi/overseas-price/v1/quotations/inquire-daily-chartprice, TR FHKST03030100, 시장 구분 N 지수·X 환율·I 국채·S 금선물. 코드는 공식 해외지수 마스터 frgn_code.mst | 지수 12·환율 3·국채 2(10·30년) 구현. 원자재 6·미국 2년물은 '구현 확인 필요' |
| 키움증권 | KIWOOM_APP_KEY, KIWOOM_SECRET_KEY, KIWOOM_ENV | 공식 명세 ka20006 업종일봉(001 KOSPI, 101 KOSDAQ) | 직접 호출은 `STOCKAPP_MACRO_KIWOOM_LIVE=1` 일 때만(기본 끔: 새 토큰이 수집기에 주는 영향 미확인). 끄면 수집기 저장 코스피 분봉의 날짜별 마지막 값 |
| 한국은행 ECOS | BOK_ECOS_API_KEY | StatisticSearch 731Y001/0000001 원/미국달러(매매기준율, 원). 공개 시험키(sample)로 경로·코드 확인 | 키 설정 시 |
| 공공데이터포털 | DATA_GO_KR_SERVICE_KEY(디코딩 키) | 금융위원회_지수시세정보 GetMarketIndexInfoService_V3/getStockMarketIndex_V3(포털 Swagger) | 키 설정 시. idxNm '코스피'·'코스닥' 일치 미검증 |

- 키는 서버 환경변수 또는 운영·설정 > 데이터 공급처 연결(`/ops#ops-providers`, 화면 등록 키 우선)에서 넣는다. 상세 `docs/ops/provider-keys.md`.
- 인증 성공과 데이터 수신 성공은 따로 표시. 한 지표가 실패해도 나머지는 계속. 동시 조회 1개.
- 한투 토큰은 웹 프로세스 안에서 재사용(만료 응답 EGW00123/EGW00121이면 한 번 재발급).
- 비밀값은 응답·CSV·로그 사유에서 가린다(REDACTOR).
- 원자재 후보 코드(마스터): WTI C:WTIF·E:M0402/M0401, 브렌트 C:BRENTF·E:M0405/M0404, 금 C:NYGOLD·GOLDLNPM·E:M0101, 은 C:NYSILV·SLVRLN·E:M0102, 구리 C:LMECOC·E:M0201~M0203. 천연가스·미국 2년물은 마스터에 없음.
