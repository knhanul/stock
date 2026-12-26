"""데이터 사전의 항목: 표준 지표(mdcatalog.SERIES) + 그 밖의 저장 자료(분봉·일봉·달력·분석·사건·이야기·이력).

지표의 이름·단위·주기·공급처는 등록부에서 읽는다. 여기 DATASETS 는 등록부(지표 사전)에 없는 표 단위 자료만 다룬다.
표의 열·기본키는 마이그레이션 SQL 에서 읽어 오므로 따로 적지 않는다.
"""

from __future__ import annotations

import functools
import glob
import os
import re
from dataclasses import dataclass
from typing import Any

from .. import mdcatalog as M

CATEGORIES = ("국내 주식", "국내 시장지수", "해외 시장지수", "개별 종목", "분봉", "일봉", "투자자 수급", "환율", "금리", "원자재", "경제통계", "거래일 달력",
              "분석지표", "유사 시장 분석", "금융 사건", "AI 해설", "시장 이야기", "운영 및 수집 이력")
FREQ_KO = {"D": "일별", "W": "주별", "M": "월별", "Q": "분기별", "1m": "1분", "E": "발생할 때"}
MD_TABLE = {"daily": ("md_daily", "trade_date"), "observation": ("md_observation", "obs_date"), "economic": ("md_economic", "period_start")}
_CAT = {"FX": "환율", "RATE": "금리", "CMD": "원자재", "ECO": "경제통계", "FLOW": "투자자 수급"}
RETENTION_OF = {"FX": "fx.daily", "RATE": "rate.daily", "CMD": "cmd.yahoo_daily", "ECO": "eco.release", "FLOW": "flow.investor"}


@dataclass(frozen=True)
class Dataset:
    id: str
    name: str
    name_en: str
    cats: tuple[str, ...]
    freq: str                       # 1m·D·E
    unit: str
    meaning: str
    why: str
    providers: tuple[str, ...]      # 공급처 id 또는 'internal'
    nas: tuple[str, ...] = ()       # NAS 표(첫 표가 보유 집계 기준)
    ovh: tuple[str, ...] = ()       # '파일.db:표'
    market: str | None = "KRX"      # 거래일 기준 시장. None = 날마다 생기는 자료가 아님(누락을 판정하지 않음)
    origin: bool = True             # 원본(True)·계산해서 만든 자료(False)
    formula: str = ""
    caution: str = ""
    modules: tuple[str, ...] = ()
    used: tuple[tuple[str, str], ...] = ()      # (쓰이는 곳, 화면 경로) — 소스에서 확인한 것만
    planned: tuple[str, ...] = ()
    retention: str | None = None    # mdcatalog.RETENTION dataset_key
    recollect: str = "unknown"
    delete_rule: str = "이 서비스는 NAS 자료를 지우지 않습니다."


DATASETS: tuple[Dataset, ...] = (
    Dataset("DS.TOSS_1M", "토스 종목 1분봉", "Toss 1-minute bars", ("국내 주식", "개별 종목", "분봉"), "1m", "원, 주", "국내 전 종목의 1분 단위 시가·고가·저가·종가와 거래량",
            "장중 추세와 평소 대비 거래량을 계산하는 가장 큰 원본 자료", ("toss",), ("toss_bars_1m",), ("toss.db:toss_bars_1m", "toss_deep.db:toss_bars_1m"),
            caution="거래대금은 종가×거래량 추정. 상장폐지 종목은 과거 자료에 없을 수 있음(생존 편향)", modules=("live/tossfeed.py", "live/tossdeep.py", "archive.py", "live/trend.py", "trendbt.py", "mdquery.py"),
            used=(("전 종목 추세·평소 대비 거래량", "/"), ("추세 백테스트", "/trend-lab")), planned=("투자기법 연계(STOCK-14)",), retention="kr.stock.toss_bars_1m.recent", recollect="partial",
            delete_rule="OVH: 보관기간 밖이고 NAS 대조가 일치한 날만 정리. NAS: 지우지 않음"),
    Dataset("DS.KIWOOM_1M", "키움 실시간 1분봉", "Kiwoom 1-minute bars", ("국내 주식", "개별 종목", "분봉"), "1m", "원, 주", "실시간으로 구독한 종목의 1분봉과 수신 시각",
            "그 시각에 실제로 알 수 있었던 값만으로 장면을 다시 보기 위한 자료", ("kiwoom",), ("bars_1m",), ("stockapp.db:bars_1m",),
            caution="구독한 상위 종목만 있음(전체 시장 아님)", modules=("live/", "repo.py", "archive.py", "pastdays.py"),
            used=(("시장 현황", "/"), ("종목", "/symbol"), ("실시간 관찰", "/watch"), ("시장 다시보기", "/replay"), ("종목 실험", "/experiment"), ("일괄 검증", "/batch")),
            planned=("시뮬레이션 확장(STOCK-15)",), retention="kr.stock.bars_1m.kiwoom", recollect="partial", delete_rule="OVH: 보관기간 밖이고 NAS 대조가 일치한 날을 기존 이관 작업이 정리. NAS: 지우지 않음"),
    Dataset("DS.TRADE_SIDE", "체결 강도 1분 집계", "Trade side per minute", ("국내 주식", "개별 종목", "분봉", "투자자 수급"), "1m", "주, 원", "1분 동안 매수로 체결된 양과 매도로 체결된 양",
            "사는 힘과 파는 힘 가운데 어느 쪽이 센지 봄", ("kiwoom",), ("trade_side_1m",), ("stockapp.db:trade_side_1m",), caution="실시간 체결에서만 만들어져 과거를 다시 받을 수 없음",
            modules=("live/", "repo.py"), used=(("종목", "/symbol"), ("실시간 관찰", "/watch")), recollect="no", delete_rule="OVH: 이관 확인 뒤 기존 작업이 정리. NAS: 지우지 않음"),
    Dataset("DS.TOSS_1D", "토스 종목 일봉", "Toss daily bars", ("국내 주식", "개별 종목", "일봉"), "D", "원, 주", "국내 종목의 하루 시가·고가·저가·종가와 거래량", "종목의 긴 흐름을 보기 위한 자료", ("toss",),
            ("toss_bars_1d",), caution="수정주가가 아닌 원래 가격이라 액면분할 전후를 바로 비교할 수 없음", modules=("live/tossdeep.py",), planned=("투자기법 연계(STOCK-14)",),
            retention="kr.stock.daily", recollect="yes"),
    Dataset("DS.TOSS_INDEX_1M", "토스 지수 1분봉", "KOSPI/KOSDAQ 1-minute", ("국내 시장지수", "분봉"), "1m", "포인트", "코스피·코스닥의 1분 단위 값", "장중 시장 흐름의 장기 기록", ("toss",), ("toss_index_1m",),
            modules=("live/tossdeep.py", "trendhist.py"), planned=("과거 장중 분석",), retention="kr.index.minute", recollect="partial"),
    Dataset("DS.KIWOOM_INDEX_1M", "키움 코스피 1분 지수", "KOSPI 1-minute (Kiwoom)", ("국내 시장지수", "분봉"), "1m", "포인트", "실시간으로 받은 코스피 1분 값과 수신 시각", "시장 현황과 재생 화면의 지수 흐름", ("kiwoom",),
            ("index_1m",), ("stockapp.db:index_1m",), modules=("live/", "repo.py"), used=(("시장 현황", "/"), ("시장 다시보기", "/replay")), retention="kr.index.minute", recollect="partial",
            delete_rule="OVH: 보관기간 밖이고 NAS 대조가 일치한 날을 기존 이관 작업이 정리. NAS: 지우지 않음"),
    Dataset("DS.CALENDAR", "거래일 달력", "Market calendar", ("거래일 달력",), "D", "개장 여부", "시장마다 어느 날 열렸고 닫혔는지", "휴장일을 누락으로 잘못 세지 않게 하는 기준", ("internal",), ("md_market_calendar", "trading_days"),
            ("stockapp.db:trading_days",), caution="달력 행이 없는 평일은 휴장인지 확인할 수 없음", modules=("mdnas.py", "autocollect/markets.py"),
            used=(("자동 수집 판단", "/data/schedule"), ("누락 판단", "/data/gaps"), ("과거 유사 시장", "/stories/similar")), recollect="yes"),
    Dataset("DS.TREND_LIVE", "실시간 추세 기록", "Live trend log", ("국내 주식", "분석지표"), "1m", "비율, %", "장중에 계산한 시장 국면과 테마 순위의 기록", "그날 화면에 실제로 보였던 판단을 남김", ("internal",),
            ("trend_market", "trend_theme"), ("quotes.db:trend_market",), origin=False, formula="토스 1분봉과 현재가로 계산(live/trend.py)", modules=("live/trend.py", "archive.py"), used=(("시장 현황", "/"),),
            retention="drv.features", recollect="no"),
    Dataset("DS.TREND_HIST", "과거 추세 재계산", "Recomputed trend history", ("국내 주식", "분석지표"), "1m", "비율, %", "과거 1분봉으로 다시 계산한 시장 국면과 테마 순위", "실시간 기록이 없는 과거 기간의 흐름", ("internal",),
            ("trend_market_hist", "trend_theme_hist"), origin=False, formula="토스 1분봉으로 다시 계산(trendhist.py). 테마 구성은 계산 시점 기준", modules=("trendhist.py", "live/tossdeep.py"), planned=("과거 장중 국면 비교",),
            retention="drv.features", recollect="yes"),
    Dataset("DS.FEATURE", "지표별 하루 특징값", "Daily features", ("분석지표",), "D", "변화율, 표준화 점수", "지표마다 1·5·20일 변화, 변동성, 이동평균과의 거리를 계산한 값", "단위가 다른 지표를 같은 잣대로 비교", ("internal",),
            ("md_feature_daily", "md_feature_state"), market=None, origin=False, formula="1·5·20관측 변화(가격 %, 금리 bp). 표준화 = 직전 250관측의 중앙값과 MAD 기준", modules=("analysis/calc.py", "analysis/features.py", "analysis/store.py"),
            used=(("오늘의 시장 이야기", "/stories"), ("과거 유사 시장", "/stories/similar")), retention="drv.features", recollect="yes"),
    Dataset("DS.SIMILAR", "시장 상태·유사 시장 결과", "Market state and similar days", ("유사 시장 분석",), "E", "점(0~100)", "기준 시각의 시장 상태와 비슷했던 과거 날 목록", "과거 비슷한 때에 무엇이 있었는지 살펴봄", ("internal",), (),
            ("stockapp.db:an_result",), market=None, origin=False, formula="거리 65%·방향 20%·경로 15%(analysis/config.py). 미래 수익률은 유사도 계산에 넣지 않음", caution="비슷하다고 같은 결과가 나온다는 뜻은 아님",
            modules=("analysis/similar.py", "analysis/state.py"), used=(("과거 유사 시장", "/stories/similar"), ("오늘의 시장 이야기", "/stories")), recollect="yes",
            delete_rule="최근 결과만 남기고 오래된 결과는 자동으로 비움(원본이 있으면 다시 계산)"),
    Dataset("DS.EVENT", "금융 사건 기록", "Market events", ("금융 사건",), "E", "건", "시장에 영향을 줄 수 있었던 사건과 출처, 발생·공개 시각", "시장이 움직인 날 무슨 일이 있었는지 확인", ("internal",), ("md_event", "md_event_source"), ("stockapp.db:st_event",),
            market=None, caution="사건과 시세를 나란히 보여 줄 뿐 원인으로 단정하지 않음", modules=("aistory/", ), used=(("시장 사건 기록", "/stories/events"), ("과거 유사 시장", "/stories/similar"), ("오늘의 시장 이야기", "/stories")),
            retention="event.economic", recollect="partial"),
    Dataset("DS.SCHEDULE", "시장 일정", "Market schedule", ("금융 사건", "거래일 달력"), "E", "건", "만기일, 휴장·거래시간 변경, 미국·한국 경제 발표, 지수 변경 일정과 바뀐 기록", "오늘과 다음 거래일 전까지 시장이 바빠질 수 있는 때를 미리 앎", ("internal",),
            ("md_schedule_revision",), ("stockapp.db:mc_schedule",), market=None, caution="만기와 휴장은 거래소 규칙으로 계산. 경제 발표는 미국 연준·노동통계국·경제분석국, 한국은행, 일본은행, MSCI 의 공식 일정에서 옮김. 일정만으로 오르내림을 알 수 없음",
            modules=("marketcalendar/",), used=(("시장 일정", "/stories/calendar"), ("오늘의 시장 이야기", "/stories"), ("과거 유사 시장", "/stories/similar")), retention="event.schedule", recollect="partial"),
    Dataset("DS.EXPIRY_DAY", "만기일 비교용 하루 요약", "Expiry day summary", ("분석지표", "국내 시장지수"), "D", "%", "코스피·코스닥의 하루 등락, 가격 폭, 마지막 30분과 마감 단일가 움직임", "만기일의 장 끝 움직임을 같은 요일의 다른 날과 비교", ("internal",), (), ("stockapp.db:mc_day",),
            origin=False, formula="NAS 일봉과 지수 1분봉에서 계산. 1분봉이 없는 날은 비워 둠", caution="장 끝 1분 자료가 있는 기간만 비교. 코스피200 자료가 없어 코스피를 참고 지수로 씀", modules=("marketcalendar/days.py", "marketcalendar/stats.py"),
            used=(("시장 일정", "/stories/calendar"), ("오늘의 시장 이야기", "/stories")), retention="drv.expiry", recollect="yes"),
    Dataset("DS.AI_RESULT", "AI 조사·해설 결과", "AI research results", ("AI 해설",), "E", "건", "조사 전용 에이전트가 돌려준 결과와 검사 내용", "사람이 다시 검토할 수 있게 원문과 판정을 남김", ("internal",), ("md_ai_result",), ("stockapp.db:st_ai_result",),
            market=None, origin=False, caution="AI 가 만든 문장. 출처 확인 단계가 함께 표시됨", modules=("aistory/service.py", "deploy/nunimac/iyagitock_bridge.py"), used=(("AI 관리", "/data/ai"), ("오늘의 시장 이야기", "/stories")),
            retention="ai.story", recollect="no"),
    Dataset("DS.STORY", "시장 이야기", "Market stories", ("시장 이야기",), "E", "편", "날짜와 장전·장중·장후별로 만든 이야기와 근거", "그날 시장을 근거와 함께 짧게 이해", ("internal",), ("md_story",), ("stockapp.db:st_story",), market=None, origin=False,
            formula="저장된 분석 결과와 사건을 규칙 문장으로 구성", modules=("marketstory/build.py", "marketstory/service.py"), used=(("오늘의 시장 이야기", "/stories"), ("지난 이야기", "/stories/archive")),
            retention="ai.story", recollect="partial"),
    Dataset("DS.OPS_LOG", "운영·수집 이력", "Operation logs", ("운영 및 수집 이력",), "E", "건", "수집·이관·대조 작업이 언제 실행되고 어떻게 끝났는지", "자료가 비었을 때 원인을 찾는 단서", ("internal",), ("archive_table_log", "archive_log", "md_collection"),
            ("stockapp.db:job_runs",), market=None, modules=("jobs.py", "autocollect/", "backfill/"), used=(("시스템 진단", "/data/system"), ("자동 수집 관리", "/data/schedule"), ("저장공간 관리", "/data/storage")),
            retention="ops.collect_log", recollect="no"),
)
DATASET_BY_ID = {d.id: d for d in DATASETS}


def series_cats(s: M.Series) -> tuple[str, ...]:
    if s.category == "IDX":
        return ("국내 시장지수" if s.country == "KR" else "해외 시장지수", "일봉")
    return (_CAT.get(s.category, "분석지표"),) + (("일봉",) if s.store_kind == "daily" else ())


def retention_key(s: M.Series) -> str:
    return RETENTION_OF.get(s.category) or ("kr.index.daily" if s.country == "KR" else "global.index.daily")


@functools.lru_cache(maxsize=1)
def table_defs() -> dict[str, dict[str, Any]]:
    """마이그레이션 SQL → {표: {columns, pk}}. NAS 정의를 우선한다."""
    root = os.path.join(os.path.dirname(os.path.dirname(__file__)), "migrations")
    out: dict[str, dict[str, Any]] = {}
    for sub in ("nas_md", "mysql", "sqlite"):
        for f in sorted(glob.glob(os.path.join(root, sub, "*.sql"))):
            sql = "\n".join(x.split("--")[0] for x in open(f, encoding="utf-8").read().splitlines())
            for m in re.finditer(r"CREATE TABLE (?:IF NOT EXISTS )?(\w+)\s*\((.*?)\)\s*(?:ENGINE[^;]*)?;", sql, flags=re.S):
                body = m.group(2)
                pk = re.search(r"PRIMARY KEY\s*\(([^)]*)\)", body)
                one = re.search(r"^\s*(\w+)[^,]*PRIMARY KEY\s*(?:,|$)", body, flags=re.M)
                flat = re.sub(r"\([^)]*\)", "", body)
                cols = [w.split()[0].strip("`\"") for w in flat.split(",") if w.split()]
                out.setdefault(m.group(1), {
                    "columns": [c for c in cols if c.upper() not in ("PRIMARY", "KEY", "UNIQUE", "CONSTRAINT", "INDEX")],
                    "pk": [c.strip().strip("`\"") for c in pk.group(1).split(",")] if pk else ([one.group(1)] if one else [])})
    return out
