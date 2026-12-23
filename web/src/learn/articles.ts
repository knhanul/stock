// 투자 이야기 원고. 글과 체험 유형만 담는다: 실시간 자료·이동 주소·실행 코드는 넣지 않는다(연결은 registry.ts 의 등록표가 맡는다).
// 원고 속 숫자는 모두 교육용 가상 사례다.

export type LabKind = "breadth" | "vwap" | "breakout";
export type TargetKey = "market-numbers" | "story-vwap" | "replay-training";

export interface Article {
  /** 바꾸지 않는 고유 ID(즐겨찾기·최근 기록이 이 값을 쓴다) */
  id: string;
  slug: string;
  title: string;
  topic: string;
  /** 검색어: 용어와 별칭 */
  terms: string[];
  question: string;
  talk: { who: string; text: string }[];
  why: string[];
  lab: LabKind;
  limits: string[];
  target: TargetKey;
  published: boolean;
}

export const ARTICLES: Article[] = [
  {
    id: "index-and-my-stock", slug: "index-and-my-stock", title: "지수는 올랐는데 왜 내 종목은 내렸을까?", topic: "시장 읽기",
    terms: ["상승 종목 비율", "지수", "코스피", "코스닥", "확산", "쏠림", "시가총액", "등락 종목 수", "breadth"],
    question: "뉴스에서는 시장이 올랐다고 하는데, 내가 가진 종목은 내렸습니다. 지수가 잘못된 걸까요?",
    talk: [
      { who: "하나", text: "오늘 지수가 0.8% 올랐대. 그런데 내 종목은 파란불이야." },
      { who: "두리", text: "지수는 큰 회사일수록 크게 반영돼. 큰 회사 몇 곳이 많이 오르면, 내린 종목이 더 많아도 지수는 오를 수 있어." },
      { who: "세찬", text: "그럼 지수만 보지 말고 오른 종목이 몇 개인지도 같이 세어 보자." },
    ],
    why: [
      "지수는 회사 크기를 반영한 평균이고, 상승 종목 비율은 회사 크기와 상관없이 오른 종목의 수를 센 값입니다.",
      "둘을 함께 보면 시장이 넓게 오르는지, 일부 큰 종목이 끌어올리는지 구분할 수 있습니다.",
    ],
    lab: "breadth",
    limits: [
      "비율은 '무엇을 세었는가'에 따라 달라집니다. 관측한 종목의 범위와 지수를 구성하는 종목은 서로 다를 수 있습니다.",
      "보합과 거래가 없는 종목을 어떻게 다루는지에 따라서도 값이 바뀝니다.",
      "비율이 낮다는 사실만으로 특정 종목이 왜 내렸는지는 알 수 없습니다. 종목마다 이유가 따로 있을 수 있습니다.",
    ],
    target: "market-numbers", published: true,
  },
  {
    id: "vwap-and-volume", slug: "vwap-and-volume", title: "VWAP는 왜 거래량에 따라 달라질까?", topic: "가격과 거래량",
    terms: ["VWAP", "거래량 가중 평균 가격", "평균 가격", "평균선", "거래대금", "브이왑"],
    question: "같은 가격에서 거래됐는데, 왜 평균은 가운데에 있지 않을까요?",
    talk: [
      { who: "하나", text: "10,000원과 11,000원에 거래됐으면 평균은 10,500원 아니야?" },
      { who: "두리", text: "두 가격에서 같은 양이 거래됐을 때만 그래. 10,000원에서 아홉 주, 11,000원에서 한 주가 거래됐다면 평균은 10,000원 쪽으로 끌려가." },
      { who: "세찬", text: "그래서 VWAP는 가격이 아니라 거래가 많이 일어난 자리를 따라 움직이는구나." },
    ],
    why: [
      "VWAP는 거래대금을 거래량으로 나눈 값입니다. 많이 거래된 가격일수록 평균에 크게 반영됩니다.",
      "지금 가격이 그날 거래가 많이 일어난 가격대보다 위인지 아래인지 견주어 볼 때 씁니다.",
    ],
    lab: "vwap",
    limits: [
      "VWAP는 그날 거래의 평균일 뿐, 지금 그 종목을 가진 사람들의 매수 원가가 아닙니다. 예전에 산 사람의 가격은 들어 있지 않습니다.",
      "가격이 VWAP에서 반드시 멈추거나 튀어 오르지 않습니다. 지지선이나 저항선이 되리라는 보장이 없습니다.",
      "거래가 아주 적은 종목은 한두 번의 큰 거래에도 평균이 크게 흔들립니다.",
    ],
    target: "story-vwap", published: true,
  },
  {
    id: "after-first-range", slug: "after-first-range", title: "첫 5분 고점을 넘은 뒤에는 어떻게 됐을까?", topic: "장 초반 움직임",
    terms: ["첫 범위 돌파", "ORB", "오프닝 레인지", "첫 5분 고점", "돌파", "되돌림", "장 초반 범위"],
    question: "첫 5분의 가장 높은 가격을 넘었습니다. 이제 돌파했다고 말해도 될까요?",
    talk: [
      { who: "하나", text: "첫 5분 고점이 10,000원인데 방금 10,050원으로 마감했어. 넘은 거지?" },
      { who: "두리", text: "그 봉은 넘었어. 그런데 다음 봉이 9,970원으로 마감하면 다시 아래로 돌아온 거야." },
      { who: "세찬", text: "한 번 넘었는지, 넘은 뒤에 버텼는지를 나눠서 봐야겠네." },
    ],
    why: [
      "장 초반 범위는 그날 처음으로 만들어진 기준선입니다. 많은 사람이 같은 선을 보기 때문에 넘는 순간 거래가 몰리기도 합니다.",
      "넘은 순간과 넘은 뒤의 유지를 나누어 보면, 잠깐 스친 움직임과 이어진 움직임을 구분할 수 있습니다.",
    ],
    lab: "breakout",
    limits: [
      "두 봉이 연속으로 넘었다고 해서 앞으로도 오른다는 뜻은 아닙니다. 세 번째 봉에서 되돌아올 수도 있습니다.",
      "여기서 바꿔 본 것은 조건 하나뿐입니다. 실제 기법은 거래량, 유지 시간, 무효 조건까지 함께 봅니다.",
      "거래가 적은 종목은 한 호가 차이로도 넘었다 내려왔다를 반복할 수 있습니다.",
    ],
    target: "replay-training", published: true,
  },
];

export const PUBLISHED = ARTICLES.filter((a) => a.published);
export const TOPICS = [...new Set(PUBLISHED.map((a) => a.topic))];
export const bySlug = (slug: string | undefined) => PUBLISHED.find((a) => a.slug === slug) || null;

/** 제목·용어·별칭·주제에서 찾는다. 띄어쓰기와 대소문자는 구분하지 않는다. */
export function searchArticles(q: string, topic: string): Article[] {
  const n = (s: string) => s.toLowerCase().replace(/\s+/g, "");
  const w = n(q);
  return PUBLISHED.filter((a) => (!topic || a.topic === topic) && (!w || [a.title, a.topic, ...a.terms].some((x) => n(x).includes(w))));
}
