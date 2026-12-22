"""지표 해설(오를 때·내릴 때·함께 볼 지표·주의). 이름·단위·정의·중요한 이유는 mdcatalog 에서 가져오므로 여기 적지 않는다.

일반적인 해석이며 이 서비스가 성과를 검증한 규칙이 아니다(화면에도 그렇게 표시). 투자 판단 문구를 넣지 않는다.
"""

from __future__ import annotations

GENERAL_NOTE = "일반적으로 알려진 해석입니다. 시기에 따라 반대로 움직이기도 하며, 이 서비스가 성과를 검증한 규칙은 아닙니다."

_KR_STOCK = ("국내 주식을 사려는 힘이 강하다는 뜻", "국내 주식을 팔려는 힘이 강하다는 뜻")
_US_STOCK = ("위험자산을 선호하는 분위기로 읽힘. 다음 날 국내 시장에 이어지는 경우가 있음", "위험자산을 피하는 분위기로 읽힘. 다음 날 국내 시장에 부담이 될 수 있음")
_WORLD = ("해당 지역 경기와 투자심리가 나아진다는 뜻으로 읽힘", "해당 지역 경기와 투자심리가 나빠진다는 뜻으로 읽힘")
_YIELD = ("채권 가격은 내려감. 성장·물가 기대가 커졌거나 돈줄이 조여진다는 뜻일 수 있음", "채권 가격은 올라감. 경기 둔화나 금리 인하 기대가 커졌다는 뜻일 수 있음")
_GRAIN = ("작황 악화나 수요 증가. 시차를 두고 식품 물가에 영향", "작황 개선이나 수요 감소")
_FUT = "연속 근월물 선물 가격이라 만기 교체일에 값이 튈 수 있음"
_REV = "발표 뒤 값이 수정됨. 과거를 볼 때는 그 시점에 발표된 값을 써야 함"
_FLOW_C = "공급처가 금액 단위를 표기하지 않아 크기 비교보다 방향과 흐름 위주로 봄"

# series_id → (오를 때, 내릴 때, 함께 볼 지표, 주의할 점)
HELP: dict[str, tuple[str, str, tuple[str, ...], str]] = {
    "IDX.KR.KOSPI": (*_KR_STOCK, ("FX.USDKRW", "FLOW.KR.KOSPI.FOREIGN_NET", "IDX.US.SOX"), "일부 대형주 비중이 커서 종목 대부분의 흐름과 다를 수 있음"),
    "IDX.KR.KOSDAQ": (*_KR_STOCK, ("IDX.KR.KOSPI", "IDX.US.COMP", "RATE.KR.KTB3Y"), "성장주 비중이 커서 금리 변화에 더 민감한 편"),
    "IDX.KR.KOSPI200": (*_KR_STOCK, ("IDX.KR.KOSPI",), "선물·옵션 만기일 전후로 수급 영향이 커질 수 있음"),
    "IDX.KR.KOSDAQ150": (*_KR_STOCK, ("IDX.KR.KOSDAQ",), "코스닥 전체가 아니라 대표 150종목의 흐름"),
    "IDX.US.DJI": (*_US_STOCK, ("IDX.US.SPX", "RATE.US.UST10Y"), "30종목의 주가 평균 방식이라 시장 전체를 대표하지는 않음"),
    "IDX.US.SPX": (*_US_STOCK, ("IDX.US.VIX", "RATE.US.UST10Y", "IDX.KR.KOSPI"), "한국 시간으로는 새벽에 끝나므로 국내에는 다음 거래일에 반영됨"),
    "IDX.US.COMP": (*_US_STOCK, ("RATE.US.UST10Y", "IDX.US.SOX", "IDX.KR.KOSDAQ"), "대형 기술주 몇 종목의 영향이 큼"),
    "IDX.US.NDX": (*_US_STOCK, ("IDX.US.COMP", "RATE.US.UST10Y"), "금융주를 뺀 100종목이라 나스닥 종합과 다르게 움직일 수 있음"),
    "IDX.US.SOX": ("반도체 업황 기대가 커진다는 뜻. 국내 반도체 대형주와 함께 보는 경우가 많음", "반도체 업황 우려가 커진다는 뜻", ("IDX.KR.KOSPI", "IDX.TW.TAIEX", "ECO.KR.EXPORT"), "미국에 상장된 반도체 기업 지수라 메모리 업황과 다를 수 있음"),
    "IDX.US.VIX": ("앞으로 30일의 주가 변동이 커질 것이라는 불안이 커짐", "시장이 안정적이라고 보는 분위기", ("IDX.US.SPX", "RATE.US.HY_OAS"), "낮다고 안전하다는 뜻은 아님. 주가와 대체로 반대로 움직임"),
    "IDX.JP.N225": (*_WORLD, ("FX.USDJPY", "IDX.KR.KOSPI"), "엔화가 약하면 수출주 때문에 오르는 경우가 많음"),
    "IDX.CN.SHCOMP": (*_WORLD, ("FX.USDCNY", "CMD.COPPER"), "개인 투자자 비중이 크고 정책 영향이 큼"),
    "IDX.HK.HSI": (*_WORLD, ("IDX.CN.SHCOMP", "FX.USD_BROAD"), "중국 기업 비중이 크지만 외국인 자금 영향도 큼"),
    "IDX.TW.TAIEX": (*_WORLD, ("IDX.US.SOX", "IDX.KR.KOSPI"), "반도체 한 종목의 비중이 매우 큼"),
    "IDX.DE.DAX": (*_WORLD, ("IDX.GB.FTSE", "IDX.US.SPX"), "배당을 다시 투자한 것으로 계산하는 지수라 다른 지수와 장기 수익률을 바로 비교하기 어려움"),
    "IDX.GB.FTSE": (*_WORLD, ("CMD.BRENT", "IDX.DE.DAX"), "원자재·금융 기업 비중이 커서 영국 내수와 다를 수 있음"),
    "CMD.WTI": ("수요 증가나 공급 차질. 물가 상승 압력", "수요 둔화나 공급 증가. 물가 부담 완화", ("CMD.BRENT", "ECO.US.CPI", "ECO.KR.IMPORT"), _FUT + ". 마이너스 가격이 나온 적이 있음(2020년 4월)"),
    "CMD.BRENT": ("국제 원유 수급이 빠듯해짐", "국제 원유 수급이 느슨해짐", ("CMD.WTI",), _FUT + ". 거래소에 따라 다른 상품일 수 있음"),
    "CMD.NATGAS": ("난방·발전 수요 증가나 공급 차질", "재고 증가나 온화한 날씨", ("CMD.WTI",), _FUT + ". 계절과 날씨에 따라 변동이 매우 큼"),
    "CMD.GOLD": ("불안 심리나 실질금리 하락, 달러 약세와 함께 나타나는 경우가 많음", "위험자산 선호나 실질금리 상승", ("FX.DXY", "RATE.US.UST10Y", "CMD.SILVER"), _FUT),
    "CMD.SILVER": ("금과 비슷하게 움직이면서 산업 수요도 반영", "산업 수요 둔화나 금 약세", ("CMD.GOLD", "CMD.COPPER"), _FUT + ". 금보다 변동이 큼"),
    "CMD.COPPER": ("제조업·건설 경기가 좋아진다는 신호로 읽힘", "경기 둔화 신호로 읽힘", ("IDX.CN.SHCOMP", "CMD.GOLD", "RATE.US.UST10Y"), _FUT + ". 런던거래소 가격(톤당)과 단위가 다름"),
    "CMD.CORN": (*_GRAIN, ("CMD.WHEAT", "CMD.SOYBEAN"), _FUT + ". 센트 단위"),
    "CMD.SOYBEAN": (*_GRAIN, ("CMD.CORN",), _FUT + ". 센트 단위"),
    "CMD.WHEAT": (*_GRAIN, ("CMD.CORN",), _FUT + ". 센트 단위"),
    "FX.USDKRW": ("원화 약세. 수출 기업에는 도움이 될 수 있으나 외국인 매도와 함께 나타나는 경우가 많음", "원화 강세. 외국인 매수와 함께 나타나는 경우가 많음", ("FX.DXY", "FLOW.KR.KOSPI.FOREIGN_NET", "FX.USDCNY"), "마감 기준 시각에 따라 값이 다름. 한국은행 매매기준율과 섞어 쓰지 않음"),
    "FX.USDKRW.BOK_BASE": ("원화 약세", "원화 강세", ("FX.USDKRW",), "전날 거래의 평균 환율이라 그날 시장 환율 종가와 다름"),
    "FX.DXY": ("달러 강세. 신흥국 주식과 원자재에 부담이 되는 경우가 많음", "달러 약세. 신흥국 주식과 원자재에 우호적인 경우가 많음", ("FX.USD_BROAD", "FX.USDKRW", "CMD.GOLD"), "6개 통화만 반영하고 유로 비중이 절반을 넘음"),
    "FX.USD_BROAD": ("무역 상대국 통화 전체에 대해 달러가 강해짐", "무역 상대국 통화 전체에 대해 달러가 약해짐", ("FX.DXY", "FX.USDKRW"), "며칠 늦게 발표됨. 달러인덱스와 다른 지표"),
    "FX.USDJPY": ("엔화 약세. 엔화를 빌려 투자하는 자금이 늘 때 나타나기도 함", "엔화 강세. 불안할 때 급하게 강해지기도 함", ("IDX.JP.N225", "RATE.US.UST10Y"), "일본은행 정책과 개입에 따라 급변할 수 있음"),
    "FX.USDCNY": ("위안화 약세. 원화도 함께 약해지는 경우가 많음", "위안화 강세", ("FX.USDKRW", "IDX.CN.SHCOMP"), "중국 당국이 하루 변동 범위를 관리하는 환율"),
    "RATE.US.UST2Y": (*_YIELD, ("RATE.US.EFFR", "RATE.US.T10Y2Y"), "연준 정책 기대를 가장 빠르게 반영"),
    "RATE.US.UST10Y": (*_YIELD, ("IDX.US.COMP", "FX.DXY", "RATE.KR.KTB10Y"), "오른 이유가 성장 기대인지 물가 우려인지에 따라 주식 영향이 다름"),
    "RATE.US.UST30Y": (*_YIELD, ("RATE.US.UST10Y",), "재정과 장기 물가 기대의 영향이 큼"),
    "RATE.US.EFFR": ("돈을 빌리는 비용이 커짐", "돈을 빌리는 비용이 작아짐", ("RATE.US.FFR_TARGET_UPPER", "RATE.US.UST2Y"), "정책 목표가 아니라 실제 거래된 금리의 평균"),
    "RATE.US.FFR_TARGET_UPPER": ("통화 긴축", "통화 완화", ("RATE.US.EFFR", "RATE.US.FFR_TARGET_LOWER"), "회의 결정이 있을 때만 계단처럼 바뀜"),
    "RATE.US.FFR_TARGET_LOWER": ("통화 긴축", "통화 완화", ("RATE.US.EFFR", "RATE.US.FFR_TARGET_UPPER"), "회의 결정이 있을 때만 계단처럼 바뀜"),
    "RATE.US.T10Y2Y": ("장기 성장 기대가 커지거나 단기 금리 인하 기대가 커짐", "0 아래로 내려가면(역전) 경기 침체 신호로 자주 언급됨", ("RATE.US.UST10Y", "RATE.US.UST2Y"), "역전 뒤 실제 침체까지 걸린 기간은 시기마다 크게 달랐음"),
    "RATE.US.T10Y3M": ("장단기 차이가 벌어짐", "0 아래로 내려가면(역전) 경기 침체 신호로 자주 언급됨", ("RATE.US.T10Y2Y",), "역전 뒤 실제 침체까지 걸린 기간은 시기마다 크게 달랐음"),
    "RATE.US.HY_OAS": ("신용도가 낮은 기업의 자금 사정 우려가 커짐", "위험을 감수하려는 분위기", ("IDX.US.VIX", "IDX.US.SPX"), "이 공급처는 최근 3년만 제공하고 재배포를 금지함"),
    "RATE.KR.KTB3Y": (*_YIELD, ("RATE.KR.BASE", "RATE.KR.KTB10Y"), "한국은행 기준금리 기대를 가장 빠르게 반영"),
    "RATE.KR.KTB10Y": (*_YIELD, ("RATE.US.UST10Y", "RATE.KR.KTB3Y"), "미국 장기 금리를 따라가는 경우가 많음"),
    "RATE.KR.CORP3Y_AAM": ("기업이 돈을 빌리는 비용이 커짐", "기업이 돈을 빌리는 비용이 작아짐", ("RATE.KR.KTB3Y",), "금리 자체보다 국고채 3년과의 차이를 함께 봐야 함"),
    "RATE.KR.BASE": ("통화 긴축", "통화 완화", ("RATE.KR.KTB3Y", "ECO.KR.CPI"), "회의 결정이 있을 때만 계단처럼 바뀜"),
    "ECO.KR.CPI": ("물가 상승. 금리 인하가 늦어질 수 있음", "물가 하락은 드묾. 보통은 상승률이 낮아지는지를 봄", ("RATE.KR.BASE", "ECO.KR.PPI"), "지수 값이 아니라 1년 전 대비 변화율로 해석. " + _REV),
    "ECO.KR.PPI": ("기업 원가 부담이 커짐", "기업 원가 부담이 줄어듦", ("ECO.KR.CPI", "CMD.WTI"), "변화율로 해석. " + _REV),
    "ECO.KR.EXPORT": ("수출 경기가 좋아짐", "수출 경기가 나빠짐", ("IDX.US.SOX", "ECO.KR.IMPORT", "FX.USDKRW"), "조업일수와 명절에 따라 달라져 1년 전과 비교. " + _REV),
    "ECO.KR.IMPORT": ("내수나 원자재 수입이 늘어남", "내수 둔화나 원자재 가격 하락", ("ECO.KR.EXPORT", "CMD.WTI"), _REV),
    "ECO.KR.M2_AVG": ("시중에 도는 돈이 늘어남", "증가율이 낮아지면 돈줄이 조여진다는 뜻", ("RATE.KR.BASE",), "금액보다 증가율로 해석하고 두 달쯤 늦게 발표됨"),
    "ECO.US.CPI": ("물가 압력이 커져 금리 인하가 늦어질 수 있음", "물가 압력이 줄어 금리 인하 여지가 생김", ("ECO.US.CORE_PCEPI", "RATE.US.UST2Y"), "예상과의 차이가 시장을 움직임. " + _REV),
    "ECO.US.PCEPI": ("물가 압력이 커짐", "물가 압력이 줄어듦", ("ECO.US.CORE_PCEPI", "ECO.US.CPI"), "변화율로 해석. " + _REV),
    "ECO.US.CORE_PCEPI": ("연준이 보는 물가 압력이 커짐", "연준이 보는 물가 압력이 줄어듦", ("RATE.US.EFFR", "ECO.US.CPI"), "식품·에너지를 뺀 값. " + _REV),
    "ECO.US.UNRATE": ("고용이 나빠짐", "고용이 좋아짐", ("ECO.US.PAYEMS", "ECO.US.ICSA"), "경기보다 늦게 움직이는 편. 구직을 포기한 사람은 빠짐"),
    "ECO.US.PAYEMS": ("일자리가 늘어남", "일자리가 줄어듦", ("ECO.US.UNRATE", "RATE.US.UST2Y"), "총수보다 전달 대비 늘어난 수로 해석. 이후 두 달 동안 크게 수정되기도 함"),
    "ECO.US.GDP": ("경제 규모가 커짐(물가 상승분 포함)", "경제 규모가 줄어듦", ("ECO.US.GDPC1",), "물가를 빼지 않은 값. " + _REV),
    "ECO.US.GDPC1": ("실제 생산이 늘어남", "실제 생산이 줄어듦", ("ECO.US.GDP", "ECO.US.PAYEMS"), _REV),
    "ECO.US.M2": ("시중에 도는 돈이 늘어남", "시중에 도는 돈이 줄어듦", ("RATE.US.EFFR",), "금액보다 증가율로 해석. " + _REV),
    "ECO.US.ICSA": ("해고가 늘고 있다는 신호", "고용이 튼튼하다는 신호", ("ECO.US.UNRATE",), "주마다 들쭉날쭉해 4주 평균으로 보는 경우가 많음"),
    "FLOW.KR.KOSPI.FOREIGN_NET": ("외국인이 산 금액이 판 금액보다 많음", "외국인이 판 금액이 산 금액보다 많음", ("FX.USDKRW", "IDX.KR.KOSPI"), _FLOW_C),
    "FLOW.KR.KOSPI.INSTITUTION_NET": ("기관이 순매수", "기관이 순매도", ("IDX.KR.KOSPI", "FLOW.KR.KOSPI.PENSION_NET"), _FLOW_C),
    "FLOW.KR.KOSPI.INDIVIDUAL_NET": ("개인이 순매수. 하락하는 날 늘어나는 경우가 많음", "개인이 순매도", ("FLOW.KR.KOSPI.FOREIGN_NET",), _FLOW_C),
    "FLOW.KR.KOSPI.PENSION_NET": ("연기금이 순매수. 시장이 약할 때 받쳐 주는 역할로 언급됨", "연기금이 순매도", ("FLOW.KR.KOSPI.INSTITUTION_NET",), _FLOW_C),
}
