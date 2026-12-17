# UX 개편 진행 기록 (STOCK-UX-00-07)

세션이 끊기면 아래 상태표와 `git log`를 대조하고 **첫 미완료 단계부터** 재개한다.

- 브랜치: `claude/project-thread-hostat` (main `27fefb7`에서 시작)
- 지시서: STOCK-UX-00-07.md(사용자 업로드, 저장소에 넣지 않음). 공통 지침: `/mnt/project-files/CLAUDE.md` v1.0(수정하지 않음)
- 범위: 합성 자료만. 실제 키·증권사 호출·외부 AI·실제 알림·주문·운영 DB·배포 없음. `stockp0`·`stockp1a`·`stockp1b` CLI 호환 유지.
- 상태 구분: 완료(합성 검증) / 부분 완료 / 차단 / 미착수

## 상태표

| 단계 | 상태 | 문서 |
|---|---|---|
| UX-00 시각·전략·모의 체결 오류 수정 | 완료(합성 검증) | [UX-00.md](UX-00.md) |
| UX-01 메뉴와 공통 화면 구조 | 완료(합성 검증) | [UX-01.md](UX-01.md) |
| UX-02 오늘의 시장과 테마 탐색 | 완료(합성 검증) | [UX-02.md](UX-02.md) |
| UX-03 종목 발굴과 실시간 관찰 | 완료(합성 검증) | [UX-03.md](UX-03.md) |
| UX-04 이야기 차트 공통화 | 완료(합성 검증) | [UX-04.md](UX-04.md) |
| UX-05 기법 연구소 편집 경험 | 완료(합성 검증) | [UX-05.md](UX-05.md) |
| UX-06 가상 실험·시장 재생·일괄 검증 | 완료(합성 검증) | [UX-06.md](UX-06.md) |
| UX-07 모바일·접근성·전체 흐름 마감 | 완료(합성 검증) | [UX-07.md](UX-07.md) |

## 재개 지점

- UX-00~07 모두 완료(합성 검증). 최종 점검: [final-review.md](final-review.md).
- 마지막 검증(2026-12-17): pytest 255 passed, `ux.mjs` 138/138, `run.mjs` 32/32, tsc·build 통과, stockp0·stockp1a·stockapp 도움말 호환(stockp0 소스는 main과 동일).
- 다음: 사용자 검토 후 PR 병합. 남은 것은 final-review.md의 '미검증' 목록(실제 장중·실제 기기·운영 DB).

## 검증 명령

```
pip install -e '.[dev,app]'
python -m pytest -q                      # 전체
python -m pytest -q tests/test_ux00.py   # 단계별
cd web && npm ci && npm run typecheck && npm run build && node e2e/run.mjs --shots /tmp/shots
```

## 단계별 브라우저 검증

`node web/e2e/ux.mjs --shots /tmp/uxs [--only UX-01]` — 단계 완료 기준 시나리오(`web/e2e/ux-stages.mjs`). 기존 전체 흐름은 `node web/e2e/run.mjs`.
