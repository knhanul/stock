# 02. 기존 메뉴 및 기능별 소스 매핑

- 작성: STOCK-01 (2026-12-20). 근거: `web/src/TopBar.tsx`(`GROUPS`), `web/src/App.tsx`(라우트), `web/src/pages/*.tsx`, `src/stockapp/api.py`.
- 데이터 연결 상태 구분
  - **실데이터**: `STOCKAPP_MODE=live` 에서 실제 수집 자료(키움·한투·토스)를 읽는 기능
  - **합성**: `STOCKAPP_MODE=synthetic`(기본)에서 합성 시장 생성기(`synth.py`) 자료. 같은 코드가 live 에서는 실데이터를 읽는다
  - **버튼 조회**: 사용자가 누를 때만 외부 API 를 호출하고 저장하지 않는 기능
- 모든 화면은 두 모드에서 같은 코드다. 합성 모드는 시험·데모용이며, 운영(OVH)은 live 모드로 운영 중이라고 기존 문서·커밋이 기재한다(운영 실측 주장은 [문서] 근거).

## 1. 메뉴 구조(현재)

```mermaid
flowchart TB
  T["상단 바: 서비스명 · 기준 시각 모드(실시간/시각 고정/과거 재생) · 날짜·시각 · 로그인/로그아웃 · ⚙ 운영·설정"]
  T --> G1["오늘의 시장 /"]
  T --> G2["종목 발굴"] --> G2a["테마 탐색 /theme"] & G2b["종목 /symbol"]
  T --> G3["실시간 관찰"] --> G3a["관찰 목록 /watch"]
  T --> G4["기법 연구소"] --> G4a["기법 편집 /lab"] & G4b["이야기 차트 /story"] & G4c["추세 백테스트 /trend-lab"]
  T --> G5["시뮬레이션"] --> G5a["종목 실험 /experiment"] & G5b["시장 재생 /replay"] & G5c["일괄 검증 /batch"]
  T --> G6["운영·설정 /ops (#구역)"]
  G6 --> O1["일반 설정"] & O2["진단"] & O3["데이터 공급처 연결"] & O4["매크로 데이터 연결·추출"] & O5["야후 파이낸스 원자재"] & O6["DB 보기"] & O7["백업·복원"] & O8["시험용 장애 설정(합성만)"]
```

사용자가 언급한 "실시간 시세·시각 고정·과거 재생"은 독립 메뉴가 아니라 **상단 공통 패널의 기준 시각 모드**(`TopBar.tsx` `seg` 라디오, URL `?mode=live|fixed|replay&date=&t=`)다. "외부 데이터 공급처 연결"은 운영·설정 안의 구역이다.

## 2. 화면별 매핑

| 기존 메뉴 | URL | 기능 | 프론트엔드 | 백엔드 | 사용 API | 사용 DB 표 | 공급처 | 실시간 | 구현 상태 | 향후 | 신규 배치 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 오늘의 시장 | `/` | 지수·시장 폭·테마 움직임·변화 시간표·테마 순위·근거 해설·전 종목 상승률/거래대금 상위·전 종목 추세 후보·AI 해설 | `pages/Market.tsx` | `market.py`, `wide.py`, `trendview.py`, `ai.py` | `/api/market`, `/api/ai/market` | Hot: `bars_1m`, `index_1m`, `prev_close`, `symbols`, `themes`, `theme_membership`, `feed_gaps` / `quotes.db`: `quotes`, `quotes_meta`, `trend_*` / `toss.db` | 키움(수집기)·토스(워커) | 예(5초 폴링) | 실데이터(live) + 합성. AI 는 기본 문장만(외부 전송 차단) | 유지·개선 | 투자 분석 > 시장 종합. 일부 카드를 시장 이야기 > 오늘의 이야기에 재사용 |
| 테마 탐색 | `/theme` | 테마 순위·상세·구성 종목·전 종목 추세(30분) | `pages/Theme.tsx` | `market.theme_detail`, `trendview.py` | `/api/market`, `/api/themes/{id}` | 위와 같음 + `trend_theme` | 키움 테마(ka90001/ka90002)·토스 | 예 | 실데이터 + 합성 | 유지 | 투자 분석 > 주도주 및 테마 |
| 종목 | `/symbol` | 종목 발굴 후보·선정 이유·편입/탈락 이력·스냅샷·관찰 등록 | `pages/Symbol.tsx` | `discovery.py` | `/api/discovery`, `/api/discovery/snapshot*`, `/api/symbols/{s}`, `/api/watch`, `/api/strategies` | `candidate_snapshots`, `bars_1m`, `watchlist` | 키움·토스 | 예 | 실데이터 + 합성 | 유지 | 투자 분석 > 종목 발굴 |
| 관찰 목록 | `/watch` | 관찰 종목 상태 전환·남은 조건·알림 이력(로컬) | `pages/Watch.tsx` | `monitor.py` | `/api/monitor`, `/api/watch*`, `/api/bars/{s}`, `/api/alerts` | `watchlist`, `alerts`, `bars_1m`, `trade_side_1m` | 키움 | 예 | 실데이터 + 합성. 실제 알림 발송 없음(`channel=local`) | 유지 | 투자 분석 > 실시간 관찰 |
| 기법 편집 | `/lab` | 조건 AST 편집·충돌 검사·버전 저장/복원/비교·기본 기법 12개 | `pages/Lab.tsx`, `LabEditors.tsx` | `lab.py`, `engine/*` | `/api/indicators`, `/api/strategy*`, `/api/strategies`, `/api/lab/check`, `/api/lab/diff`, `/api/lab/guide` | `strategies`, `strategy_versions` | 없음(계산) | 아니오 | 구현 완료 | 유지·확장(매크로 조건) | 투자 분석 > 기법 연구소 |
| 이야기 차트 | `/story` | 종목 하루 차트에 가격·거래·지표·사건·신호 레이어, 커서 이후 차단 | `pages/Story.tsx` | `story.py` | `/api/story/{s}` (GET·POST 초안) | `bars_1m`, `strategy_versions` | 키움 | 기준 시각 따름 | 구현 완료 | 유지 | 투자 분석 > 기법 연구소(이름 유지). 시장 이야기와 이름이 겹치므로 표시명 검토 필요 |
| 추세 백테스트 | `/trend-lab` | 토스 과거 1분봉으로 지연 재현 추세 조건 시험 | `pages/TrendLab.tsx`, `TrendParts.tsx` | `trendbt.py` | `/api/lab/trend-bt*` | `toss.db` `toss_bars_1m`, Hot `symbols`·`themes` | 토스 | 아니오 | 실데이터(토스 백필분) | 유지 | 투자 분석 > 기법 연구소 |
| 종목 실험 | `/experiment` | 신호·가상 체결 분리, 비용·슬리피지·부분 체결 | `pages/Experiment.tsx`, `SimParts.tsx` | `experiment.py` | `/api/experiments*`, `/api/meta`, `/api/context` | `experiments` | 없음(계산) | 아니오 | 구현 완료 | 유지 | 투자 분석 > 시뮬레이션 |
| 시장 재생 | `/replay` | 당시 이용 가능 자료로 화면 재구성, 기록 대조(미래 참조 검사) | `pages/Replay.tsx` | `replay.py` | `/api/replay/*` | `recorded_signals`, `bars_1m` | 없음 | 재생 | 구현 완료 | 유지·공통 기준시점으로 확장 | 투자 분석 > 시장 다시보기 |
| 일괄 검증 | `/batch` | 개발/검증 기간 분리 전략 일괄 검증, 사후 선택 편향 비교 | `pages/Batch.tsx` | `batch.py` | `/api/batch*` | `batch_runs` | 없음 | 아니오 | 구현 완료 | 유지 | 투자 분석 > 시뮬레이션·성과 분석 |
| 운영·설정 › 일반 설정 | `/ops#ops-general` | 차단 기능 상태·임시 한도 | `pages/Ops.tsx` | `settings.py` | `/api/settings` | 없음 | 없음 | — | 완료 | 통합 | 데이터 관리 > 시스템 관리 |
| 운영·설정 › 진단 | `/ops#ops-diag` | 서버 상태·자료 품질·운영 기록 | `pages/Ops.tsx` | `ops.py` | `/api/ops/status`, `/api/ops/quality` | `ops_log`, 표별 건수 | 없음 | — | 완료 | 통합 | 데이터 관리 > 데이터 대시보드·데이터 검증 |
| 운영·설정 › 데이터 공급처 연결 | `/ops#ops-providers` | 한투·키움·ECOS·data.go.kr 키 화면 등록(암호화)·연결 확인 | `pages/Providers.tsx` | `provider_keys.py`, `macro.MacroService.check` | `/api/ops/providers*` | `provider_credentials`, `provider_state` | 4곳 | 버튼 | 완료(실서버 연결 확인은 사용자 몫, 문서상 미검증) | 확장(토스·FRED·Yahoo 상태 추가) | 데이터 관리 > 데이터 공급처 |
| 운영·설정 › 매크로 데이터 연결·추출 | `/ops#ops-macro` | 해외지수 12·환율·국채·국내 지수 최근 7/30/90일 조회, CSV/JSON | `pages/Macro.tsx` | `macro.py` | `/api/ops/macro/catalog`, `/run`, `/csv` | **저장 안 함** | 한투·키움·ECOS·data.go.kr | 버튼 | 버튼 조회. 원자재 6·미국 2년물 "구현 확인 필요" | 통합(수집 모듈의 "수신 테스트"로) | 데이터 관리 > 데이터 수집(수신 테스트) |
| 운영·설정 › 야후 파이낸스 원자재 | `/ops#ops-yahoo` | 원자재 9종 일봉 조회·`yahoo.db` 저장(UPSERT)·저장 자료 차트 | `pages/Yahoo.tsx` | `yahoo.py` | `/api/ops/yahoo/catalog`, `/stored`, `/sync` | `yahoo.db`: `yahoo_daily`, `yahoo_sync` | Yahoo(비공식 chart API) | 버튼 | 버튼 조회 + 저장 | 통합(이전 후 공통 시계열로) | 데이터 관리 > 데이터 수집·데이터 조회 |
| 운영·설정 › DB 보기 | `/ops#ops-db` | 데이터 폴더 SQLite 전부 + NAS MySQL 읽기 전용 조회 | `pages/DbView.tsx` | `dbview.py` | `/api/ops/db*` | 모든 파일 | 없음 | 아니오 | 완료 | 유지 | 데이터 관리 > 데이터 조회(원본 표 보기) |
| 운영·설정 › 백업·복원 | `/ops#ops-backup` | SQLite 백업 실행 | `pages/Ops.tsx` | `ops.backup` | `/api/ops/backup` | 파일 | 없음 | — | 완료(PG 미지원) | 통합 | 데이터 관리 > 시스템 관리 |
| 운영·설정 › 시험용 장애 설정 | `/ops#ops-fault` | 합성 시계·피드 장면·AI 모의 실패 | `pages/Ops.tsx`, `TopBar.tsx` | `api.py` | `/api/clock`, `/api/feed`, `/api/ai/mock` | 없음 | 없음 | — | 합성 전용 | 유지 | 데이터 관리 > 시스템 관리(개발용, 합성만) |

### 2.1 공통(화면 없음) API

| API | 용도 |
|---|---|
| `GET /api/health` | Docker 헬스체크, 수집기 상태 |
| `GET /api/context`, `/api/meta` | 기준 시각 맥락, 이름표 |
| `POST /api/internal/jobs/{job}`, `GET /api/internal/jobs` | n8n 배치(토큰) |
| `/auth/nuni/*`, `/api/auth/me`, `/api/auth/logout` | 로그인 |
| `GET /api/ai/logs` | AI 검증 기록(손님 차단) |
| `POST /api/analyze`, `GET /api/evaluate` | 조건 분석·평가 |

## 3. 화면만 있거나 제한된 기능

| 기능 | 상태 | 근거 |
|---|---|---|
| AI 해설(OpenClaw) | 어댑터·검증 로직 구현, **실제 전송 차단**(`BlockedTransport`, 기본 endpoint `openclaw.invalid`). 화면은 기본 문장만 | `ai.py`, `settings.blocked_features()` |
| 실제 알림 발송 | 없음(로컬 `alerts` 기록만) | `monitor.py` |
| 매크로 원자재 6종·미국 2년물 | 목록에 "구현 확인 필요"로 표시만, 호출 안 함 | `macro.CATALOG` `_todo` |
| 키움 매크로 직접 호출 | 기본 끔(`macro_kiwoom_live`), 끄면 수집기 저장 코스피 분봉의 일별 마지막 값 | `macro.py` |
| 조건검색(키움 ka10171~4)·투자자 수급(ka10064/65) | 명세 존재만 확인, 미구현 | `stockp0/providers/kiwoom.py`, `capabilities.py` |
| 시험용 장애 설정 | 합성 모드 전용 | `Ops.tsx` |

## 4. 테스트·샘플·Mock 사용

- 합성 모드 기본: `synth.py` 가 가상 종목(9xxxxx)·18거래일 분봉을 결정적으로 생성. 합성 DB 는 `meta.origin='synthetic'` 으로 잠겨 live 와 섞이지 않는다(`Repo.assert_origin`).
- 테스트는 모의 공급처(`tests/live_fakes.py`, `stockp0/synthetic.py` 의 가짜 키움 서버)와 `MockTransport`(AI) 사용.
- 운영 live 모드 화면 응답은 실제 수집 자료다. 단, `value`(거래대금)의 REST·토스 봉은 종가×거래량 추정(문서·응답 표시).

## 5. 시장 이야기 신규 메뉴와 기존 기능의 관계

| 시장 이야기 메뉴(제안) | 재사용 가능한 기존 기능 | 새로 필요한 것 |
|---|---|---|
| 오늘의 이야기 | `market.py` 시장 숫자·변화 시간표, `ai.py` 근거 검증 | 해외·원자재·환율·금리 저장 데이터, 이야기 생성·보관 |
| 세계시장 이야기 | 매크로 조회 코드(`macro.py` 한투 해외지수) | 일별 저장·표준 지표, 미국장 마감 기준 시점 |
| 경제지표 이야기 | ECOS 클라이언트 일부 | FRED·ECOS 경제통계 수집, 발표 일정·수정 이력 |
| 과거의 오늘 / 시장의 흐름 | `replay.py` 기준 시점 원칙 | 장기 일별 이력, 파생지표, 유사 시장 검색 |
| 테마 이야기 / 종목 이야기 | `theme_detail`, `discovery`, `story.py` | 사건·공시 연결 |
| 경제사건 기록관 / 이야기 보관함 | 없음 | 사건 DB, AI 이야기 저장 |
