# n8n 자동 수집 신호(STOCK-07)

- 작성: 2026-12-21. 예시 파일: [`deploy/n8n/md-auto.workflow.example.json`](../../../deploy/n8n/md-auto.workflow.example.json)(가져오기용, `active:false`).
- **운영 등록은 사용자 승인 후 그록봇이 한다**([STOCK-07-DEPLOY](STOCK-07-DEPLOY.md) 9절). 이 저장소 작업에서는 등록하지 않았다.

## 1. 구성 [구현]

- 워크플로 **하나**: Schedule Trigger(cron `7,22,37,52 * * * *`, 시간대 Asia/Seoul) → HTTP Request `POST {STOCKAPP_BASE_URL}/api/internal/jobs/md-auto`.
- 헤더 `X-Internal-Token: {{$env.STOCKAPP_INTERNAL_TOKEN}}` — 기존 내부 작업과 같은 토큰·같은 경로 규칙([docs/live/runbook](../../live/runbook.md) 4절). 워크플로 본문에 주소·토큰 평문 금지. 무인증 API 를 새로 만들지 않았다.
- 본문 `{}`(전체 판단). 선택: `{"providers":["fred"]}`·`{"series":["IDX.US.SPX"]}`·`{"dry_run":true}`(등록 없이 계산만).
- 분을 7·22·37·52 로 둔 이유: 기존 일정(03:00 backup, 08:40 sync-master, 15:40 reconcile, 16:00 archive-nas)과 같은 분에 겹치지 않게. 신호는 대기열 등록만 하므로(보통 1초 안팎) 기존 작업을 막지 않는다. md-auto 는 기존 작업 잠금(`job_lock`)과 별개다.

## 2. 응답 [구현]

| 상황 | HTTP | 본문 |
|---|---|---|
| 판단 완료 | 200 | `ok:true, due, enqueued, repair_enqueued, nothing_to_do, external_calls:0` |
| 다른 판단 진행 중(중복 신호) | 200 | `ok:true, skipped:"busy"` |
| 일정 주체가 워커 | 200 | `ok:true, skipped:"scheduler"` |
| 토큰 미설정 / 불일치 | 503 / 401 | |
| 처리 오류 | 500 | `ok:false` |

- 할 일이 없어도 200(`nothing_to_do:true`). 휴장일·주말에도 호출해도 된다(판단이 휴장을 안다).
- 신호가 45분(15분 × 3) 넘게 없으면 `/data/schedule` 에 '신호 끊김' 경고. 신호가 돌아오면 빠진 기간을 자동으로 따라잡는다(상태 기반).

## 3. 하지 않는 것

- 지표별·공급처별 워크플로를 만들지 않는다. 공급처를 n8n 에서 직접 호출하지 않는다.
- `STOCKAPP_MD_AUTO_SCHEDULER=worker` 로 바꾸면 이 워크플로는 끈다(일정 주체 하나).
