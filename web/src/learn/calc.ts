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
