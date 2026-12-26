"""일정 종류 표: 이름·묶음·나라·중요도(1~5)·시간대·쉬운 설명. 화면 문구와 규칙·수집이 모두 이 표를 쓴다."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Kind:
    title: str
    group: str                 # expiry 만기 · econ 경제 · index 지수변경 · corp 기업 · session 휴장·거래시간
    country: str               # KR · US · JP · GL(전 세계 공통: 한국·미국 거르기 어느 쪽에도 보인다)
    importance: int
    easy: str
    line: str = ""             # 오늘 시장 이야기 위 한 줄
    concept: str | None = None
    source: str = "거래소 상품 규칙"
    source_url: str | None = None
    at: str | None = None      # 현지 발표 시각(공식 자료로 확인한 것만)
    minor: bool = False        # 기본으로 접어 두는 자주 있는 일정


KRX_OPT = "https://global.krx.co.kr/contents/GLB/02/0201/0201040202/GLB0201040202.jsp"
_EXP = "만기는 선물·옵션 계약이 끝나는 날입니다. 계약을 정리하거나 다음 달로 옮기려는 주문이 장 끝에 겹칠 수 있습니다. 오를지 내릴지를 알려 주지는 않습니다."

KINDS: dict[str, Kind] = {
    "expiry_joint": Kind("선물·옵션 동시만기", "expiry", "KR", 5, "코스피200 선물과 옵션이 같은 날 함께 끝나는 날입니다(3·6·9·12월). " + _EXP, "마감 주문이 몰릴 수 있는 날", "동시만기", source_url=KRX_OPT),
    "expiry_monthly": Kind("옵션 월물 만기", "expiry", "KR", 4, _EXP, "장 끝 주문이 늘 수 있는 날", "만기", source_url=KRX_OPT),
    "expiry_weekly_mon": Kind("월요일 위클리 옵션 만기", "expiry", "KR", 1, "한 주짜리 옵션이 끝나는 날입니다. 매주 있어 평소에는 접어 둡니다.", "", "만기", source_url=KRX_OPT, minor=True),
    "expiry_weekly_thu": Kind("목요일 위클리 옵션 만기", "expiry", "KR", 1, "한 주짜리 옵션이 끝나는 날입니다. 매주 있어 평소에는 접어 둡니다.", "", "만기", source_url=KRX_OPT, minor=True),
    "period_end": Kind("월말 마지막 거래일", "session", "KR", 2, "달·분기·해의 마지막 거래일입니다. 펀드와 기관이 비중을 맞추는 주문을 낼 수 있습니다.", "비중을 맞추는 주문이 나올 수 있는 날", source="거래일 달력"),
    "closed_kr": Kind("국내 증시 휴장", "session", "KR", 3, "국내 주식시장이 쉬는 날입니다. 쉬는 동안 해외에서 일어난 일은 다음 거래일 첫 가격에 한꺼번에 반영될 수 있습니다.", "국내 증시가 쉬는 날", source="한국거래소 휴장일"),
    "late_kr": Kind("국내 증시 거래시간 변경", "session", "KR", 3, "평소와 여는 시각이나 닫는 시각이 다른 날입니다.", "거래시간이 평소와 다른 날", source="한국거래소 공지"),
    "closed_us": Kind("미국 증시 휴장", "session", "US", 2, "미국 주식시장이 쉬는 날입니다. 다음 날 아침 국내 시장이 참고할 간밤 미국 종가가 없습니다.", "간밤 참고할 미국 종가가 없는 날", source="뉴욕증권거래소 휴장일",
                      source_url="https://www.nyse.com/markets/hours-calendars"),
    "early_us": Kind("미국 증시 조기 폐장", "session", "US", 2, "미국 주식시장이 오후 1시(현지)에 일찍 닫습니다.", "미국 시장이 일찍 닫는 날", source="뉴욕증권거래소 휴장일", source_url="https://www.nyse.com/markets/hours-calendars"),
    "us_expiry": Kind("미국 월물 옵션 만기", "expiry", "US", 2, "S&P500 월물 옵션이 끝나는 날입니다(셋째 금요일). 미국 장 끝 무렵 거래가 늘 수 있습니다.", "", "만기", source="미국 옵션 상품 규칙"),
    "us_expiry_quad": Kind("미국 선물·옵션 동시만기", "expiry", "US", 3, "미국 주가지수 선물과 옵션이 함께 끝나는 날입니다(3·6·9·12월 셋째 금요일). 미국 장 끝 무렵 거래가 크게 늘 수 있습니다.", "미국 장 끝 거래가 늘 수 있는 날", "동시만기",
                           source="미국 선물·옵션 상품 규칙"),
    "krx_index": Kind("코스피200·코스닥150 정기 변경 적용", "index", "KR", 4, "지수에 들어가고 빠지는 종목이 실제로 바뀌는 날입니다. 지수를 따라가는 펀드는 보통 하루 앞 장 마감 때 종목을 바꿉니다.", "지수 구성 종목이 바뀌는 날", source="한국거래소 지수 관리 기준"),
    "ftse": Kind("FTSE 글로벌지수 정기 변경 적용", "index", "GL", 2, "해외 펀드가 많이 따라가는 지수의 구성이 바뀌는 날입니다.", "", source="FTSE Russell 지수 규칙", source_url="https://www.lseg.com/en/ftse-russell"),
    "msci_announce": Kind("MSCI 지수 정기 변경 발표", "index", "GL", 3, "지수에 들어가고 빠질 종목이 발표되는 날입니다. 실제로 바뀌는 날은 따로 있습니다.", "", source="MSCI 지수 검토 일정", source_url="https://www.msci.com/indexes/index-review"),
    "msci_effective": Kind("MSCI 지수 정기 변경 적용", "index", "GL", 4, "해외 펀드가 많이 따라가는 지수의 구성이 실제로 바뀌는 날입니다. 펀드는 보통 하루 앞 장 마감 때 종목을 바꿉니다.", "해외 펀드의 종목 교체가 반영되는 날", source="MSCI 지수 검토 일정",
                           source_url="https://www.msci.com/indexes/index-review"),
    "fomc": Kind("미국 기준금리 결정(FOMC)", "econ", "US", 5, "미국 중앙은행이 기준금리를 정하는 날입니다. 달러와 금리, 전 세계 주식이 함께 움직일 수 있습니다.", "미국 금리가 결정되는 날", source="미국 연방준비제도",
                 source_url="https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", at="14:00"),
    "fomc_minutes": Kind("FOMC 회의록 공개", "econ", "US", 3, "지난 금리 회의에서 오간 의견이 공개되는 날입니다.", "", source="미국 연방준비제도", source_url="https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", at="14:00"),
    "us_cpi": Kind("미국 소비자물가(CPI) 발표", "econ", "US", 5, "미국 물가가 얼마나 올랐는지 나오는 날입니다. 예상과 다르면 금리 전망이 바뀌며 시장이 크게 움직일 수 있습니다.", "미국 물가가 나오는 날", source="미국 노동통계국",
                   source_url="https://www.bls.gov/schedule/news_release/cpi.htm", at="08:30"),
    "us_jobs": Kind("미국 고용보고서 발표", "econ", "US", 5, "미국의 일자리와 실업률이 나오는 날입니다. 경기와 금리 전망을 바꾸는 대표 지표입니다.", "미국 고용이 나오는 날", source="미국 노동통계국",
                    source_url="https://www.bls.gov/schedule/news_release/empsit.htm", at="08:30"),
    "us_ppi": Kind("미국 생산자물가(PPI) 발표", "econ", "US", 3, "기업이 물건을 내놓는 단계의 물가입니다. 소비자물가보다 먼저 움직이는 경우가 있습니다.", "", source="미국 노동통계국", source_url="https://www.bls.gov/schedule/news_release/ppi.htm", at="08:30"),
    "us_pce": Kind("미국 개인소비지출 물가(PCE) 발표", "econ", "US", 4, "미국 중앙은행이 가장 중요하게 보는 물가 지표입니다.", "미국 중앙은행이 보는 물가가 나오는 날", source="미국 경제분석국", source_url="https://www.bea.gov/news/schedule", at="08:30"),
    "us_gdp": Kind("미국 국내총생산(GDP) 발표", "econ", "US", 3, "미국 경제가 얼마나 커졌는지 나오는 날입니다. 같은 분기를 세 번에 걸쳐 고쳐 발표합니다.", "", source="미국 경제분석국", source_url="https://www.bea.gov/news/schedule", at="08:30"),
    "bok": Kind("한국은행 기준금리 결정", "econ", "KR", 5, "한국은행 금융통화위원회가 기준금리를 정하는 날입니다. 원화와 국내 금리, 은행·건설처럼 금리에 민감한 업종이 움직일 수 있습니다.", "국내 기준금리가 결정되는 날", source="한국은행",
                source_url="https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do?mtgSe=A&menuNo=200755"),
    "boj": Kind("일본은행 기준금리 결정", "econ", "JP", 3, "일본 중앙은행이 기준금리를 정하는 날입니다. 엔화가 크게 움직이면 국내 시장에도 영향을 줄 수 있습니다.", "일본 금리가 결정되는 날", source="일본은행",
                source_url="https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm"),
    "exdiv": Kind("배당 기준일", "corp", "KR", 2, "이날 주주 명부에 있으면 배당을 받습니다. 보통 하루 앞 거래일(배당락일)부터는 사도 이번 배당을 받지 못하고, 가격이 배당만큼 낮게 시작할 수 있습니다.", "", source="한국예탁결제원(한국투자증권 조회)"),
    "earnings": Kind("기업 실적 발표", "corp", "KR", 2, "회사가 매출과 이익을 알리는 날입니다.", "", source="직접 확인해 넣은 자료"),
    "lockup": Kind("의무보유 해제", "corp", "KR", 2, "상장 뒤 일정 기간 팔 수 없던 주식을 팔 수 있게 되는 날입니다. 팔 수 있다는 뜻이지 판다는 뜻은 아닙니다.", "", source="직접 확인해 넣은 자료"),
    "event": Kind("예정된 사건", "econ", "GL", 3, "출처가 확인된 예정 사건입니다.", "", source="시장 사건 기록"),
}
GROUPS = {"expiry": "만기", "econ": "경제", "index": "지수변경", "corp": "기업", "session": "휴장·거래시간"}
CONFIDENCE = {"official": "공식 확인", "rule": "규칙 계산", "estimated": "일자 확인 중"}
MANUAL_TYPES = ("fomc", "fomc_minutes", "us_cpi", "us_jobs", "us_ppi", "us_pce", "us_gdp", "bok", "boj", "msci_announce", "msci_effective", "earnings", "exdiv", "lockup")
TZ = {"KR": "Asia/Seoul", "US": "America/New_York", "JP": "Asia/Tokyo", "GL": "Asia/Seoul"}
