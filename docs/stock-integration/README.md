# 이야기가 있는 스톡 통합 프로젝트 문서

기존 서비스에 데이터 관리·시장 이야기를 통합하는 개발(STOCK-01~15)의 문서 모음이다. 이전 개발 이력 문서(`docs/phase0`, `docs/live`, `docs/ux` 등)는 그대로 두고 여기서 링크한다.

## 처음 읽는 순서

1. [HANDOFF.md](HANDOFF.md) — 지금 어디까지 했고 다음에 무엇을 하는지
2. [../../CLAUDE.md](../../CLAUDE.md) — 공통 개발 지침
3. [PROJECT.md](PROJECT.md) — 목적과 방향
4. [ROADMAP.md](ROADMAP.md) · [PROGRESS.md](PROGRESS.md) — 단계와 상태
5. 해당 단계의 설계 문서

## 문서 목록

| 문서 | 내용 |
|---|---|
| [PROJECT.md](PROJECT.md) | 목적·최종 방향·범위·원칙 |
| [ARCHITECTURE.md](ARCHITECTURE.md) | 현재 구조와 목표 구조 |
| [ROADMAP.md](ROADMAP.md) | STOCK-01~15 단계 계획 |
| [PROGRESS.md](PROGRESS.md) | 단계별 상태 |
| [DECISIONS.md](DECISIONS.md) | 설계 결정(사용자 확정/개발자 제안 구분) |
| [HANDOFF.md](HANDOFF.md) | 최신 인수인계 |
| analysis/[01](analysis/01-CURRENT-SYSTEM.md) [02](analysis/02-EXISTING-FEATURES.md) [03](analysis/03-CURRENT-DATABASE.md) [04](analysis/04-DATA-PROVIDERS.md) [05](analysis/05-REUSE-PLAN.md) | 현재 시스템·기능·DB·공급처·재사용 |
| design/[01](design/01-MENU-DESIGN.md) [02](design/02-DATA-CATALOG.md) [03](design/03-PROVIDER-MAPPING.md) [04](design/04-DATABASE-DESIGN.md) [05](design/05-STORAGE-SYNC.md) [06](design/06-DATA-POLICY.md) [07](design/07-COLLECTION-PLAN.md) [08](design/08-MACRO-ANALYSIS.md) [09](design/09-AI-STORY.md) [10](design/10-OPEN-ISSUES.md) | 메뉴·카탈로그·공급처 매핑·DB·동기화·보관·수집·매크로 분석·AI·미결 사항 |
| [FINAL-TEST-CHECKLIST.md](FINAL-TEST-CHECKLIST.md) | 최종 통합 테스트로 미룬 미검증 항목(누적) |
| [stages/](stages/) | 단계별 요구·결과·시험 기록(STOCK-07 까지) |

## 문서 관리 규칙

- 단계 종료: `PROGRESS.md` 상태, `HANDOFF.md` 갱신, `FINAL-TEST-CHECKLIST.md` 에 미검증 항목 추가. 중요한 결정·DB 변경만 `DECISIONS.md`·해당 설계 문서에 반영. 단계별 상세 보고서는 만들지 않는다(기준은 CLAUDE.md).
- 수치(건수·기간·용량)는 문서에 고정하지 말고 확인일과 함께 적거나 화면에서 계산.
- 확인하지 못한 내용은 "확인 필요"와 확인 방법을 적는다.
