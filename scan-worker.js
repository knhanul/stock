// 선행 스캐너 계산 (Web Worker). 입력: 대상·후보 봉, 모드. 출력: 후보별 지표.
importScripts("stats.js");
const kst = ts => new Date(ts * 1000 + 9 * 3600e3).toISOString().slice(0, 10);
const usDated = s => /^(IDX:|MAC:)/.test(s) || s === "RATE:US10Y";
const isLevel = s => s.startsWith("RATE:");
const ret = (s, a, b) => (a == null || b == null ? null : isLevel(s) ? b - a : a > 0 && b > 0 ? Math.log(b / a) : null);
const Phi = z => { const t = 1 / (1 + 0.2316419 * Math.abs(z)), d = 0.3989423 * Math.exp(-z * z / 2);
  const p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274)))); return z > 0 ? 1 - p : p; };
const corrP = (r, n) => (r == null || n < 10 ? 1 : 2 * (1 - Phi(Math.abs(r) * Math.sqrt(n))));
const lagCorr = (y, x, k, a = 0, b = y.length) => { const ys = [], xs = [];
  for (let t = a; t < b; t++) { const xv = x[t - k], yv = y[t]; if (yv != null && xv != null && t - k >= a && t - k < b) { ys.push(yv); xs.push(xv); } }
  const r = S.corr(ys, xs); return { r: r.c, n: r.n }; };
function granger(y, x, p) {  // 결측 있는 행은 제외
  const Y = [], R = [], U = [];
  for (let t = p; t < y.length; t++) { if (y[t] == null) continue; const ly = [], lx = []; let ok = true;
    for (let k = 1; k <= p && ok; k++) { if (y[t - k] == null || x[t - k] == null) ok = false; else { ly.push(y[t - k]); lx.push(x[t - k]); } }
    if (!ok) continue; Y.push(y[t]); R.push([1, ...ly]); U.push([1, ...ly, ...lx]); }
  const d2 = Y.length - 2 * p - 1; if (d2 < 20) return null;
  const r = S.ols(Y, R), u = S.ols(Y, U); if (!r || !u) return null;
  const F = ((r.rss - u.rss) / p) / (u.rss / d2); return { F, p: S.fPval(F, p, d2), n: Y.length }; };
function bestLag(y, x, K, a, b, posOnly) { let best = null;
  for (let k = -K; k <= K; k++) { if (k === 0 || (posOnly && k < 0)) continue; const c = lagCorr(y, x, k, a, b);
    if (c.r != null && (!best || Math.abs(c.r) > Math.abs(best.r))) best = { k, ...c }; } return best; }

onmessage = ({ data: { target, cands, bars, mode } }) => {
  const K = mode === "1m" ? 30 : 10, GL = mode === "1m" ? [1, 2, 5, 10] : [1, 2, 3, 4, 5];
  let series = {}, axis;
  if (mode === "1d") {
    // 축 = 대상 날짜(대상이 미국 날짜면 그대로). 미국 날짜 후보는 '그 날짜 이전 마지막 값'(전일 미국 종가), 나머지는 같은 날짜만.
    const tb = bars[target] ?? []; axis = tb.map(b => kst(b[0]));
    const tUS = usDated(target);
    for (const s of [target, ...cands]) { const bb = bars[s] ?? [], keys = bb.map(b => kst(b[0])), out = [], jj = []; let j = -1;
      const prior = usDated(s) && !tUS;
      for (const k of axis) { while (j + 1 < keys.length && (prior ? keys[j + 1] < k : keys[j + 1] <= k)) j++;
        const ok = j >= 0 && (prior || keys[j] === k); out.push(ok ? bb[j][1] : null); jj.push(ok ? j : -1); }
      // 새 관측이 없는 날(미국 휴장 등으로 같은 종가가 반복)은 수익률 0이 아니라 결측
      series[s] = out.map((v, i) => (i && jj[i] >= 0 && jj[i] !== jj[i - 1] ? ret(s, out[i - 1], v) : null));
    }
  } else {
    // 분봉: 정규장(09:00~15:30)만, 하루별 분 격자. 거래 없는 분은 결측(채우지 않음), 수익률은 바로 앞 1분 봉이 있을 때만. 날 사이에는 결측 간격 삽입.
    const days = [...new Set((bars[target] ?? []).map(b => kst(b[0])))].sort();
    const grid = []; for (const d of days) { const t0 = Date.parse(d + "T00:00:00Z") / 1000;  // = 09:00 KST
      for (let m = 0; m <= 390; m++) grid.push(t0 + m * 60); for (let g = 0; g < K + 11; g++) grid.push(null); }
    axis = grid;
    for (const s of [target, ...cands]) { const m = new Map((bars[s] ?? []).map(b => [b[0], b[1]]));
      series[s] = grid.map(t => (t == null ? null : ret(s, m.get(t - 60), m.get(t)))); }
  }
  const y = series[target], n = y.length, cut = Math.floor(n * 0.7), half = Math.floor(n / 2);
  const rows = cands.map(s => { const x = series[s];
    const all = []; for (let k = -K; k <= K; k++) if (k) { const c = lagCorr(y, x, k); if (c.r != null) all.push({ k, ...c, p: corrP(c.r, c.n) }); }
    if (!all.length) return { sym: s, err: (bars[s] ?? []).length ? "공통 관측치 부족" : (mode === "1m" ? "분봉 없음 (백필 대기)" : "데이터 없음") };
    const best = all.reduce((a, b) => (Math.abs(b.r) > Math.abs(a.r) ? b : a)), lead = all.filter(c => c.k > 0).reduce((a, b) => (Math.abs(b.r) > Math.abs(a.r) ? b : a));
    const c0 = lagCorr(y, x, 0);
    const gxy = GL.map(p => ({ p, g: granger(y, x, p) })).filter(v => v.g), gyx = GL.map(p => ({ p, g: granger(x, y, p) })).filter(v => v.g);
    const minG = a => (a.length ? a.reduce((m, v) => (v.g.p < m.g.p ? v : m)) : null);
    const mxy = minG(gxy), myx = minG(gyx);
    const h1 = bestLag(y, x, K, 0, half, true), h2 = bestLag(y, x, K, half, n, true);
    const disc = bestLag(y, x, K, 0, cut, true), test = disc ? lagCorr(y, x, disc.k, cut, n) : null;
    return { sym: s, n: c0.n, r0: c0.r, best, lead, all,
      gxy: mxy && { lag: mxy.p, p: mxy.g.p, pAdj: Math.min(1, mxy.g.p * gxy.length) }, gyx: myx && { lag: myx.p, p: myx.g.p, pAdj: Math.min(1, myx.g.p * gyx.length) },
      h1, h2, disc, test: test && { ...test, p: corrP(test.r, test.n) } }; });
  // BH: 후보 × 시차(0 제외) 전체 교차상관 p값
  const ps = []; rows.forEach((r, i) => r.all?.forEach((c, j) => ps.push({ i, j, p: c.p })));
  ps.sort((a, b) => a.p - b.p); const m = ps.length; let prev = 1;
  for (let q = m - 1; q >= 0; q--) { prev = Math.min(prev, ps[q].p * m / (q + 1)); rows[ps[q].i].all[ps[q].j].q = prev; }
  for (const r of rows) { if (!r.all) continue; const f = k => r.all.find(c => c.k === k);
    r.best.q = f(r.best.k).q; r.lead.q = f(r.lead.k).q;
    const stable = r.h1 && r.h2 && Math.abs(r.h1.k - r.h2.k) <= 1 && Math.sign(r.h1.r) === Math.sign(r.h2.r);
    const oos = r.test && r.disc && r.test.r != null && Math.sign(r.test.r) === Math.sign(r.disc.r) && r.test.p < 0.05;
    // 선행 강도(휴리스틱 0~100): |선행 상관|×√n 을 z로 보고, BH·안정성·표본외로 가중
    const z = Math.abs(r.lead.r) * Math.sqrt(r.lead.n);
    r.stable = stable; r.oos = oos;
    r.score = Math.round(Math.min(100, z * 10) * (r.lead.q < 0.05 ? 1 : 0.4) * (stable ? 1 : 0.7) * (oos ? 1 : 0.6) * (r.gxy && r.gxy.pAdj < 0.05 ? 1 : 0.8));
    r.ccf = r.all.map(c => ({ k: c.k, r: c.r, q: c.q, n: c.n })); delete r.all; }
  rows.sort((a, b) => (b.score ?? -1) - (a.score ?? -1));
  // 겹쳐보기용: 같은 축의 수익률(결측 null)과 축 라벨(분봉은 날짜 사이 간격 null)
  const labels = mode === "1d" ? axis : axis.map(t => (t == null ? null : t));
  postMessage({ rows, n, labels, series, nTests: m, from: mode === "1d" ? axis[0] : null, to: mode === "1d" ? axis.at(-1) : null, days: mode === "1m" ? axis.filter(t => t).length / 391 : null });
};
