"""실시세(live) 적재: 키움 REST·WebSocket(주력) + 한국투자증권 당일 분봉(읽기 전용 보조) → OVH(Hot) DB.

- 시세 조회 전용. 주문·계좌 API·계좌번호는 이 패키지 어디에도 없다.
- 접속 정보는 환경변수(KIWOOM_*, KIS_*)에서만 읽고 로그에는 stockp0.secrets.REDACTOR 로 가린 값만 남긴다.
"""
