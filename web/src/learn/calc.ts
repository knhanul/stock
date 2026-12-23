// 체험 계산(순수 함수). 모두 교육용 가상 사례의 숫자이며 실제 자료 조회에 쓰지 않는다.

export const BREADTH = { total: 100, flat: 6, max: 94, start: 38, index: 0.8 };
export function breadth(up: number) {
  const u = Math.max(0, Math.min(BREADTH.max, Math.round(up)));
  return { up: u, flat: BREADTH.flat, down: BREADTH.total - BREADTH.flat - u, pct: Math.round((u / BREADTH.total) * 100) };
}

export const VW = { low: 10_000, high: 11_000, total: 10, min: 1, max: 9, start: 1 };
export function vwap(highQty: number) {
  const h = Math.max(VW.min, Math.min(VW.max, Math.round(highQty))), l = VW.total - h;
  const value = VW.low * l + VW.high * h;
  const avg = value / VW.total;
  /** dist: 평균에 견준 마지막 거래 가격(11,000원)의 거리(%) */
  return { high: h, low: l, value, avg, dist: (VW.high / avg - 1) * 100 };
}

export const BO = { line: 10_000, base: 9_950, first: 10_050, start: 9_970, min: 9_900, max: 10_100, step: 10 };
/** 두 번 연속 초과: 첫 종가와 다음 종가가 모두 기준선보다 높다. 되돌림: 다음 종가가 기준선 아래로 내려왔다. 같은 값은 어느 쪽도 아니다. */
export function breakout(next: number) {
  return { next, diff: next - BO.line, twice: BO.first > BO.line && next > BO.line, back: next < BO.line };
}

export const SHARE = { market: 100, b: 30, c: 20, aPlusD: 50, min: 0, max: 50, step: 5, start: 40 };
/** 겹치는 종목 A(억 원). 테마 가 = A·B·C, 테마 나 = A·D. 시장 합계에는 A 를 한 번만 넣는다 */
export function themeShare(a: number) {
  const d = SHARE.aPlusD - a, ga = a + SHARE.b + SHARE.c, na = a + d, market = a + SHARE.b + SHARE.c + d;
  const gaPct = (ga / market) * 100, naPct = (na / market) * 100;
  return { a, d, ga, na, market, gaPct, naPct, sum: gaPct + naPct };
}

export const RV = { prev: [8_000, 12_000, 11_000, 9_000, 10_000], min: 0, max: 30_000, step: 1_000, start: 20_000 };
export const RV_AVG = RV.prev.reduce((x, y) => x + y, 0) / RV.prev.length;
/** 누적 상대 거래량(배) = 오늘 동시간 누적 ÷ 이전 5거래일 동시간 평균 */
export const relVolume = (today: number) => today / RV_AVG;

export const NB = { sell: 1_000, index: -0.7, min: 800, max: 1_400, step: 100, start: 1_200 };
export function netBuy(buy: number) {
  const net = buy - NB.sell;
  return { net, dir: net > 0 ? "순매수" : net < 0 ? "순매도" : "차이 없음" };
}

export const RSI = { n: 14, prev: 10_040, gain: 70, loss: 30, min: -150, max: 100, step: 10, start: 20 };
/** 첫 RSI(14회 변화의 단순 평균). at: 30 미만 0, 50 미만 1, 50 2, 70 미만 3, 70 4, 70 초과 5. 경계는 반올림 전 정수로 비교한다 */
export function firstRsi(change: number) {
  const gain = RSI.gain + Math.max(change, 0), loss = RSI.loss + Math.max(-change, 0), sum = gain + loss;
  const cmp = (line: number) => 100 * gain - line * sum;
  return { gain, loss, close: RSI.prev + change, rsi: (100 * gain) / sum, at: cmp(30) < 0 ? 0 : cmp(50) < 0 ? 1 : cmp(50) === 0 ? 2 : cmp(70) < 0 ? 3 : cmp(70) === 0 ? 4 : 5 };
}

export const ATR = { n: 14, high: 10_300, low: 10_200, prior: 1_300, min: 9_700, max: 10_500, step: 50, start: 10_000 };
/** 한 봉의 TR 과 최근 14개 TR 의 단순 평균(기존 엔진과 같은 방식). at: 이전 종가가 고저 범위보다 아래 0, 안·경계 1, 위 2 */
export function trueRange(prev: number) {
  const range = ATR.high - ATR.low, toHigh = Math.abs(ATR.high - prev), toLow = Math.abs(ATR.low - prev), tr = Math.max(range, toHigh, toLow);
  return { range, toHigh, toLow, tr, atr: (ATR.prior + tr) / ATR.n, at: prev < ATR.low ? 0 : prev <= ATR.high ? 1 : 2 };
}

export const RS = { market: -3, min: -6, max: 4, step: 1, start: -1 };
/** 시장 대비 상대강도(%p) = 종목 등락률 - 지수 등락률. at: 시장보다 낮음 0, 같음 1, 하락했지만 덜 하락 2, 보합 3, 상승 4 */
export function relStrength(stock: number) {
  return { pp: stock - RS.market, at: stock < RS.market ? 0 : stock === RS.market ? 1 : stock < 0 ? 2 : stock === 0 ? 3 : 4 };
}

export const EX = { total: 2_200, min: 0, max: 2_200, step: 100, start: 1_200 };
/** 체결강도(%) = 매수 방향 ÷ 매도 방향 × 100. 매도 방향이 0이면 계산할 수 없음(null). share 는 두 방향 합계 중 매수 방향 비중으로 다른 숫자다. at: 계산 불가 0, 매도 방향이 많음 1, 같음 2, 매수 방향이 많음 3 */
export function execStrength(buy: number) {
  const sell = EX.total - buy;
  return { sell, pct: sell > 0 ? (100 * buy) / sell : null, share: (100 * buy) / EX.total, at: sell === 0 ? 0 : buy < sell ? 1 : buy === sell ? 2 : 3 };
}

export const PB = { high: 10_250, step2: 10_000, ref: 10_000, stop: 9_840, rebound: 10_080, min: 9_700, max: 10_200, step: 10, start: 10_080 };
/** 09:25 종가의 단계. 무효(고점 대비 -4%)를 먼저 보고 그다음 3분 +0.8% 를 본다. 경계는 가격(원)으로 비교한다. at: 무효 0, 형성 중 1, 충족 2 */
export function pullback(close: number) {
  const at = close <= PB.stop ? 0 : close >= PB.rebound ? 2 : 1;
  return { drawdown: (close / PB.high - 1) * 100, change3m: (close / PB.ref - 1) * 100, at, state: ["무효", "형성 중", "충족"][at] };
}

export const FB = { line: 10_000, below: 9_950, above: 10_050, window: 10, min: 1, max: 15, step: 1, start: 7 };
/** 상향 교차(09:10) 뒤 t분째에 하향 교차. 10분째까지 포함한다. closes 는 -1분부터 t분까지의 종가만(그 뒤 봉은 만들지 않는다). at: 10분 전 0, 10분째 1, 지난 뒤 2 */
export function failedBreakout(t: number) {
  const closes = Array.from({ length: t + 2 }, (_, i) => ({ m: i - 1, c: i === 0 || i === t + 1 ? FB.below : FB.above }));
  return { time: `09:${String(10 + t).padStart(2, "0")}`, seen: t <= FB.window, closes, at: t < FB.window ? 0 : t === FB.window ? 1 : 2 };
}
