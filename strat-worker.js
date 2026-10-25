// 전략 백테스트 Web Worker (module). 서버 엔진과 같은 rules.js 사용.
import { alignBars, backtest, metrics, validateStrategy } from './rules.js';
onmessage = ({ data: { s, bars, startTs, fill, comm, tax, split, perYear } }) => {
  const v = validateStrategy(s); if (!v.ok) { postMessage({ err: v.errors.join(' / ') }); return; }
  const A = alignBars(s.target, bars, s.timeframe);
  let start = A.ts.findIndex(t => t >= startTs); if (start < 0) start = 0;
  const bt = backtest(s, A, { fill, comm, tax, startIndex: start }), N = A.axis.length;
  const cut = split ? start + Math.floor((N - start) * (1 - split)) : N;
  const m = { all: metrics(bt, A, s.target, start, N, perYear), ...(split ? { is: metrics(bt, A, s.target, start, cut, perYear), oos: metrics(bt, A, s.target, cut, N, perYear) } : {}) };
  const px = A.close[s.target], p0 = px[start], e0 = bt.equity[start] ?? 1;
  postMessage({ axis: A.axis.slice(start), ts: A.ts.slice(start), price: px.slice(start), equity: bt.equity.slice(start).map(e => (e == null ? null : (e / e0 - 1) * 100)),
    bh: px.slice(start).map(p => (p == null ? null : (p / p0 - 1) * 100)), trades: bt.trades.map(t => ({ ...t, entryIdx: t.entryIdx - start, exitIdx: t.exitIdx - start })),
    open: bt.open && { ...bt.open, entryIdx: bt.open.entryIdx - start }, pending: bt.pending, m, cutAt: split ? A.axis[cut] : null, cutIdx: cut - start,
    entryBars: bt.sig.entry.slice(start).filter(Boolean).length, exitBars: bt.sig.exit.slice(start).filter(Boolean).length });
};
