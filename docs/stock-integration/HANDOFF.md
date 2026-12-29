# 인수인계 (최신)

- 갱신: 2026-12-29, STOCK-STORY-INTRADAY-01(장중 이야기에 오늘 등락 반영)
- 다음 세션은 이 문서 → [CLAUDE.md](../../CLAUDE.md) → [ROADMAP](ROADMAP.md) 해당 단계 → 관련 설계 순서로 읽는다.

## 1. 현재 개발 단계

STOCK-01~13 **개발 완료**. 이번 작업은 운영 커밋 `d439fc7` 을 포함한 브랜치 `claude/project-thread-4i8b33` 에서 했다. main 병합·배포·운영 NAS 변경·운영 자료 삭제는 하지 않았다.

| 커밋 | 내용 |
|---|---|
| `39d562e` | STOCK-12 보완: 조사 에이전트를 `stock-research` 로 고정(서버·브리지가 각각 확인) |
| `71cede5` | STOCK-08 저장공간 최적화 |
| `acef29c` | STOCK-09 데이터 사전·관리 도움말 |

### STOCK-RT-03 구독 밖 종목의 빈칸과 무체결 표시(2026-12-29, 브랜치 `claude/project-thread-wu7r98`, main `97cb318` 위, main 미반영)

- `symbolflow.py` `late`(표시용 값)·`hint`(자료 상태 단서). `api.py` 가 구성 종목에 `late` 를 붙이고 `quote_hint` 를 토스 현재가, 없으면 토스 분봉 순서로 본다. 화면은 `Theme.tsx`·`m/MMarket.tsx`, 가격 줄은 `live.tsx` `barOf`.
- 테마 집계는 그대로(D-199). DB·설정 변경 없음. 웹만 새 판으로 바꾸면 된다.
- 알려진 점: '단일 종목 쏠림' 계산에서 구독 밖 종목의 거래대금은 여전히 0 이다(`market.py` `theme_stat`).
- 검증: 새 `tests/test_late_members.py` 와 관련 시험, 타입 검사·빌드, PC·휴대폰 화면(가상 자료).

### STOCK-STORY-INTRADAY-01 장중 이야기에 오늘 등락 반영(2026-12-29, main `ae8f71f` 위, 브랜치 `claude/project-thread-hfdmy9`, main 미반영)

- 장중 이야기: `marketstory/live.py` 가 기준시각까지 받은 코스피(`index_1m`)·코스닥(`quotes.db` `last_index`) 등락을 만들고, `build.py` 가 제목·첫 줄·`korea.now`·목록 숫자에 넣는다. 확정 종가 줄과 상태·유사 시장 계산은 그대로다(D-198).
- 지난 이야기 카드: 값마다 기준일, 특징의 기간(최근 5·20거래일 흐름, 변동성은 1년 비교 수준), 늦은 지수 안내(`digest.late`). 기준일·기간 표시는 이미 저장된 이야기에도 나오고, 장중 등락과 늦음 안내는 새로 만드는 이야기부터 나온다.
- DB·설정 추가 없음. 배포 대상은 웹과 수집 워커(md-auto). 둘을 함께 바꾼다.
- 알려진 한계: 코스닥 장중 값은 약 10분 간격이라 코스피와 시각이 다를 수 있어 시각을 각각 적는다. 수신이 30분 넘게 끊기면 장중 등락 없이 예전 모양으로 만든다.

### STOCK-UX-REVIEW-02 UX 검토 후속(2026-12-27, main `7d22a50` 위, 브랜치 `claude/stock-uiux-review-fixes`, main 미반영)

- 화면: 홈·휴대폰 홈 맨 위 '오늘의 결론'(`pages/Home.tsx` `Verdict`, 규칙 `homeview.ts` `verdict`·`afterSignal`). 시장 현황은 변화 시간표 3개·테마 순위 10개, 테마 움직임은 묶음마다 3개, 장전·장후·과거 비교·별도 표시 종목·숫자 기준은 접음. 테마 상세 대장주 교체는 한 줄 요약 + 펼치기. 관찰 화면 비로그인 맛보기(`Watch.tsx` `GuestTaste`, `/api/discovery` 읽기만).
- 서버: 테마 상태 `theme-state-v2`(평균 등락 +2%·절반 이상 상승이면 움직임 감지), 쏠림 문구가 상승 비율과 맞게(`market.py`). 금리 축 급변 하한 `rate_jump_bp`=15(`analysis/config.py`, `state._rate_jump`). 이야기 장면 7 신호 `after.signal` → 장면 1 첫 줄·장면 8 첫 항목, `summary.caution`(`marketstory/build.py`). 종목 발견 조건에 `need`(후보가 되는 조건) 추가. 기존 응답 키는 그대로이고 키만 더했다.
- 이야기 문장: 새로 만드는 이야기는 '오늘' 대신 날짜. 예전 저장본은 화면(`storyparts.sayDay`)에서 바꿔 읽는다. 장면 8 일정은 보는 날 기준으로 지난 일정을 다시 나눈다.
- 다음 할 일: 휴대폰 알림(보낼 곳·기간은 사용자 결정), 기법 성적표(기간·비용 가정 결정 필요), 거래대금 1위 차이 원인 확인. DB·설정 추가 없음(분석 설정 키 `rate_jump_bp` 만).

### STOCK-EVENT-01~05 시장 일정·만기일 분석(2026-12-26, main `11d6ffb` 위)

- 기능: 시장 일정 화면(주간·월간·자세히·만기일 비교), 오늘의 이야기 일정 한 줄과 장면 8(오늘 / 다음 국내 거래일 전까지 / 그 이후), 이야기 없는 날의 일정 요약, 장후 만기일 비교 문장, 과거 유사 시장 이름표와 '같은 일정만', 자동 수집 관리의 '시장 일정' 구역, 배우기 `expiry-day-closing-orders`.
- 소스: `src/stockapp/marketcalendar/`(rules 규칙, closures 휴장일, store 저장, sources 공식 출처, jobs 자동 실행, days·stats 만기일 비교, service·routes·cli), 화면 `web/src/pages/StoryCalendar.tsx`, `web/src/MarketCalendarCard.tsx`.
- DB: 운영 `017_market_calendar.sql`(mc_schedule, mc_day), NAS `nas_md/004_schedule.sql`(md_schedule_revision). 추가만 했고 기존 표는 그대로다. 근거와 날짜는 [operations/MARKET-CALENDAR.md](operations/MARKET-CALENDAR.md).
- 설정: `STOCKAPP_MD_CALENDAR_ENABLED`(기본 1, 0 이면 화면·수집 모두 꺼지고 이야기는 예전 모양). 자동 실행은 md-auto 워커가 한다: 매일 06:00 공식 일정, 08:20·15:50 재시도, 거래일 16:20 부터 만기일 비교 자료.
- 배포 순서: 이미지 준비 → 운영 DB(시작할 때 자동) → `stockapp nas-md apply --yes` → 웹·md-auto·토스 워커 교체 → `stockapp market-calendar preview` → `collect --yes` → `stats --yes`. 되돌리기는 이전 이미지로 바꾸면 된다(새 표는 예전 판이 쓰지 않음).
- 운영: 2026-12-26 배포. 백업 `/srv/stock/backups/pre-9c2eafc-20261226-214356/`. 첫 판(9c2eafc)에서 실패한 출처를 매분 다시 확인하던 문제(시각 이름의 콜론)와 MSCI·BEA·일본은행 읽기 누락을 다음 커밋에서 고쳤다.
- 다음 할 일: 2027 거래소 휴장일이 공식 발표되면 `closures.csv` 갱신(한투 휴장일 조회로도 가까운 날은 확인됨). 노동통계국·한국은행 일정은 해마다 연말에 파일로 넣는다.

### STOCK-UX-LOGO-01 서비스 로고 교체(2026-12-25, main `2ee5713` 위, main 미반영)

- 사용자가 준 SVG 를 `web/src/logo.svg` 한 곳에 두고 PC 상단(`TopBar.tsx`)·스마트폰 상단(`MobileApp.tsx`, 뒤로 단추가 없는 화면)·브라우저 탭 아이콘에 함께 쓴다. `web/public/` 의 `favicon.ico`·`apple-touch-icon.png` 는 같은 그림에서 뽑은 것이라 로고를 바꾸면 함께 다시 만든다.
- `auth.py`: `/apple-touch-icon.png` 를 로그인 없이 받을 수 있게 했다(`/favicon.ico` 는 원래 공개). DB·설정 변경 없음.
- 알려진 문제(이번 변경 이전부터): `test_auth_nuni_id.py::test_public_read_every_write_route_blocked` 가 `/api/internal/ai/tasks/x/heartbeat` 에서 401·503 대신 422 를 받아 실패. 너비 320px 휴대폰 홈이 가로로 26px 넘침.

### STOCK-FIX-01 공급처 이용조건 관리 간소화(2026-12-23, 브랜치 `claude/project-thread-whremr`, `6c0f5ad` 위)

- 기능: 공급처 기본 이용 정책(`src/stockapp/provider_policy.py`)을 프로그램이 적용. `provider_terms` 가 비어 있어도 확인된 공급처는 수집 가능. 이용조건 입력 탭 제거, '이용안내·도움말' 탭(읽기 전용). 막힌 이유를 지표마다 표시.
- 판정 함수: `backfill/policy.collect_permission`(이름·인자·반환 키 그대로) → `provider_hub.terms_effective`. 화면용 요약은 `provider_hub.collect_state`.
- DB·설정: 새 표·새 설정 없음. 기존 표와 기록은 그대로. 근거 없는 허용 기록은 적용하지 않음(D-140).
- 합성 자료 기준 수집 가능 연결 0 → 30(FRED 18, ECOS 10, 공공데이터포털 2). FRED 저장은 약관의 저장 금지 조항을 알고 사용자가 허용(D-139). FRED VIX·하이일드 2개와 야후 9는 차단, 한투 32·키움·토스는 장기 저장 근거 확인 필요.
- 알려진 문제: FRED 저장은 서면 동의가 없어 약관과 어긋난다(사용자 판단). 공공데이터포털 값을 다른 로그인 회원에게 보이는 것이 제3자 제공인지 확인 필요. `STOCK-06-DEPLOY` 5절·`BACKFILL-GUIDE` 의 이용조건 등록 절차는 더 이상 필요 없음.
- 최소 검증: `tests/test_fix01_policy.py` 와 관련 시험 선별, 타입 검사·빌드. e2e 는 미실행(기대값 갱신 필요).

### STOCK-FIX-02 시장 이야기 생성 구조 개선(2026-12-23, 브랜치 `claude/project-thread-4o5x9k`, STOCK-FIX-01 `b5119be` 위)

- 생성 조건: `analysis/service.run_story` 가 시장 상태를 먼저 만들고 유사 시장은 따로 시도한다. 유효한 지표 묶음이 하나라도 있으면 이야기를 만든다. 장면 상태는 `scene_status`, 확보 수준은 `readiness.level`(D-144).
- 기존 자료: `analysis/legacy.py` 가 토스·키움 지수 분봉과 `yahoo.db` 를 읽을 때 집계해 분석에 붙인다(NAS 쓰기·외부 호출 없음, 실시세 모드만, D-141~D-143). 공급처의 '내부 통계 계산'이 막히면 읽지 않는다.
- 달력·최신성: `marketstory/cal.py`(네 가지 판단), `asof.freshness`(지표별 기준일·늦어짐), `store.sync_calendar`(D-145).
- 변환: `backfill/convert.py`, 화면 `/data/backfill` 의 '보유 분봉 → 일별 집계'. 진단: `/api/data/story-readiness`, `/data/schedule` 와 `/stories`(관리자)에 표시.
- DB·설정: 새 표 없음(meta `an.calendar`·`an.sources` 만 추가). 새 설정 `STOCKAPP_MD_ANALYSIS_LEGACY`(기본 1, 0 이면 예전처럼 저장된 특징값만).

운영 적용(별도 요청이 있을 때 운영 담당자, 웹·수집 워커 이미지 교체 뒤). 5번은 저장이 허용된 뒤에만 필요하다.

```
# 1) 읽기 전용 확인: 보유 분봉의 기간·확정일·미완성일·중복·공식 일봉과의 차이
stockapp md-backfill convert-preview --mode full
stockapp md-backfill convert-preview --mode full --start 2026-12-01 --end 2026-12-18 --links IDX.KR.KOSPI@toss
stockapp md-backfill yahoo-preview
# 2) 거래일 달력 이어 붙이기 + 바뀐 특징값만 계산(NAS 쓰기: md_market_calendar·md_feature_*)
stockapp md-analysis plan
stockapp md-analysis build --yes
# 3) 시장 이야기 만들기(NAS 읽기, 운영 DB 저장). 화면의 '이 시점의 이야기 만들기'와 같음
stockapp market-story build --yes --phase pre
# 4) 관리자 진단 확인: /data/schedule 의 '시장 이야기 준비 진단'
# 5) 일별 집계를 NAS 에 저장(지금은 토스·키움 장기 저장이 막혀 있어 이유를 알리고 거절한다)
stockapp md-backfill convert --yes --mode full      # 처음. 다시 실행해도 같은 값은 쓰지 않음
stockapp md-backfill convert --yes --mode new       # 이후 새 날짜만
stockapp md-backfill worker --once                  # md-auto 워커가 켜져 있으면 그 워커가 처리
stockapp md-analysis build --yes --series IDX.KR.KOSPI,IDX.KR.KOSDAQ
```

- 알려진 제약: 미국 지수와 수급은 자료가 없어 장면이 빠진다. 지금 자료로는 유사도 충족률이 70% 에 못 미쳐 닮은 때는 '일부' 상태로 남을 것으로 예상(합성 확인, 운영 미확인). 자동 갱신은 `md-auto` 워커와 `STOCKAPP_MD_ANALYSIS_AUTO=1` 이 켜져 있어야 하고, 꺼져 있으면 3번이나 화면 버튼으로 만든다.
- 최소 검증: `tests/test_fix02_story.py`(요청 시나리오)와 STOCK-04·06~13·FIX-01 관련 시험, MySQL 5.6.51, 타입 검사·빌드. 730거래일 토스 분봉 집계 읽기 약 1.6초(시험용 MySQL).

### STOCK-UX-HOME-01 첫 화면 개편과 투자 이야기(2026-12-23, 브랜치 `claude/project-thread-vidwvu`, `7c28b03` 위)

- 경로: 새 `/home`(로고·기본 접속), `/market`(기존 오늘의 시장 그대로), `/learn`·`/learn/:slug`. 옛 `/` 는 분석 조건이 있으면 `/market`, 없으면 `/home`(`App.tsx` 에서 선택 복원보다 먼저 판단). 조건 없는 옛 `/` 북마크는 이제 홈이 열린다. 나머지 주소·서버 권한은 그대로. 로그인 기본 복귀 주소(`/`)도 서버 변경 없이 홈으로 이어진다.
- 홈: `web/src/pages/Home.tsx`(배치), `homeview.ts`(고르는 규칙). 재사용 API 는 `/api/market`·`/api/context`·`/api/meta`, 회원만 `/api/market-stories/story`, 추세 자료가 없을 때만 `/api/discovery`. 새 API 는 읽기 전용 `GET /api/home`(`src/stockapp/homeview.py`) 하나. 홈에서 `/api/monitor` 를 부르지 않는다(실시간에서 알림을 쓴다).
- 이동: `ctx.tsx` 의 돌아가기에 스크롤 위치와 앞 단계가 더해졌다. `/watch?watch_id=` 로 특정 관찰을 바로 연다. `/story?view=vwap` 은 저장한 버전에 VWAP 층을 켜고 초안은 건드리지 않는다.
- 투자 이야기: `web/src/learn/`(원고 `articles.ts`, 등록표 `registry.ts`, 계산 `calc.ts`, 체험 `Labs.tsx`, 개념 패널 `Concept.tsx`, 기기 저장 `store.ts`). 원고를 늘릴 때는 `articles.ts` 에 추가하고 `published` 로 공개한다. 홈 자동 연결은 `divergence.flag === "index_up_breadth_weak"` 이고 수신이 정상일 때만.
- 정식 원고(2026-12-23, STOCK-EDU-01-03): 3편의 글·대화·표·반례·짧은 설명을 사용자 원고로 교체(D-150). 화면 연결은 원고의 키(`links[].to`)로 고르고 이동은 `Learn.tsx` 가 맡는다. 기법 연구소·이야기 차트 연결 추가. 체험 계산은 원고 검증값 11개와 일치(`ux-home.mjs` 에 포함, 92/92). 
- 4~6편(2026-12-23, STOCK-EDU-04-06, D-153): `theme-value-share`·`relative-volume`·`foreign-net-buy`. 체험 `share`·`relvol`·`netbuy`(`calc.ts`·`Labs.tsx`), 바로 여는 연결은 `Learn.tsx` 의 `SCREENS`. 개념 설명은 테마 화면(점유율·구성 종목), 시장 테마 순위, 시장 이야기의 수급에 붙였다. 종목 발굴의 15분 조건에는 누적 지표 설명을 붙이지 않았다. 검증값 14개 일치.
- 7~9편(2026-12-23, STOCK-EDU-07-09, D-154): `rsi`·`atr`·`market-relative-strength`. 체험 `rsi`·`atr`·`relstrength`. 연구소에 `지표 설명`(`Lab.tsx` `IND_GUIDE`, 산식을 바꾸면 함께 고칠 것), 종목 발굴 조건·테마 숫자·시장 테마 순위에 상대강도 설명. `/api/strategies` 에 `inds`(조건에 쓰인 지표)·`chart_ind`(이야기 차트 지표 칸) 추가(기존 항목 그대로). `/story?view=indicator` 는 저장본으로 지표 층을 켠다. 상대강도의 비교 지수는 코스피 하나(`live_index_code` 001)라 코스닥 종목도 코스피와 비교한다. 검증값 17개 일치.
- 10~12편(2026-12-23, STOCK-EDU-10-12, D-155): `execution-strength`·`pullback-rebound`·`failed-breakout`. 체험 `exec`·`pullback`·`failed`. 기법 연결은 `Learn.tsx` 의 `TECH`(개념별 기본 기법)와 `useTech` 한 곳. 종목 발굴 빠른 필터 옆과 연구소 `지표 설명`에 체결강도, 종목·관찰의 조건표는 기법 이름에서도 개념을 찾는다(`EvalView name`). 기법의 단계나 제한 시간을 바꾸면 11·12편 원고와 `calc.ts` 의 `PB`·`FB` 도 확인할 것. 검증값 18개 일치.
- 13~15편(2026-12-23, STOCK-EDU-13-15, D-156): `trading-value-rank`·`theme-value-ratio`·`theme-breadth`. 체험 `valuerank`·`valueratio`·`themebreadth`, 계산은 `calc.ts` 의 `VR`·`TV`·`TB`. 테마 화면의 역할 카드(`#theme-roles`)·숫자, 종목 발굴의 거래대금 1위, 연구소 `지표 설명`에 용어 설명을 붙였다. 쏠림 기준 60%(`THEME_STATE_PARAMS`)나 테마 기법의 1.5배·60%·1%p 를 바꾸면 14·15편 원고와 `TV.line` 도 확인할 것. 검증값 19개 일치. 알려진 차이(기존 동작, 안 바꿈): 거래대금이 같을 때 테마 역할 카드는 종목코드가 뒤인 종목을, 순위 지표는 앞선 종목을 먼저 둔다. 상위 N 관측 설정에서 테마 숫자의 배수는 비우지만 흐름 그래프에는 배수가 그려진다.
- 16~18편(2026-12-23, STOCK-EDU-16-18, D-157): `similar-market-score`·`signal-vs-fill`·`win-rate-net-pnl`. 체험 `similar`·`fill`·`winrate`, 계산은 `calc.ts` 의 `SM`·`FL`·`WR`. 용어 설명은 과거 유사 시장의 사례 카드, 다시보기의 전략 신호, 실험 보고서(`ReportView`)의 체결·승률에 붙였다(일괄 검증은 두 보고서 중 개발 구간에만). `ToReplay` 는 `kind`(training·failed·signal)로 나눈다. 유사도 기준(30%·70%·85%)이나 체결 규칙, 작은 표본 30건을 바꾸면 원고와 `calc.ts` 도 확인할 것. 검증값 20개 일치.
- 19~21편(2026-12-23, STOCK-EDU-19-21, D-158): `planned-realized-payoff`·`maximum-drawdown`·`overfitting-validation`. 체험 `payoff`·`drawdown`·`overfit`, 계산은 `calc.ts` 의 `PO`·`DD`·`OV`. 용어 설명은 연구소의 청산 가정(`#lab-exit`), 실험 보고서의 최대 손실, 일괄 검증의 분리일 안내에 붙였다. 연구소 버전 목록은 `#lab-versions`. `ToReplay` 의 `case` 는 보던 종목·날짜가 있을 때만 버튼을 보인다. 보고서의 낙폭 분모(투입 금액)나 분리일 규칙을 바꾸면 원고와 안내 문구도 확인할 것. 검증값 18개 일치.
- 22~24편(2026-12-23, STOCK-EDU-22-24, D-159): `lookahead-bias`·`win-rate-sample-size`·`market-environment-mix`. 체험 `lookahead`·`sample`·`envmix`, 계산은 `calc.ts` 의 `LA`·`SS`·`EM`. 용어 설명은 다시보기의 재생 카드, 실험 보고서의 표본, 일괄 검증의 시장 환경별·사후 선택 비교에 붙였다. `availableBars` 는 모의훈련에서 이후 봉을 아예 돌려주지 않으니 화면에서 `LA.bars` 를 직접 쓰지 말 것. `batch._env` 의 분류나 표본 30건을 바꾸면 원고와 안내 문구도 확인할 것. 검증값 23개 일치.
- 25~27편(2026-12-23, STOCK-EDU-25-27, D-160): `transaction-cost-net`·`liquidity-partial-fill`·`intrabar-order-ambiguity`. 체험 `cost`·`partial`·`intrabar`, 계산은 `calc.ts` 의 `TC`·`PF`·`IB`. 용어 설명은 가상 실험의 비용·유동성 가정, 보고서의 비용, 거래 상세의 부분 체결·순서 불명 표시에 붙였다. 체결 규칙이나 표시 문구("순서 불명", "부분 체결")를 바꾸면 `TradeDetail` 의 버튼 조건과 원고도 확인할 것. 검증값 13개 일치.
- 28~30편(2026-12-23, STOCK-EDU-28-30, D-161): `capital-allocation-overlap`·`duplicate-signal-position`·`comparable-backtest-basis`. 체험 `alloc`·`dupsignal`·`basis`, 계산은 `calc.ts` 의 `CA`·`DS`·`CB`. 용어 설명은 보고서의 신호 수, 자산 곡선 생략 안내, 일괄 검증의 전략 비교 제목에 붙였다. 전략 비교의 기준 항목을 서버(`compare_runs`)에서 늘리면 `Batch.tsx` 의 `BASIS` 도 함께 고칠 것. 검증값 23개 일치.
- 31~33편(2026-12-23, STOCK-EDU-31-33, D-162): `market-share-vs-amount`·`recent-vs-cumulative-leader`·`candidate-entry-exit`. 체험 `sharebase`·`leader`·`candidate`, 계산은 `calc.ts` 의 `MS`·`LD`·`CH`. 용어 설명은 시장의 테마 순위 제목, 테마의 대장주, 종목 발굴 제목, 다시보기의 그 시점 후보에 붙였다. 종목 발굴은 최근 체결이 없어 제외된 종목을 이력에서 건너뛰므로 탈락 기록이 남지 않을 수 있다(기존 동작, 링크 설명에 적음). 검증값 26개 일치.
- 34~36편(2026-12-23, STOCK-EDU-34-36, D-163): `near-is-not-probability`·`alert-cooldown-history`·`quote-bar-data-lag`. 체험 `near`·`alertlog`·`quotelag`, 계산은 `calc.ts` 의 `NR`·`AL`·`QB`. 용어 설명은 관찰 상세의 남은 조건 줄과 자료 상태 안내, 알림 이력 제목, 종목의 자료 상태에 붙였다. `/watch` 는 실시간일 때 여는 것만으로 새 전환이 로컬 알림에 기록된다(기존 동작, 연결 설명에 적음). 검증값 26개 일치.
- 37~39편(2026-12-23, STOCK-EDU-37-39, D-164): `similarity-score-percentile`·`similarity-data-coverage`·`similarity-outcome-horizon`. 체험 `simrank`·`simcover`·`simafter`, 계산은 `calc.ts` 의 `SP`·`SC`·`SO`. 용어 설명은 과거 유사 시장의 "가장 유사했던 과거"와 "과거에는 어떻게 움직였을까"(`#sim-after`) 제목에 붙였다. 링크는 저장된 결과만 열고 분석을 실행하지 않는다.
- 40~42편(2026-12-23, STOCK-EDU-40-42, D-165): `similarity-weight-ranking`·`similar-market-date-deduplication`·`similar-outcome-mean-median`. 체험 `simweight`·`simgap`·`simmean`, 계산은 `calc.ts` 의 `SW`·`SG`·`SA`. 용어 설명은 과거 유사 시장의 두 카드 제목과 "그룹별 닮은 정도"에 붙였다.
- 43~46편(2026-12-23, STOCK-EDU-43-46, D-166): `exchange-rate-stock-impact`·`interest-rate-present-value`·`oil-gold-copper-compare`·`us-korea-market-timing`. 체험 `fxexpo`·`pvrate`·`commod`·`uskr`, 계산은 `calc.ts` 의 `FE`·`PV`·`CO`·`UK`. 용어 설명은 오늘의 시장 이야기의 세계시장 카드 제목과 간밤 장면에 붙였다.
- 47~50편(2026-12-23, STOCK-EDU-47-50, D-167): `mixed-macro-signals`·`news-price-causality`·`ai-market-explanation-verification`·`market-to-validation-workflow`. 체험 `macromix`·`newscause`·`aicheck`·`workflow`, 계산은 `calc.ts` 의 `MX`·`NC`·`AV`·`WF`. 용어 설명은 오늘의 시장 이야기의 첫 구역·세계시장 장면과 시장 사건 기록 목록 제목에 붙였다. 50편은 특정 화면의 용어가 아니어서 설명 버튼이 없다.
- 문구(2026-12-24, D-168): 6~50편 본문·용어 설명·체험·연결 안내의 개발용 표현을 쉬운 말로 바꿨다. 화면에는 코드 이름 대신 화면 이름(종목 발굴, 일괄 검증, 가상 실험 등)과 "이 서비스"를 쓴다.
- 기법 연구소 쉬운 설명(2026-12-24, D-169): `web/src/learn/techguide.ts`(기본 기법 14개의 별명·쉬운 말·순서·말뜻·그림)와 `TechIntro.tsx`. `engine/library.py` 의 기본 기법 조건이나 숫자를 바꾸면 `techguide.ts` 도 함께 고칠 것. 버전 1 이 아닌 기본 기법과 내 전략에는 저장된 조건 문장을 쓴다. DB·API·설정 변경 없음.
- 만화(D-151): 추가할 때는 `web/src/learn/comics/<원고 id>-<번호>.webp` 를 넣고 `comics.ts` 에 가져와 그 원고 목록에 한 줄(자리 `at`, 크기, 컷별 대사, `cuts`)을 더한 뒤 빌드한다. 자리는 `intro`(글 대화는 대본 보기로 접힘)·`why:번호`(원리 소제목 뒤)·`try`·`limits`·`one`, 같은 자리에 여러 장 가능. 1~50편 도입부에 한 장씩 등록(한 장 약 140KB, 상세를 열 때 그 편 것만 받음). `ux-home.mjs` 889개(1~50편 전체 실행 모두 통과).
- DB·설정·패키지: 변경 없음.
- 검증: 타입 검사·빌드, 새 `tests/test_ux_home.py` 9개, 새 `web/e2e/ux-home.mjs` 83개(4개 화면 크기, 손님·회원·관리자 요청, 장전·장중·장후·휴장·지연). 옛 `/` 를 쓰던 e2e 는 `/market` 으로 옮겼고 `run` 32/32, `ux-stages` 통과.
- 알려진 문제(이 작업 이전부터): `stock02.mjs` 는 없어진 `/stories` 안내 화면, `stock03.mjs` 는 없어진 '이용조건' 탭을 기다리다 멈춘다. `test_public_read_every_write_route_blocked` 는 `/api/internal/ai/tasks/{id}/heartbeat` 가 토큰보다 본문을 먼저 검사해 422 를 주어 실패한다(`7c28b03` 에서도 같음).

### STOCK-UX-REVIEW-01 UI/UX 검토 과제 12개(2026-12-24, 브랜치 `claude/project-thread-sr6q3f`, main `29b4ed3` 위)

- 기능: 메뉴 이름·역할 한 줄, 홈 축소, 손님용 이야기 구성, 숫자 어긋남의 까닭 표시, 마감 기준 시각과 장 시간 막대, 응답 지연 안내, 종목을 고른 이유 이어 보기, 내 기록, 용어·빈 화면 정리, 데이터 관리 분리(D-185~D-189). 화면 대응표·용어표는 [design/12](design/12-SCREEN-MAP.md).
- 주요 파일: `web/src/marketclock.tsx`(기준 시각), `why.tsx`(고른 이유), `words.ts`·`src/stockapp/josa.py`(조사), `ctx.tsx`(주소에 붙는 선택), `hooks.ts`(시간 제한), `pages/Recap.tsx`·`src/stockapp/recap.py`(내 기록), `market.py`(두 지수 엇갈림, 빠진 종목의 까닭).
- DB·설정: 운영 DB 016 `day_notes`(추가만), `STOCKAPP_RECAP_ENABLED`(기본 켬). API 추가: `GET /api/recap`, `POST /api/recap/note`. 테마 상세 응답에 `members[].missing`, `counts.excluded` 추가(기존 필드 그대로).
- 확인된 원인: 휴대폰 테마 화면은 고른 시각 대신 최신 시장 값으로 첫 테마를 골라, 시각을 고정하면 비어 보일 수 있었다. 고른 시각의 값을 쓰게 고쳤다. '무한 로딩'은 운영에서 재현하지 못해 시간 제한(20초)과 다시 시도로 막았다.
- 알려진 문제: 관찰·실험은 회원 공용 목록이라 내 기록에도 공용으로 보인다. `test_public_read_every_write_route_blocked`(heartbeat 422)는 이 작업 전부터 실패. `test_wide::test_quote_round_batches_and_change` 는 병렬 호출 순서에 따라 가끔 실패(이 작업에서 계산 코드는 바꾸지 않음).
- 배포: 웹만 바꾸면 된다(수집기·워커 변경 없음).

### STOCK-FLOW-01 장전·장후 시세, 과거 장중 비교, 수급·호가(2026-12-24, 브랜치 `claude/project-thread-wu7r98`, main `a62e871` 위)

- 장전·장후(D-182): 토스 워커 `live/quotes.py` `round_ext` → `quotes_ext`. 화면용은 `extended.py`, `GET /api/market/context` 의 `ext` 와 `/api/live/detail/{symbol}` 의 `ext`.
- 과거 비교(D-183): `pastcompare.py`. 밤에 `live/tossdeep.py` 가 하루 한 번 NAS(`trend_market_hist`·`trend_market`·`toss_index_1m`)를 읽어 `trend_past` 에 요약한다. NAS 에는 쓰지 않는다. `/api/market/context` 의 `past`.
- 수급·호가(D-184): `symbolflow.py` `ranking`·`book`, `GET /api/flows`, 화면 `/flows`(`pages/Flows.tsx`). 호가는 수집기 `_follow_books`(기본 끔).
- 화면: `pages/MarketExtra.tsx`(오늘의 시장 두 묶음), `live.tsx` `SymbolExtra`(장전·장후, 호가. 휴대폰 종목·관찰에도 같이 나온다). 휴대폰의 `/flows` 와 `/m/market` 짝 화면은 없음.
- 함께 고친 결함: STOCK-RT-02 의 토스 분봉 차트가 과거 시각으로 고정했을 때 그 뒤의 봉까지 보일 수 있던 것(백필 봉의 `avail` 이 0). 이제 봉이 끝난 시각으로도 거른다.
- DB·설정: `live_books`(015), `quotes.db` 의 `quotes_ext`·`trend_past`. 설정 `STOCKAPP_TOSS_EXT_INTERVAL_S`(120)·`STOCKAPP_TREND_PAST`(1)·`STOCKAPP_LIVE_BOOK_MAX`(0). 웹·키움 수집기·토스 워커를 함께 새 판으로 바꾼다.
- 검증: 새 `tests/test_flow01.py` 와 관련 시험, 타입 검사·빌드, PC 화면 3개와 휴대폰 종목 화면 확인. 운영 미검증.

### STOCK-UX-PC-01 PC 관찰·시장 화면 정리(2026-12-24, 브랜치 `claude/project-thread-wu7r98`, STOCK-RT-02 위)

- 관찰(`pages/Watch.tsx`): 상세를 넓은 칸으로, 목록은 4열(종목·기법, 현재가, 상태, 남은 조건과 거리), 알림 이력은 목록 아래. 폭 1100px 이하는 목록, 상세, 알림 순서.
- 남은 거리: `engine/evaluate.py` 의 `gap_text`(조건마다 새 키, 기존 키 그대로). 조건표에도 남은 조건에만 표시.
- 시장(`pages/Market.tsx`): 요약, 숫자, 변화 시간표(최근 8개), 장중 흐름, 테마 움직임(이름만), 순위(주요 7열) 순서. 해설·판정 기준은 접기. 전 종목 상승률·거래대금 상위에서 종목 화면으로 이동.
- DB·설정: 없음. 휴대폰 화면(`web/src/m/`)은 바꾸지 않음(2차는 별도 스레드에서 진행).

### STOCK-RT-02 구독 밖 종목 보완과 매수·매도 체결대금(2026-12-24, 브랜치 `claude/project-thread-wu7r98`, main `c9d63e5` 위)

- 임시 구독(D-177): 화면 `useViewing` 이 1분마다 `POST /api/live/view` → `live_views` → 수집기 `_follow_views` 가 3초마다 확인해 빈자리에서 구독. 구독 전 분봉은 기존 REST 채우기로 메운다.
- 구독 밖 차트(D-178): `src/stockapp/symbolflow.py` 의 `bars`. `/api/bars/{symbol}` 응답에 `source`·`source_label` 추가(기존 키 그대로).
- 체결대금·추세(D-179): `GET /api/live/detail/{symbol}`(`flow`, `trend`). 화면 부품은 `web/src/live.tsx` 의 `SymbolExtra`, PC·휴대폰의 종목과 관찰 화면에서 쓴다.
- 함께 고친 결함: 전일 종가를 몰라 등락률이 빈 구독 밖 종목을 열면 500 이 나던 것(`engine/evaluate.py`).
- DB·설정: 새 표 `live_views`(014). `STOCKAPP_LIVE_VIEW_MAX`(기본 10, 0 이면 끔), `STOCKAPP_LIVE_VIEW_TTL_S`(기본 180).
- 배포: 웹과 키움 수집기를 모두 새 판으로 바꿔야 임시 구독이 동작한다. 토스 워커는 그대로.
- 알려진 문제: 구독 밖 종목의 기법 평가는 여전히 실시간 구독 분봉만 쓴다(차트는 보이지만 평가는 '분봉 늦음'). 구독 200자리가 차 있으면 임시 구독은 되지 않고 1분 시세와 최대 10분 늦은 차트로 본다.
- 다음 후보: 순매수 체결대금을 기법 조건으로, PC 관찰·시장 정리와 휴대폰 2차, 장전·장후 시세.

### STOCK-RT-01 관찰·알림과 실시간 현재가(2026-12-24, 브랜치 `claude/project-thread-wu7r98`, `18832b3` 위)

- 기능: 관찰 이어가기(`watchlist.py`, D-173), 화면 없이 하는 알림 판정(`alertwatch.py`, D-174)과 모든 화면의 새 알림 표시, 실시간 현재가(`livequote.py`, `live/collector.py`, `web/src/live.tsx`, D-175), PC 종목 화면의 현재가·당일 차트·종목 검색. 새로 등록한 관찰은 15초 안에 실시간 구독(빈자리가 있을 때).
- API 추가: `/api/live/quotes?symbols=`, `/api/alerts/recent`(회원만). `/api/monitor` 항목에 `registered_date`·`last_price`·`change_pct` 추가, `date` 는 보고 있는 날짜.
- DB·설정: 운영 DB 013 `live_quotes`. `STOCKAPP_WATCH_CARRY`(1), `STOCKAPP_ALERT_EVAL_S`(20), `STOCKAPP_LIVE_QUOTE_WRITE_S`(2).
- 운영 적용(별도 요청 때): 웹과 키움 수집기를 모두 새 판으로 바꿔야 한다. 웹만 바꾸면 현재가는 토스 1분 시세로 나온다. 수집기 재시작은 장 마감 뒤에 한다.
- 알려진 점: 예전 관찰이 한꺼번에 다시 보일 수 있다. 관찰이 20종목(기본 설정)을 넘으면 추세 종목의 구독 자리가 줄어 화면에 안내한다. '새 알림 확인'은 기기마다 따로 기억한다.
- 다음 후보: 구독 밖 종목 보완, PC 관찰·시장 화면 정리와 휴대폰 2차.

### STOCK-UX-MOBILE-02 스마트폰 전용 화면 2차(2026-12-24, 브랜치 `claude/project-thread-eg6084`, STOCK-UX-PC-01 `7a247f4` 위)

- 기능: 1차에서 PC 화면으로 열리던 분석 화면을 모두 스마트폰 화면으로 만들었다. `/m/chart`(이야기 차트, 실시간 현재가)·`/m/replay`(시장 다시보기)·`/m/similar`·`/m/events`·`/m/archive`·`/m/lab`·`/m/trend-lab`·`/m/experiment`·`/m/batch`. 기존 주소도 휴대폰에서는 이 화면으로 연다. 데이터 관리(`/data`)와 운영·설정(`/ops`)만 PC 화면이다.
- 구조: 상태·실행은 PC 화면과 같은 훅을 쓴다(`useStoryChart`·`useReplay`·`useLab`·`useExperiment`·`useBatch`·`useSimilar`, 각 `pages/*.tsx`). 새 파일 `web/src/m/`의 `MChart`·`MReplay`·`MSimilar`·`MLab`·`MSim`. 사건 기록·지난 이야기·추세 백테스트는 PC 조각을 `.m-stack` 안에 그대로 쓴다.
- 공용 변경: `Table` 칸에 `data-h`(열 이름, 휴대폰에서 표를 줄마다 한 칸으로 바꿔 보일 때 씀), `StoryChart` 의 `compact`·`from`(휴대폰 폭, 보일 구간). PC 화면 내용은 그대로다.
- DB·API·설정·패키지: 변경 없음.
- 검증: 타입 검사·빌드, `web/e2e/mobile.mjs` 136/136. PC 14개 주소(1440px·390px)의 화면 내용이 이전 판과 같음(추세 백테스트의 안내 한 문장에서 '왼쪽에서'를 뺀 것만 다름). 실제 휴대폰·실시세는 미검증.

### STOCK-UX-MOBILE-01 스마트폰 전용 화면 1차(2026-12-24, 브랜치 `claude/project-thread-eg6084`, `3bb756c` 위)

- 경로: `/m`(홈)·`/m/story`(시장 이야기, 한 장면씩)·`/m/find`(종목 발굴)·`/m/symbol`·`/m/watch`·`/m/watch/:id`·`/m/learn`·`/m/learn/:slug`·`/m/market`·`/m/theme`·`/m/more`. 휴대폰에서는 짝이 있는 기존 주소(`/home`·`/market`·`/symbol` 등)도 고른 종목·시점을 지닌 채 `/m` 화면으로 열고, 짝이 없는 기존 화면(`/lab` 등)에는 아래 메뉴만 붙인다(`m/path.ts` `preferPhone`·`phoneOf`, D-171). PC 폭에서는 기존과 같다. 첫 문서(`index.html`)는 `Cache-Control: no-cache` 로 보내 배포 뒤 예전 화면이 남지 않게 한다. 좁은 폭의 PC 화면을 시험할 때는 `stockapp.ui=pc` 를 넣는다. '더보기'에서 PC 화면을 고르면 이 기기(`localStorage` `stockapp.ui`)에 기억하고, 좁은 화면의 기존 화면 맨 아래에 '스마트폰 화면으로 보기'가 있다.
- 파일: `web/src/m/`(`MobileApp.tsx` 틀·탭·시점, `MHome`·`MMarket`(테마 포함)·`MFind`(종목 포함)·`MWatch`·`MStory`·`MMore`, 공통 `parts.tsx`, 모양 `m.css`). 고친 기존 파일은 `App.tsx`(분기·바닥글), `ctx.tsx`(`PathMap`), `pages/StoryToday.tsx`(`useStory`·`StoryBasis`·`Body only` 로 나눔, PC 표시는 같음).
- 재사용 규칙: 계산·고르는 규칙은 `homeview.ts` 등 기존 것을 쓰고 화면만 새로 둔다. `PathMap` 이 기존 조각 안의 `go`·`link` 를 짝이 되는 `/m` 주소로 바꾼다. 스마트폰 화면을 더할 때는 `path.ts` `PAIR` 와 `MobileApp.tsx` 경로에 한 줄씩 넣으면 '더보기'에서 자동으로 빠진다. 투자 이야기의 연결 구역 이름(`market-themes`·`theme-numbers` 등)은 스마트폰 화면에도 같은 id 로 둔다.
- 나머지 분석 화면은 STOCK-UX-MOBILE-02 에서 만들었다. 데이터 관리는 PC 에 둔다.
- DB·API·설정·패키지: 변경 없음.
- 검증: 타입 검사·빌드, 새 `web/e2e/mobile.mjs` 81/81(390px·320px, 손님 포함), PC `/stories`·`/home`·`/learn` 화면 내용이 이전 판과 같음. `ux-home.mjs` 886/889: 남은 3건(`/lab` 개념 설명)은 D-169 에서 그 줄을 없앤 뒤 기대값을 고치지 않은 것이며 이전 판에서도 같다. 넓은 화면(1101px 이상)에서는 기법 목록이 고정되고 안에서 따로 스크롤된다(`.lab-side`·`.lab-list`). 남색 카드(`.card.hero`) 안의 글자색은 `storytelling.css` 에서 맞춘다: 차트·표·역할 칸·말뜻·그림은 밝은 바탕, 카드에 바로 놓인 글자는 밝은 색. 이 카드에 새 요소를 넣으면 두 색 중 하나로 정할 것.

### STOCK-YAHOO-AUTO-01 야후 원자재 매일 자동 수집(2026-12-24, 브랜치 `claude/project-thread-g30nq1`, `18832b3` 위)

- 기능: 원자재 9종을 미국 선물 장 마감 30분 뒤(한국 07:30, 서머타임 06:30)부터 하루 한 번 받는다. `/data/schedule` 에서 지표별로 끄고 켠다. **기본으로 켜져 있어 배포하면 바로 시작한다**(D-172).
- 흐름: 실행 신호(md-auto) → 수집 워커 → `autocollect/yahoo_daily.py` 가 받아 `yahoo.db` 저장 → `backfill/yahoo_migrate.run_task` 가 NAS 적재. 빠진 날은 다음 실행에서 메운다. NAS 가 비어 있으면 첫 실행에서 `yahoo.db` 전체를 옮긴다.
- 주요 파일: 위 두 개와 `autocollect/rules.py`(일정), `provider_policy.py`(허용 근거), `extract/allowlist.py`(허용 주소), `backfill/plan.py`(하루 120회 상한).
- DB·설정: 새 표·새 설정 없음. 동작 조건은 `md-auto` 워커와 실행 신호, 종목마다 `yahoo.db` 저장 자료가 한 번 이상 있을 것.
- 부수 효과: 과거 데이터 수집 화면에서 야후 기존 자료 이관도 할 수 있게 됐다.
- 알려진 문제: 비공식 경로라 막히거나 형식이 바뀔 수 있다(화면에 실패로 표시, 기존 값 유지). 미국 휴장일 달력(CME)이 없으면 휴장일에 3시간마다 다시 확인한다.
- 최소 검증: 관련 pytest 선별, 타입 검사·빌드. 실제 야후 호출은 하지 않음.

### STOCK-STORY-TIME-01 정해진 시각에 시장 이야기 생성(2026-12-24, 브랜치 `claude/project-thread-jdkkif`, `d4982e1` 위)

- 기능: `marketstory/schedule.py`. 거래일 08:30·10:30·13:30·16:10·18:30 에 웹 서버 스레드가 그때 있는 자료로 이야기를 만든다(D-176). 수집 워커·n8n 과 무관. 오늘 결과는 meta `ms.schedule`, 화면은 '시장 이야기 준비 진단'의 '정해진 시각 생성' 줄과 빈 화면의 '다음 자동 생성' 안내.
- 설정: `STOCKAPP_MD_STORY_TIMES`(쉼표로 나열, 빈 값이면 끔). 새 표·새 API 없음. 실시세 모드에서만 돈다.
- 운영 적용(별도 요청 때): 웹(`story-stock`)만 새 판으로 바꾸면 된다. n8n 변경 없음. `STOCKAPP_MD_ANALYSIS_AUTO=1` 은 자료가 들어온 뒤의 갱신과 특징값 계산에 여전히 필요하다.
- 알려진 제약: NAS 에 연결하지 못하고 서버 메모리에도 자료가 없으면 만들지 못한다(다시 시도하고 진단에 표시). 수집이 오래 멈추면 이야기는 나오지만 오래된 지표가 빠진다. 휴장일 목록에 없는 평일 휴장일에는 거래일로 보고 만들 수 있다. 서버가 장전 내내 꺼져 있었으면 그날 장전 이야기는 없다.
- 수정(2026-12-25, D-190): 예약 생성본이 나중의 자동 갱신본을 가리던 문제. 저장 자료·표·설정 변경 없음. 배포는 웹과 수집 워커(`md-auto worker`) 둘 다.
- `claude/project-thread-wu7r98`(STOCK-RT-01, D-173~D-175)과 합쳐 2026-12-24 main 에 반영했다. 함께 배포할 때는 웹과 키움 수집기를 모두 새 판으로 바꾼다.

## 2. 구현 기능(STOCK-08·09)

- STOCK-08 `src/stockapp/storagemgr/`, `mdquery.py`, `pastdays.py`, `live/dayprofile.py`: 보관기간 미리보기, 날짜별 상세 대조와 차이 원인 분류, 다시 보내기, OVH 토스 1분봉 정리(기본 꺼짐), 정리 이력, 용량 추세, NAS·OVH 이어 읽기, 보관기간 밖 날짜의 다시보기·실험. 화면은 저장공간 관리의 '보관·검증·정리'.
- STOCK-09 `src/stockapp/datacatalog/`: 화면 `/data/catalog`(목록·상세·연도/월/일 보유·정책 도움말 14항목). 화면은 운영 DB 집계만 읽고, 집계는 관리자 버튼·`stockapp catalog refresh`·NAS 상태 확인(매일 이관 뒤 포함) 다음에 NAS 를 읽기만 한다.

## 3. DB·설정(STOCK-08·09)

- 운영 DB(웹 시작 때 자동 적용, 추가만): `011_storage_mgmt.sql`(`storage_task`·`storage_verify`·`storage_cleanup`·`storage_measure`), `012_data_catalog.sql`(`dc_coverage`·`dc_state`). `toss.db` 에 `toss_day_profile`·`toss_purged` 추가. NAS 스키마 변경 없음.
- 새 설정: `STOCKAPP_STORAGE_CLEANUP_ENABLED`(기본 0), `STOCKAPP_DATA_CATALOG_ENABLED`(기본 1), 누니맥 `STOCK_AI_AGENT=stock-research`(필수).

## 4. STOCK-01~13 기능과 통합 배포

| 단계 | 기능 |
|---|---|
| 01~03A | 설계, 통합 메뉴, 공급처 7곳·인증정보, 시스템 진단 |
| 04~05A | NAS 중심 저장(`md_*`), 저장공간·보관정책, 데이터 추출 검증 |
| 06~07 | 과거 일괄 수집, 자동 수집·누락 복구 |
| 08~09 | 대조·정리·통합 조회, 데이터 사전·도움말 |
| 10~11 | 시장 분석지표, 과거 유사 시장 |
| 12~13 | AI 사건 조사, 시장 이야기 |

`d439fc7` 이 운영에 있으면 이번에 필요한 일은 다음뿐이다(별도 요청 시 운영 담당자가 실행).

1. `stockapp.db` 백업 → 웹 교체(011·012 자동 적용) → `/data/storage`, `/data/catalog` 확인 → 데이터 사전에서 집계 1회
2. 누니맥 브리지 파일 교체와 `STOCK_AI_AGENT=stock-research` 설정 → `check` → `once`. 서버 `STOCKAPP_MD_AI_AGENT` 와 이름이 같아야 한다
3. 토스 워커를 이 브랜치 판으로 교체. **정리를 켜기 전에 반드시 먼저 한다**(예전 워커는 정리한 날을 다시 받는다). 백필 상태를 확인하고 진행
4. 상세 대조가 일치한 하루로 시험 정리 → 결과 확인 뒤 계속 사용. 수집 워커(`md-auto`)는 이번 변경과 무관
- 되돌리기: 추가 표만 있으므로 웹은 이전 이미지로 되돌릴 수 있다. 정리를 한 번이라도 실행했다면 토스 워커는 예전 판으로 되돌리지 않는다.

## 5. 최소 검증(2026-12-22)

- 신규 `test_stock08_storage.py`(14건)·`test_stock09_catalog.py`(10건)과 영향 받은 저장소·추세·토스·진단·자동 수집 시험 통과(시험용 MySQL 5.6.19 포함). `npm run typecheck`·`build` 통과. 합성 자료로 화면을 한 번 확인.
- 전체 pytest·e2e·회귀·성능·실제 자료는 하지 않음([FINAL-TEST-CHECKLIST](FINAL-TEST-CHECKLIST.md)).

## 6. 알려진 문제·제약

- 12-16·12-18 대조 불일치의 원인은 운영 자료가 있어야 확정된다. NAS 에만 있는 행은 지우지 않으므로 그 경우 불일치가 남고 그날은 정리 대상에서 빠진다.
- 휴장일이 적재되지 않은 시장은 다른 자료와 비교해 누락을 판정하거나 '확인 불가'로 둔다(U36). 중간 구간이 뒤늦게 채워지면 증분 집계에는 최대 일주일 뒤 반영되며 '처음부터 집계'로 바로 맞출 수 있다.
- 분봉은 그날 자료가 있는지만 본다. 하루 안의 빈 시간은 상세 대조에서 확인한다.
- 외부 AI 전달이 허용된 공급처가 없어(U8b) 이야기는 규칙 문장만 나온다. PDF 출처는 관리자가 직접 확인한다. 수급 금액 단위 미확인.
- `stock02` e2e 의 `/stories` 안내·준비 중 메뉴 기대값과 기존 `/ops` 1건은 최종 통합 테스트 때 고친다.

## 7. 다음 단계 의존성

- STOCK-14 는 상태 축·사건(`st_event`)·이야기와 `mdquery.read_minute_range` 를 그대로 쓰면 된다. 새 자료를 추가하면 `datacatalog/items.py` 또는 지표 등록부에 한 줄 추가한다.

## 8. 사용자 결정 상태

사용자 확정과 개발자 제안은 [DECISIONS](DECISIONS.md) D-129~D-137 에 나누어 적었다. 남은 결정: 배포·main 병합 시점, 토스 보관기간과 정리 켜기, 외부 AI 전송 이용조건, 자동 조사 켜기, 휴장일 적재(U36).
