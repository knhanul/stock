"""시장 분석(STOCK-10)·과거 유사 시장(STOCK-11) 독립 모듈. 기존 모듈은 이 패키지에 의존하지 않는다(api.py·cli.py 에서 붙이기만 한다).

config    분석 가정(임계값·가중치·기간) 한 곳, JSON 으로 덮어쓰기
calc      순수 계산(변화율·bp·변동성·표준화). 입출력 없음
asof      값별 '알 수 있게 된 시각'
features  지표별 특징값 계산(그 관측일까지의 자료만)
store     NAS md_feature_daily·md_feature_state 읽기·쓰기(쓰기는 CLI build 만), OVH an_result 캐시
state     기준시점 시장 요약·상태 축·상대 움직임·문장
계산식·기준은 docs/stock-integration/design/11-MARKET-ANALYSIS.md 한 문서에 있다.
"""

CALC_VER = "calc-v2"      # v2: 실제 수신 시각이 있으면 마감+여유 추정보다 우선(D-119)
