# 진행 상태

상태 값: 예정 / 분석 중 / 설계 완료 / 개발 중 / 개발 완료 / 검증 완료 / 보류. 구현하지 않은 기능을 개발 완료로 적지 않는다.

| 단계 | 이름 | 상태 | 갱신일 | 비고 |
|---|---|---|---|---|
| STOCK-01 | 기존 시스템 분석 및 통합 설계 | **설계 완료** | 2026-12-20 | 문서만. 사용자 결정 Q1~Q12 반영 완료(2026-12-20, D-020~D-032). 작업 브랜치 커밋·푸시, 병합 없음([HANDOFF](HANDOFF.md)) |
| STOCK-02 | 통합 메뉴 및 공통 UI/UX | **개발 완료(합성 검증)** | 2026-12-20 | 3영역 메뉴·좌측 메뉴·`/stories` 안내·`/data` 대시보드·관리자 판정. pytest 412 실패 0, e2e 기존 32/32·신규 44/44. 운영 반영·실제 로그인 확인 전([stages/STOCK-02](stages/STOCK-02.md)) |
| STOCK-03 | 공급처·인증정보 통합 관리 | **개발 완료(합성 검증)** | 2026-12-20 | 7개 공급처(FRED 신규) 공통 등록부·상태 계산, `/data/providers` 목록·상세·연결 확인·이력·이용조건, 관리자 공통 판정. pytest 422 실패 0, e2e 신규 35/35. 실제 연결·운영 반영 전, U13 운영 확인 필요([stages/STOCK-03](stages/STOCK-03.md)) |
| STOCK-03A | 운영환경 사전 점검·중간 배포 준비 | **개발 완료(합성 검증)** | 2026-12-20 | STOCK-03 과 04 사이 운영 검증 단계. 관리자 시스템 진단 `/data/system`(조회 전용·내려받기 MD/JSON 허용 목록), 호스트 점검 스크립트, 운영 문서 4종(operations/). pytest 439 실패 0(신규 17), e2e 신규 29/29. 운영 배포·main 병합·운영 DB 변경 없음([stages/STOCK-03A](stages/STOCK-03A.md)) |
| STOCK-04 | NAS 중심 통합 금융데이터 저장체계 | **개발 완료(합성 검증)** | 2026-12-21 | PostgreSQL 보류(D-054). NAS `md_` 표 12개(명시 적용 `nas-md`), 지표 34개, `mdnas`·`mdquery`·`storage`, 저장공간 관리 `/data/storage`·`/data/retention`. pytest 469 실패 0(MySQL 5.6.51 지정 시 486 실패 0), e2e 신규 36/36·기존 전부 통과. 운영 NAS 적용·배포 없음([stages/STOCK-04](stages/STOCK-04.md)) |
| STOCK-05 | 공급처별 추출·수신 검증 | **개발 완료(합성 검증)** | 2026-12-21 | 데이터 추출 검증 `/data/extract`, 공통 `extract/` 계층(어댑터 7·조회 전용 허용 목록·품질 검사·비교·범위 탐색), 결과 메타데이터 `extract_check`(006), NAS 1MiB 묶음, 진단 보완. 신규 시험 29개·e2e 32/32. 실제 수신은 운영 관리자 실행 후 확정([stages/STOCK-05](stages/STOCK-05.md)) |
| STOCK-05A | 운영 검증 결과 반영·수집 대상 확대 | **개발 완료(합성 검증)** | 2026-12-21 | 검증 상태 11종·성공 보존·`extract rebuild-verify`(dry-run 기본), ECOS `*AA`, 단위 정규화, 집계 지표/연결 분리, ECOS 9·FRED 18·한투 국내 지수·코스피 투자자 4종, NAS 적재 준비 7상태·후보 MD/JSON. 지표 62·연결 77. pytest(MySQL 5.6.51 지정) 580 통과·6 건너뜀(신규 65), e2e 신규 33/33. 배포·운영 NAS 쓰기 없음([stages/STOCK-05A](stages/STOCK-05A.md)) |
| STOCK-06 | 과거 이력 일괄 수집·NAS 통합 적재 | **개발 완료(합성 검증)** | 2026-12-21 | 이용조건 관리 보완(8항목·조건부 허용·지표별 예외·일괄·미리보기), `/data/backfill`, 별도 백필 워커(`md-backfill`)·`bf_*` 큐(007), NAS 기존 md_ 표 직접 적재·누락 구간·수정 이력, 야후 이관. pytest(MySQL 5.6.51 지정) 638 통과·4 건너뜀(신규 44), e2e 신규 33/33. 배포·운영 NAS 쓰기·대량 수집 없음([stages/STOCK-06](stages/STOCK-06.md)) |
| STOCK-07 | 자동 수집·누락 검사·재수집 | **개발 완료(합성 검증)** | 2026-12-21 | n8n 신호 하나 → 판단(외부 0) → `md-auto` 워커(STOCK-06 엔진 상속), 상태 기반 따라잡기, NAS 장애 시 호출 중지·이어받기, 오류 14분류·재시도, `md_gap` 누락 탐색·자동 복구, 달력·서머타임, 시장 이야기 준비 상태, `/data/schedule`·`/data/gaps`, 운영 DB 008. 운영 배포·n8n 등록·활성화 없음([stages/STOCK-07](stages/STOCK-07.md)) |
| STOCK-08 | 실시간 NAS 이관·로컬 정리 | **개발 완료(합성 검증)** | 2026-12-22 | `storagemgr/`(보관기간 미리보기·상세 대조·다시 보내기·로컬 정리·이력·용량 추세), `mdquery`·`pastdays`(NAS·OVH 이어 읽기, 과거 재생), 운영 DB 011. 정리 실행은 기본 꺼짐, NAS 삭제 없음. D-130~D-134 |
| STOCK-09 | 데이터 사전·도움말 | **개발 완료(합성 검증)** | 2026-12-22 | `datacatalog/`, `/data/catalog`(목록·상세·연도/월/일 보유·정책 도움말 14항목), 운영 DB 012, CLI `stockapp catalog`. D-135~D-137 |
| STOCK-10 | 시장 변화량·분석지표 엔진 | **개발 완료(합성 검증)** | 2026-12-22 | `src/stockapp/analysis/`(기준시점·변화량·특이성·상대 움직임·상태 축 12개), NAS 002(`md_feature_daily`·`md_feature_state`), 운영 DB 009(`an_result`), CLI `md-analysis`. STOCK-08·09 보다 먼저 진행(사용자 지시). 관련 시험만 실행(MySQL 5.6.33 포함), 운영 미적용([design/11](design/11-MARKET-ANALYSIS.md)) |
| STOCK-11 | 과거 유사 시장 탐색·비교 화면 | **개발 완료(합성 검증)** | 2026-12-22 | `/stories/similar`(회원 전용), `analysis/similar`·`outcomes`·`brief`. 관련 시험·타입 검사·빌드만 실행, 실제 자료 미검증([design/11](design/11-MARKET-ANALYSIS.md) 5절) |
| STOCK-12 | AI 시장 사건 조사·해설 엔진 | **개발 완료(합성 검증)** | 2026-12-22 | `src/stockapp/aistory/`(Pull 대기열·전송 제한·JSON 검증·근거 수준·사건 저장), 누니맥 연동 프로그램 `deploy/nunimac/`, `/data/ai`, 운영 DB 010·NAS 003, 수집 뒤 특징값 자동 계산(기본 꺼짐), 유사도 백분위. 실제 OpenClaw·외부 AI 미연결([연동 지침](operations/OPENCLAW-STORY-INTEGRATION.md)) |
| STOCK-13 | 시장 이야기 서비스 | **개발 완료(합성 검증)** | 2026-12-22 | `src/stockapp/marketstory/`(여덟 장면, 규칙 문장, 버전 보관), `/stories`·`/stories/events`·`/stories/archive`. 외부 AI 없이 동작. 관련 시험·타입 검사·빌드·합성 화면 1회 확인. `/`(투자 분석 첫 화면)은 그대로 |
| STOCK-14 | 투자분석·투자기법 연계 | 예정 | — | |
| STOCK-15 | 통합 시뮬레이션·성과 검증 | 예정 | — | |
| STOCK-FIX-01 | 공급처 이용조건 관리 간소화 | **개발 완료(합성 검증)** | 2026-12-23 | 기본 이용 정책 자동 적용, 입력 탭 제거, 막힌 이유 표시. 결정 D-138~D-140 |
| STOCK-FIX-02 | 시장 이야기 생성 구조 개선 | **개발 완료(합성 검증)** | 2026-12-23 | 유사 시장과 분리, 확보 수준 6종, 보유 분봉·yahoo.db 읽을 때 집계, 달력·최신성 표시, 변환 명령·관리자 진단. 결정 D-141~D-145 |
| STOCK-UX-HOME-01 | 통합 홈·메뉴 개편, 투자 이야기 | **개발 완료(합성 검증)** | 2026-12-23 | `/home` 첫 화면, 오늘의 시장 `/market`, 투자 이야기 `/learn` 3편과 개념 설명 패널, 읽기 전용 `/api/home`. DB·설정 변경 없음. 정식 원고 3편(STOCK-EDU-01-03) 반영. 결정 D-146~D-150 |

## 기존 기능 상태(STOCK-01 시점, 참고)

이전 개발 이력은 [`docs/progress.md`](../progress.md) 와 각 단계 문서에 있다. 요약: 합성 서비스 전 기능 구현·합성 검증, 실시세 수집(키움·한투·토스)·NAS 이관 구현(운영 실측 기재 있음), 공급처 키 화면 등록·매크로 조회·야후 저장·DB 보기 구현. AI 외부 연결·실제 알림은 미구현(차단).
