# 이야기가 있는 스톡

한국 주식 장중 탐색·관찰·학습·모의 검증 서비스. 현재 단계: **0차 데이터 검증**.

- 0차 검증 도구: `stockp0` (`src/stockp0`)
- 실행 방법: [docs/phase0/runbook.md](docs/phase0/runbook.md)
- 근거와 권한: [docs/phase0/evidence.md](docs/phase0/evidence.md)
- 결과 보고: [docs/phase0/report.md](docs/phase0/report.md)
- 1A 합성 수집·저장·복구 검증: `stockp1a` (`src/stockp0/phase1a`), 문서 [docs/phase1a/](docs/phase1a/report.md). 합성 전용, 증권사 호출 없음
- 서비스 `stockapp` (`src/stockapp`): 기본은 합성 데모(`STOCKAPP_MODE=synthetic`). 실시세(`STOCKAPP_MODE=live`, 키움 주력·한투 보조 조회 전용) 수집·OVH/NAS 2단 저장·n8n 배치는 [docs/live/runbook.md](docs/live/runbook.md)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
pytest
stockp0 synthetic
```

실거래 주문·자동매매·알림 발송 기능은 없다. 인증정보는 환경변수로만 받는다(`.env.example`).
