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
    easy: "관측한 종목 가운데 전일보다 오른 종목이 얼마나 되는지 센 비율입니다. 회사 크기와 상관없이 한 종목을 하나로 셉니다.",
    why: "지수가 오를 때 시장이 넓게 함께 오르는지, 일부 큰 종목이 끌어올리는지 구분하려고 봅니다.",
    hard: "관측한 종목의 범위와 보합을 다루는 방식에 따라 값이 달라집니다. 전 종목 집계와 분봉을 받은 종목만의 집계는 서로 바로 견줄 수 없습니다.",
    article: "index-and-my-stock", match: /상승 종목|adv_ratio|theme_breadth/,
  },
  vwap: {
    term: "VWAP(거래량 가중 평균 가격)",
    easy: "그날 거래대금을 거래량으로 나눈 평균 가격입니다. 많이 거래된 가격일수록 평균에 크게 반영됩니다.",
    why: "지금 가격이 그날 거래가 많이 일어난 가격대보다 위인지 아래인지 견주려고 봅니다.",
    hard: "보유자의 매수 원가가 아니고 지지선을 보장하지도 않습니다. 거래가 적은 종목은 큰 거래 한 번에도 크게 흔들립니다.",
    article: "vwap-and-volume", match: /vwap/i,
  },
  orb: {
    term: "첫 범위 돌파",
    easy: "장이 열리고 처음 몇 분 동안의 가장 높은 가격을 기준선으로 두고, 그 뒤 완성된 봉의 종가가 그 선을 넘었는지 보는 방법입니다.",
    why: "그날 처음 만들어진 가격 범위를 벗어나는 움직임과, 벗어난 뒤 유지되는지를 나누어 보려고 씁니다.",
    hard: "한 번 넘은 뒤 바로 되돌아오는 일이 흔합니다. 거래량과 유지 여부를 함께 보지 않으면 잠깐 스친 움직임과 구분하기 어렵습니다.",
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
