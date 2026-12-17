"""공급원별 기능표. '문서상'과 '실측'을 분리한다.

분류: 실시간 가능 / 주기적 갱신 가능 / 과거 참고용 / 미확인
문서 근거 표기는 docs/phase0/evidence.md의 출처 ID(K1, K2, S1 ...)를 쓴다.
실측 열은 실제 장중 측정이 끝나기 전까지 '미검증'이다.
"""

from __future__ import annotations

from typing import Any

NOT_MEASURED = "미검증(인증정보 없음·실서버 미접속)"

CAPABILITIES: list[dict[str, Any]] = [
    # ---------------- 키움 ----------------
    {"provider": "kiwoom", "feature": "인증 토큰(au10001)", "class": "해당 없음", "doc": "확인",
     "doc_detail": "POST /oauth2/token, 응답 expires_dt·token. 가이드 화면 'TR 호출 한도 초당 5회' 표기(적용 범위 불명확)",
     "sources": ["K1", "K2"], "implemented": "예(토큰 재사용·만료 5분 전 재발급)", "measured": NOT_MEASURED},
    {"provider": "kiwoom", "feature": "거래대금 상위(ka10032)", "class": "주기적 갱신 가능(문서)", "doc": "확인",
     "doc_detail": "시장 000/001/101, 거래소 1 KRX·2 NXT·3 통합, 연속조회 cont-yn/next-key. 응답에 기준 시각 필드 없음. 페이지당 건수 미기재",
     "sources": ["K2"], "implemented": "예(연속조회 상한 지정)", "measured": NOT_MEASURED},
    {"provider": "kiwoom", "feature": "테마 그룹(ka90001)·구성 종목(ka90002)", "class": "주기적 갱신 가능(문서)", "doc": "확인",
     "doc_detail": "종목검색(qry_tp=2)으로 소속 테마 조회, 그룹코드로 구성 종목 조회. date_tp 1~99일은 기간수익률 기준. 구성 기준일·과거 구성 이력 필드 없음",
     "sources": ["K2"], "implemented": "예", "measured": NOT_MEASURED},
    {"provider": "kiwoom", "feature": "테마 구성 이력(과거 시점 구성)", "class": "미확인", "doc": "명세에서 찾지 못함",
     "doc_detail": "현재 구성만 조회되는 것으로 보임. 과거 구성은 1차부터 직접 스냅샷을 쌓아야 함(권한 확인 후)",
     "sources": ["K2"], "implemented": "아니오", "measured": "해당 없음"},
    {"provider": "kiwoom", "feature": "분봉(ka10080)", "class": "과거 참고용 + 당일 보완(문서)", "doc": "확인",
     "doc_detail": "tic_scope 1·3·5·10·15·30·45·60분, base_dt, 수정주가 구분, 거래소별 코드(_NX/_AL). 최대 조회 기간 미기재",
     "sources": ["K2"], "implemented": "예", "measured": NOT_MEASURED},
    {"provider": "kiwoom", "feature": "틱 차트(ka10079)", "class": "과거 참고용(문서)", "doc": "확인(존재만)",
     "doc_detail": "명세 존재. 0차 미구현. 과거 틱 보존 범위 미확인", "sources": ["K2"], "implemented": "아니오", "measured": "해당 없음"},
    {"provider": "kiwoom", "feature": "실시간 체결(0B)", "class": "실시간 가능(문서)", "doc": "확인",
     "doc_detail": "wss://api.kiwoom.com:10000/api/dostk/websocket, LOGIN 후 REG/REMOVE. 체결시간 HHmmss(초 단위), 발행 순번 필드 없음, 290 장구분, 9081 거래소구분, 228 체결강도(산식 미기재)",
     "sources": ["K2", "K3"], "implemented": "예(재접속·재구독)", "measured": NOT_MEASURED},
    {"provider": "kiwoom", "feature": "실시간 호가잔량(0D)", "class": "실시간 가능(문서)", "doc": "확인",
     "doc_detail": "호가시간 21(HHmmss), 10단계 호가·잔량, KRX/NXT 중간가 필드", "sources": ["K2"], "implemented": "예", "measured": NOT_MEASURED},
    {"provider": "kiwoom", "feature": "실시간 동시 구독 한도", "class": "미확인", "doc": "부분 확인(이용안내)",
     "doc_detail": "이용안내 페이지: 토큰당 실시간 세션 1개, 세션당 200종목, 실시간 조건검색 10개(저장본 2026-09-20, 2026-12-17 직접 재확인 실패). "
                   "REST 명세 본문에는 수치 없음. 도구 상한 5종목, 한도 탐색 목적의 초과 시험은 하지 않음",
     "sources": ["K2", "K7"], "implemented": "예(상한 5종목, 사전 점검에서 차단)", "measured": "미측정(시험 규모: 합성 3종목)"},
    {"provider": "kiwoom", "feature": "REST 호출 제한", "class": "미확인", "doc": "부분 확인(이용안내)",
     "doc_detail": "이용안내 페이지: 국내주식 조회 TR 1초당 5회·주문 TR 1초당 5회(계좌·토큰별), 모의투자 TR당 1초 1회(저장본 2026-09-20). "
                   "오류코드 1700(API별)·1701(전체)·1702(그룹). TR별 개별 한도 수치는 미확인. "
                   "도구: 같은 공급원·환경·주소의 모든 호출(페이지·재시도·토큰·여러 스레드)이 공통 예산 1초 4회(모의 1회)·최소 간격 0.25s 공유",
     "sources": ["K1", "K2", "K7"], "implemented": "예(공통 예산·유한 대기·제한된 재시도)", "measured": NOT_MEASURED},
    {"provider": "kiwoom", "feature": "조건검색(ka10171~ka10174)", "class": "미확인", "doc": "확인(존재만)",
     "doc_detail": "WebSocket 경로. 사용자가 HTS에 저장한 조건식 필요. 0차 미호출", "sources": ["K2"], "implemented": "Unsupported 반환", "measured": "해당 없음"},
    {"provider": "kiwoom", "feature": "장중 투자자 수급(ka10064·ka10065 등)", "class": "미확인", "doc": "확인(존재만)",
     "doc_detail": "잠정·확정 여부와 갱신 간격이 명세에 없음", "sources": ["K2"], "implemented": "Unsupported 반환", "measured": "해당 없음"},
    {"provider": "kiwoom", "feature": "과거 호가", "class": "미확인", "doc": "명세에서 찾지 못함",
     "doc_detail": "과거 호가 조회 TR을 찾지 못함 → 호가 기반 기법은 녹화 없이는 재현 불가", "sources": ["K2"], "implemented": "아니오", "measured": "해당 없음"},
    {"provider": "kiwoom", "feature": "모의투자 서버 지원 범위", "class": "미확인", "doc": "부분 확인",
     "doc_detail": "mockapi.kiwoom.com 존재, 오류 8104 '모의투자에서 지원하지 않는 API' 존재. TR별 지원 여부 미기재",
     "sources": ["K2"], "implemented": "해당 없음", "measured": NOT_MEASURED},
    # ---------------- KIS ----------------
    {"provider": "kis", "feature": "인증 토큰(/oauth2/tokenP)·웹소켓 접속키(/oauth2/Approval)", "class": "해당 없음", "doc": "공식 GitHub 예제로 확인",
     "doc_detail": "토큰 재발급 1분당 1회(README), 유효 1일(kis_auth.py)", "sources": ["S1", "S2"], "implemented": "예", "measured": NOT_MEASURED},
    {"provider": "kis", "feature": "당일 분봉(FHKST03010200)", "class": "주기적 갱신 가능(문서)", "doc": "공식 GitHub 예제로 확인",
     "doc_detail": "당일만, 호출당 최대 30건, 시장 J/NX/UN", "sources": ["S3"], "implemented": "예", "measured": NOT_MEASURED},
    {"provider": "kis", "feature": "실시간 체결(H0STCNT0)", "class": "실시간 가능(문서)", "doc": "공식 GitHub 예제로 확인",
     "doc_detail": "'0|TR|건수|필드^...' 형식, 체결시간 HHMMSS. 공식 설정의 실시간 주소가 ws://(암호화 없음) → 공식 보안 접속 확인 전까지 접속키를 평문으로 보내지 않음",
     "sources": ["S2", "S4"], "implemented": "파서·구독 패킷만. 실연결은 차단(wss 아닌 주소 거부)", "measured": "미측정(평문 차단으로 실시간 비교 대신 완성 분봉 비교)"},
    {"provider": "kis", "feature": "REST 호출 제한·동시 구독 한도", "class": "미확인", "doc": "포털 미열람",
     "doc_detail": "개발 환경에서 포털 열람 실패('해외에서 이용할 수 없음' 안내). 포털 실패만으로 API 전체·국가 단위 차단으로 결론내지 않음. README는 '모의투자 호출 제한이 낮다'·EGW00201만 언급", "sources": ["S1", "S5"],
     "implemented": "예(공통 예산 1초 2회·최소 간격 0.5s)", "measured": NOT_MEASURED},
    {"provider": "kis", "feature": "테마 구성", "class": "미확인", "doc": "공식 예제 목록에서 찾지 못함",
     "doc_detail": "", "sources": ["S3"], "implemented": "Unsupported 반환", "measured": "해당 없음"},
]


def render_markdown(caps: list[dict[str, Any]] | None = None) -> str:
    caps = caps or CAPABILITIES
    lines = ["| 공급원 | 기능 | 분류 | 문서 | 문서 요지 | 출처 | 구현 | 실측 |", "|---|---|---|---|---|---|---|---|"]
    for c in caps:
        lines.append("| {provider} | {feature} | {class} | {doc} | {doc_detail} | {src} | {implemented} | {measured} |".format(
            src=", ".join(c["sources"]), **c))
    return "\n".join(lines)
