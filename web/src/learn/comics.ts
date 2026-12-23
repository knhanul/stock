/// <reference types="vite/client" />
// 콘텐츠별 완성 만화 등록표. 그림은 고치지 않고 받은 파일 그대로 comics/ 에 둔다.
// 추가하는 법: ① comics/ 에 '<원고 id>-<번호>.webp'(웹용: 긴 변 1200px) 를 넣고 ② 아래에서 가져와 ③ 그 원고의 목록에 한 줄 더한다(화면 코드는 고치지 않는다).
import afterFirstRange1 from "./comics/after-first-range-1.webp";
import themeValueShare1 from "./comics/theme-value-share-1.webp";
import relativeVolume1 from "./comics/relative-volume-1.webp";
import foreignNetBuy1 from "./comics/foreign-net-buy-1.webp";
import rsi1 from "./comics/rsi-1.webp";
import atr1 from "./comics/atr-1.webp";
import marketRelativeStrength1 from "./comics/market-relative-strength-1.webp";
import executionStrength1 from "./comics/execution-strength-1.webp";
import pullbackRebound1 from "./comics/pullback-rebound-1.webp";
import failedBreakout1 from "./comics/failed-breakout-1.webp";
import tradingValueRank1 from "./comics/trading-value-rank-1.webp";
import themeValueRatio1 from "./comics/theme-value-ratio-1.webp";
import themeBreadth1 from "./comics/theme-breadth-1.webp";
import similarMarketScore1 from "./comics/similar-market-score-1.webp";
import signalVsFill1 from "./comics/signal-vs-fill-1.webp";
import winRateNetPnl1 from "./comics/win-rate-net-pnl-1.webp";
import plannedRealizedPayoff1 from "./comics/planned-realized-payoff-1.webp";
import maximumDrawdown1 from "./comics/maximum-drawdown-1.webp";
import overfittingValidation1 from "./comics/overfitting-validation-1.webp";
import lookaheadBias1 from "./comics/lookahead-bias-1.webp";
import winRateSampleSize1 from "./comics/win-rate-sample-size-1.webp";
import marketEnvironmentMix1 from "./comics/market-environment-mix-1.webp";
import transactionCostNet1 from "./comics/transaction-cost-net-1.webp";
import liquidityPartialFill1 from "./comics/liquidity-partial-fill-1.webp";
import intrabarOrderAmbiguity1 from "./comics/intrabar-order-ambiguity-1.webp";
import capitalAllocationOverlap1 from "./comics/capital-allocation-overlap-1.webp";
import duplicateSignalPosition1 from "./comics/duplicate-signal-position-1.webp";
import comparableBacktestBasis1 from "./comics/comparable-backtest-basis-1.webp";
import marketShareVsAmount1 from "./comics/market-share-vs-amount-1.webp";
import recentVsCumulativeLeader1 from "./comics/recent-vs-cumulative-leader-1.webp";
import candidateEntryExit1 from "./comics/candidate-entry-exit-1.webp";
import nearIsNotProbability1 from "./comics/near-is-not-probability-1.webp";
import alertCooldownHistory1 from "./comics/alert-cooldown-history-1.webp";
import quoteBarDataLag1 from "./comics/quote-bar-data-lag-1.webp";
import similarityScorePercentile1 from "./comics/similarity-score-percentile-1.webp";
import similarityDataCoverage1 from "./comics/similarity-data-coverage-1.webp";
import similarityOutcomeHorizon1 from "./comics/similarity-outcome-horizon-1.webp";
import similarityWeightRanking1 from "./comics/similarity-weight-ranking-1.webp";
import similarMarketDateDeduplication1 from "./comics/similar-market-date-deduplication-1.webp";
import similarOutcomeMeanMedian1 from "./comics/similar-outcome-mean-median-1.webp";
import exchangeRateStockImpact1 from "./comics/exchange-rate-stock-impact-1.webp";
import interestRatePresentValue1 from "./comics/interest-rate-present-value-1.webp";
import oilGoldCopperCompare1 from "./comics/oil-gold-copper-compare-1.webp";
import usKoreaMarketTiming1 from "./comics/us-korea-market-timing-1.webp";
import mixedMacroSignals1 from "./comics/mixed-macro-signals-1.webp";
import newsPriceCausality1 from "./comics/news-price-causality-1.webp";
import aiMarketExplanationVerification1 from "./comics/ai-market-explanation-verification-1.webp";
import marketToValidationWorkflow1 from "./comics/market-to-validation-workflow-1.webp";
import indexAndMyStock1 from "./comics/index-and-my-stock-1.webp";
import vwapAndVolume1 from "./comics/vwap-and-volume-1.webp";

/** 넣을 자리. intro: 도입부(글 대화는 대본 보기로 접힌다), why:2: 원리 설명의 두 번째 소제목 뒤, 나머지: 그 부분의 끝 */
export type Spot = "intro" | `why:${number}` | "try" | "limits" | "one";
/** 한 컷의 위치(원본 픽셀) */
export interface Cut { x: number; y: number; w: number; h: number }

export interface Comic {
  src: string;
  /** 원본 크기(픽셀). 불러오기 전에 자리를 잡아 둔다 */
  w: number;
  h: number;
  at: Spot;
  /** 화면 읽기용 설명(그림 전체) */
  alt: string;
  /** 컷마다의 대사. 한 컷씩 보여 줄 때 화면 읽기에 쓴다. 읽는 순서 */
  lines?: string[];
  /** 좁은 화면에서 한 컷씩 크게 보여 줄 나눔: [가로 칸, 세로 칸] 또는 컷마다의 위치. 없으면 늘 한 장으로 보인다 */
  cuts?: [cols: number, rows: number] | Cut[];
}

/** 원고 ID → 만화 목록. 같은 자리에 여러 장이면 적은 순서대로 나온다 */
const COMICS: Record<string, Comic[]> = {
  "index-and-my-stock": [
    { src: indexAndMyStock1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "지수는 종목별 비중이 다르고 상승 종목 수는 각 종목을 하나씩 세므로 함께 확인하는 이야기.",
      lines: [
        "지우: 코스피는 올랐는데 왜 내 종목은 내리지?",
        "도현: 지수는 종목마다 비중이 달라.",
        "서연: 상승 종목 수는 하나씩 세는 거야.",
        "지우: 두 숫자를 같이 보면 되겠네!",
      ] },
  ],
  "vwap-and-volume": [
    { src: vwapAndVolume1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "거래량이 많은 가격이 가중평균에 더 큰 영향을 준다는 이야기.",
      lines: [
        "지우: 두 가격의 평균은 가운데 아닌가?",
        "도현: 거래된 수량이 다르면 평균도 달라져.",
        "서연: 많이 거래된 가격 쪽으로 평균이 움직여.",
        "지우: 그래서 거래량도 같이 보는 거구나!",
      ] },
  ],
  "after-first-range": [
    { src: afterFirstRange1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "첫 5분 고점 돌파와 이후 유지 여부가 다를 수 있다는 이야기.",
      lines: [
        "지우: 첫 5분 고점을 넘었어!",
        "도현: 고점을 넘는 것과 유지하는 건 달라.",
        "서연: 다음 봉에서 다시 내려올 수도 있어.",
        "지우: 돌파한 뒤의 움직임도 봐야겠네!",
      ] },
  ],
  "theme-value-share": [
    { src: themeValueShare1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "지우가 테마 점유율 합이 100%를 넘는 이유를 묻고 도현과 서연이 종목의 중복 소속과 시장 합계의 중복 제거를 설명하는 만화.",
      lines: [
        "지우: 테마 점유율을 더하니 100%가 넘네?",
        "도현: 한 종목이 여러 테마에 속할 수 있어.",
        "서연: 시장 합계에는 한 번만 들어가.",
        "지우: 테마끼리 겹칠 수도 있구나!",
      ] },
  ],
  "relative-volume": [
    { src: relativeVolume1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "같은 종목의 이전 5거래일 동시간 거래량과 오늘의 거래량을 비교하며 가격 방향은 별개의 정보라는 점을 이해하는 만화.",
      lines: [
        "지우: 거래량이 평소의 두 배래!",
        "도현: 지난 5일의 같은 시각과 비교한 거야.",
        "서연: 거래가 늘어도 주가는 내릴 수 있어.",
        "지우: 거래량과 가격을 따로 봐야겠네!",
      ] },
  ],
  "foreign-net-buy": [
    { src: foreignNetBuy1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "외국인 순매수와 지수 하락이 함께 나타날 수 있고 순매수와 가격 변화가 별개임을 이해하는 만화.",
      lines: [
        "지우: 외국인이 순매수했는데 지수는 내렸네?",
        "도현: 순매수는 매수에서 매도를 뺀 값이야.",
        "서연: 거래 주체와 가격 변화는 다른 정보야.",
        "지우: 두 숫자를 함께 해석해야겠네!",
      ] },
  ],
  "rsi": [
    { src: rsi1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "RSI가 70이어도 주가가 계속 오를 수 있으며 RSI는 미래 가격을 알려 주는 값이 아니라는 만화.",
      lines: [
        "지우: RSI가 70이면 곧 떨어질까?",
        "도현: 최근 상승 폭과 하락 폭을 비교한 값이야.",
        "서연: 70을 넘고도 더 오를 수 있어.",
        "지우: 미래 가격을 알려주는 건 아니네!",
      ] },
  ],
  "atr": [
    { src: atr1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "고가·저가와 이전 종가의 거리를 함께 반영하는 TR과 방향을 나타내지 않는 ATR에 관한 만화.",
      lines: [
        "지우: 고가와 저가 차이는 작은데 ATR은 크네?",
        "도현: 이전 종가와의 거리도 반영해.",
        "서연: ATR은 방향이 아닌 움직임의 크기야.",
        "지우: 상승과 하락은 따로 봐야겠네!",
      ] },
  ],
  "market-relative-strength": [
    { src: marketRelativeStrength1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "종목 가격이 내려도 시장보다 덜 하락하면 시장 대비 상대강도는 양수가 될 수 있다는 만화.",
      lines: [
        "지우: 주가가 내렸는데 상대강도는 플러스야?",
        "도현: 시장보다 덜 내려도 상대적으로 강해.",
        "서연: 상대강도가 높아도 손실일 수 있어.",
        "지우: 등락률과 함께 봐야겠네!",
      ] },
  ],
  "execution-strength": [
    { src: executionStrength1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "체결강도가 매수자 사람 수가 아니라 분류된 방향별 체결량의 비율임을 설명하는 만화.",
      lines: [
        "지우: 체결강도 120%면 매수자가 더 많아?",
        "도현: 사람 수가 아니라 체결 수량의 비율이야.",
        "서연: 모든 거래에는 매수자와 매도자가 있어.",
        "지우: 어느 쪽이 적극적으로 체결했는지 보는 거네!",
      ] },
  ],
  "pullback-rebound": [
    { src: pullbackRebound1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "상승 이후의 조정과 그 이후 반등·추가 하락 가능성을 구분하는 만화.",
      lines: [
        "지우: 오르다가 내리면 다 눌림목이야?",
        "도현: 먼저 올랐는지, 거래량은 줄었는지 봐.",
        "서연: 다시 오를 수도, 더 내릴 수도 있어.",
        "지우: 조건의 순서와 이후 움직임도 중요하네!",
      ] },
  ],
  "failed-breakout": [
    { src: failedBreakout1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "전일 고점 상향 교차와 이후 하향 교차가 서로 다른 사건임을 설명하는 만화.",
      lines: [
        "지우: 전일 고점을 넘었어!",
        "도현: 넘은 뒤에도 그 위에 있는지 봐야 해.",
        "서연: 다시 내려오면 돌파가 실패할 수 있어.",
        "지우: 돌파 순간과 이후 조건은 다르구나!",
      ] },
  ],
  "trading-value-rank": [
    { src: tradingValueRank1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "지우·도현·서연이 거래대금 1위와 등락률이 다른 측정값임을 설명하는 대화.",
      lines: [
        "지우: 거래대금 1위인데 주가는 왜 내려?",
        "도현: 거래대금은 거래된 돈의 크기야.",
        "서연: 많이 거래되면서 내릴 수도 있어.",
        "지우: 순위와 등락률은 따로 봐야겠네!",
      ] },
  ],
  "theme-value-ratio": [
    { src: themeValueRatio1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "전일 동시간 거래대금 배수와 일부 종목의 거래 집중을 구분하는 대화.",
      lines: [
        "지우: 테마 거래대금이 두 배래!",
        "도현: 어제 같은 시각과 비교한 거야.",
        "서연: 한 종목에 거래가 몰릴 수도 있어.",
        "지우: 종목마다 얼마나 거래됐는지도 봐야겠네!",
      ] },
  ],
  "theme-breadth": [
    { src: themeBreadth1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "한 종목의 큰 상승이 평균을 높여도 상승 종목 비율은 낮을 수 있음을 설명하는 대화.",
      lines: [
        "지우: 테마 평균은 올랐는데 대부분 내렸어!",
        "도현: 한 종목이 크게 오르면 평균이 달라져.",
        "서연: 오른 종목의 비율은 별도야.",
        "지우: 평균과 상승 종목 수를 함께 보는 거네!",
      ] },
  ],
  "similar-market-score": [
    { src: similarMarketScore1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "비슷한 과거 시장을 찾는 유사도 점수와 미래 상승 확률이 서로 다름을 설명하는 대화.",
      lines: [
        "지우: 유사도 80점이면 오를 확률 80%야?",
        "도현: 점수는 시장이 닮은 정도야.",
        "서연: 비슷하게 시작해도 결과는 다를 수 있어.",
        "지우: 유사도와 미래 확률은 다르구나!",
      ] },
  ],
  "signal-vs-fill": [
    { src: signalVsFill1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "신호 확정과 이후 가상 체결 시도, 가격 및 수량의 차이를 설명하는 대화.",
      lines: [
        "지우: 신호가 떴는데 왜 그 가격에 못 사?",
        "도현: 신호가 확정된 뒤에 체결을 시도해.",
        "서연: 다음 봉 가격과 거래량은 다를 수 있어.",
        "지우: 신호와 체결 기록은 따로 봐야겠네!",
      ] },
  ],
  "win-rate-net-pnl": [
    { src: winRateNetPnl1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "8승 2패라도 손실 크기와 비용 때문에 총순손익이 음수가 될 수 있음을 설명하는 대화.",
      lines: [
        "지우: 열 번 중 여덟 번 이겼는데 손실이야?",
        "도현: 손실 두 번이 이익보다 클 수도 있어.",
        "서연: 수수료와 세금 같은 비용도 빠져.",
        "지우: 승률만으로 성과를 알 수 없네!",
      ] },
  ],
  "planned-realized-payoff": [
    { src: plannedRealizedPayoff1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "계획한 목표/손절 비율과 실제 발생한 이익 및 손실의 크기가 다를 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 목표가 손절보다 크면 유리한 거야?",
        "도현: 그건 처음 정한 목표와 기준이야.",
        "서연: 실제 이익과 손실은 다를 수 있어.",
        "지우: 손익의 크기와 횟수도 봐야겠네!",
      ] },
  ],
  "maximum-drawdown": [
    { src: maximumDrawdown1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "마지막 수익이 같더라도 지나온 자산 경로와 이전 고점 대비 낙폭이 다를 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 최종 수익이 같은데 왜 다르지?",
        "도현: 중간에 얼마나 내려갔는지가 달라.",
        "서연: 수익이 같아도 낙폭은 다를 수 있어.",
        "지우: 결과와 과정은 따로 봐야겠네!",
      ] },
  ],
  "overfitting-validation": [
    { src: overfittingValidation1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "과거 자료에서 고른 기법과 별도의 처음 보는 검증 기간에 평가한 결과가 서로 다를 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 과거에 제일 좋았던 기법이야!",
        "도현: 조건을 고른 기간은 따로 봐.",
        "서연: 처음 보는 기간엔 결과가 다를 수 있어.",
        "지우: 개발과 검증 기간을 나누는 거구나!",
      ] },
  ],
  "lookahead-bias": [
    { src: lookaheadBias1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "그날 종가처럼 나중에 알게 된 정보와 당시 기준 시각에 알 수 있던 정보를 구분하는 4컷.",
      lines: [
        "지우: 그날 종가를 알면 쉬웠을 텐데!",
        "도현: 그때는 아직 알 수 없던 정보야.",
        "서연: 복기와 당시 판단은 구분해야 해.",
        "지우: 그 시각에 알려진 것만 보는 거구나!",
      ] },
  ],
  "win-rate-sample-size": [
    { src: winRateSampleSize1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "승률이 같아도 거래 횟수가 다르면 한 건의 변화가 승률에 미치는 크기가 다름을 설명하는 4컷.",
      lines: [
        "지우: 둘 다 승률이 같은데?",
        "도현: 거래 횟수가 서로 달라.",
        "서연: 적은 표본은 한 건에도 크게 변해.",
        "지우: 승률 옆에 건수도 봐야겠네!",
      ] },
  ],
  "market-environment-mix": [
    { src: marketEnvironmentMix1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "같은 투자기법도 시장 환경에 따라 결과가 다르고 전체 평균만 보면 차이가 가려질 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 같은 기법인데 결과가 왜 다르지?",
        "도현: 시장 상황이 서로 달랐어.",
        "서연: 전체 평균만 보면 차이가 가려져.",
        "지우: 환경별로도 비교해 봐야겠네!",
      ] },
  ],
  "transaction-cost-net": [
    { src: transactionCostNet1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "가격 상승 금액이 수수료 등 비용보다 작으면 순손익이 음수가 될 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 가격은 올랐는데 왜 손실이야?",
        "도현: 거래에도 비용이 들어가.",
        "서연: 작은 이익은 비용에 사라질 수 있어.",
        "지우: 비용 전후를 같이 봐야겠네!",
      ] },
  ],
  "liquidity-partial-fill": [
    { src: liquidityPartialFill1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "주문 수량 중 일부만 체결되고 잔량이 남을 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 주문한 만큼 전부 체결되는 거야?",
        "도현: 거래량이 적으면 어려울 수 있어.",
        "서연: 일부만 체결되고 남을 수도 있어.",
        "지우: 주문량과 체결량은 다르구나!",
      ] },
  ],
  "intrabar-order-ambiguity": [
    { src: intrabarOrderAmbiguity1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "동일한 분봉에서 목표·손절의 순서가 OHLC만으로는 확정되지 않아 가정 결과가 달라짐을 설명하는 4컷.",
      lines: [
        "지우: 한 봉에서 목표와 손절을 모두 지났어!",
        "도현: 어느 쪽이 먼저였는지는 몰라.",
        "서연: 같은 봉에도 다른 경로가 가능해.",
        "지우: 한 가지 결과만 믿으면 안 되겠네!",
      ] },
  ],
  "capital-allocation-overlap": [
    { src: capitalAllocationOverlap1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "동시 보유에서 두 거래가 같은 자금을 사용할 수 있어 자금 배분과 거래별 손익 합을 구별하는 4컷.",
      lines: [
        "지우: 두 종목 수익을 더하면 계좌 수익이야?",
        "도현: 두 거래에 같은 돈을 쓸 수는 없어.",
        "서연: 보유 시간이 겹치면 배분이 필요해.",
        "지우: 거래 합계와 계좌는 다르구나!",
      ] },
  ],
  "duplicate-signal-position": [
    { src: duplicateSignalPosition1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "여러 신호 중 기존 보유 때문에 생략되는 원시 신호가 있을 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 신호가 많으면 거래도 많은 거야?",
        "도현: 보유 중에는 새로 진입하지 않아.",
        "서연: 같은 봉의 신호도 건너뛸 수 있어.",
        "지우: 신호와 거래 건수를 구분해야겠네!",
      ] },
  ],
  "comparable-backtest-basis": [
    { src: comparableBacktestBasis1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "검증 기간·비용 등 조건이 다른 경우 기법 자체의 성과 차이로 단정할 수 없음을 설명하는 4컷.",
      lines: [
        "지우: 두 실험 중 어느 쪽이 더 좋을까?",
        "도현: 먼저 비교 조건이 같은지 봐.",
        "서연: 비용이나 기간이 다르면 결과도 달라져.",
        "지우: 같은 기준에서 비교해야겠네!",
      ] },
  ],
  "market-share-vs-amount": [
    { src: marketShareVsAmount1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "시장 전체 거래대금이 테마보다 빠르게 증가하면 테마 금액이 늘어도 비중이 감소할 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 거래대금은 늘었는데 점유율은 줄었어!",
        "도현: 시장 전체도 같이 커졌거든.",
        "서연: 전체가 더 빨리 늘면 비중은 작아져.",
        "지우: 금액과 비중을 나눠 봐야겠네!",
      ] },
  ],
  "recent-vs-cumulative-leader": [
    { src: recentVsCumulativeLeader1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "누적 거래대금 기준과 최근 10분 거래대금 기준이 달라 대장주가 교체될 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 누적 1위는 그대로인데 대장주가 바뀌었어!",
        "도현: 최근 거래가 몰린 종목이 달라졌어.",
        "서연: 하루 누적과 최근 구간은 다르니까.",
        "지우: 어느 시간 기준인지 봐야겠네!",
      ] },
  ],
  "candidate-entry-exit": [
    { src: candidateEntryExit1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "조건을 다시 판정할 때 후보 편입·탈락·재진입 이력이 변할 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 아까 있던 후보가 왜 사라졌지?",
        "도현: 정해진 조건을 다시 확인하거든.",
        "서연: 조건을 되찾으면 재진입할 수도 있어.",
        "지우: 편입 이유와 변화 이력을 봐야겠네!",
      ] },
  ],
  "near-is-not-probability": [
    { src: nearIsNotProbability1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "남은 조건 또는 단계 하나를 뜻하는 근접 표시는 수익 확률이 아님을 설명하는 4컷.",
      lines: [
        "지우: 근접이면 수익 확률도 높은 거야?",
        "도현: 아니, 남은 조건이 하나라는 뜻이야.",
        "서연: 조건 개수는 확률이 아니야.",
        "지우: 진행 상태로 이해해야겠네!",
      ] },
  ],
  "alert-cooldown-history": [
    { src: alertCooldownHistory1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "같은 상태의 알림 기록은 일정 시간 반복 억제될 수 있으므로 전체 상태 전환과 구분함을 설명하는 4컷.",
      lines: [
        "지우: 조건이 맞았는데 알림이 또 안 왔어!",
        "도현: 같은 상태는 일정 시간 반복을 줄여.",
        "서연: 알림이 적다고 사건도 적은 건 아니야.",
        "지우: 전환 이력과 함께 봐야겠네!",
      ] },
  ],
  "quote-bar-data-lag": [
    { src: quoteBarDataLag1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "현재가와 분봉의 가격·자료 이용 시간은 다를 수 있으므로 자료 상태와 함께 읽어야 함을 설명하는 4컷.",
      lines: [
        "지우: 현재가는 변했는데 분봉은 왜 그대로야?",
        "도현: 체결과 분봉의 도착 시각이 다를 수 있어.",
        "서연: 자료가 늦으면 판단을 보류해.",
        "지우: 값과 자료 상태를 같이 봐야겠네!",
      ] },
  ],
  "similarity-score-percentile": [
    { src: similarityScorePercentile1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "같은 유사도 점수라도 비교 모집단 분포에 따라 상대 순위가 달라질 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 유사도는 같은데 순위가 왜 달라?",
        "도현: 비교하는 과거 날짜가 달라졌거든.",
        "서연: 점수와 상대 순위는 다른 값이야.",
        "지우: 상승 확률도 아니구나!",
      ] },
  ],
  "similarity-data-coverage": [
    { src: similarityDataCoverage1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "일부 지표가 누락되면 남은 비교 비중과 원점수·조정 점수·비교 제한을 같이 읽도록 설명하는 4컷.",
      lines: [
        "지우: 지표가 빠졌는데 점수가 높네?",
        "도현: 남은 지표만 많이 닮았을 수 있어.",
        "서연: 비교한 자료의 비중도 중요해.",
        "지우: 충족률과 점수를 같이 봐야겠네!",
      ] },
  ],
  "similarity-outcome-horizon": [
    { src: similarityOutcomeHorizon1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "장전·장중 및 장후의 수익률 시작점이 다르고 이후 결과가 없는 사례는 유효 수에서 제외함을 설명하는 4컷.",
      lines: [
        "지우: 이후 하루는 언제부터 계산해?",
        "도현: 장전과 장후의 시작점이 달라.",
        "서연: 결과가 없는 날은 계산에서 빼.",
        "지우: 기준 시각과 사례 수를 봐야겠네!",
      ] },
  ],
  "similarity-weight-ranking": [
    { src: similarityWeightRanking1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "지표 중요도에 따라 같은 과거 사례의 종합 점수와 순위가 달라질 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 중요도를 바꾸니 유사 순위도 바뀌었어!",
        "도현: 어떤 지표에 비중을 더 주느냐가 달라졌거든.",
        "서연: 비교 기준이 다르면 결과도 달라질 수 있어.",
        "지우: 점수와 비교 기준을 같이 봐야겠네!",
      ] },
  ],
  "similar-market-date-deduplication": [
    { src: similarMarketDateDeduplication1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "인접한 거래일을 묶어 대표 날짜를 고르고 적격 날짜 수는 따로 확인함을 설명하는 4컷.",
      lines: [
        "지우: 비슷한 날이 많은데 사례는 왜 적어?",
        "도현: 가까운 날짜는 묶어 대표를 고르거든.",
        "서연: 같은 사건이라고 확정하는 건 아니야.",
        "지우: 묶기 전 날짜 수도 따로 봐야겠네!",
      ] },
  ],
  "similar-outcome-mean-median": [
    { src: similarOutcomeMeanMedian1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "큰 상승 사례 때문에 평균이 양수여도 하락 사례 수가 더 많고 중앙값은 음수일 수 있음을 설명하는 4컷.",
      lines: [
        "지우: 평균은 플러스인데 떨어진 날이 더 많아!",
        "도현: 큰 상승 사례 하나가 평균을 끌어올렸어.",
        "서연: 중앙값은 가운데 사례의 값이야.",
        "지우: 분포와 평균을 같이 봐야겠네!",
      ] },
  ],
  "exchange-rate-stock-impact": [
    { src: exchangeRateStockImpact1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "원/달러 환율 상승 시 달러 매출과 비용의 원화 환산이 함께 변할 수 있어 기업별 영향이 다름을 설명하는 4컷.",
      lines: [
        "지우: 환율이 오르면 모든 수출주가 좋아져?",
        "도현: 달러 매출은 원화로 더 크게 계산돼.",
        "서연: 달러 비용도 함께 늘 수 있어.",
        "지우: 기업마다 영향이 다르겠네!",
      ] },
  ],
  "interest-rate-present-value": [
    { src: interestRatePresentValue1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "같은 미래 지급액의 현재가치와 할인율의 관계 및 기업 이익 기대의 영향을 설명하는 4컷.",
      lines: [
        "지우: 금리가 오르면 주가는 꼭 내려?",
        "도현: 같은 미래 현금이라면 현재가치가 작아져.",
        "서연: 실제 기업 이익과 기대도 변하잖아.",
        "지우: 금리 하나로 결정되진 않네!",
      ] },
  ],
  "oil-gold-copper-compare": [
    { src: oilGoldCopperCompare1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "유가와 금, 구리의 가격 영향 요인이 다르며 같은 비교 기간의 변화율로 읽는 방법을 설명하는 4컷.",
      lines: [
        "지우: 유가와 금, 구리는 왜 다르게 움직여?",
        "도현: 각각의 수요와 공급 조건이 달라.",
        "서연: 상승 이유도 하나로 정할 수 없어.",
        "지우: 같은 기간 변화율로 비교해 봐야겠네!",
      ] },
  ],
  "us-korea-market-timing": [
    { src: usKoreaMarketTiming1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "미국 시장과 한국 시장의 서로 다른 환경과 거래일 및 자료 가용 시각을 함께 보아야 함을 설명하는 4컷.",
      lines: [
        "지우: 미국 증시가 올랐는데 코스피는 왜 달라?",
        "도현: 국내 시장만의 요인도 함께 작용해.",
        "서연: 두 시장의 거래 시각도 달라.",
        "지우: 그때 알 수 있었던 자료로 비교해야겠네!",
      ] },
  ],
  "mixed-macro-signals": [
    { src: mixedMacroSignals1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "시장 지표마다 반응, 단위와 시점이 달라 방향을 하나의 신호로 단정할 수 없음을 설명하는 4컷.",
      lines: [
        "지우: 지표마다 방향이 왜 다를까?",
        "도현: 같은 소식에도 반응은 다를 수 있어.",
        "서연: 단위와 시점도 서로 다르지.",
        "지우: 하나의 신호로 단정하지 말아야겠네!",
      ] },
  ],
  "news-price-causality": [
    { src: newsPriceCausality1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "뉴스와 가격 변화의 시점을 비교하면서 다른 사건과 인과관계의 한계를 설명하는 4컷.",
      lines: [
        "지우: 뉴스가 나와서 주가가 오른 걸까?",
        "도현: 뉴스와 가격의 시점을 먼저 확인해.",
        "서연: 다른 사건이 함께 영향을 줬을 수도 있어.",
        "지우: 같이 움직여도 원인은 따로 확인해야겠네!",
      ] },
  ],
  "ai-market-explanation-verification": [
    { src: aiMarketExplanationVerification1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "AI 해설에서 근거 자료, 기준 시각, 확인된 사실과 해석을 구별해야 함을 설명하는 4컷.",
      lines: [
        "지우: AI 해설은 모두 믿어도 될까?",
        "도현: 근거 자료와 기준 시각을 확인해.",
        "서연: 그럴듯한 설명도 틀릴 수 있어.",
        "지우: 확인한 사실과 해석을 나눠 봐야겠네!",
      ] },
  ],
  "market-to-validation-workflow": [
    { src: marketToValidationWorkflow1, w: 1200, h: 800, at: "intro", cuts: [2, 2],
      alt: "시장 파악, 후보 근거, 관찰, 과거 자료 검증 및 결과의 한계를 하나의 분석 흐름으로 연결하는 4컷.",
      lines: [
        "지우: 이제 배운 것들을 어떻게 연결해?",
        "도현: 시장을 살피고 후보 종목의 근거를 확인해.",
        "서연: 관찰하고 과거 자료로 조건을 검증해.",
        "지우: 결과와 한계까지 확인하는 과정이구나!",
      ] },
  ],
};

/** 그 자리의 만화. why 번호가 소제목 수를 넘으면 마지막 소제목 뒤에 둔다 */
export function comicsAt(id: string, spot: Spot, last = false): Comic[] {
  return (COMICS[id] || []).filter((c) => c.at === spot || (last && c.at.startsWith("why:") && Number(c.at.slice(4)) > Number(spot.slice(4))));
}

export function cutsOf(c: Comic): Cut[] {
  if (!c.cuts) return [];
  if (typeof c.cuts[0] !== "number") return c.cuts as Cut[];
  const [cols, rows] = c.cuts as [number, number], w = c.w / cols, h = c.h / rows;
  return Array.from({ length: cols * rows }, (_, i) => ({ x: (i % cols) * w, y: Math.floor(i / cols) * h, w, h }));
}
