// 조합 최적화 (Web Worker): 후보 수익률을 학습 구간에서 고른 시차로 밀어 특성으로, 대상의 다음 h봉 누적 로그수익률을 예측.
// 워크포워드(확장/롤링), 학습 구간 안에서만 시차·표준화·alpha 선택 (선행 정보 없음).
importScripts("stats.js", "align.js");
const mean = a => a.reduce((s, v) => s + v, 0) / (a.length || 1);
const sdv = (a, m = mean(a)) => Math.sqrt(a.reduce((s, v) => s + (v - m) ** 2, 0) / Math.max(1, a.length - 1)) || 1;
const Phi = z => { const t = 1 / (1 + 0.2316419 * Math.abs(z)), d = 0.3989423 * Math.exp(-z * z / 2);
  const p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274)))); return z > 0 ? 1 - p : p; };
const corr = (a, b) => S.corr(a, b).c;

function ridge(X, y, a) { const k = X[0].length, n = X.length, A = Array.from({ length: k }, (_, i) => Array.from({ length: k }, (_, j) => (i === j ? n * a : 0))), b = Array(k).fill(0);
  for (let r = 0; r < n; r++) for (let i = 0; i < k; i++) { b[i] += X[r][i] * y[r]; for (let j = 0; j < k; j++) A[i][j] += X[r][i] * X[r][j]; }
  return S.solve(A, b) ?? Array(k).fill(0); }
function lasso(X, y, a) { const n = X.length, k = X[0].length, w = Array(k).fill(0), r = [...y], sq = Array(k).fill(0);
  for (let j = 0; j < k; j++) for (let i = 0; i < n; i++) sq[j] += X[i][j] ** 2;
  for (let it = 0; it < 200; it++) { let mx = 0;
    for (let j = 0; j < k; j++) { if (!sq[j]) continue; let rho = 0; for (let i = 0; i < n; i++) rho += X[i][j] * (r[i] + X[i][j] * w[j]);
      const nw = Math.sign(rho) * Math.max(0, Math.abs(rho) / n - a) / (sq[j] / n), d = nw - w[j];
      if (d) { for (let i = 0; i < n; i++) r[i] -= X[i][j] * d; w[j] = nw; mx = Math.max(mx, Math.abs(d)); } }
    if (mx < 1e-6) break; } return w; }
const GRID = { ridge: [0.001, 0.01, 0.1, 1, 10, 100], lasso: [0.0003, 0.001, 0.003, 0.01, 0.03, 0.1, 0.3] };

// 시차 선택: 학습 행 안에서 후보별 |corr(x_{t-m}, yf_t)| 최대 m (0..M)
function pickLags(cands, series, yf, rows, M) { return cands.map(s => { const x = series[s]; let best = { m: 0, c: 0 };
  for (let m = 0; m <= M; m++) { const a = [], b = []; for (const t of rows) { const v = x[t - m]; if (v != null && yf[t] != null) { a.push(v); b.push(yf[t]); } }
    const c = a.length > 20 ? corr(a, b) : null; if (c != null && Math.abs(c) > Math.abs(best.c)) best = { m, c }; } return best; }); }
function design(cands, series, lags, rows) { return rows.map(t => cands.map((s, j) => series[s][t - lags[j].m] ?? 0)); }  // 결측 특성은 0(=평균 근처)
function fitFold(model, cands, series, yf, tr, H) {
  const lags = pickLags(cands, series, yf, tr, H.M);
  const Xr = design(cands, series, lags, tr), mu = cands.map((_, j) => mean(Xr.map(r => r[j]))), sd = cands.map((_, j) => sdv(Xr.map(r => r[j]), mu[j]));
  const Z = Xr.map(r => r.map((v, j) => (v - mu[j]) / sd[j])), yr = tr.map(t => yf[t]), ym = mean(yr), ys = sdv(yr, ym), yz = yr.map(v => (v - ym) / ys);
  // 학습 구간 안 시계열 CV (3분할: 앞 60/70/80% 학습 → 다음 10% 검증, h봉 간격 비움)
  let bestA = GRID[model][0], bestE = Infinity; const n = Z.length;
  for (const a of GRID[model]) { let e = 0;
    for (const f of [0.6, 0.7, 0.8]) { const c = Math.floor(n * f), v0 = c + H.h, v1 = Math.min(n, Math.floor(n * (f + 0.1)) + H.h);
      if (v1 - v0 < 10) continue; const w = model === "ridge" ? ridge(Z.slice(0, c), yz.slice(0, c), a) : lasso(Z.slice(0, c), yz.slice(0, c), a);
      for (let i = v0; i < v1; i++) e += (yz[i] - Z[i].reduce((s, z, j) => s + z * w[j], 0)) ** 2; }
    if (e < bestE) { bestE = e; bestA = a; } }
  const w = model === "ridge" ? ridge(Z, yz, bestA) : lasso(Z, yz, bestA);
  return { lags, mu, sd, ym, ys, w, alpha: bestA,
    predict: rows => design(cands, series, lags, rows).map(r => ym + ys * r.reduce((s, v, j) => s + ((v - mu[j]) / sd[j]) * w[j], 0)) };
}
// 지표: 방향 적중(이항 p), R²(0 예측 대비), IC, 손익 (h봉마다 리밸런싱, 비용 포함)
function evaluate(pred, act, H, cost) {
  const pairs = pred.map((p, i) => [p, act[i]]), nz = pairs.filter(([p, a]) => a !== 0 && p !== 0), hit = nz.filter(([p, a]) => Math.sign(p) === Math.sign(a)).length, n = nz.length;
  // h>1이면 예측 구간이 겹쳐 독립이 아니므로 유효 표본 n/h로 p값 계산 (보수적)
  const hr = n ? hit / n : null, ne = n / H.h, z = n ? (hr - 0.5) * ne / Math.sqrt(ne / 4) : 0;
  const sse = pairs.reduce((s, [p, a]) => s + (a - p) ** 2, 0), sst = pairs.reduce((s, [, a]) => s + a * a, 0);
  const pnl = { lf: [], ls: [], bh: [] }; let posLF = 0, posLS = 0, cLF = 0, cLS = 0, cBH = 0, trades = 0;
  // 포지션 변화 비용: 산 수량×수수료 + 판 수량×(수수료+매도세). 공매도 진입도 '판매'로 계산.
  const trade = (from, to) => Math.max(0, to - from) * cost.comm + Math.max(0, from - to) * (cost.comm + cost.tax);
  for (let i = 0; i < pairs.length; i += H.h) { const [p, a] = pairs[i], r = Math.exp(a) - 1;
    const nLF = p > 0 ? 1 : 0, nLS = p > 0 ? 1 : p < 0 ? -1 : 0;
    if (nLF !== posLF) trades++;
    cLF += nLF * r - trade(posLF, nLF); cLS += nLS * r - trade(posLS, nLS); if (!i) cBH -= cost.comm; cBH += r; if (i + H.h >= pairs.length) cBH -= cost.comm + cost.tax;
    posLF = nLF; posLS = nLS; pnl.lf.push(cLF); pnl.ls.push(cLS); pnl.bh.push(cBH); }
  return { n: pairs.length, hr, hitP: n ? 2 * (1 - Phi(Math.abs(z))) : null, r2: sst ? 1 - sse / sst : null, ic: corr(pred, act), pnl, trades,
    final: { lf: cLF, ls: cLS, bh: cBH } };
}

let MAN = null;
onmessage = ({ data }) => {
  if (data.type === "manual") { if (!MAN) return; const { w, cost } = data;
    const pred = MAN.Z.map(r => MAN.ym + MAN.ys * r.reduce((s, v, j) => s + v * w[j], 0));
    postMessage({ type: "manual", ev: evaluate(pred, MAN.y, MAN.H, cost), pred }); return; }
  const { target, cands, bars, mode, h, model, scheme, folds, cost } = data;
  const K = mode === "1m" ? 30 : 10, H = { h, M: mode === "1m" ? 30 : 10 };
  const { axis, series } = buildSeries(target, cands, bars, mode, K);
  const y = series[target], N = y.length;
  // 다음 h봉 누적 로그수익률 (t+1..t+h 모두 있어야 함)
  const yf = y.map((_, t) => { let s = 0; for (let k = 1; k <= h; k++) { const v = y[t + k]; if (v == null) return null; s += v; } return s; });
  const rows = []; for (let t = H.M; t < N; t++) if (yf[t] != null && axis[t] != null && cands.some(c => series[c][t] != null)) rows.push(t);
  if (rows.length < 80) { postMessage({ err: `사용 가능한 관측치 ${rows.length}개 — 최소 80개 필요` }); return; }
  // 워크포워드: 처음 50% 학습, 나머지를 folds개 검증 구간으로. 학습 끝과 검증 시작 사이 h봉 비움(겹침 방지).
  const start = Math.floor(rows.length * 0.5), seg = Math.floor((rows.length - start) / folds), out = { pred: [], act: [], t: [] }, ft = [], W = [];
  for (let f = 0; f < folds; f++) {
    const a = start + f * seg, b = f === folds - 1 ? rows.length : a + seg;
    const trEnd = a - h, tr = rows.slice(scheme === "rolling" ? Math.max(0, trEnd - start) : 0, trEnd), te = rows.slice(a, b);
    if (tr.length < 40 || te.length < 5) continue;
    const m = fitFold(model, cands, series, yf, tr, H), p = m.predict(te), act = te.map(t => yf[t]);
    const ev = evaluate(p, act, H, cost);
    ft.push({ f: f + 1, train: [axis[tr[0]], axis[tr.at(-1)], tr.length], test: [axis[te[0]], axis[te.at(-1)], te.length], alpha: m.alpha, hr: ev.hr, hitP: ev.hitP, r2: ev.r2, ic: ev.ic, lf: ev.final.lf, bh: ev.final.bh,
      nz: m.w.filter(v => Math.abs(v) > 1e-9).length });
    W.push(m.w.map((w, j) => ({ w, m: m.lags[j].m })));
    out.pred.push(...p); out.act.push(...act); out.t.push(...te);
  }
  if (!out.pred.length) { postMessage({ err: "검증 구간을 만들 수 없음 (관측치 부족)" }); return; }
  const ev = evaluate(out.pred, out.act, H, cost);
  const weights = cands.map((s, j) => { const ws = W.map(w => w[j].w), ms = W.map(w => w[j].m), avg = mean(ws);
    return { sym: s, avg, min: Math.min(...ws), max: Math.max(...ws), sign: ws.filter(v => Math.sign(v) === Math.sign(avg) && v !== 0).length / ws.length, lags: ms }; });
  // 수동 모드용: 전체 표본에서 시차·표준화한 특성 (인샘플)
  const full = fitFold("ridge", cands, series, yf, rows, H), Xf = design(cands, series, full.lags, rows);
  const Zf = Xf.map(r => r.map((v, j) => (v - full.mu[j]) / full.sd[j]));
  MAN = { Z: Zf, y: rows.map(t => yf[t]), ym: full.ym, ys: full.ys, H };
  postMessage({ n: rows.length, ev: { ...ev, pnl: ev.pnl }, folds: ft, weights, oos: { t: out.t.map(t => axis[t]), pred: out.pred, act: out.act },
    manual: { y: rows.map(t => yf[t]), lags: full.lags.map(l => l.m), w: full.w, ys: full.ys, ym: full.ym, t: rows.map(t => axis[t]) },
    range: [axis[rows[0]], axis[rows.at(-1)]] });
};
