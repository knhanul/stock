// 투자 이야기와 화면을 잇는 등록표: 개념 설명, 조건 문구에서 개념 찾기, 홈에서 보여 줄 상황 규칙.
// 원고(articles.ts)는 이 표의 키만 고르고 이동 주소나 판정식을 직접 갖지 않는다.
import type { Context, Json } from "../api";
import { isHeld } from "../homeview";
import { PUBLISHED, type Article } from "./articles";

export type ConceptKey = "breadth" | "vwap" | "orb" | "share" | "relvol" | "netbuy" | "rsi" | "atr" | "relstrength" | "exec" | "pullback" | "failed" | "valuerank" | "valueratio" | "themebreadth" | "similar" | "fill" | "winrate";

export interface Concept {
  term: string;
  easy: string;
  why: string;
  hard: string;
  /** 이어지는 원고 ID. 게시되지 않았으면 링크를 내지 않는다 */
  article: string;
  /** 기법 조건 문구·지표 이름에서 이 개념을 알아보는 규칙 */
  match: RegExp;
}

export const CONCEPTS: Record<ConceptKey, Concept> = {
  breadth: {
    term: "상승 종목 비율",
    easy: "상승 종목 비율은 등락률을 확인할 수 있는 관측 종목 중 전일 대비 오른 종목의 비중입니다. 보합 종목도 분모에 포함합니다.",
    why: "지수가 오를 때 상승이 많은 종목에 퍼졌는지, 일부 종목에 그쳤는지 구분하는 데 도움이 됩니다.",
    hard: "지수와 관측 종목의 범위·기준 시각이 다를 수 있습니다. 이 숫자만으로 특정 종목의 하락 이유나 향후 방향을 알 수는 없습니다.",
    article: "index-and-my-stock", match: /(?<!테마 )상승 종목|adv_ratio/,
  },
  vwap: {
    term: "VWAP(거래량 가중 평균 가격)",
    easy: "VWAP는 정해진 시작 시점부터 누적 거래대금을 누적 거래량으로 나눈 값입니다. 거래량이 많은 가격이 평균에 더 큰 영향을 줍니다.",
    why: "현재 가격이 해당 기간의 평균 거래 가격과 얼마나 떨어져 있는지 살펴볼 수 있습니다.",
    hard: "VWAP는 현재 보유자의 평균 매입 단가와 다릅니다. 가격이 평균 위나 아래에 있다는 사실만으로 이후 방향, 지지, 저항을 보장하지 않습니다.",
    article: "vwap-and-volume", match: /vwap/i,
  },
  orb: {
    term: "첫 범위 돌파",
    easy: "ORB는 장 시작 후 일정 시간(예: 첫 5분)의 최고가와 최저가로 범위를 정하고, 그 범위를 벗어나는 움직임을 관찰하는 기법입니다.",
    why: "장 초반에 형성된 가격 범위와 이후 가격의 관계를 공통 기준으로 비교할 수 있습니다.",
    hard: "구간 완성 전의 고점은 최종 기준이 아닙니다. 돌파 발생, 유지, 거래량, 무효 등 구체적 조건은 기법의 정의마다 다르며 수익을 보장하지 않습니다.",
    article: "after-first-range", match: /ORB|장 초반 범위|첫 ?\d+분|첫 범위|or_high|or_low/,
  },
  share: {
    term: "테마 거래대금 점유율",
    easy: "테마 거래대금 점유율은 같은 시각과 관측 범위에서 테마 구성 종목의 누적 거래대금을 시장 누적 거래대금으로 나눈 값입니다. 시장 합계에는 종목당 한 번만 반영합니다.",
    why: "어느 테마에 거래 활동이 집중됐는지 상대적으로 살펴볼 수 있습니다.",
    hard: "종목이 여러 테마에 속할 수 있어 테마별 점유율을 합해도 100%가 아닐 수 있습니다. 거래대금은 순매수 금액이나 자금 순유입이 아닙니다.",
    article: "theme-value-share", match: /테마 거래대금 점유/,
  },
  relvol: {
    term: "동시간 상대 거래량(누적)",
    easy: "동시간 상대 거래량(누적)은 당일 같은 시점까지의 누적 거래량을 이전 거래일 같은 시점까지의 평균 누적 거래량으로 나눈 배수입니다. 기존 엔진은 이전 5거래일을 기준으로 합니다.",
    why: "시간대에 따른 거래량 차이를 고려해 해당 종목이 평소보다 활발히 거래되는지 비교할 수 있습니다.",
    hard: "거래량 배수는 가격 방향이나 매수·매도 체결의 우위를 직접 나타내지 않습니다. 비교 표본 부족, 분봉 누락, 기준 거래량 0이면 해석할 수 없거나 주의가 필요합니다.",
    article: "relative-volume", match: /rel_volume_cum|상대 거래량\(누적\)/,
  },
  netbuy: {
    term: "투자자별 순매수",
    easy: "투자자 집단의 순매수 거래대금은 같은 기간·시장 범위에서 집단의 매수 거래대금에서 매도 거래대금을 뺀 값입니다.",
    why: "집단별 매수·매도 금액의 차이와 그 방향이 일정 기간 어떻게 변했는지 살펴볼 수 있습니다.",
    hard: "순매수는 전체 매수 규모, 순수 자금 유입액 또는 그 집단의 모든 종목 매수를 뜻하지 않습니다. 순매수만으로 지수 등락 원인이나 이후 방향을 단정할 수 없습니다.",
    article: "foreign-net-buy", match: /순매수/,
  },
  rsi: {
    term: "RSI(상대강도지수)",
    easy: "RSI는 일정 봉 간격의 종가 변화에서 상승 폭과 하락 폭을 각각 평균 내고 그 상대적 크기를 0~100 사이의 값으로 나타내는 지표입니다.",
    why: "선택한 기간과 봉 단위에서 상승 움직임과 하락 움직임 중 어느 쪽의 크기가 상대적으로 두드러졌는지 살펴볼 수 있습니다.",
    hard: "70·30은 관례적 참고 기준입니다. 높은 RSI가 곧 하락하거나 낮은 RSI가 곧 반등한다는 뜻은 아닙니다. 봉 단위·기간·초기화 방식에 따라 값이 달라집니다.",
    article: "rsi", match: /\bRSI\b/i,
  },
  atr: {
    term: "ATR(평균 실제 범위)",
    easy: "ATR은 각 봉의 실제 범위(TR)를 평균 낸 변동폭 지표입니다. TR에는 해당 봉의 고가·저가 차이와 이전 종가에서 고가 또는 저가까지의 거리도 반영합니다.",
    why: "최근 가격이 어느 정도 범위로 움직였는지 같은 종목과 시간 단위에서 수치로 비교할 수 있습니다.",
    hard: "ATR은 가격 방향, 최대 손실, 미래 변동폭을 보장하지 않습니다. 가격 단위와 봉 단위, 계산 방식이 다르면 직접 비교에 주의해야 합니다.",
    article: "atr", match: /\bATR\b/i,
  },
  relstrength: {
    term: "시장 대비 상대강도",
    easy: "이 서비스의 시장 대비 상대강도는 기준 시각까지의 종목 등락률에서 같은 시각의 시장 지수 등락률을 뺀 차이입니다. 단위는 퍼센트포인트(%p)입니다.",
    why: "종목의 등락률이 지수보다 얼마나 높거나 낮았는지 비교해 절대 방향과 시장에 대한 상대적 움직임을 구분합니다.",
    hard: "양수여도 종목 가격은 하락할 수 있습니다. 비교지수와 기준일·시각이 다르면 값의 의미가 달라집니다. RSI와 다른 지표이며 이후 수익률을 보장하지 않습니다.",
    article: "market-relative-strength", match: /rel_strength|상대강도(?!지수)/,
  },
  exec: {
    term: "체결강도",
    easy: "체결강도는 공급처가 매수 방향과 매도 방향으로 분류한 체결량의 비율입니다. 키움 기준으로 당일 누적 매수체결량을 당일 누적 매도체결량으로 나누어 100을 곱합니다.",
    why: "분류된 체결 중 매수 방향과 매도 방향의 수량이 얼마나 차이 나는지 관찰할 수 있습니다.",
    hard: "매수·매도 투자자 수, 전체 거래량 중 매수 비중, 투자자별 순매수, 향후 가격 방향과 다른 숫자입니다. 매도체결량이 0이거나 체결 분류 자료가 없으면 단순 산식을 적용할 수 없습니다.",
    article: "execution-strength", match: /체결강도|exec_strength/,
  },
  pullback: {
    term: "눌림목 반등",
    easy: "눌림목은 일반적으로 상승 흐름 중 나타나는 조정을 가리키는 말입니다. 이 서비스의 눌림목 반등 후보는 상승, 고점 대비 조정 및 거래량 감소, 이후 짧은 구간의 반등을 정해진 시간 안에 순차적으로 관찰합니다.",
    why: "같은 가격 하락이라도 앞선 상승과 후속 조건을 구분하여 현재 어느 관찰 단계인지 설명할 수 있습니다.",
    hard: "눌림목의 정의는 하나로 정해져 있지 않습니다. 조정이나 조건 충족만으로 추세 지속·수익을 보장하지 않습니다. 임계값은 서비스의 실험용 예시입니다.",
    article: "pullback-rebound", match: /눌림목|pullback_rebound/,
  },
  failed: {
    term: "고점 돌파 실패",
    easy: "이 서비스의 고점 돌파 실패 예시는 완료 봉 종가가 전일 고가를 상향 교차한 후 정해진 시간 내 다시 하향 교차한 흐름입니다.",
    why: "돌파 발생과 이후 가격 유지 실패를 별도 사건으로 관찰하고, 어느 시점에 조건이 확인됐는지 구분합니다.",
    hard: "실패 판정의 기준선, 봉 단위, 시간 조건은 기법마다 다릅니다. 창 안에 실패가 관측되지 않았다고 향후 가격 상승이나 성공을 보장하지 않습니다.",
    article: "failed-breakout", match: /돌파 실패|실패 패턴|failed_breakout/,
  },
  valuerank: {
    term: "거래대금 순위",
    easy: "거래대금은 성립한 각 거래의 가격과 수량을 곱한 금액의 합입니다. 누적 거래대금 순위는 같은 기준 시각까지의 금액을 비교한 순위입니다.",
    why: "어떤 종목에서 거래가 많이 이루어졌는지 금액 기준으로 비교할 수 있습니다. 같은 수량도 거래 가격에 따라 금액은 다릅니다.",
    hard: "거래대금은 매수와 매도 중 한 방향만의 자금 유입액이 아닙니다. 높은 순위가 높은 상승률 또는 이후 가격 상승을 뜻하지 않습니다.",
    article: "trading-value-rank", match: /거래대금 순위|거래대금 상위|value_rank/,
  },
  valueratio: {
    term: "테마 거래대금 배수(전일 동시간)",
    easy: "테마 거래대금 배수는 같은 구성 종목의 오늘 기준 시각까지 누적 거래대금을 직전 거래일의 같은 시각까지 누적 거래대금으로 나눈 값입니다.",
    why: "테마 단위에서 거래 규모가 직전 거래일에 비해 달라졌는지 비교합니다. 최근 구간의 거래 집중도와 함께 보면 합계 안의 분포도 관찰할 수 있습니다.",
    hard: "배수가 커도 일부 종목에만 거래가 몰렸을 수 있습니다. 가격 상승 여부나 미래 수익은 별개이며 비교 표본과 시간 범위에 주의합니다.",
    article: "theme-value-ratio", match: /테마 거래대금 (증가|전일)|theme_value_ratio/,
  },
  themebreadth: {
    term: "테마 상승 종목 비율",
    easy: "테마 평균 등락률은 등락률이 유효한 구성 종목의 산술평균입니다. 상승 종목 비율은 그 유효 종목 중 등락률이 0보다 큰 종목의 수를 유효 종목 수로 나눈 값입니다.",
    why: "평균이 몇 %인지와 상승이 얼마나 넓게 분포하는지는 각각 다른 정보를 제공합니다. 시장 대비 상대강도는 평균 등락률과 시장 등락률의 차이입니다.",
    hard: "평균 상승이 다수 종목 상승을 의미하지 않습니다. 등락률 미확인 종목을 0%나 하락으로 처리하지 않으며 테마의 실제 투자 수익률과도 다릅니다.",
    article: "theme-breadth", match: /테마 상승 종목|테마 동반 상승|theme_breadth/,
  },
  similar: {
    term: "시장 유사도 점수",
    easy: "과거 유사 시장의 점수는 선택된 지표의 움직임·방향·경로 같은 특징이 기준 시점과 얼마나 닮았는지 나타내는 비교 점수입니다.",
    why: "현재 상황과 닮은 과거를 찾고, 어떤 항목이 비슷했거나 달랐는지, 이후에는 어떤 다양한 움직임이 있었는지 살펴볼 수 있습니다.",
    hard: "80점은 상승 확률 80%가 아닙니다. 자료 충족률, 비교 조건, 후보 날짜 선정, 이후 성과의 유효 표본 수를 구분합니다.",
    article: "similar-market-score", match: /유사 시장|유사도/,
  },
  fill: {
    term: "신호와 가상 체결",
    easy: "신호는 일정 조건이 충족되었다는 관측 결과입니다. 가상 체결은 그 신호의 자료가 이용 가능해진 뒤, 실험이 가정한 가격과 수량으로 거래되었다고 놓는 별도 사건입니다.",
    why: "같은 신호라도 자료 도착, 체결 지연, 다음 봉 시가, 유동성 가정에 따라 실험 손익의 출발점이 달라질 수 있습니다.",
    hard: "조건 충족은 주문이나 체결이 아닙니다. 분봉은 실제 호가 대기열 및 틱 순서를 완전히 보여 주지 못합니다. 가상 실험 결과는 실제 주문 체결을 보장하지 않습니다.",
    article: "signal-vs-fill", match: /가상 체결|부분 체결|미체결/,
  },
  winrate: {
    term: "승률과 순손익",
    easy: "승률은 이익을 낸 완료 거래 수를 완료된 거래 수로 나눈 비율입니다. 확인한 가상 실험에서는 비용 후 순손익이 0보다 큰 거래만 이익 거래로 셉니다.",
    why: "승률은 이익이 발생한 빈도를 알려줍니다. 각 이익·손실 크기와 비용, 총순손익 및 표본 수를 함께 비교하면 과거 실험의 구조를 읽을 수 있습니다.",
    hard: "높은 승률은 총손익이 양수이거나 미래 수익을 낼 가능성을 보장하지 않습니다. 미체결은 완료 거래 분모에 포함하지 않으며 표본이 너무 적으면 판단을 제한합니다.",
    article: "win-rate-net-pnl", match: /승률/,
  },
};

export const conceptArticle = (k: ConceptKey): Article | null => PUBLISHED.find((a) => a.id === CONCEPTS[k].article) || null;

/** 화면에 실제로 나온 조건 문구에서 설명할 개념을 고른다 */
export function conceptsIn(text: string): ConceptKey[] {
  return (Object.keys(CONCEPTS) as ConceptKey[]).filter((k) => CONCEPTS[k].match.test(text));
}

/** 홈 맨 아래 한 줄: 서버가 판정한 상황과 정확히 맞고 자료를 믿을 수 있을 때만. 비슷한 다른 상황에 억지로 붙이지 않는다. */
export function relatedArticle(market: Json | null, ctx: Context | undefined, session: Json | null | undefined): Article | null {
  if (!market || market.status !== "ok" || !session || session.waiting || !["intraday", "post"].includes(session.phase) || isHeld(ctx)) return null;
  if (market.divergence?.flag !== "index_up_breadth_weak" || !(market.breadth?.observed > 0) || market.breadth.ratio == null || market.index?.gap) return null;
  return conceptArticle("breadth");
}
