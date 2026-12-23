// 투자 이야기와 화면을 잇는 등록표: 개념 설명, 조건 문구에서 개념 찾기, 홈에서 보여 줄 상황 규칙.
// 원고(articles.ts)는 이 표의 키만 고르고 이동 주소나 판정식을 직접 갖지 않는다.
import type { Context, Json } from "../api";
import { isHeld } from "../homeview";
import { PUBLISHED, type Article } from "./articles";

export type ConceptKey = "breadth" | "vwap" | "orb";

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
    article: "index-and-my-stock", match: /상승 종목|adv_ratio|theme_breadth/,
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
