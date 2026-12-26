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

export const VR = { others: [70, 40, 20], returns: [-2, 3, 1, 0], min: 0, max: 120, step: 10, start: 100 };
/** 가상 4종목 안에서 A 의 거래대금 순위(동점은 종목코드가 앞선 A 가 먼저). 등락률 순위는 금액과 무관하게 따로 센다. at: 1위 0, 아니면 1 */
export function valueRank(a: number) {
  const rank = 1 + VR.others.filter((x) => x > a).length;
  return { total: a + VR.others.reduce((x, y) => x + y, 0), rank, returnRank: 1 + VR.returns.filter((x) => x > VR.returns[0]).length, at: rank === 1 ? 0 : 1 };
}

export const TV = { prev: 100, earlier: 20, recent: 100, line: 60, min: 20, max: 100, step: 4, start: 80 };
/** 다섯 종목의 최근 10분과 오늘 누적(억 원). 배수는 오늘 누적 합 ÷ 전일 동시간 누적 합이라 분포가 바뀌어도 같다. conc 는 최근 10분, cumMax 는 오늘 누적의 최대 종목 비중(%). at: 모두 같음 0, 60% 이상 1, 그 사이 2 */
export function themeConcentration(a: number) {
  const recent = [a, ...Array(4).fill((TV.recent - a) / 4)] as number[], today = recent.map((x) => x + TV.earlier), total = today.reduce((x, y) => x + y, 0);
  const conc = (Math.max(...recent) * 100) / TV.recent;
  return { recent, today, total, ratio: total / TV.prev, conc, cumMax: (Math.max(...today) * 100) / total, met: conc >= TV.line, at: a === TV.min ? 0 : conc >= TV.line ? 1 : 2 };
}

export const TB = { others: [-1, -2, -1, -1], market: -1, min: -5, max: 15, step: 1, start: 10 };
/** 유효 5종목의 평균 등락률(%)·상승 종목 비율(%)·시장 대비(%p). 0% 는 보합이며 상승으로 세지 않는다. at: 상승 없음 0, A 만 오르고 평균은 0% 이하 1, 평균도 상승 2 */
export function themeAverage(a: number) {
  const all = [a, ...TB.others], n = all.length, sum = all.reduce((x, y) => x + y, 0), count = (f: (x: number) => boolean) => all.filter(f).length;
  const up = count((x) => x > 0);
  return { all, n, avg: sum / n, up, down: count((x) => x < 0), flat: count((x) => x === 0), pct: (up / n) * 100, rel: (sum - TB.market * n) / n, at: up === 0 ? 0 : sum <= 0 ? 1 : 2 };
}

export const SM = { raw: 80, neutral: 50, minScore: 30, minCoverage: 70, minComparable: 85, min: 20, max: 100, step: 5, start: 100 };
/** 유사도 보정 점수 = 50 + (원점수 - 50) × 비교 가능 비중(분석 엔진과 같은 식). 현재 자료를 100% 로 두어 충족률과 비교 가능 비중이 같다. 비중 30% 미만은 점수를 내지 않는다(null). at: 비교 불가 0, 제한 1, 충족 2 */
export function similarScore(coverage: number) {
  const at = coverage < SM.minScore ? 0 : coverage < SM.minCoverage || coverage < SM.minComparable ? 1 : 2;
  return { score: at ? SM.neutral + ((SM.raw - SM.neutral) * coverage) / 100 : null, at, status: ["비교 불가", "비교 제한", "비교 조건 충족"][at] };
}

export const FL = { close: 10_000, end: 60, capital: 1_000_000, share: 10, bars: [{ open: 10_100, volume: 200 }, { open: 10_200, volume: 600 }, { open: 9_900, volume: 5 }, { open: 10_050, volume: 1_500 }], min: 0, max: 180, step: 15, start: 15 };
/** 09:00:00 부터 센 초 → 시각 */
export const clock = (s: number) => `09:${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
/** 신호 봉 마감 뒤 delay 초에 자료가 도착하면, 시작 시각이 그 이후인 첫 봉 시가에 한 번만 체결을 시도한다(정각 도착은 그 봉 포함). 시각은 09:00:00 부터의 초. at: 미체결 0, 부분 1, 전량 2 */
export function signalFill(delay: number) {
  const j = Math.ceil(delay / 60), { open, volume } = FL.bars[j];
  const want = Math.floor(FL.capital / open), cap = Math.floor((volume * FL.share) / 100), qty = Math.min(want, cap);
  const at = qty === 0 ? 0 : qty < want ? 1 : 2;
  return { confirm: FL.end + delay, attempt: FL.end + 60 * j, open, volume, want, cap, qty, cancel: want - qty, amount: open * qty, at, status: ["미체결", "부분 체결", "전량 체결"][at] };
}

export const WR = { wins: 8, losses: 2, gain: 10_000, fee: 1_000, small: 30, min: 10_000, max: 50_000, step: 5_000, start: 45_000 };
/** 완료 거래 10건의 승률(비용 후 순손익이 0보다 큰 비율)과 총손익. at: 총순손익 양수 0, 0원 1, 음수 2 */
export function winRate(loss: number) {
  const nets = [...Array(WR.wins).fill(WR.gain - WR.fee), ...Array(WR.losses).fill(-loss - WR.fee)] as number[], n = nets.length;
  const sum = (x: number[]) => x.reduce((a, b) => a + b, 0), net = sum(nets), cost = WR.fee * n;
  return { n, gross: net + cost, cost, net, won: sum(nets.filter((x) => x > 0)), lost: sum(nets.filter((x) => x <= 0)), pct: (nets.filter((x) => x > 0).length * 100) / n, avg: net / n, at: net > 0 ? 0 : net === 0 ? 1 : 2 };
}

export const PO = { wins: 4, losses: 6, loss: 10_000, planned: 1.5, even: 15_000, min: 5_000, max: 30_000, step: 5_000, start: 20_000 };
/** 비용 후 완료 거래 10건의 실현 손익비 = 평균 순이익 ÷ |평균 순손실|. 금액은 이미 비용 후라 다시 빼지 않는다. breakEven(%)은 이익·손실 크기를 고정했을 때 평균이 0 이 되는 이익 거래 비율. at: 순손익 음수 0, 0원 1, 양수 2 */
export function realizedPayoff(gain: number) {
  const n = PO.wins + PO.losses, net = PO.wins * gain - PO.losses * PO.loss;
  return { n, ratio: gain / PO.loss, net, avg: net / n, pct: (PO.wins * 100) / n, breakEven: (100 * PO.loss) / (gain + PO.loss), at: net < 0 ? 0 : net === 0 ? 1 : 2 };
}

export const DD = { capital: 100_000, line: 20_000, min: 0, max: 30_000, step: 5_000, start: 0 };
/** 다섯 완료 거래의 종료 시점 자산 곡선(시작점 포함)과 최대 낙폭. won 은 이전 고점과의 차이 중 최소(원), peakPct 는 시점마다 그때까지의 고점으로 나눈 낙폭의 최소(%),
    capitalPct 는 won 을 처음 투입금으로 나눈 값(가상 실험 보고서와 같은 식). from·to 는 won 이 처음 나온 고점·저점 위치 */
export function drawdownPath(recovery: number) {
  const nets = [30_000, -20_000, recovery, -20_000, 30_000 - recovery], equity = [DD.capital];
  for (const x of nets) equity.push(equity[equity.length - 1] + x);
  const peaks = equity.map((_, i) => Math.max(...equity.slice(0, i + 1))), falls = equity.map((x, i) => x - peaks[i]);
  const won = Math.min(...falls), to = falls.indexOf(won);
  return { nets, equity, peaks, won, from: equity.indexOf(peaks[to]), to, net: equity[equity.length - 1] - DD.capital, peakPct: Math.min(...falls.map((x, i) => (x * 100) / peaks[i])), capitalPct: (won * 100) / DD.capital, at: recovery < DD.line ? 0 : 1 };
}

export const OV = { names: ["A", "B", "C", "D", "E"], dev: [500, 900, 1_600, 2_300, 2_900], val: [600, 700, 300, -400, -900], trades: 40, min: 1, max: 5, step: 1, start: 5 };
/** 가상 조건(1~5)의 개발·검증 구간 거래당 평균 순손익(원)과 총 순손익(평균 × 40건). at: 개발 평균이 가장 높은 E 0, 그 밖 1 */
export function validationSplit(index: number) {
  const dev = OV.dev[index - 1], val = OV.val[index - 1];
  return { name: OV.names[index - 1], dev, val, devTotal: dev * OV.trades, valTotal: val * OV.trades, gap: dev - val, at: index === OV.max ? 0 : 1 };
}

export const LA = {
  base: 10 * 60, ends: [-1, 0, 1, 2, 3, 4], min: 0, max: 5, step: 1, start: 1,
  bars: [{ id: "b0", end: -1, avail: 0, close: 10_000 }, { id: "b1", end: 0, avail: 2, close: 9_800 }, { id: "b2", end: 1, avail: 2, close: 10_100 }, { id: "b3", end: 2, avail: 4, close: 9_900 }, { id: "b4", end: 3, avail: 4, close: 10_200 }, { id: "b5", end: 4, avail: 5, close: 10_300 }],
};
/** 10:00 에서 m 분 지난 시각 */
export const minuteAt = (m: number) => `${String(Math.floor((LA.base + m) / 60)).padStart(2, "0")}:${String((LA.base + m) % 60).padStart(2, "0")}`;
/** 기준 시각(10:00 + minute)에 이용할 수 있던 봉만 돌려준다. 이후 봉은 전체 복기(review)일 때만 future 에 담고, 모의훈련에서는 값도 개수도 돌려주지 않는다.
    at: 10:01 은 0, 10:02 는 1, 전체 복기 2, 그 밖 -1(원고 문구 없음) */
export function availableBars(minute: number, review: boolean) {
  const visible = LA.bars.filter((b) => b.avail <= minute), latest = visible.reduce((a, b) => (b.end > a.end ? b : a));
  return { visible, latest, future: review ? LA.bars.filter((b) => b.avail > minute) : [], at: review ? 2 : minute === 1 ? 0 : minute === 2 ? 1 : -1 };
}

export const SS = { a: { n: 10, wins: 6 }, b: { n: 100, wins: 60 }, base: 60, small: 30, min: 0, max: 5, step: 1, start: 0 };
/** 두 표본에서 이익 거래 k 건을 손실로 바꾼 승률(%)과 처음 대비 변화(%p). 완료 건수는 그대로. at: 0건 0, 그 밖 1 */
export function sampleFlip(k: number) {
  const one = ({ n, wins }: { n: number; wins: number }) => ({ n, wins: wins - k, losses: n - wins + k, pct: ((wins - k) * 100) / n, pp: k ? (-k * 100) / n : 0 });
  return { a: one(SS.a), b: one(SS.b), at: k === 0 ? 0 : 1 };
}

export const EM = { total: 100, a: 2_000, b: -1_000, min: 0, max: 100, step: 10, start: 70 };
/** 환경 A 건수에 따른 그룹별 순손익 합과 전체 평균(원). 0건 그룹의 관측 평균은 null. at: 한쪽이 0건 0, 그 밖 1 */
export function environmentMix(a: number) {
  const b = EM.total - a, aNet = a ? a * EM.a : 0, bNet = b ? b * EM.b : 0, net = aNet + bNet;
  return { a, b, aNet, bNet, net, avg: net / EM.total, aAvg: a ? aNet / a : null, bAvg: b ? bNet / b : null, at: a && b ? 1 : 0 };
}

export const TC = { buy: 1_000_000, sell: 1_001_000, tax: 5, min: 0, max: 5, step: 1, start: 3 };
/** 같은 체결 금액에서 가상 수수료(bp, 매수·매도 각각)만 바꾼 비용과 순손익(원, 소수 첫째 자리). 체결 가격은 이미 정해졌으므로 슬리피지를 따로 빼지 않는다. at: 순손익 양수 0, 0 이하 1 */
export function costNet(bps: number) {
  const r1 = (x: number) => Math.round(x * 10) / 10;
  const gross = TC.sell - TC.buy, buyFee = r1((TC.buy * bps) / 10_000), sellFee = r1((TC.sell * bps) / 10_000), tax = r1((TC.sell * TC.tax) / 10_000);
  const fees = r1(buyFee + sellFee + tax), net = r1(gross - fees);
  return { gross, buyFee, sellFee, commission: r1(buyFee + sellFee), tax, fees, net, at: net > 0 ? 0 : 1 };
}

export const PF = { want: 100, volumes: [150, 350, 200], price: 10_000, min: 0, max: 20, step: 5, start: 10 };
/** 봉마다 거래량 × 참여 상한(%)까지만 차례로 체결하고 체결 창이 끝나면 남은 수량을 취소한다(가상 실험과 같은 규칙, 중간 청산 없음). at: 체결 없음 0, 부분 1, 전량 2 */
export function partialFill(pct: number) {
  let left = PF.want;
  const bars = PF.volumes.map((volume) => { const cap = Math.floor((volume * pct) / 100), qty = Math.min(left, cap); left -= qty; return { volume, cap, qty, left }; });
  const filled = PF.want - left, at = filled === 0 ? 0 : left ? 1 : 2;
  return { bars, filled, cancel: left, rate: (filled * 100) / PF.want, amount: filled * PF.price, at, status: ["체결 없음", "부분 체결", "전량 체결"][at] };
}

export const IB = { qty: 100, entry: 10_000, target: 10_300, stop: 9_800, open: 10_000, high: 10_400, low: 9_600, close: 10_100, min: 0, max: 1, step: 1, start: 0 };
/** 같은 시가·고가·저가·종가를 만드는 두 가상 경로(0 고가 먼저, 1 저가 먼저)에서 먼저 닿은 기준과 그 가격의 가정 손익(원). 경로는 순번일 뿐 시각이 아니다. hit 은 기준에 닿은 위치(순번). at 은 경로와 같다 */
export function intrabarPath(index: number) {
  const up = index === 0, path = up ? [IB.open, IB.high, IB.low, IB.close] : [IB.open, IB.low, IB.high, IB.close];
  let k = 0;
  while (Math.max(path[k], path[k + 1]) < IB.target && Math.min(path[k], path[k + 1]) > IB.stop) k++;
  const first = path[k + 1] >= IB.target ? "목표" : "손절", exit = first === "목표" ? IB.target : IB.stop;
  return { path, names: up ? ["시가", "고가", "저가", "종가"] : ["시가", "저가", "고가", "종가"], first, exit, gross: (exit - IB.entry) * IB.qty, hit: k + (exit - path[k]) / (path[k + 1] - path[k]), at: index };
}

export const CA = { budget: 1_000_000, each: 800_000, aExit: 10, lag: 5, aNet: 30_000, bNet: -10_000, end: 20, min: 5, max: 15, step: 1, start: 5 };
/** A 는 0~10 봉, B 는 진입 봉부터 5봉 뒤까지(양끝 포함) 원금을 예약한다고 볼 때의 겹친 봉 수와 최대 예약액. 독립 손익 합은 늘 같고 계좌 수익률은 계산하지 않는다. at: 겹침 0, 안 겹침 1 */
export function capitalOverlap(entry: number) {
  const exit = entry + CA.lag, overlap = Math.max(0, Math.min(CA.aExit, exit) - entry + 1), peak = overlap > 0 ? CA.each * 2 : CA.each;
  return { entry, exit, overlap, peak, gap: Math.max(0, peak - CA.budget), sum: CA.aNet + CA.bNet, at: overlap > 0 ? 0 : 1 };
}

export const DS = { signals: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], end: 13, min: 1, max: 6, step: 1, start: 3 };
/** 봉마다 하나씩 나온 가상 신호를 차례로 처리한다. 직전 청산 봉 이하의 신호는 건너뛰고(미체결이 아니다), 나머지는 다음 봉에 진입해 hold 개 봉을 보유한다(가상 실험의 중복 진입 규칙과 같다). at: 한 봉 보유 0, 그 밖 1 */
export function duplicateSignals(hold: number) {
  const accepted: number[] = [], skipped: number[] = [], intervals: { signal: number; entry: number; exit: number }[] = [];
  let busy = -1;
  for (const s of DS.signals) {
    if (s <= busy) { skipped.push(s); continue; }
    busy = s + hold;
    accepted.push(s); intervals.push({ signal: s, entry: s + 1, exit: busy });
  }
  return { accepted, skipped, intervals, at: hold === 1 ? 0 : 1 };
}

export const CB = { trades: 10, capital: 1_000_000, aGross: 80_000, bGross: 100_000, aFee: 2_000, min: 1_000, max: 6_000, step: 1_000, start: 5_000 };
/** 완료 10건씩인 두 가상 실험에서 B 의 거래당 비용만 바꾼 순손익과 평균 거래 수익률(%, 계좌 수익률이 아님). diff 는 B - A. at: 비용 기준 다름 0, 같음 1 */
export function comparisonBasis(bFee: number) {
  const one = (gross: number, fee: number) => { const cost = fee * CB.trades, net = gross - cost; return { gross, fee, cost, net, pct: (net * 100) / (CB.trades * CB.capital) }; };
  const a = one(CB.aGross, CB.aFee), b = one(CB.bGross, bFee), same = bFee === CB.aFee;
  return { a, b, diff: b.net - a.net, same, at: same ? 1 : 0 };
}

export const MS = { marketBefore: 1_000, themeBefore: 100, themeNow: 120, sharePct: 10, themeGrowth: 20, min: 1_100, max: 2_100, step: 100, start: 1_500 };
/** 테마 금액은 100억에서 120억으로 고정하고 시장 전체 합계만 바꾼 점유율(%)과 변화(%p). 소수 둘째 자리. at: 늘어남 0, 그대로 1, 줄어듦 2 */
export function shareBase(marketNow: number) {
  const share = +((MS.themeNow / marketNow) * 100).toFixed(2), same = (MS.marketBefore * MS.themeNow) / MS.themeBefore;
  return { market: marketNow, growth: Math.round((marketNow / MS.marketBefore - 1) * 100), share, pp: +(share - MS.sharePct).toFixed(2), other: marketNow - MS.themeNow, at: marketNow < same ? 0 : marketNow === same ? 1 : 2 };
}

export const LD = { aBefore: 100, bBefore: 60, aRecent: 10, before: "A", min: 0, max: 70, step: 10, start: 30 };
/** 두 가상 종목의 최근 10분 1위와 누적 1위. 동률은 공동으로 둔다(실제 화면은 종목 코드 순서로 하나를 고른다). at: 원고 상태 문구 순서 */
export function leaderBase(bRecent: number) {
  const first = (a: number, b: number) => (a === b ? "공동 1위" : a > b ? "A" : "B");
  const a = LD.aBefore + LD.aRecent, b = LD.bBefore + bRecent, total = LD.aRecent + bRecent;
  return { a, b, recent: first(LD.aRecent, bRecent), cum: first(a, b), total, conc: +((Math.max(LD.aRecent, bRecent) / total) * 100).toFixed(2), at: bRecent < LD.aRecent ? 0 : bRecent === LD.aRecent ? 1 : b < a ? 2 : b === a ? 3 : 4 };
}

export const CH = {
  rankMax: 15, volMin: 2, strMin: 1, min: 0, max: 6, step: 1, start: 2,
  rows: [["10:04", 12, 2.5, 1.4], ["10:09", 10, 2, 1], ["10:14", 17, 2.8, 1.5], ["10:19", 13, null, 1.2], ["10:24", 14, 2.2, 1.1], ["10:29", 12, null, 1.5], ["10:34", 12, 2.4, 1.2]] as [string, number, number | null, number][],
};
/** 고른 봉까지만 차례로 판정한 결과(그 뒤의 행은 돌려주지 않는다). 자료가 없으면 판단 보류(null)이고, 이력은 종목 찾기와 같이 후보였다가 후보가 아니게 되면(보류 포함) '탈락'으로 남긴다. at: 후보 0, 미선정 1, 보류 2 */
export function candidateHistory(checkpoint: number) {
  let was = false, ever = false;
  return CH.rows.slice(0, checkpoint + 1).map(([time, rank, vol, str]) => {
    const conds = [{ l: "거래대금 순위", ok: rank <= CH.rankMax }, { l: "상대 거래량", ok: vol === null ? null : vol >= CH.volMin }, { l: "시장 대비 상대 강도", ok: str >= CH.strMin }];
    const candidate = conds.some((c) => c.ok === null) ? null : conds.every((c) => c.ok), now = candidate === true;
    const event = now && !was ? (ever ? "재진입" : "편입") : was && !now ? "탈락" : null;
    was = now; ever = ever || now;
    const reason = candidate === null ? `${conds.filter((c) => c.ok === null).map((c) => c.l).join(", ")} 자료 없음(판단 보류)` : candidate ? "세 조건 충족" : `${conds.filter((c) => !c.ok).map((c) => c.l).join(", ")} 기준 밖`;
    return { time, rank, vol, str, conds, candidate, status: candidate === null ? "판단 보류" : candidate ? "후보" : "미선정", event, reason, at: candidate === null ? 2 : candidate ? 0 : 1 };
  });
}

export const NR = {
  min: 0, max: 9, step: 1, start: 1,
  rows: [
    ["동시 조건: 1개 충족", "AND", [true, false, false], "미충족"], ["동시 조건: 2개 충족", "AND", [true, true, false], "미충족"], ["동시 조건: 3개 충족", "AND", [true, true, true], "충족"],
    ["동시 조건: 필수값 누락", "AND", [true, true, null], "알 수 없음"], ["순서 조건: 1단계 완료", "THEN", [true, false, false], "형성 중"], ["순서 조건: 2단계 완료", "THEN", [true, true, false], "형성 중"],
    ["순서 조건: 무효", "THEN", [true, true, false], "무효"], ["선택 조건 OR", "OR", [true, false, false], "충족"], ["단일 조건", "LEAF", [false], "미충족"], ["평가 불가", "AND", [true, true, false], "평가 불가"],
  ] as [string, "AND" | "THEN" | "OR" | "LEAF", (boolean | null)[], string][],
};
/** 관찰 목록의 근접 판정과 같은 규칙: 순서 조건은 형성 중이고 한 단계만 남았을 때, 동시 조건은 자료 누락 없이 하나만 남았을 때. 그 밖은 판정하지 않는다(left=null). 확률은 계산하지 않는다. at: 근접 0, 근접 아님 1, 판정 안 함 2 */
export function nearCase(index: number) {
  const [label, op, conds, status] = NR.rows[index];
  const no = { label, op, conds, status, applicable: false, near: false, left: null as number | null, at: 2 };
  if (status === "평가 불가" || (op !== "AND" && op !== "THEN") || conds.includes(null)) return no;
  const left = conds.filter((c) => c !== true).length, near = left === 1 && (op === "AND" || status === "형성 중");
  return { ...no, applicable: true, near, left, at: near ? 0 : 1 };
}

export const AL = { events: [[0, "충족"], [4, "무효"], [12, "충족"], [19, "무효"], [30, "충족"], [34, "무효"], [42, "충족"]] as [number, "충족" | "무효"][], min: 0, max: 40, step: 5, start: 30 };
/** 전환마다 같은 상태의 마지막 신규 기록과 비교한다. 간격이 억제 시간보다 짧으면 억제하고 마지막 기록 시각은 그대로 둔다(정확히 같으면 신규). at: 억제 없음 0, 그 밖 1 */
export function alertCooldown(cooldown: number) {
  const last: Record<string, number> = {};
  const rows = AL.events.map(([minute, state]) => {
    const prev = last[state] ?? null, suppressed = prev !== null && minute - prev < cooldown;
    if (!suppressed) last[state] = minute;
    return { minute, state, prev, suppressed };
  });
  const made = rows.filter((r) => !r.suppressed), held = rows.filter((r) => r.suppressed);
  return { rows, made, held, at: cooldown === 0 ? 0 : 1 };
}

export const QB = {
  min: 0, max: 6, step: 1, start: 3,
  rows: [["정상 수신", "정상", 70, 70, null, false], ["명시적 무체결 기록", "정상", 67, 70, "halt", false], ["분봉 구독 공백 기록", "정상", 67, 70, "subscription_gap", false], ["현재가만 더 최근", "정상", 67, 70, null, true], ["피드 전체 지연", "지연", 67, 67, null, false], ["피드 끊김", "끊김", 67, 67, null, false], ["개별 정체, 추가 근거 없음", "정상", 67, 70, null, false]] as [string, string, number, number, "halt" | "subscription_gap" | null, boolean][],
};
/** 종목 자료 상태 분류: 피드 상태를 먼저 보고, 종목 봉이 시장보다 적으면 공백 기록, 현재가 단서 순서로 나눈다. 근거가 없으면 무체결로 추정한다. 봉 수 k 의 마지막 봉은 09:00 부터 k-1 분 뒤. at: 정상 0, 무체결 1, 보류 2 */
export function quoteBar(index: number) {
  const [label, feed, symbol, market, gap, quote] = QB.rows[index], bar = (k: number) => `${String(9 + Math.floor((k - 1) / 60)).padStart(2, "0")}:${String((k - 1) % 60).padStart(2, "0")}`;
  const state = feed !== "정상" ? feed : symbol >= market ? "정상" : gap === "halt" ? "무체결" : gap === "subscription_gap" ? "수신 공백" : quote ? "분봉 늦음" : "무체결";
  const hold = state === "정상" ? "보류 사유 없음" : state === "무체결" ? "무체결 안내" : `판단 보류: 자료 ${state}`;
  return { label, feed, symbol, market, gap, quote, state, hold, symbolBar: bar(symbol), marketBar: bar(market), guess: state === "무체결" && !gap, fresh: state === "정상", at: state === "정상" ? 0 : state === "무체결" ? 1 : 2 };
}

export const SP = {
  score: 72, need: 250, min: 0, max: 8, step: 1, start: 0,
  rows: [["비교 기간 A", 260, 2, 38], ["비교 기간 B", 270, 2, 228], ["같은 비교일 수, 동점 많음", 250, 22, 28], ["소규모 비교 기간", 80, 1, 19], ["신뢰 표시 기준 직전", 200, 1, 48], ["신뢰 표시 기준 도달", 200, 1, 49], ["가상 전체 동점", 0, 300, 0], ["가상 최고점", 299, 1, 0], ["가상 최저점", 0, 1, 299]] as [string, number, number, number][],
};
/** 고정 점수의 백분위(동점은 절반)와 상위 비율(%). 비교일이 need 보다 적으면 상대 순위로 읽지 않는다(과거 유사 시장과 같은 규칙). at: 순위 보류 0, 표시 1 */
export function scoreRank(index: number) {
  const [label, below, equal, above] = SP.rows[index], n = below + equal + above, p = ((below + equal / 2) / n) * 100;
  const reliable = n >= SP.need;
  return { label, below, equal, above, n, percentile: +p.toFixed(2), top: +(100 - p).toFixed(2), reliable, at: reliable ? 1 : 0 };
}

export const SC = {
  neutral: 50, minCoverage: 70, minComparable: 85, minScore: 30, min: 0, max: 9, step: 1, start: 2,
  rows: [["모두 비교 가능", 100, 100, 80, false], ["현재 일부 누락, 과거 비교는 모두 가능", 80, 80, 80, false], ["현재·과거 일부 누락, 기준 충족", 80, 70, 80, false], ["같은 충족률, 비교 가능 비중 부족", 100, 70, 80, false], ["최소 충족률 미달", 70, 60, 80, false], ["핵심 지표 누락", 80, 70, 80, true], ["비교 범위 너무 작음", 80, 20, 80, false], ["낮은 원점수와 누락", 100, 80, 40, false], ["원점수 50, 일부 누락", 80, 70, 50, false], ["현재 지표가 전부 없음", 0, 0, null, false]] as [string, number, number, number | null, boolean][],
};
/** have = 현재 쓸 수 있는 비중, got = 과거와 함께 비교한 비중(원래 선택 100 기준 %). got 이 30 미만이면 점수가 없고(0 이 아니다), 그 밖은 원점수를 50 점 쪽으로 당긴다. at: 점수 없음 0, 비교 제한 1, 적격 2 */
export function similarCoverage(index: number) {
  const [label, have, got, raw, coreMissing] = SC.rows[index];
  if (got < SC.minScore || raw === null) return { label, have, got, comparable: null, raw: null, score: null, kind: "자료 부족·점수 없음", reasons: [] as string[], at: 0 };
  const comp = got / have, reasons = [...(got < SC.minCoverage ? ["최소 충족률 미달"] : []), ...(comp * 100 < SC.minComparable ? ["현재 지표 대비 비교 가능 비중 부족"] : []), ...(coreMissing ? ["핵심 지표 누락"] : [])];
  return { label, have, got, comparable: +(comp * 100).toFixed(2), raw, score: +(SC.neutral + (raw - SC.neutral) * Math.min(1, comp)).toFixed(2), kind: reasons.length ? "비교 제한" : "적격 비교일", reasons, at: reasons.length ? 1 : 2 };
}

export const SO = {
  phases: ["장전", "장중", "장후"], horizons: [1, 3, 5], days: ["D-1", "D", "D+1", "D+2", "D+3", "D+4", "D+5"], flat: 0.05, small: 10, min: 0, max: 8, step: 1, start: 7,
  rows: [["A", [100, 102, 103, 104, 101, 100, 98]], ["B", [100, 99, 100, 101, 104, 105, 106]], ["C", [100, 100, 102, 101, null, null, null]]] as [string, (number | null)[]][],
};
/** 장전·장중은 전일 종가, 장후는 당일 종가에서 시작해 n 거래일 뒤 종가까지의 변화(%). 끝 종가가 아직 없으면 null 이고 집계에서 뺀다. at: 빠진 사례 있음 0, 모두 있음 1 */
export function outcomeAfter(index: number) {
  const phase = Math.floor(index / 3), h = SO.horizons[index % 3], from = phase === 2 ? 1 : 0, to = from + h;
  const cases = SO.rows.map(([name, c]) => { const a = c[from], b = c[to]; return { name, a, b, pct: a && b ? (b / a - 1) * 100 : null }; });
  const v = cases.map((c) => c.pct).filter((x): x is number => x !== null).sort((a, b) => a - b), n = v.length, k = Math.floor(n / 2);
  const up = v.filter((x) => x > SO.flat).length, down = v.filter((x) => x < -SO.flat).length;
  return { phase: SO.phases[phase], h, from, to, cases, n: cases.length, valid: n, up, down, flat: n - up - down, ratio: n ? (up / n) * 100 : null, mean: n ? v.reduce((a, b) => a + b, 0) / n : null, median: n ? (n % 2 ? v[k] : (v[k - 1] + v[k]) / 2) : null, small: n < SO.small, at: n < cases.length ? 0 : 1 };
}

export const SW = { groups: ["미국 시장", "금리"], A: [90, 40], B: [50, 80], min: 0, max: 100, step: 10, start: 70 };
/** 두 그룹 점수의 가중합. 비중 합은 늘 100 이고 자료 충족률·비교 가능 비중은 100% 로 둔다. us·rate 는 그룹별 기여. at: A 높음 0, 동점 1, B 높음 2 */
export function weightRank(us: number) {
  const rate = 100 - us, one = ([a, b]: number[]) => ({ us: (a * us) / 100, rate: (b * rate) / 100, score: (a * us + b * rate) / 100 });
  const A = one(SW.A), B = one(SW.B), at = A.score > B.score ? 0 : A.score === B.score ? 1 : 2;
  return { us, rate, A, B, higher: ["A", "동점", "B"][at], at };
}

export const SG = {
  last: 22, rows: [[0, 92], [2, 88], [4, 92], [8, 80], [10, 85], [14, 75], [15, 78], [20, 70], [22, 68]] as [number, number][], maxCases: 30, drop: 10, min: 0, max: 8, step: 1, start: 4,
};
export const tday = (pos: number) => `T${String(pos).padStart(2, "0")}`;
/** 점수 높은 순(같으면 빠른 날)으로 대표를 고르고 이미 고른 대표와 gap 거래일 이내면 건너뛴다(과거 유사 시장과 같은 규칙). members 는 카드의 "비슷한 시기"에 드는 날 */
export function groupDays(gap: number) {
  const chosen: [number, number][] = [];
  for (const r of [...SG.rows].sort((a, b) => b[1] - a[1] || a[0] - b[0])) if (chosen.length < SG.maxCases && !(gap && chosen.some((c) => Math.abs(c[0] - r[0]) <= gap))) chosen.push(r);
  const near = (pos: number) => [...chosen].sort((a, b) => Math.abs(a[0] - pos) - Math.abs(b[0] - pos) || a[0] - b[0])[0];
  const reps = chosen.map((c) => {
    const members = SG.rows.filter(([p, s]) => p === c[0] || (gap > 0 && s >= c[1] - SG.drop && Math.abs(p - c[0]) <= gap && near(p) === c)).map(([p]) => p);
    return { pos: c[0], score: c[1], members, from: members[0], to: members[members.length - 1], days: members.length };
  });
  const skipped = SG.rows.map(([p]) => p).filter((p) => !reps.some((r) => r.pos === p));
  return { gap, eligible: SG.rows.length, reps, skipped, at: gap ? 1 : 0 };
}

export const SA = { fixed: [-4, -3, -2, -1, 1, 2], flat: 0.05, small: 10, min: 2, max: 12, step: 1, start: 12 };
/** 가상 사례 7개의 평균·중앙값·상승 비율(%). 보합은 사례마다 판정하며 평균이 0 인 것과 다르다. at: 평균 음수 0, 0 1, 양수 2 */
export function meanMedian(last: number) {
  const xs = [...SA.fixed, last], v = [...xs].sort((a, b) => a - b), n = v.length, k = Math.floor(n / 2), sum = v.reduce((a, b) => a + b, 0);
  const up = v.filter((x) => x > SA.flat).length, down = v.filter((x) => x < -SA.flat).length;
  return { xs, n, up, down, flat: n - up - down, ratio: (up / n) * 100, mean: sum / n, median: n % 2 ? v[k] : (v[k - 1] + v[k]) / 2, min: v[0], max: v[n - 1], small: n < SA.small, at: sum < 0 ? 0 : sum === 0 ? 1 : 2 };
}

export const FE = {
  base: 1300, min: 1200, max: 1500, step: 50, start: 1400,
  A: { usdIn: 1000, usdOut: 400, krwIn: 0, krwOut: 500_000 }, B: { usdIn: 1000, usdOut: 1200, krwIn: 900_000, krwOut: 500_000 },
};
/** 두 가상 기업의 단순 차액(원)과 기준 환율 대비 변화. 회계상 이익이 아니다. at: 기준보다 높음 0, 같음 1, 낮음 2 */
export function fxExposure(rate: number) {
  const one = (c: typeof FE.A) => { const net = c.usdIn - c.usdOut; return { net, gap: net * rate + c.krwIn - c.krwOut, change: net * (rate - FE.base) }; };
  return { rate, A: one(FE.A), B: one(FE.B), at: rate > FE.base ? 0 : rate === FE.base ? 1 : 2 };
}

export const PV = { cash: 1_000_000, years: [1, 5], min: 2, max: 10, step: 1, start: 4 };
/** 한 번 받을 금액의 현재가치(원). at: 기준 4% 보다 높음 0, 같음 1, 낮음 2 */
export function presentValue(pct: number) {
  const [pv1, pv5] = PV.years.map((y) => PV.cash / (1 + pct / 100) ** y);
  return { pct, pv1, pv5, at: pct > PV.start ? 0 : pct === PV.start ? 1 : 2 };
}

export const CO = {
  min: 360, max: 440, step: 10, start: 420,
  goods: [["WTI", "달러/배럴", 80, 88], ["금", "달러/트로이온스", 2000, 1940], ["구리", "달러/파운드", 4, null]] as [string, string, number, number | null][],
};
/** 시작값을 100 으로 놓은 종료 값. 가격이 없거나 0 이하면 null(계산하지 않음) */
export const index100 = (from: number | null, to: number | null) => (from !== null && to !== null && from > 0 && to > 0 ? (to * 100) / from : null);
/** 구리 종료 가격은 센트로 받아 달러로 계산한다. at: 구리 상승 0, 그대로 1, 하락 2 */
export function commodityIndex(cents: number) {
  const rows = CO.goods.map(([name, unit, from, fixed]) => { const to = fixed ?? cents / 100, idx = index100(from, to); return { name, unit, from, to, idx, pct: idx === null ? null : idx - 100 }; });
  return { usd: cents / 100, rows, at: cents > 400 ? 0 : cents === 400 ? 1 : 2 };
}

export const UK = {
  min: 5, max: 40, step: 1, start: 16, from: -32,
  us: [["D-2", -18, 100], ["D-1", 6, 102], ["D", 30, 99]] as [string, number, number][],
  kr: [["D-2", -32, 200], ["D-1", -8, 204], ["D", 16, 198], ["D+1", 40, 201]] as [string, number, number][],
};
/** D 00시부터 센 시간을 "D 08:00" 꼴로 */
export const dHour = (h: number) => { const d = Math.floor(h / 24); return `D${d ? (d > 0 ? `+${d}` : d) : ""} ${String(h - d * 24).padStart(2, "0")}:00`; };
/** 기준 시각까지 알려진 자료만 돌려준다(뒤의 값은 결과에 넣지 않는다). 변화율은 알려진 마지막 두 값으로, 하나뿐이면 null */
export function knownBy(hour: number) {
  const one = (s: [string, number, number][]) => {
    const seen = s.filter((r) => r[1] <= hour), last = seen[seen.length - 1] ?? null, prev = seen[seen.length - 2] ?? null;
    return { seen, day: last?.[0] ?? null, at: last?.[1] ?? null, value: last?.[2] ?? null, pct: last && prev && last[2] > 0 && prev[2] > 0 ? (last[2] / prev[2] - 1) * 100 : null };
  };
  return { hour, us: one(UK.us), kr: one(UK.kr), at: hour < 6 ? 0 : hour < 16 ? 1 : hour < 30 ? 2 : hour < 40 ? 3 : 4 };
}

export const MX = {
  need: 5, min: -2, max: 2, step: 0.5, start: -1,
  rows: [["주가지수", "%", 1, [-2, -1, 0, 1, 2]], ["원/달러", "%", 0.3, [-0.4, -0.2, 0, 0.2, 0.4]], ["국채 금리", "bp", 10, [-10, -5, 0, 5, 10]], ["금", "%", null, [-1, -0.5, 0, 0.5, 1]]] as [string, string, number | null, number[]][],
};
/** 평소(이전 변화)와 비교한 표준화 값. 표본 부족·값 없음·분산 0 이면 null(0 이 아니다). 표준편차는 표본(n-1) */
export function zScore(cur: number | null, hist: number[]) {
  const n = hist.length, mean = n ? hist.reduce((a, b) => a + b, 0) / n : null;
  const sd = mean !== null && n > 1 ? Math.sqrt(hist.reduce((a, b) => a + (b - mean) ** 2, 0) / (n - 1)) : null;
  return { mean, sd, z: cur === null || n < MX.need || mean === null || !sd || sd < 1e-9 ? null : (cur - mean) / sd };
}
/** 금만 바꾸고 나머지 세 지표는 고정한다. 지표끼리 더하지 않는다. at: 금 하락 0, 그대로 1, 상승 2 */
export function macroMix(gold: number) {
  return { rows: MX.rows.map(([name, unit, fixed, hist]) => { const cur = fixed ?? gold; return { name, unit, cur, hist, ...zScore(cur, hist) }; }), at: gold < 0 ? 0 : gold === 0 ? 1 : 2 };
}

export const NC = { min: 0, max: 25, step: 1, start: 7, from: 5, to: 10, other: 8, points: [[0, 100], [5, 100], [10, 103], [15, 103], [20, 101], [25, 104]] as [number, number][] };
/** 뉴스가 처음 공개된 시각과 가격 관측 구간(T05~T10)의 앞뒤. 어느 경우에도 원인은 확정하지 않는다. at: 앞 0, 구간 내 또는 경계 1, 뒤 2 */
export function newsTiming(t: number) {
  const price = (m: number) => NC.points.find((p) => p[0] === m)![1], a = price(NC.from), b = price(NC.to), at = t < NC.from ? 0 : t <= NC.to ? 1 : 2;
  return { t, a, b, pct: (b * 100) / a - 100, rel: ["앞", "구간 내 또는 경계", "뒤"][at], edge: t === NC.from || t === NC.to, cause: "확정할 수 없음", at };
}

/** 미리 써 둔 가상 해설과 근거(T10 기준). 실제 AI 를 부르지 않고 점수도 매기지 않는다 */
export const AV = {
  min: 0, max: 4, step: 1, start: 2, cutoff: "T10",
  cases: [
    { label: "근거 자료 없음", ai: "가상 지수가 0.8% 올랐다.", source: "제공된 가격 자료 없음", record: null, value: null,
      fact: "확인 불가", reading: "판단 보류" },
    { label: "숫자 불일치", ai: "가상 지수가 1.2% 올랐다.", source: "가상 가격 기록 확인", record: "T10 기준 +0.8%", value: 0.8,
      fact: "불일치", reading: "판단 보류" },
    { label: "수치는 맞지만 원인 미확인", ai: "정책 발표 덕분에 가상 지수가 0.8% 올랐다.", source: "가상 가격·정책 발표 기록 확인", record: "T10 기준 +0.8%; 정책 발표 기록 있음; 원인 확인 자료 없음", value: 0.8,
      fact: "가격 사실 일치", reading: "인과관계 미확인" },
    { label: "근거와 일치하는 표현", ai: "T10 기준 가상 지수는 0.8% 올랐다. 같은 시기에 정책 발표가 있었다. 시장 변화의 원인은 확인되지 않았다.", source: "가상 가격·정책 발표 기록 확인", record: "T10 기준 +0.8%; 정책 발표 기록 있음; 원인 확인 자료 없음", value: 0.8,
      fact: "표시된 사실 일치", reading: "한계를 명시" },
    { label: "기준 시각 이후 자료", ai: "해설 근거가 기준 시각 이후에 제공되었다고 가정", source: "T10 기준 가용 자료 없음", record: null, value: null,
      fact: "이 시점에서 확인 불가", reading: "판단 보류" },
  ] as { label: string; ai: string; source: string; record: string | null; value: number | null; fact: string; reading: string }[],
};

/** 다섯 기능 둘러보기. 고른 단계의 내용만 꺼내 쓴다. 다섯 번째는 앞의 가상 종목과 별개다 */
export const WF = {
  min: 1, max: 5, step: 1, start: 1, notional: 1_000_000, cost: 3000, gross: [3, -1, 1, -2],
  stages: [
    { title: "시장 살펴보기", route: "/stories", screen: "시장과 거시지표 이야기", time: "T00", candidate: null, watch: null,
      facts: ["가상 지수 +0.5%", "가상 테마 거래대금 점유율 5%→7% (+2%p)"],
      question: "무엇이 달라졌으며 기준 시각과 근거는 무엇인가?" },
    { title: "후보 발견 근거 확인", route: "/symbol", screen: "종목 찾기", time: "T10", candidate: "조건 충족", watch: null,
      facts: ["가상 종목 A 거래대금 순위 12위(조건 ≤20)", "15분 상대 거래량 1.8배(조건 ≥1.5배)", "시장 대비 +1.2%p(조건 ≥1.0%p)"],
      question: "어떤 조건이 이 가상 후보를 포함시키는가?" },
    { title: "조건과 상태 관찰", route: "/watch", screen: "실시간 관찰", time: "T15", candidate: null, watch: "가상 조건 충족",
      facts: ["가상 기법 조건: 가격 ≥100, 상대 거래량 ≥1.5배; 무효 조건: 가격 <98", "T10: 가격 99, 상대 거래량 1.8배(1개 미충족)", "T15: 가격 101, 상대 거래량 1.6배(두 조건 충족)"],
      question: "무엇이 충족되었고 어떤 조건이 무효를 만들 수 있는가?" },
    { title: "그 시점의 자료로 재생", route: "/replay", screen: "재생", time: "T20", candidate: null, watch: "가상 무효",
      facts: ["T10 가격 99 / 상대 거래량 1.8배", "T15 가격 101 / 상대 거래량 1.6배", "T20 가격 97 / 상대 거래량 1.5배 → 가상 무효 조건 성립"],
      question: "T10 또는 T15에 T20의 가격을 사용할 수 있었는가?" },
    { title: "가상 실험과 한계 확인", route: "/experiment", screen: "가상 실험", time: "별도 가상 완료 실험", candidate: null, watch: null,
      facts: ["별도 동일 명목 100만원의 가상 거래 4건, 비용 전 개별 손익률 +3%, -1%, +1%, -2%", "각 건 3000원 고정 비용 가정, 비용 후 +2.7%, -1.3%, +0.7%, -2.3%", "비용 전 평균 +0.25%; 비용 후 평균 -0.05%"],
      question: "거래 표본·비용·손실·가정이 결과를 어떻게 바꾸는가?" },
  ] as { title: string; route: string; screen: string; time: string; candidate: string | null; watch: string | null; facts: string[]; question: string }[],
};
/** 실험 단계에서만 가상 거래 4건의 비용 전후 평균(%)을 계산한다 */
export function workflowStage(stage: number) {
  const s = WF.stages[stage - 1], fee = (WF.cost / WF.notional) * 100, avg = (x: number[]) => +(x.reduce((a, b) => a + b, 0) / x.length).toFixed(4), net = WF.gross.map((g) => +(g - fee).toFixed(4));
  return { ...s, trades: stage === 5 ? { gross: WF.gross, net, grossMean: avg(WF.gross), netMean: avg(net) } : null };
}

/** 만기일과 보통 날의 마지막 30분(모두 가상). 15:20 뒤로는 주문만 모으고 15:30 에 한 가격으로 맺는다 */
export const XD = {
  start: 0, times: ["15:00", "15:05", "15:10", "15:15", "15:20", "15:30"],
  cases: [
    { label: "크게 움직인 만기일", expiry: true, p: [1000, 999, 999, 998, 997, 985] },
    { label: "평범했던 만기일", expiry: true, p: [1000, 1000, 1001, 1000, 1001, 1001] },
    { label: "크게 움직인 보통 날", expiry: false, p: [1000, 1001, 1002, 1003, 1003, 1012] },
  ],
  quiz: ["만기일이면 장 끝에 내린다", "만기일이면 장 끝에 오른다", "만기일만으로 방향을 판단할 수 없다"], answer: 2,
};
export const last30 = (p: number[]) => Math.round((p[p.length - 1] / p[0] - 1) * 1000) / 10;
