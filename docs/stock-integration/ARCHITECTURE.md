# 아키텍처 (현재 구조 / 목표 구조)

- 작성: STOCK-01 (2026-12-20), 갱신: 같은 날 사용자 결정 Q1~Q12 반영(D-021~D-032). 현재 구조 상세는 [analysis/01-CURRENT-SYSTEM.md](analysis/01-CURRENT-SYSTEM.md).

## 1. 현재 구조 (구현됨)

- 하나의 Python 패키지(`stockapp`)가 세 프로세스로 실행: 웹(`serve`), 키움 수집기(`collect`), 토스 워커(`toss-collect`). n8n 이 배치 4개를 내부 API 로 호출.
- 저장: OVH SQLite 여러 파일(Hot `stockapp.db`, `toss.db`, `quotes.db`, `toss_deep.db`, `yahoo.db`) + NAS MySQL 5.6(분봉 원본).
- 매크로·원자재: 화면 버튼 조회(매크로는 저장 안 함, 야후는 `yahoo.db` 저장).
- 공통: 누니 ID 로그인, 시점(PIT) 규칙(`avail`), 비밀값 가림, 주문 API 없음.

## 2. 목표 구조 (설계, 모듈형 모놀리스)

마이크로서비스로 나누지 않는다. 같은 저장소·같은 이미지에서 **모듈과 프로세스 역할**만 나눈다.

```mermaid
flowchart TB
  subgraph Web["웹 프로세스 (stockapp serve)"]
    UI["화면: 시장 이야기 / 투자 분석 / 데이터 관리"]
    API["API: 기존 /api/* + /api/stories/* + /api/data/*(관리자)"]
  end
  subgraph Workers["워커 프로세스"]
    COL["키움 수집기 (기존)"]
    TOSS["토스 워커 (기존 + 토스 지표·달력 작업)"]
    DATA["데이터 수집 워커 (신규 컨테이너): 수집·표준화·검증·저장·재처리·NAS 동기화"]
  end
  subgraph Store["저장"]
    HOT[("stockapp.db (기존)")]
    TD[("toss.db / quotes.db (기존)")]
    MD[("신규 금융데이터 PostgreSQL (OVH 컨테이너)")]
    YH[("yahoo.db (읽기 전용 보존)")]
    NAS[("NAS MySQL")]
  end
  UI --> API
  API -->|읽기| HOT & TD & MD
  API -->|작업 요청 기록| MD
  DATA -->|어댑터| EXT["FRED · ECOS · 한투 · data.go.kr · 야후"]
  TOSS --> TOSSAPI["토스 Open API"]
  DATA --> MD
  DATA -->|토스 작업 요청| MD
  MD -->|토스 작업 가져감| TOSS
  TOSS --> TD & MD
  COL --> HOT
  DATA -->|동기화| NAS
  COL -.archive-nas(기존).-> NAS
  MAC["사용자 Ubuntu 맥북 (AI 처리)"] -->|Pull: 작업 가져가기·결과 등록| API
  API -->|AI 작업 대기열| MD
```

## 3. 모듈 경계 (요구사항 12절의 17개 역할 배치)

| 역할 | 모듈(현재 → 목표) |
|---|---|
| 1 사용자·권한 | `auth.py` + `require_admin()`(신규 공통 함수) |
| 2 공통 설정 | `settings.py`(유지) |
| 3 공급처 관리 | `provider_keys.py` 확장 + `data/providers/registry.py` |
| 4 외부 API 어댑터 | `data/providers/{fred,ecos,kis,toss,yahoo,datago}.py`(기존 클라이언트 감쌈) |
| 5 수집 | `data/collect.py`(작업·실행·이어받기) |
| 6 표준화 | `data/normalize.py`(단위·표시 방향·거래일) |
| 7 품질 검증 | `data/quality.py` |
| 8 저장 | `data/store.py`(`db.Database` 위) |
| 9 동기화 | `data/sync.py`(`archive.py` 원리 재사용) |
| 10 지표 계산 | `data/derive.py` |
| 11 시장 분석 | `market.py`(기존) + `analysis/macro.py` |
| 12 유사 시장 | `analysis/similar.py` |
| 13 경제사건 | `stories/events.py` |
| 14 AI 이야기 | `ai.py`(기존 검증) + `stories/generate.py` |
| 15 투자기법 | `engine/*`, `lab.py`(기존, 매크로 지표 추가) |
| 16 시뮬레이션 | `experiment.py`, `batch.py`, `replay.py`(기존) |
| 17 운영·모니터링 | `ops.py`, `jobs.py`(기존) + 데이터 대시보드 |

`data/`, `analysis/`, `stories/` 는 신규 하위 패키지(이름은 STOCK-03/04 에서 확정). 기존 모듈은 신규 모듈을 import 하지 않는다(신규가 기존을 호출) → 신규 모듈을 꺼도 기존 기능 영향 없음.

## 4. 데이터 흐름

1. 수집: 데이터 수집 워커가 `md_job` 일정/요청(lane·우선순위) → 어댑터 → 원본 응답(가림) → 표준화 → 품질 검사 → PostgreSQL `md_obs_daily` UPSERT(+수정 이력) + 동기화 dirty 표시(같은 트랜잭션). 토스 자료는 워커가 요청 행만 쓰고 토스 워커가 호출·저장.
2. 조회: 화면은 신규 금융데이터 PostgreSQL 과 기존 DB 만 읽음(외부 호출 없음). "수신 테스트"만 외부 호출(관리자).
3. 분석: 파생지표·유사 시장은 `value_asof(series, T)` 로만 입력을 읽음.
4. 동기화: dirty 묶음 → NAS UPSERT → 대조값 비교 → 일치 시 완료.
5. AI: 분석 결과 + 근거 → OVH AI 작업 대기열(`ai_task`) → 맥북이 가져가 처리(Pull) → 결과 등록 → 서버 검증 → `md_story`([design/09](design/09-AI-STORY.md) 2절).

## 5. DB 역할 (사용자 확정 D-022)

| 저장소 | 역할 |
|---|---|
| 기존 DB(`stockapp.db`·`toss.db`·`quotes.db`·`toss_deep.db`) | 기존 기능. 유지, 전체 이전 없음 |
| 신규 금융데이터 PostgreSQL(OVH 컨테이너) | 신규 금융데이터 운영·분석, 수집 작업·품질·동기화 상태, AI 작업 대기열 |
| NAS MySQL 5.6 | 장기 보관(기존 분봉 원본 + 신규 데이터 사본) |
| `yahoo.db` | 이전 완료까지 원본 보존(읽기 전용) |

운영 Hot DB 가 이미 PostgreSQL 이면 같은 인스턴스의 별도 DB·스키마를 검토한다(U1). 이전의 SQLite `market_data.db` 안은 기각됐다. 상세는 [design/04](design/04-DATABASE-DESIGN.md) 1절, 검토 이력은 [analysis/03](analysis/03-CURRENT-DATABASE.md) 6절.

## 5.1 프로세스(컨테이너) 역할 (D-023)

| 컨테이너 | 역할 | 비고 |
|---|---|---|
| story-stock(웹) | 화면·조회 API·작업 요청 기록·AI 결과 검증 | 기존 |
| story-stock-collector(키움) | 키움 실시세 | 기존 |
| story-stock-toss(토스 워커) | 토스 호출 전부, 토큰 발급 유일 프로세스 | 기존 + 토스 지표·달력 작업 종류 |
| story-stock-data(데이터 수집 워커, 가칭) | 수집·표준화·검증·저장·재처리·NAS 동기화, lane 별 우선순위·동시 실행 상한 | 신규(STOCK-05/07) |
| PostgreSQL(가칭 story-stock-pg) | 신규 금융데이터 DB | 신규(STOCK-04), 자원 확인 U14 후 |
| n8n | 기존 4개 배치 일정. 같은 작업의 일정 주체는 하나 | 기존 |

## 6. 시간 관리

공통 기준 시점 규칙은 [design/08](design/08-MACRO-ANALYSIS.md) 1절. 기존 실시간·시각 고정·과거 재생 모드는 `Ctx.as_of` 하나로 모든 영역에 적용하고, 데이터 관리 영역에는 적용하지 않는다([design/01](design/01-MENU-DESIGN.md) 4절).

## 7. 보안

요구사항 21절은 기존 구현과 대부분 일치한다(비밀값 서버 보관·암호화·가림, 주문 API 없음, NAS VPN). 추가: 관리자 공통 권한 함수(관리자 미설정 시 신규 데이터 관리 기본 차단, D-021), 어댑터 조회 경로 허용 목록, 데이터 관리 API 손님 차단, 원본 응답 저장 전 비밀값 가림.
