# 09. AI 이야기 생성 및 경제사건 관리 설계

- 상태: 설계. **OpenClaw·이야기톡의 실제 연결 인터페이스는 확인되지 않았다.** 따라서 이 문서는 연결 방식이 정해지면 끼울 수 있는 경계만 정하고, 특정 API 를 이미 쓸 수 있는 것처럼 설계하지 않는다.

## 1. 현재 구현 [소스: `stockapp/ai.py`]

- 기본 문장(프로그램이 만든 근거 ID 포함 문장)을 먼저 만들고, AI 는 **문장 다듬기만**.
- AI 응답 검증: 근거에 없는 숫자, 원인 단정 표현(`때문`, `영향으로`, `덕분`, `탓에`, `여파로`, `호재`, `악재`, `수혜`, `세력`, `매집`), 유효시간 초과, 오류·빈 응답 → 버리고 기본 문장 유지.
- 전송: `OpenClawAdapter` + `Transport` 프로토콜. 운영 기본 `BlockedTransport`(외부 전송 차단), 기본 endpoint `https://openclaw.invalid/v1/explain`(가짜). 시험은 `MockTransport`.
- 기록: Hot `ai_logs`(요청·응답·판정).
- 이 원칙(숫자는 프로그램, AI 는 문장, 검증 실패 시 기본 문장)은 요구사항 19절과 같다. **그대로 확장한다.**

## 2. 연결 방식 후보 (확인 필요)

| 후보 | 설명 | 필요한 확인 |
|---|---|---|
| A. 맥북의 HTTP 엔드포인트를 WireGuard 로 호출 | OVH → 맥북 OpenClaw 의 HTTP API | OpenClaw 가 HTTP API 를 제공하는지, 인증 방식, 요청 간 대화 맥락 분리 옵션 |
| B. 맥북이 작업을 가져가는 방식(pull) | OVH 에 `md_story` 작업 대기열, 맥북 에이전트가 내부 API 로 가져가 결과 제출 | 이야기톡 에이전트가 외부 HTTP 호출·일정 실행 가능한지. 맥북이 꺼져도 OVH 영향 없음(권장 후보) |
| C. n8n 경유 | n8n 이 OVH 작업을 읽어 OpenClaw 호출 후 결과 저장 | n8n ↔ OpenClaw 연결 수단 |

권장: 연결 방식 확인 전까지 **B 형태의 작업 대기열 계약만 설계**하고 구현은 STOCK-12 에서. 이유: 맥북(개인 장비)이 항상 켜져 있지 않아도 되고, OVH 에서 인바운드로 맥북에 접근할 필요가 없으며, AI 장애가 웹에 전파되지 않는다.

### 2.1 작업 계약(초안, 공급처 중립)

```
POST /api/internal/ai/tasks/claim   (X-Internal-Token)  → {task_id, kind, prompt_version, input:{facts, stats, evidence_ids, as_of, constraints}}
POST /api/internal/ai/tasks/{id}/result                → {text, claims:[{sentence, type: fact|stat|interpretation, evidence_ids, sources:[url]}], model, generated_at}
```

- 요청마다 독립 맥락(대화 이력 없음): 입력에 필요한 사실을 모두 넣고, 세션 ID 를 재사용하지 않는다.
- 결과 저장 전 기존 `validate()` 확장 검사(숫자·원인 단정·출처 URL 형식·유효시간).

## 3. 데이터 구조

| 표 | 주요 열 |
|---|---|
| `md_story` | `story_id`, `kind`(today/world/economy/on_this_day/theme/symbol/similar), `as_of`(분석 기준 시각), `generated_at`, `prompt_version`, `data_version`(입력 자료 해시), `model`, `state`(draft/validated/rejected/published), `text`, `fallback_text`(기본 문장), `reject_reason` |
| `md_story_evidence` | `story_id`, `seq`, `sentence`, `claim_type`(확인된 사실/통계적 관계/AI 해석), `evidence_ids`(지표·관측 키), `source_url`, `verified` |
| `md_event` | `event_id`, `title`, `category`(FOMC/금통위/지표발표/금리결정/금융위기/전쟁·지정학/감염병/정책/관세·무역/실적/공시/산업), `occurred_at`, `announced_at`, `source_name`, `source_url`, `countries`, `fact_summary`, `ai_interpretation`, `verify_state`(미검증/출처 확인/사람 확인), `created_by`(human/ai), `created_at` |
| `md_event_link` | `event_id`, `link_type`(series/symbol/theme/industry/country), `target`, `note` |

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
| 야후 | 개인 용도 | yfinance 고지 |
| 공공데이터포털·ECOS | 공공누리 1유형(출처 표시) / ECOS 확인 필요 | 공식 페이지 |

AI 서버가 사용자 본인 소유 맥북이고 외부 LLM 공급자에게 다시 전송하는지 여부에 따라 판단이 달라진다 → 사용자 확인 필요([10](10-OPEN-ISSUES.md) Q6).
