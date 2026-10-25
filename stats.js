// 공통 통계 (브라우저 계산): OLS, F분포 p값, VAR, IRF
const S = {};
S.solve = (A, b) => { const n = b.length, M = A.map((r, i) => [...r, b[i]]);
  for (let c = 0; c < n; c++) { let p = c; for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    [M[c], M[p]] = [M[p], M[c]]; if (Math.abs(M[c][c]) < 1e-14) return null;
    for (let r = 0; r < n; r++) if (r !== c) { const f = M[r][c] / M[c][c]; for (let k = c; k <= n; k++) M[r][k] -= f * M[c][k]; } }
  return M.map((r, i) => r[n] / r[i]); };
S.ols = (Y, X) => { const k = X[0].length, XtX = Array.from({ length: k }, () => Array(k).fill(0)), Xty = Array(k).fill(0);
  for (let i = 0; i < Y.length; i++) for (let a = 0; a < k; a++) { Xty[a] += X[i][a] * Y[i]; for (let b = 0; b < k; b++) XtX[a][b] += X[i][a] * X[i][b]; }
  const beta = S.solve(XtX, Xty); if (!beta) return null;
  const resid = Y.map((y, i) => y - X[i].reduce((s, v, j) => s + v * beta[j], 0));
  return { beta, resid, rss: resid.reduce((s, e) => s + e * e, 0) }; };
S.lgamma = x => { const c = [76.18009172947146, -86.50532032941677, 24.01409824083091, -1.231739572450155, 0.1208650973866179e-2, -0.5395239384953e-5];
  let y = x, t = x + 5.5; t -= (x + 0.5) * Math.log(t); let s = 1.000000000190015; for (const v of c) s += v / ++y; return -t + Math.log(2.5066282746310005 * s / x); };
S.betacf = (a, b, x) => { let qab = a + b, qap = a + 1, qam = a - 1, c = 1, d = 1 - qab * x / qap; if (Math.abs(d) < 1e-30) d = 1e-30; d = 1 / d; let h = d;
  for (let m = 1; m <= 200; m++) { const m2 = 2 * m; let aa = m * (b - m) * x / ((qam + m2) * (a + m2));
    d = 1 + aa * d; if (Math.abs(d) < 1e-30) d = 1e-30; c = 1 + aa / c; if (Math.abs(c) < 1e-30) c = 1e-30; d = 1 / d; h *= d * c;
    aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2)); d = 1 + aa * d; if (Math.abs(d) < 1e-30) d = 1e-30; c = 1 + aa / c; if (Math.abs(c) < 1e-30) c = 1e-30; d = 1 / d;
    const del = d * c; h *= del; if (Math.abs(del - 1) < 3e-12) break; } return h; };
S.ibeta = (a, b, x) => { if (x <= 0) return 0; if (x >= 1) return 1;
  const bt = Math.exp(S.lgamma(a + b) - S.lgamma(a) - S.lgamma(b) + a * Math.log(x) + b * Math.log(1 - x));
  return x < (a + 1) / (a + b + 2) ? bt * S.betacf(a, b, x) / a : 1 - bt * S.betacf(b, a, 1 - x) / b; };
S.fPval = (F, d1, d2) => (F <= 0 ? 1 : S.ibeta(d2 / 2, d1 / 2, d2 / (d2 + d1 * F)));
S.corr = (a, b) => { const p = a.map((v, i) => [v, b[i]]).filter(([x, y]) => x != null && y != null && isFinite(x) && isFinite(y)); const n = p.length; if (n < 10) return { c: null, n };
  const ma = p.reduce((s, q) => s + q[0], 0) / n, mb = p.reduce((s, q) => s + q[1], 0) / n; let c = 0, va = 0, vb = 0;
  for (const [x, y] of p) { c += (x - ma) * (y - mb); va += (x - ma) ** 2; vb += (y - mb) ** 2; } return { c: va && vb ? c / Math.sqrt(va * vb) : null, n }; };
// y_t ~ const + y_{t-1..p} (+ x_{t-1..p}); x→y 그랜저 F검정
S.granger = (y, x, p) => { const Y = [], R = [], U = [];
  for (let t = p; t < y.length; t++) { const ly = [], lx = []; for (let k = 1; k <= p; k++) { ly.push(y[t - k]); lx.push(x[t - k]); }
    Y.push(y[t]); R.push([1, ...ly]); U.push([1, ...ly, ...lx]); }
  const r = S.ols(Y, R), u = S.ols(Y, U); if (!r || !u) return null; const n = Y.length, d2 = n - 2 * p - 1;
  const F = ((r.rss - u.rss) / p) / (u.rss / d2); return { F, p: S.fPval(F, p, d2), n }; };
// 2변수 VAR(p): data = [[x,y],...]
S.varFit = (data, p, start = p) => { const T = data.length - start, X = [], Ys = [[], []];
  for (let t = start; t < data.length; t++) { const row = [1]; for (let k = 1; k <= p; k++) row.push(...data[t - k]); X.push(row); Ys[0].push(data[t][0]); Ys[1].push(data[t][1]); }
  const f = Ys.map(Y => S.ols(Y, X)); if (f.some(v => !v)) return null;
  const E = f.map(v => v.resid), Sig = [[0, 0], [0, 0]]; for (let a = 0; a < 2; a++) for (let b = 0; b < 2; b++) Sig[a][b] = E[a].reduce((s, e, i) => s + e * E[b][i], 0) / T;
  const det = Sig[0][0] * Sig[1][1] - Sig[0][1] ** 2;
  const A = []; for (let k = 0; k < p; k++) A.push([[f[0].beta[1 + 2 * k], f[0].beta[2 + 2 * k]], [f[1].beta[1 + 2 * k], f[1].beta[2 + 2 * k]]]);
  return { p, T, aic: Math.log(det) + 2 * 4 * p / T, A, c: [f[0].beta[0], f[1].beta[0]], Sig, E }; };
S.irf = (v, H) => { const L11 = Math.sqrt(v.Sig[0][0]), L21 = v.Sig[0][1] / L11, L22 = Math.sqrt(Math.max(1e-30, v.Sig[1][1] - L21 * L21)), P = [[L11, 0], [L21, L22]];
  const Phi = [[[1, 0], [0, 1]]]; const mm = (a, b) => [[a[0][0] * b[0][0] + a[0][1] * b[1][0], a[0][0] * b[0][1] + a[0][1] * b[1][1]], [a[1][0] * b[0][0] + a[1][1] * b[1][0], a[1][0] * b[0][1] + a[1][1] * b[1][1]]];
  for (let h = 1; h <= H; h++) { let s = [[0, 0], [0, 0]]; for (let k = 1; k <= Math.min(h, v.p); k++) { const m = mm(v.A[k - 1], Phi[h - k]); s = s.map((r, i) => r.map((q, j) => q + m[i][j])); } Phi.push(s); }
  return Phi.map(F => mm(F, P)); };  // [h][반응변수][충격변수]
S.bootIrf = (data, v, H, reps = 200) => { const out = []; const n = v.E[0].length;
  for (let r = 0; r < reps; r++) { const sim = data.slice(0, v.p).map(a => [...a]);
    for (let t = 0; t < n; t++) { const i = Math.floor(Math.random() * n), e = [v.E[0][i], v.E[1][i]], val = [...v.c];
      for (let k = 1; k <= v.p; k++) { const lag = sim[sim.length - k]; for (let a = 0; a < 2; a++) val[a] += v.A[k - 1][a][0] * lag[0] + v.A[k - 1][a][1] * lag[1]; }
      sim.push([val[0] + e[0], val[1] + e[1]]); }
    const f = S.varFit(sim, v.p); if (f) out.push(S.irf(f, H)); }
  const q = (arr, pr) => { const s = [...arr].sort((a, b) => a - b); return s[Math.floor(pr * (s.length - 1))]; };
  return Array.from({ length: H + 1 }, (_, h) => [0, 1].map(i => [0, 1].map(j => { const xs = out.map(o => o[h][i][j]); return [q(xs, 0.05), q(xs, 0.95)]; }))); };
