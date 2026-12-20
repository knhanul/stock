# 09. AI 이야기 생성 및 경제사건 관리 설계

- 상태: 설계 + 사용자 확정 반영(2026-12-20: Pull 대기열 D-025, 야후 외부 AI 전송 제외 D-029). **OpenClaw·이야기톡의 실제 연결 인터페이스는 확인되지 않았다.** 따라서 이 문서는 연결 방식이 정해지면 끼울 수 있는 경계만 정하고, 특정 API 를 이미 쓸 수 있는 것처럼 설계하지 않는다.

## 1. 현재 구현 [소스: `stockapp/ai.py`]

- 기본 문장(프로그램이 만든 근거 ID 포함 문장)을 먼저 만들고, AI 는 **문장 다듬기만**.
- AI 응답 검증: 근거에 없는 숫자, 원인 단정 표현(`때문`, `영향으로`, `덕분`, `탓에`, `여파로`, `호재`, `악재`, `수혜`, `세력`, `매집`), 유효시간 초과, 오류·빈 응답 → 버리고 기본 문장 유지.
- 전송: `OpenClawAdapter` + `Transport` 프로토콜. 운영 기본 `BlockedTransport`(외부 전송 차단), 기본 endpoint `https://openclaw.invalid/v1/explain`(가짜). 시험은 `MockTransport`.
- 기록: Hot `ai_logs`(요청·응답·판정).
- 이 원칙(숫자는 프로그램, AI 는 문장, 검증 실패 시 기본 문장)은 요구사항 19절과 같다. **그대로 확장한다.**

## 2. 연결 방식: Pull 방식 AI 작업 대기열 (사용자 확정 D-025, 2026-12-20)

OVH 에 AI 작업 대기열을 두고, 사용자의 Ubuntu 맥북이 작업을 **가져가(pull)** 처리한 뒤 결과를 등록한다. OVH 에서 맥북으로 들어가는 연결은 만들지 않는다. 맥북이 꺼져 있어도 OVH 서비스는 영향이 없다(작업은 대기 상태로 남고, 화면은 기본 문장 표시).

- **OpenClaw·이야기톡의 특정 API 는 가정하지 않는다.** 맥북 쪽은 "대기열에서 작업을 가져와 → 로컬 AI 도구로 처리 → 결과 등록"하는 작은 클라이언트로 두고, 로컬 AI 도구를 부르는 방법은 STOCK-12 구현 시 확인한다(U17).
- 검토했던 대안(OVH → 맥북 HTTP 직접 호출, n8n 경유)은 채택하지 않았다(이력: Git `d69bdd4` 의 이 절).

### 2.1 작업 상태와 규칙

```mermaid
stateDiagram-v2
  [*] --> queued: 작업 등록
  queued --> claimed: 가져가기(임대 시작)
  claimed --> running: 처리 시작 알림(선택)
  claimed --> queued: 임대 만료(제한시간 초과)
  running --> queued: 임대 만료 → 재시도 남음
  running --> submitted: 결과 등록
  submitted --> validated: 검증 통과
  submitted --> rejected: 검증 실패(기본 문장 유지)
  queued --> failed: 재시도 횟수 초과
  queued --> cancelled: 관리자 취소
```

| 요구 | 설계 |
|---|---|
| 작업 등록 | 웹·데이터 워커가 `ai_task` 에 행 추가: `kind`, `input`(사실·통계·근거 ID·기준 시각, JSONB), `input_hash`, `prompt_version_id`, `priority`, `not_before`, `expires_at`(이 시각이 지나면 쓸모없는 작업) |
| 가져오기 | 맥북 클라이언트가 내부 API 로 요청 → 서버가 `FOR UPDATE SKIP LOCKED` 로 가장 오래된 `queued` 1건을 `claimed` 로 바꾸고 `lease_until`, `claim_token`(1회용) 발급 |
| 처리 중 상태 | `claimed`/`running`, `heartbeat_at`. 클라이언트가 오래 걸리면 임대 연장 요청 |
| 중복 처리 방지 | 같은 `kind`+`input_hash`+`prompt_version_id` 의 결과가 이미 있으면 새 작업을 만들지 않음. 결과 등록은 `claim_token` 이 맞을 때만 받음(만료된 임대의 늦은 결과는 버리고 기록만) |
| 처리 제한시간 | `lease_until` 경과 시 다음 가져가기 때 자동으로 `queued` 로 되돌림(또는 재시도 초과 시 `failed`) |
| 실패 재시도 | `attempts`, `max_attempts`(기본 3), 지수 대기(`not_before` 증가). 클라이언트가 보고한 실패 사유를 `ai_task_attempt` 에 기록 |
| 결과 등록 | `text`, 문장별 `claims`(사실/통계/해석, 근거 ID, 출처 URL), `model`(클라이언트가 보고한 모델 이름), `generated_at` → 서버가 기존 `validate()` 확장 검사 후 `md_story` 에 저장 |
| 작업 이력 | `ai_task_attempt`(task_id, attempt_no, claimed_at, client_id, finished_at, outcome, error_kind, latency_ms). 기존 Hot `ai_logs` 는 그대로 |
| 요청별 독립 대화 맥락 | 입력에 필요한 사실을 모두 넣고, 이전 작업의 대화를 이어 쓰지 않는다는 조건을 계약에 명시. 클라이언트가 작업마다 새 세션을 쓰는지 결과에 `context_mode` 로 보고(지원 방법은 U17) |
| AI 모델·프롬프트 버전 | `ai_prompt_version`(id, kind, template_hash, created_at, note). 결과에 `model`, `prompt_version_id` 저장. 같은 입력이라도 버전이 다르면 별도 결과 |
| 인증 | 내부 토큰(기존 `X-Internal-Token` 방식과 같은 원리, 맥북 전용 토큰을 따로 둠). 토큰 원문은 서버·맥북 환경변수에만 |
| 데이터 이용 범위 | 작업 등록 전 입력 자료의 공급처가 `md_usage_policy.external_ai=1` 또는 사용자 본인 장비 처리 허용인지 확인. **야후 원본 데이터는 넣지 않는다**(D-029). 확인되지 않은 공급처 자료는 숫자 대신 프로그램이 만든 요약 문장만 |

### 2.2 내부 API 계약(초안, 구현 시 확정)

```
POST /api/internal/ai/tasks/claim          → {task_id, claim_token, lease_until, kind, prompt_version_id, input}
POST /api/internal/ai/tasks/{id}/heartbeat → {lease_until}
POST /api/internal/ai/tasks/{id}/result    ← {claim_token, text, claims:[...], model, context_mode, generated_at}
POST /api/internal/ai/tasks/{id}/fail      ← {claim_token, error_kind, message}
```

- 경로 이름은 제안이며 STOCK-12 에서 확정한다. 응답·로그에 토큰 원문을 넣지 않는다.

## 3. 데이터 구조

| 표 | 주요 열 |
|---|---|
| `md_story` | `story_id`, `kind`(today/world/economy/on_this_day/theme/symbol/similar), `as_of`(분석 기준 시각), `generated_at`, `prompt_version`, `data_version`(입력 자료 해시), `model`, `state`(draft/validated/rejected/published), `text`, `fallback_text`(기본 문장), `reject_reason` |
| `md_story_evidence` | `story_id`, `seq`, `sentence`, `claim_type`(확인된 사실/통계적 관계/AI 해석), `evidence_ids`(지표·관측 키), `source_url`, `verified` |
| `md_event` | `event_id`, `title`, `category`(FOMC/금통위/지표발표/금리결정/금융위기/전쟁·지정학/감염병/정책/관세·무역/실적/공시/산업), `occurred_at`, `announced_at`, `source_name`, `source_url`, `countries`, `fact_summary`, `ai_interpretation`, `verify_state`(미검증/출처 확인/사람 확인), `created_by`(human/ai), `created_at` |
| `md_event_link` | `event_id`, `link_type`(series/symbol/theme/industry/country), `target`, `note` |
| `ai_task` | `task_id`, `kind`, `state`, `priority`, `input`(JSONB), `input_hash`, `prompt_version_id`, `attempts`, `max_attempts`, `not_before`, `expires_at`, `lease_until`, `claim_token_hash`, `client_id`, `created_at`, `finished_at`, `story_id` |
| `ai_task_attempt` | `task_id`, `attempt_no`, `client_id`, `claimed_at`, `finished_at`, `outcome`, `error_kind`, `latency_ms` |
| `ai_prompt_version` | `prompt_version_id`, `kind`, `template_hash`, `created_at`, `note` |

- 일정형 사건(FOMC·금통위·지표 발표)은 발표 예정 시각을 미리 넣고 `announced_at` 을 나중에 채움 → "그 시점에 예정이었는지/발표됐는지"를 구분.
- AI 가 조사한 사건은 `verify_state=미검증`, 출처 URL 필수. 사람 확인 전에는 "AI 조사(미확인)" 배지.

## 4. 화면 표시 원칙

1. 문장마다 배지: **확인된 사실**(저장 데이터·공식 출처) / **통계적 관계**(프로그램 계산) / **AI 해석**.
2. AI 해석 문장에 숫자가 있으면 그 숫자는 근거 데이터와 일치해야 하며, 아니면 표시하지 않는다.
3. "때문에" 같은 인과 단정은 사실 출처가 있는 경우에만, 그 외에는 "같은 시기에", "~와 함께" 같은 표현.
4. AI 장애·미연결: 기본 문장과 숫자 카드만 표시(투자 분석 기능은 영향 없음).
5. 저장된 이야기를 재사용(같은 `as_of`·`data_version`·`prompt_version` 이면 다시 생성하지 않음).

## 5. 이용조건 검토(외부 AI 전송 전)

| 데이터 | 외부 AI 전송 | 근거 |
|---|---|---|
| FRED 연준 자료(금리 등) | 가능할 것으로 보이나 FRED 표시 의무 | FRED 약관 |
| FRED 제3자 저작권 시리즈(S&P·다우·나스닥·VIX) | **개인 용도 외 허락 필요** → 맥북(개인 장비)으로의 전송이 개인 용도 범위인지 사용자 판단 | FRED 약관·시리즈 노트 |
| 키움·한투·토스 시세 | 약관 본문 미검토(기존 evidence 도 "외부 AI 전송: 미확인") | 확인 필요 |
| 야후 | **외부 AI 전송 제외**(사용자 확정 D-029) | yfinance 고지(개인 용도), 사용자 결정 |
| 공공데이터포털·ECOS | 공공누리 1유형(출처 표시) / ECOS 확인 필요 | 공식 페이지 |

AI 서버가 사용자 본인 소유 맥북이고 외부 LLM 공급자에게 다시 전송하는지 여부에 따라 판단이 달라진다 → 사용자 확인 필요([10](10-OPEN-ISSUES.md) U17, U8b).
