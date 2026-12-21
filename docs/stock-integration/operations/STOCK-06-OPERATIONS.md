# STOCK-06 과거 데이터 수집 운영 안내

- 작성: 2026-12-21(개발자 제안, 운영 확인 전). 배포 절차는 [STOCK-06-DEPLOY](STOCK-06-DEPLOY.md), 화면 사용법은 [BACKFILL-GUIDE](BACKFILL-GUIDE.md).

## 1. 구성

```
관리자 화면 /data/backfill ──(요청만)──▶ OVH 운영 DB bf_job·bf_task (대기열·진행 상태·위치)
                                              ▲            │
                                              │ 상태 기록   ▼ 하나씩 가져감(잠금 bf_lock)
                                  수집 워커  stockapp md-backfill worker  (웹과 다른 프로세스)
                                    │  공급처 조회(허용 목록·간격·하루 상한)
                                    ▼
                         NAS MySQL 5.6 nuni_stock  md_daily · md_observation · md_economic
                                                   md_value_revision · md_collection · md_gap
```

- 웹: 화면·계획·대기열만. 외부 공급처는 부르지 않고(관리자 '실행' 버튼이 있는 추출 검증 화면과 별개) NAS 에 쓰지 않는다.
- 워커: 하나만. 장애·재시작 뒤 마지막 성공 구간 다음부터 이어받음.
- 시세 값은 OVH 에 저장하지 않는다(구간 하나만 메모리에). OVH 에는 작업 메타데이터와 NAS 보유 요약(meta `bf.nas.snapshot`)만.

## 2. 일상 점검

| 주기 | 할 일 | 명령·화면 |
|---|---|---|
| 수집 중 매일 | 워커 신호·오늘 호출 수·오류 task | `stockapp md-backfill status`, 화면 '수집 작업' |
| 수집 중 매일 | OVH·NAS 디스크 | `df -h`, `stockapp nas-md status` |
| 수집 끝난 뒤 | NAS 보유 요약 새로고침, 누락 구간 확인 | 화면 'NAS 요약 새로고침', 필터 '누락 존재만' |
| 이관 뒤 | 야후 이관 검증 | `stockapp md-backfill yahoo-verify` |

## 3. 장중 영향 줄이기

- 워커 강도 `--intensity low`(호출 간격 2배), 쉬는 시간 `--quiet 08:30-16:00`(한국 시각 평일, 그 시간에는 새 구간을 시작하지 않음).
- 공급처별 하루 상한(수집 워커만): 한투 3,000 · 공공데이터 2,000(개발 계정 일 10,000 을 웹과 공유) · ECOS 2,000 · FRED 3,000. 다 쓰면 그 공급처 task 는 다음 날 이어받음.
- 토스·키움은 수집 대상이 아니다(토스 워커·수집기 소관). 토스 백필과 같은 NAS 를 쓰므로 표본 단계에서 NAS 응답 시간을 본다.

## 4. 상태 값

| task 상태 | 뜻 |
|---|---|
| 수집 대기(queued) | 워커가 가져갈 차례를 기다림(하루 상한·쉬는 시간으로 돌아온 경우 포함) |
| 수집 진행 중(running) | 워커가 처리 중 |
| 일시정지(paused) | 관리자가 멈춤 → 이어받기 |
| NAS 연결 대기(waiting_nas) | NAS 끊김, 재연결 뒤 자동 이어받기 |
| 중지(stopped) | 관리자가 중지(저장분 유지) |
| 수집 완료(done) | 대상 기간 처리 끝, 누락 없음 |
| 부분 완료(partial) | 처리 끝, 누락 구간 남음(누락 구간만 수집으로 다시) |
| 오류(failed) | 오류 종류(`error_kind`)와 메시지 참고, '실패 재시도' |

## 5. 사건 기록(bf_event)

`segment`(구간 저장: 새로·같음·변경·표시, 경고) · `skip`(NAS 에 이미 있어 건너뜀) · `resume`(이어받기) · `pause` · `nas_down` · `provider_end`(제공 범위 끝 판정) · `error` · `done`. 상세 화면 '오류 이력'과 CLI 로 본다. 문구에 키·주소는 들어가지 않는다(가림 처리).

## 6. 하지 않는 것

자동 삭제·VACUUM, NAS 설정 변경, 새 NAS 표, 일별 자동 일정(STOCK-07), 토스 표 쓰기, 야후 새 호출, 웹에서 토스·키움 토큰 발급.
