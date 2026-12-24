"""시장 이야기(STOCK-13): 저장된 분석(analysis)과 사건(aistory)을 여덟 장면의 쉬운 문장으로 엮는다.

- build: 분석 결과 → 이야기(규칙 문장, 외부 AI 없이 동작). words: 쉬운 설명 문구
- service: 생성·버전 보관·조회·지난 이야기·사건 기록. schedule: 정해진 시각 생성(웹 서버 스레드). routes: /api/market-stories/*
"""

VERSION = "story-v2"
