# 합성 표본

`stockp0 synthetic`으로 만든 **합성 자료**다. 종목코드 9000xx, 종목명 '합성종목NN', 테마 '합성테마-가/나/다'는 모두 가상이며 실제 시세가 아니다.
지연·왕복 시간은 합성 서버 설정값(REST 40ms, 구독 승인 20ms 등)에서 나온 값이라 실제 성능으로 해석하지 않는다.

- `synthetic_result.json` — 12개 시나리오 실행 결과(origin: synthetic). `baseline`은 600초 정식 창, 나머지는 30~60초 짧은 시험
- `synthetic_summary.json` — 같은 실행의 시나리오별 요약(`stockp0 synthetic` 출력)
- `synthetic_recording.jsonl` — 합성 녹화 표본(첫 줄 헤더, 이후 이벤트). `stockp0 verify-recording`으로 재독출 점검
