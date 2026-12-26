"""제품 설정. 실측이 필요한 값과 실제 연동 스위치를 코드에서 분리한다.

우선순위: 기본값 < JSON 파일(STOCKAPP_SETTINGS) < 환경변수(STOCKAPP_<이름 대문자>).
mode=synthetic(기본, 기존 합성 데모·테스트)과 mode=live(키움 주력·한투 보조 실시세 조회 전용)를 STOCKAPP_MODE 로 고른다.
외부 AI·실제 알림은 여전히 차단된다. 주문·계좌 기능은 어느 모드에도 없다.
비밀값(증권사 키·NAS 암호·내부 토큰)은 이 설정에 담지 않고 각 모듈이 환경변수에서 직접 읽는다(설정 출력에 섞이지 않게).
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field, fields
from typing import Any


@dataclass
class Settings:
    mode: str = "synthetic"                # synthetic | live (STOCKAPP_MODE)
    data_dir: str = os.path.join("runs", "stockapp")
    db_backend: str = "sqlite"            # sqlite | postgres
    pg_dsn: str = ""                       # postgres일 때만. 격리된 시험 DB만 사용
    seed: int = 20261217
    host: str = "127.0.0.1"
    port: int = 8765
    # 시계·피드(합성)
    live_date: str = "2026-12-17"          # 합성 '오늘'
    live_start_hhmm: str = "09:00"         # 서버 시작 시 합성 시계 시작 시각
    live_speed: float = 1.0                # 합성 시계 배속
    bar_latency_s: int = 2                 # 분봉 완성 후 이용 가능까지(합성 가정)
    stale_after_s: int = 90                # 마지막 자료가 이보다 오래되면 '지연'
    disconnected_after_s: int = 300        # 이보다 오래되면 '끊김' 후보(연결 상태와 함께 판단)
    observation_scope: str = "full"        # full | top:N (상위 N종목만 관측하는 경우를 흉내)
    # 실측 후 조정할 값(임시)
    rank_refresh_s: int = 10
    theme_refresh_s: int = 30
    market_comment_refresh_s: int = 60
    alert_cooldown_min: int = 30
    alert_eval_s: int = 20                 # 실시세: 관찰 알림을 웹 서버가 스스로 판정하는 간격(초). 0 이면 끔(관찰 화면을 열 때만 판정)
    watch_carry: bool = True               # 관찰을 해제할 때까지 다음 거래일에도 이어서 봄. 0 이면 등록한 날짜에만(실시간 구독도 그날 것만)
    recap_enabled: bool = True             # 내 기록(날짜별 관찰·가상 실험·읽은 개념·한 줄 메모) 화면. 0 이면 끔
    measured: bool = False                 # 위 값이 실측 근거로 확정됐는지
    # 실제 연동 스위치(이번 실행은 모두 차단)
    real_provider_enabled: bool = False
    ai_enabled: bool = False
    ai_endpoint: str = ""
    ai_timeout_s: float = 5.0
    ai_ttl_s: int = 120
    notify_enabled: bool = False
    # ---- 실시세(live) 운영 ----
    hot_retention_days: int = 30           # OVH(Hot) DB에 남길 최근 거래일 수. 초과분은 NAS 이관·대조 성공 시에만 삭제
    backup_keep: int = 14                  # 남길 백업 개수
    live_exchange: str = "KRX"             # KRX | NXT | INTEGRATED (분봉·실시간 구독 거래소)
    live_universe_top_n: int = 100         # 거래대금 상위 몇 종목을 실시간 구독할지(키움 세션당 200종목 한도 이하)
    live_universe_exclude_kinds: str = "etf"  # 실시간 구독에서 뺄 종목 종류(쉼표 구분, etf 에 ETN 포함). 빈 값이면 제외 없음(예전 동작)
    live_diag_0b_max: int = 300               # 진단: 키움 0B 원본 값(체결시각·가격·부호 있는 수량·체결강도 228) 하루 기록 건수(종목당 1분 1건). 0 이면 끔
    live_universe_refresh_s: int = 300     # 거래대금 순위로 구독 대상을 넓히는 주기
    live_universe_mode: str = "trend"      # trend = 고정+거래대금+전 종목 추세 몫(10분마다 교체), value = 거래대금 순위로 넓히기만(예전)
    live_universe_trend_n: int = 60        # 추세 몫 자리 수
    live_universe_spare: int = 20          # 비워 두는 예비 자리(200 한도 중)
    live_universe_swap_max: int = 20       # 한 번에 넣고 빼는 최대 종목 수(각각)
    live_universe_rebalance_s: int = 600   # 교체 주기
    live_universe_min_hold_s: int = 1800   # 구독 뒤 이 시간 안에는 빼지 않음
    live_universe_trend_stale_s: int = 1800  # 추세 표가 이보다 낡으면 예전 방식으로 복귀
    live_quote_write_s: int = 2            # 구독 종목의 마지막 체결가를 화면용 표(live_quotes)에 덮어쓰는 간격(초). 0 이면 끔(화면은 분봉 가격만)
    live_view_max: int = 10                # 회원이 열어 둔 구독 밖 종목을 빈자리에서 잠깐 실시간으로 받는 최대 수. 0 이면 끔
    live_book_max: int = 0                 # 호가를 함께 받을 관찰 종목 수(0 이면 끔, 최대 30). 구독 한도에 어떻게 세는지 확인 전이라 기본 끔
    live_view_ttl_s: int = 180             # 그 종목 화면을 닫은 뒤(마지막 신호 뒤) 이만큼 지나면 구독을 뺌
    live_index_code: str = "001"           # 지수 분봉(ka20005) 업종코드. 001=KOSPI 종합
    live_theme_limit: int = 300            # sync-master 에서 구성 종목을 조회할 테마 수 상한
    live_bar_grace_s: int = 3              # 분이 바뀐 뒤 이만큼 기다렸다가 직전 분봉을 확정 저장
    live_heartbeat_s: int = 5              # 수집기 상태 기록 주기
    live_reconnect_max_s: float = 60.0     # 재접속 지수 백오프 상한
    kiwoom_bar_label: str = "end"          # 키움 ka10080 cntr_tm 이 봉의 끝(end) 시각인지 시작(start) 시각인지(미검증, 실측 후 확정)
    kis_bar_label: str = "end"             # 한투 FHKST03010200 stck_cntg_hour 해석(미검증)
    kis_fallback: bool = True              # 키움 분봉 실패·누락 시 한투(읽기 전용) 당일 분봉으로 보완
    macro_kiwoom_live: bool = False        # 운영·설정 > 매크로 데이터: 키움 ka20006 직접 호출(새 토큰이 수집기에 주는 영향 미확인이라 기본 끔)
    archive_batch_rows: int = 1000         # NAS UPSERT 한 번에 보내는 행 수
    archive_extra: bool = True             # 토스 분봉·체결강도·추세 기록도 NAS에 쌓기(archive-nas 작업에서 함께)
    archive_extra_batch_rows: int = 4000   # 확장 표 UPSERT 한 번에 보내는 행 수(NAS max_allowed_packet 1MB 안: 약 0.3MB)
    archive_extra_purge: bool = True       # 보관 기간 밖 날짜를 NAS 대조 일치 시 OVH에서 지우기
    archive_extra_max_s: int = 900         # 한 번 실행에서 확장 표 이관에 쓰는 최대 초(넘으면 남은 날은 다음 실행에서 이어서)
    # ---- 토스 Open API 1분봉(전 종목 보완·과거 백필, stockapp toss-collect) ----
    toss_fill_interval_s: int = 600        # 장중 전 종목 최근 봉을 토스로 받는 주기
    toss_fill_max_pages: int = 3           # 채우기 1회 종목당 최대 페이지(페이지당 200봉)
    toss_backfill_days: int = 30           # 과거 백필 거래일 수(hot_retention_days 이하 권장)
    toss_backfill_max_pages: int = 400     # 종목당 백필 페이지 상한(무한 순회 방지, 30거래일 ≈ 110페이지)
    toss_workers: int = 16                 # 동시 조회 스레드(서버→토스 왕복 약 1.6초라 여럿 필요. 초당 한도는 공용 rate gate 가 지킨다)
    toss_rate_margin: float = 1.5          # 요청 시작 간격 = 1/초당한도 × 이 값
    toss_disk_max_pct: float = 80.0        # 데이터 디스크 사용률이 이 값 이상이면 과거 백필 일시정지(장중 채우기는 계속)
    toss_bar_label: str = "end"            # 토스 캔들 timestamp 가 봉 끝(end) 시각인지 시작(start) 시각인지(2026-12-18 실측: end 로 보임)
    toss_store_ext: bool = True            # 정규장 밖(NXT 프리·애프터마켓) 봉도 session='nxt' 로 보관
    toss_kinds: str = "stock,preferred,etf"  # 대상 종목 종류(symbols.kind). etf 에 ETN 포함 — 키움 실시간에서 뺀 ETF·ETN 도 토스로 채움
    toss_keep_1m_days: int = 30            # OVH에 1분봉으로 남길 최근 거래일 수. 더 오래된 날은 NAS 이관·대조 일치 뒤 archive-nas 가 지움
    toss_compact_5m: bool = False          # 예전 방식(오래된 1분봉을 OVH에서 5분봉으로 묶고 1분봉 삭제). NAS가 원본이 된 뒤 기본 끔
    toss_db_path: str = ""                 # 토스 분봉 파일(분석 전용, 화면 DB와 분리). 빈 값이면 <data_dir>/toss.db
    # 3년 과거 자료 → NAS(분석 원본). 토스 워커 안에서 30일 백필이 끝난 뒤, 쉬는 시간을 피해 가장 낮은 우선순위로(live/tossdeep.py)
    toss_deep_years: int = 3               # 0 이면 끔
    toss_deep_chunk_days: int = 20         # 1분봉을 몇 거래일씩 받아 NAS 로 보내고 임시 파일에서 지울지(한 구간 ≈ 1.2GB)
    toss_deep_disk_max_pct: float = 70.0   # 데이터 디스크 사용률이 이 값 이상이면 3년 백필 받기만 쉼(적재·삭제는 계속)
    toss_deep_quiet: str = "08:00-17:00"   # 거래일에 3년 백필을 쉬는 시간(장중·장 마감 채우기·16:00 이관)
    toss_deep_nas_quiet: str = "15:50-16:40"  # 매일 쉬는 시간(archive-nas 와 NAS 쓰기가 겹치지 않게)
    toss_deep_trend: bool = True           # 1분봉을 다 받은 뒤 추세 기록(시장 국면·테마 순위) 재계산
    toss_deep_trend_step: int = 1          # 추세 재계산 간격(분). 실시간과 같은 1분
    toss_deep_path: str = ""               # 3년 백필 임시 파일·상태. 빈 값이면 <data_dir>/toss_deep.db
    toss_quotes: bool = True               # 장중 전 종목 현재가 표(quotes.db) — '시장 현황' 전 종목 시장 폭·테마 등락
    toss_quote_interval_s: int = 60        # 전 종목 현재가 주기(200종목씩 약 22번 호출, 현재가 전용 초당 한도라 분봉 채우기와 따로 감)
    toss_ext_interval_s: int = 120         # 장전(08:00~08:50)·장후(15:40~20:00) 전 종목 현재가 주기(초, quotes.db quotes_ext). 0 이면 끔
    trend_past: bool = True                # 과거 같은 시각 시장 흐름 비교용 요약을 하루 한 번 NAS 추세 기록에서 가져옴(quotes.db trend_past, 토스 워커)
    toss_trend: bool = True                # 전 종목 장중 추세(현재가 바퀴마다, quotes.db 의 trend_* 표) — 분봉 최대 10분 지연
    toss_quotes_path: str = ""               # 빈 값이면 <data_dir>/quotes.db
    # ---- NAS 통합 금융데이터·저장공간 관리(STOCK-04). NAS 접속 정보는 기존 NAS_STOCK_DB_* 를 그대로 쓴다(다시 입력받지 않음)
    md_nas_enabled: bool = True            # 0 이면 신규 NAS 금융데이터 기능(상태 확인·통합 조회) 끔. 기존 archive-nas·백필과 무관
    md_nas_connect_timeout_s: int = 5      # NAS 연결 제한시간(초)
    md_nas_query_timeout_s: float = 10.0   # NAS 조회 제한시간(초, 넘으면 두 번째 연결로 KILL QUERY — 5.6 은 문장 시간 제한 없음)
    md_nas_cooldown_s: int = 300           # 연속 실패(2회) 뒤 이 시간 동안 NAS 호출을 바로 거절(웹 응답 지연 방지)
    md_nas_retries: int = 1                # 연결 실패·끊김 재시도 횟수(멱등 작업만)
    extract_enabled: bool = True           # 0 이면 데이터 추출 검증(STOCK-05) 실행 끔(화면 조회는 됨). 외부 호출은 관리자 버튼으로만
    # ---- 과거 데이터 수집·NAS 적재(STOCK-06). 실제 수신·적재는 별도 프로세스 stockapp md-backfill worker 만 한다(웹은 대기열만)
    md_backfill_enabled: bool = True       # 0 이면 /data/backfill 의 수집 요청·제어를 끔(화면 조회는 됨)
    md_backfill_intensity: str = "normal"  # normal | low(호출 간격 2배) — 토스 백필·실시간 수집과 함께 돌 때 low 권장
    md_backfill_quiet: str = ""            # 쉬는 시간(한국 시각 평일 'HH:MM-HH:MM', 예 08:30-16:00). 빈 값이면 없음
    md_backfill_poll_s: float = 15.0       # 대기 작업이 없을 때 워커가 다시 볼 간격(초)
    # ---- 자동 수집·누락 복구(STOCK-07). 실행 신호는 하나의 일정 주체만(n8n 기본 | worker). 지표별 자동 수집은 기본 꺼짐(관리자가 켬)
    md_auto_enabled: bool = True           # 0 이면 /data/schedule·/data/gaps API 와 내부 작업 md-auto 를 붙이지 않음
    md_auto_scheduler: str = "n8n"         # n8n: /api/internal/jobs/md-auto 신호로 실행 | worker: 수집 워커가 tick_min 마다 스스로 실행
    md_auto_tick_min: int = 15             # 실행 신호 간격(분) — 화면의 '신호 끊김' 판단(3배 넘으면 경고)과 worker 모드 간격
    md_auto_log_days: int = 45             # ac_run(자동 수집 실행 기록) 보관 일수(이 표만 정리, 시세·기존 표 무관)
    # ---- 저장공간 관리(STOCK-08). 조회·검증·미리보기는 항상 되고, 로컬 정리(삭제) 실행만 아래를 켜야 한다. 기존 archive-nas 의 정리와 무관
    storage_cleanup_enabled: bool = False  # 1 이면 관리자가 화면에서 'NAS 대조 완료 + 보관기간 밖' 토스 1분봉 정리를 실행할 수 있음
    # ---- 데이터 사전(STOCK-09). 화면은 집계만 읽고, 집계는 관리자 버튼·CLI·NAS 상태 확인 뒤에 NAS 를 읽기만 한다
    data_catalog_enabled: bool = True      # 0 이면 /api/data/catalog 를 붙이지 않음
    md_temp_max_mb: int = 512              # 신규 수집 워커의 NAS 이관 전 임시 저장 상한(MB). 기존 백필에는 적용하지 않음
    # ---- 시장 분석·과거 유사 시장(STOCK-10·11). 웹은 '분석 실행' 때만 NAS 를 읽고, 특징값 계산·NAS 쓰기는 CLI stockapp md-analysis build 만
    md_analysis_enabled: bool = True       # 0 이면 /api/market-analysis/* 를 붙이지 않음
    md_analysis_config: str = ""           # 분석 가정(임계값·가중치) JSON 파일. 빈 값이면 코드 기본값(analysis/config.py)
    md_analysis_cache_keep: int = 60       # 운영 DB an_result 에 남길 결과 수(종류별)
    md_analysis_legacy: bool = True        # 1 이면 저장된 특징값에 더해 기존 보유 자료(토스·키움 지수 분봉, yahoo.db)를 읽을 때 집계해 쓴다(원본·NAS 쓰기 없음, 실시세 모드만)
    md_analysis_auto: bool = False         # 1 이면 수집 워커(md-auto)가 대기 작업을 끝낸 뒤 바뀐 지표의 특징값을 이어서 계산(처음 전체 계산은 CLI)
    # ---- AI 시장 사건 조사(STOCK-12). 웹은 AI 를 부르지 않고 대기열만 둔다. 누니맥 연동 토큰은 환경변수 STOCKAPP_AI_CLIENT_TOKEN
    md_ai_enabled: bool = True             # 0 이면 AI 작업·사건 API 를 붙이지 않음
    md_ai_config: str = ""                 # AI 작업 한도 JSON 파일(aistory/config.LIMIT_SPEC 이름). 관리자 화면 값이 우선
    md_ai_agent: str = "stock-research"    # 금융 조사 전용 OpenClaw 에이전트 ID(STOCKAPP_MD_AI_AGENT). 빈 값·main·iyagitock 이면 작업을 내주지 않음(D-129)
    md_story_enabled: bool = True          # 0 이면 시장 이야기 API 를 붙이지 않음(md_analysis_enabled 필요)
    md_story_times: str = "08:30,10:30,13:30,16:10,18:30"  # 거래일에 웹 서버가 그때 있는 자료로 이야기를 만드는 시각(한국 시각, 실시세 모드만). 빈 값이면 끔
    md_calendar_enabled: bool = True       # 0 이면 시장 일정(만기·공식 발표) 화면·이야기 연결·자동 확인을 모두 끔(EVENT-01~05)
    storage_levels: str = "60,70,75,80"    # 디스크 사용률 단계(주의·대량 수집 제한 검토·신규 백필 중지 검토·비필수 수집 중지)

    @property
    def is_live(self) -> bool:
        return self.mode == "live"

    def blocked_features(self) -> list[dict[str, str]]:
        out = []
        if self.is_live:
            out.append({"feature": "실제 증권사 연결", "state": "사용(시세 조회 전용)",
                        "reason": "키움 REST·WebSocket(주력)과 한국투자증권 당일 분봉(읽기 전용 보조)만 호출. 주문·계좌 API는 코드에 없음"})
        else:
            out.append({"feature": "실제 증권사 연결", "state": "차단",
                        "reason": "이용 권한(저장·재생·제3자·AI) 미확인, 이번 실행은 합성 전용" + (" (스위치 켜짐이지만 권한 미확인)" if self.real_provider_enabled else "")})
        out.append({"feature": "외부 AI 해설(OpenClaw)", "state": "차단",
                    "reason": "외부 전송 권한 미확인, 이번 실행은 외부 통신 OFF. 기본 해설만 사용" + (" (스위치 켜짐이지만 차단 유지)" if self.ai_enabled else "")})
        out.append({"feature": "실제 알림 발송(Telegram 등)", "state": "차단", "reason": "실제 발송 범위 밖. 로컬 알림 이력만 기록"})
        out.append({"feature": "주문·계좌", "state": "미구현", "reason": "범위 밖(실거래 주문·자동매매 금지)"})
        return out

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["pg_dsn"] = "설정됨" if self.pg_dsn else ""
        d["ai_endpoint"] = "설정됨" if self.ai_endpoint else ""  # 주소에 토큰이 들어갈 수 있음
        return d


def load(path: str | None = None, env: dict[str, str] | None = None, **override: Any) -> Settings:
    env = os.environ if env is None else env
    data: dict[str, Any] = {}
    p = path or env.get("STOCKAPP_SETTINGS")
    if p:
        with open(p, encoding="utf-8") as f:
            data.update(json.load(f))
    names = {f.name for f in fields(Settings)}
    bad = set(data) - names
    if bad:
        raise ValueError(f"알 수 없는 설정: {sorted(bad)}")
    for n in names:
        v = env.get(f"STOCKAPP_{n.upper()}")
        if v is not None:
            data[n] = v
    data.update({k: v for k, v in override.items() if v is not None})
    base = Settings()
    conv: dict[str, Any] = {}
    for k, v in data.items():
        b = getattr(base, k)
        if isinstance(b, bool):
            conv[k] = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
        elif isinstance(b, int):
            conv[k] = int(v)
        elif isinstance(b, float):
            conv[k] = float(v)
        else:
            conv[k] = str(v)
    s = Settings(**conv)
    if s.mode not in ("synthetic", "live"):
        raise ValueError("mode(STOCKAPP_MODE)는 synthetic 또는 live")
    if s.live_universe_mode not in ("trend", "value") or s.live_universe_rebalance_s < 60 or not 0 <= s.live_universe_trend_n <= 180 \
            or not 0 <= s.live_universe_spare <= 100 or s.live_universe_swap_max < 1:
        raise ValueError("live_universe_* 설정 범위 오류(mode trend|value, rebalance_s≥60, trend_n 0~180, spare 0~100, swap_max≥1)")
    if s.kiwoom_bar_label not in ("start", "end") or s.kis_bar_label not in ("start", "end") or s.toss_bar_label not in ("start", "end"):
        raise ValueError("kiwoom_bar_label·kis_bar_label·toss_bar_label 은 start 또는 end")
    if s.toss_fill_interval_s < 60 or s.toss_backfill_days < 0 or not 1 <= s.toss_workers <= 32 or s.toss_rate_margin < 1.0 \
            or not 1 <= s.toss_fill_max_pages <= 20 or s.toss_backfill_max_pages < 1 or s.toss_keep_1m_days < 1 or s.toss_quote_interval_s < 30:
        raise ValueError("toss_* 설정 범위 오류(fill_interval_s≥60, backfill_days≥0, workers 1~32, rate_margin≥1, fill_max_pages 1~20)")
    if s.toss_deep_years < 0 or not 1 <= s.toss_deep_chunk_days <= 60 or not 1 <= s.toss_deep_trend_step <= 30:
        raise ValueError("toss_deep_* 설정 범위 오류(years≥0, chunk_days 1~60, trend_step 1~30)")
    for rng in (s.toss_deep_quiet, s.toss_deep_nas_quiet):
        if rng and not re.fullmatch(r"\d{2}:\d{2}-\d{2}:\d{2}", rng):
            raise ValueError("toss_deep_quiet·toss_deep_nas_quiet 은 HH:MM-HH:MM")
    if s.live_exchange not in ("KRX", "NXT", "INTEGRATED"):
        raise ValueError("live_exchange 는 KRX·NXT·INTEGRATED")
    if not (s.alert_eval_s == 0 or 5 <= s.alert_eval_s <= 600) or not 0 <= s.live_quote_write_s <= 60:
        raise ValueError("alert_eval_s 는 0 또는 5~600, live_quote_write_s 는 0~60")
    if not 0 <= s.live_view_max <= 50 or not 90 <= s.live_view_ttl_s <= 3600:
        raise ValueError("live_view_max 는 0~50, live_view_ttl_s 는 90~3600")
    if not 0 <= s.live_book_max <= 30 or not (s.toss_ext_interval_s == 0 or 30 <= s.toss_ext_interval_s <= 1800):
        raise ValueError("live_book_max 는 0~30, toss_ext_interval_s 는 0 또는 30~1800")
    from .storage import parse_levels

    parse_levels(s.storage_levels)
    if not 1 <= s.md_nas_connect_timeout_s <= 60 or not 1 <= s.md_nas_query_timeout_s <= 600 or s.md_nas_cooldown_s < 0 \
            or not 0 <= s.md_nas_retries <= 5 or s.md_temp_max_mb < 16:
        raise ValueError("md_nas_* 설정 범위 오류(connect_timeout 1~60, query_timeout 1~600, cooldown≥0, retries 0~5, temp_max_mb≥16)")
    if not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", x.strip()) for x in s.md_story_times.split(",") if x.strip()):
        raise ValueError("md_story_times 는 HH:MM 을 쉼표로 나열(빈 값이면 끔)")
    if not 1 <= s.md_analysis_cache_keep <= 1000:
        raise ValueError("md_analysis_cache_keep 은 1~1000")
    if s.hot_retention_days < 1 or s.backup_keep < 1:
        raise ValueError("hot_retention_days·backup_keep 은 1 이상")
    if s.db_backend not in ("sqlite", "postgres"):
        raise ValueError("db_backend는 sqlite 또는 postgres")
    if not (s.observation_scope == "full" or s.observation_scope.startswith("top:")):
        raise ValueError("observation_scope는 full 또는 top:N")
    return s
