# 금융 조사 에이전트(OpenClaw stock-research) 연동 지침

- 대상: 운영 담당자(그록봇), 누니맥 사용자. 작성 2026-12-22, STOCK-12·13.
- 상태: 2026-12-22 운영 연결 완료(운영 커밋 `d439fc7`, 조사 1건 처리 확인 — 같은 날 사전 점검 보고서). 아래 브리지 2판과 허용 에이전트 확인은 그 뒤에 개발해 합성 검증만 했다.
- **금융 작업은 전용 에이전트 `stock-research`(웹 검색·읽기만 가능)만 쓴다(D-129).** `main`·`iyagitock` 은 다른 용도이며, 설정이 빠지거나 틀려도 그쪽으로 바꾸지 않는다.
- 근거: OpenClaw 명령은 공식 npm 패키지 `openclaw` 2026.9.2 의 문서로 확인(확인일 2026-12-22, [agent CLI](https://docs.openclaw.ai/cli/agent)). 운영 누니맥은 OpenClaw 2026.10.1 이고 필요한 옵션이 모두 있음을 점검에서 확인했다.

## 1. 구조

```
누니맥: iyagitock_bridge.py ──HTTPS(나가는 연결만)──▶ OVH 웹 /api/internal/ai/tasks/*
        └─ openclaw agent --agent stock-research (작업마다 새 세션)     운영 DB: 대기열·화면용 사본
                                                                 ▼ stockapp market-story sync
                                                                NAS: md_event·md_ai_result·md_story(장기 원본)
```

- 서버가 누니맥에 접속하지 않는다. 누니맥에 포트를 열거나 터널을 만들 필요가 없다.
- 누니맥이 꺼져 있어도 화면은 저장된 자료와 프로그램이 만든 문장으로 동작한다. 작업은 기다리다가 48시간 뒤 만료된다.

## 2. OVHCloud 측

1. 토큰을 만들어 웹 컨테이너 환경변수에 넣고 웹을 다시 만든다(24자 이상, 기존 `STOCKAPP_INTERNAL_TOKEN` 과 다른 값).
   ```
   python3 -c "import secrets; print(secrets.token_urlsafe(36))"
   STOCKAPP_AI_CLIENT_TOKEN=<위 값>
   ```
   값은 Git·문서·대화방에 남기지 않는다. 토큰이 없으면 연동 API 는 503 으로 닫혀 있다.
2. 운영 DB 표(010)는 웹이 시작될 때 자동으로 생긴다.
3. 프록시(HTTPS)가 `/api/internal/ai/` 의 POST 를 웹으로 넘기는지, 기존에 `/api/internal/` 을 밖에서 막아 두었는지 확인한다. 막혀 있으면 이 경로만 연다. 헤더 `X-AI-Client-Token` 이 전달되고 접근 기록에 남지 않아야 한다.
4. 에이전트: `STOCKAPP_MD_AI_AGENT=stock-research`(기본값도 같음). 빈 값·`main`·`iyagitock` 이면 작업을 내주지 않고 `/data/ai` 에 이유를 표시한다.
5. 기능 끄기: `STOCKAPP_MD_AI_ENABLED=0`(AI 작업·사건), `STOCKAPP_MD_STORY_ENABLED=0`(시장 이야기).

## 3. 신규 NAS 테이블과 첫 계산(운영 담당자가 별도 승인 뒤 실행)

웹과 같은 이미지·환경에서 순서대로 실행한다. 앞 두 명령은 계획만 보여 준다.

```
stockapp nas-md plan                # 002_feature, 003_event_story 가 보이는지 확인
stockapp md-analysis plan
stockapp nas-md apply --yes         # 표 추가만 한다(기존 표 변경 없음)
stockapp md-analysis build --yes    # 첫 전체 계산. 이후에는 바뀐 구간만
stockapp market-story status        # NAS 로 옮길 행 수
stockapp market-story sync --yes    # 사건·AI 결과·이야기를 NAS 로 보관
stockapp market-story build --yes   # 최신 이야기 한 번 만들기(외부 AI 없이 동작)
```

- 003 이 추가하는 표: `md_event`, `md_event_source`, `md_event_date`, `md_event_market`, `md_ai_result`, `md_story`.
- 정기 실행: 수집 워커(`stockapp md-auto worker`)에 `STOCKAPP_MD_ANALYSIS_AUTO=1` 을 주면, 수집할 일이 끝날 때마다 바뀐 지표만 계산하고 이야기 갱신과 NAS 보관까지 이어서 한다. 새 n8n 작업은 필요 없다. 첫 전체 계산 전에는 아무것도 하지 않는다.
- 운영 DB 를 새로 만들었을 때: `stockapp market-story pull --yes` 가 NAS 에만 있는 행을 되살린다.

## 4. 누니맥 측

1. 설치된 OpenClaw 확인. 설정을 바꾸지 않는 조회 명령이다.
   ```
   openclaw --version
   openclaw agents list                 # stock-research 가 있는지
   openclaw agent --help                # --agent, --session-key, --message-file, --json, --timeout 지원 여부
   ```
   `--message-file` 이나 `--session-key` 가 없으면 여기서 멈추고 버전을 알려 준다. 다른 옵션으로 바꿔 쓰지 않는다.
2. 저장소의 `deploy/nunimac/iyagitock_bridge.py` 를 `~/iyagitock-bridge/` 로, `iyagitock-bridge.env.sample` 을 `~/.config/iyagitock-bridge.env` 로 복사하고 `chmod 600` 한 뒤 `STOCK_BASE_URL`·`STOCK_AI_TOKEN`·`STOCK_AI_AGENT=stock-research` 를 채운다. `STOCK_AI_AGENT` 는 이 맥북에서 실행을 허용하는 에이전트 하나이며 필수다. 서버가 다른 이름을 보내면 실행하지 않고 오류를 기록한다. 파이썬 3.10 이상이면 되고 추가 패키지는 없다.
3. 연결 시험(5절) 뒤 `iyagitock-bridge.service.example` 을 `~/.config/systemd/user/iyagitock-bridge.service` 로 복사해 `systemctl --user enable --now iyagitock-bridge` 로 켠다.
   로그아웃 뒤에도 돌리려면 `loginctl enable-linger` 가 필요하다(사용자 판단).

연동 프로그램은 허용한 에이전트를 부르기만 하고 OpenClaw 설정, 다른 에이전트, 텔레그램·이메일 설정을 건드리지 않는다. 서버 토큰은 에이전트에 넘기지 않는다.

## 5. 연결 시험

```
set -a; . ~/.config/iyagitock-bridge.env; set +a
python3 iyagitock_bridge.py check     # AI 를 부르지 않는다. 명령·에이전트·서버 주소만 확인
```

1. `/data/ai`(관리자)에서 종류 '과거 날짜의 사건', 날짜 2008-09-15 를 고르고 **보낼 내용 미리보기**를 확인한 뒤 대기열에 넣는다.
2. `python3 iyagitock_bridge.py once` 로 하나만 처리한다. 여기서 실제 AI 요청이 1~2회 나간다.
3. `/data/ai` 의 작업 목록에서 '조사 완료' 또는 '일부 확인'과 결과의 사건·출처·주소 확인 상태를 본다.
4. 문제가 없으면 서비스를 켜고, 필요할 때만 자동 조사를 켠다.

## 6. 작업 조회와 결과 제출

모든 요청은 POST, 헤더 `X-AI-Client-Token`, 본문 JSON 이다. 연동 프로그램이 이미 구현하고 있어 직접 부를 일은 없다.

| 경로 | 하는 일 |
|---|---|
| `/api/internal/ai/tasks/claim` | `{client_id}` 로 작업 하나를 가져온다. 없으면 `task: null` |
| `/api/internal/ai/tasks/{id}/heartbeat` | 처리 중임을 알려 제한시간을 늘린다 |
| `/api/internal/ai/tasks/{id}/result` | AI 답 원문과 출처 주소 확인 결과를 낸다 |
| `/api/internal/ai/tasks/{id}/fail` | 실패 이유(`timeout`·`agent`·`limit`)를 알린다 |

- 가져갈 때 받은 `claim_token` 이 맞아야 결과를 받는다. 제한시간(20분)이 지난 늦은 결과는 409 로 거절한다.
- 서버가 JSON 형식·날짜 범위·분류·주소를 다시 검사한다. AI 가 적은 주소는 연동 프로그램이 실제로 열어 제목이 맞을 때만 '확인된 출처'가 된다. PDF 처럼 제목을 읽지 못한 주소는 관리자가 '직접 확인함'을 눌러야 한다.

## 7. 보내는 자료

- 사건 조사(기본): 날짜, 조사 기간, 국가·시장·분야 분류만 보낸다. 시세·계산값·개인정보·계좌·키는 넣지 않으며 보내기 직전에 한 번 더 검사한다.
- 시장 해설: 관련된 **모든** 공급처의 이용조건 '외부 AI 전송'이 `허용`인 문장만 보낸다. 조건부·미확인은 보내지 않는다. 지금은 허용이 확인된 공급처가 없으므로 해설 작업은 만들어지지 않고 프로그램 문장을 쓴다.

## 8. 요청량 제한(`/data/ai` 에서 변경)

| 항목 | 처음 값 |
|---|---|
| 자동 조사 | 꺼짐 |
| 하루 AI 요청(재시도 포함) / 자동 작업 / 회원 작업 | 10 / 6 / 5 |
| 비슷한 과거 날 자동 조사 | 대표 3개 |
| 동시 처리 / 시도 횟수 / 응답 제한시간 | 1 / 3 / 900초 |

형식이 틀린 답은 같은 세션에서 한 번만 다시 묻는다. 이 재질문은 하루 요청 수에 따로 세지 않으므로 실제 호출은 화면 숫자의 최대 두 배일 수 있다.

## 9. 장애 대처

| 보이는 상태 | 확인할 것 |
|---|---|
| 연결 대기 | 누니맥 전원·인터넷, `systemctl --user status iyagitock-bridge` |
| 누니맥 로그 401 / 503 | 토큰 불일치 / 서버에 토큰 없음 |
| 에이전트 설정이 다름 / 실패: 허용한 에이전트와 다름 | 서버 `STOCKAPP_MD_AI_AGENT` 와 누니맥 `STOCK_AI_AGENT` 가 모두 `stock-research` 인지. 고친 뒤 '다시 시도' |
| 브리지가 시작하지 않음(STOCK_AI_AGENT …) | 환경 파일에 허용 에이전트를 적는다 |
| 실패: 정해진 시간 안에 답이 오지 않음 | stock-research 단독 응답 확인, 응답 제한시간 조정 |
| 실패: 형식이 맞지 않음 | '다시 시도'. 되풀이되면 결과와 버전을 개발자에게 전달 |
| 실패: AI 사용량 한도 | 한도가 풀린 뒤 '다시 시도' |
| 모두 멈추기 | `/data/ai` 의 '작업 전달 멈춤' 또는 누니맥 서비스 중지. 화면은 계속 동작 |

토큰이 새었으면 서버 값을 바꾸고 웹을 다시 만든 뒤 누니맥 환경 파일도 바꾼다.

## 10. 운영 확인 결과와 남은 사항(2026-12-22 점검 기준)

- 확인됨: OpenClaw 2026.10.1 옵션 지원, `stock-research` 도구는 웹 검색·읽기만, 프록시 통과와 토큰 기록 제외, 조사 1건 처리(일부 확인).
- 브리지 갱신 순서: 웹을 먼저 배포하고 누니맥의 `iyagitock_bridge.py` 를 바꾼 뒤 `check` → 서비스 재시작. 이전 브리지(1판)는 새 서버와 그대로 동작하지만 로컬 허용 확인이 없다.
- 남은 사용자 결정: 자동 조사 켜기, 로그아웃 뒤 유지(`loginctl enable-linger`), 공급처별 '외부 AI 전송' 이용조건(U8b), AI 요금제의 자동 사용 한도.
