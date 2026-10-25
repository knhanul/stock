// 규칙 전략 (schema v1): 검증·정렬·신호·백테스트. 서버 엔진과 브라우저(Web Worker)가 같은 파일을 쓴다. 외부 의존성 없음.
// 주문 기능 없음: 결과는 신호/모의 손익뿐 (PAPER).
export const SCHEMA_VERSION = 1;
const SYM = /^((IDX|FX|RATE|MAC):)?[A-Z0-9@]{1,8}$/;
export const usDated = s => /^(IDX:|MAC:)/.test(s) || s === 'RATE:US10Y';
export const isLevel = s => s.startsWith('RATE:');
export const isKRStock = s => /^[0-9A-Z]{6}$/.test(s) && /\d/.test(s);
const kst = ts => new Date(ts * 1000 + 9 * 3600e3).toISOString().slice(0, 10);

// ── 스키마 ───────────────────────────────────────────
const n = (min, max, int = false) => ({ t: 'num', min, max, int });
const sym = { t: 'sym' }, opt = x => ({ ...x, optional: true });
export const ENTRY_TYPES = {
  price_ma: { sym, n: n(2, 250, true), dir: { t: 'enum', v: ['above', 'below'] }, lag: opt(n(0, 30, true)) },
  ma_order: { sym, short: n(2, 120, true), long: n(3, 250, true), lag: opt(n(0, 30, true)) },
  ma_slope: { sym, n: n(2, 250, true), k: n(1, 60, true), min: n(-100, 100), lag: opt(n(0, 30, true)) },
  ret_n: { sym, n: n(1, 250, true), op: { t: 'enum', v: ['>', '<'] }, x: n(-100, 100), lag: opt(n(0, 30, true)) },
  rs: { sym, vs: sym, n: n(1, 250, true), x: n(-100, 100), lag: opt(n(0, 30, true)) },
  corr: { sym, vs: sym, n: n(10, 250, true), min: n(-1, 1), lag: opt(n(0, 30, true)) },
};
// 봉차트 조건 (대상 종목의 OHLCV 사용, sym 없음). 매수·매도 양쪽에서 쓸 수 있다.
export const CANDLE_PATTERNS = ['bull', 'bear', 'engulf_bull', 'engulf_bear', 'hammer', 'doji', 'gap_up', 'gap_down'];
export const CANDLE_TYPES = {
  candle: { pat: { t: 'enum', v: CANDLE_PATTERNS }, lag: opt(n(0, 30, true)) },
  streak: { dir: { t: 'enum', v: ['up', 'down'] }, n: n(1, 20, true) },
  ma_cross: { n: n(2, 250, true), dir: { t: 'enum', v: ['up', 'down'] } },
  bb: { n: n(5, 250, true), k: n(0.5, 5), pos: { t: 'enum', v: ['above_upper', 'below_lower', 'cross_up_lower', 'cross_down_upper'] } },
  breakout: { n: n(2, 250, true), dir: { t: 'enum', v: ['high', 'low'] } },
  vol_spike: { n: n(2, 250, true), x: n(1, 50) },
  rsi: { n: n(2, 100, true), op: { t: 'enum', v: ['<', '>', 'cross_up', 'cross_down'] }, x: n(0, 100) },
};
Object.assign(ENTRY_TYPES, CANDLE_TYPES);
export const EXIT_TYPES = {
  zret: { sym, win: n(10, 250, true), k: n(0.5, 10), dir: { t: 'enum', v: ['down', 'up', 'abs'] } },
  voljump: { sym, short: n(2, 60, true), long: n(10, 250, true), r: n(1, 20) },
  cusum: { sym, win: n(10, 250, true), k: n(0, 5), h: n(0.5, 20), dir: { t: 'enum', v: ['down', 'up'] } },
  slope_flip: { sym, n: n(2, 250, true), to: { t: 'enum', v: ['down', 'up'] } },
  breakdown: { sym, n: n(2, 250, true) },
  spike: { sym, level: opt(n(-1e6, 1e6)), pct: opt(n(0.1, 1000)) },
  ...CANDLE_TYPES,
};
const err = (errs, path, msg) => { errs.push(`${path}: ${msg}`); };
function checkFields(spec, o, path, errs) {
  if (!o || typeof o !== 'object' || Array.isArray(o)) return err(errs, path, 'object 필요');
  for (const k of Object.keys(o)) if (k !== 'type' && !(k in spec)) err(errs, path, `알 수 없는 키 ${k}`);
  for (const [k, f] of Object.entries(spec)) {
    const v = o[k];
    if (v === undefined) { if (!f.optional) err(errs, `${path}.${k}`, '필수'); continue; }
    if (f.t === 'num') { if (typeof v !== 'number' || !Number.isFinite(v) || v < f.min || v > f.max || (f.int && !Number.isInteger(v))) err(errs, `${path}.${k}`, `${f.min}~${f.max}${f.int ? ' 정수' : ''}`); }
    else if (f.t === 'sym') { if (typeof v !== 'string' || !SYM.test(v)) err(errs, `${path}.${k}`, '종목 코드 형식'); }
    else if (f.t === 'enum') { if (!f.v.includes(v)) err(errs, `${path}.${k}`, f.v.join('|')); }
  }
}
const only = (o, keys, path, errs) => { for (const k of Object.keys(o ?? {})) if (!keys.includes(k)) err(errs, path, `알 수 없는 키 ${k}`); };
export function validateStrategy(s) {
  const errs = [];
  if (!s || typeof s !== 'object' || Array.isArray(s)) return { ok: false, errors: ['object 필요'] };
  only(s, ['v', 'name', 'target', 'timeframe', 'sizing', 'entry', 'exit', 'enabled'], '$', errs);
  if (s.v !== SCHEMA_VERSION) err(errs, '$.v', `${SCHEMA_VERSION} 이어야 함`);
  if (typeof s.name !== 'string' || !s.name.trim() || s.name.length > 60 || /[<>]/.test(s.name)) err(errs, '$.name', '1~60자, <> 불가');
  if (typeof s.target !== 'string' || !isKRStock(s.target)) err(errs, '$.target', '국내 종목 코드');
  if (!['1d', '1m'].includes(s.timeframe)) err(errs, '$.timeframe', '1d|1m');
  if (s.enabled !== undefined && typeof s.enabled !== 'boolean') err(errs, '$.enabled', 'boolean');
  const z = s.sizing; only(z, ['type', 'value'], '$.sizing', errs);
  if (!z || !['qty', 'amount'].includes(z.type) || !Number.isFinite(z.value) || z.value <= 0 || (z.type === 'qty' ? !Number.isInteger(z.value) || z.value > 1000 : z.value > 1e8)) err(errs, '$.sizing', 'qty 1~1000 정수 또는 amount ≤ 1억');
  const e = s.entry; only(e, ['op', 'groups'], '$.entry', errs);
  if (!e || !['all', 'any'].includes(e.op) || !Array.isArray(e.groups) || !e.groups.length || e.groups.length > 4) err(errs, '$.entry', 'op all|any, groups 1~4');
  else e.groups.forEach((g, gi) => { const p = `$.entry.groups[${gi}]`; only(g, ['op', 'conds'], p, errs);
    if (!['all', 'any'].includes(g?.op) || !Array.isArray(g?.conds) || !g.conds.length || g.conds.length > 8) return err(errs, p, 'op all|any, conds 1~8');
    g.conds.forEach((c, ci) => { const spec = ENTRY_TYPES[c?.type]; if (!spec) return err(errs, `${p}.conds[${ci}].type`, Object.keys(ENTRY_TYPES).join('|')); checkFields(spec, c, `${p}.conds[${ci}]`, errs);
      if (c.type === 'ma_order' && c.short >= c.long) err(errs, `${p}.conds[${ci}]`, 'short < long'); }); });
  const x = s.exit; only(x, ['op', 'confirm', 'detectors', 'safety'], '$.exit', errs);
  if (!x || !['any', 'all'].includes(x.op) || !Number.isInteger(x.confirm) || x.confirm < 1 || x.confirm > 10 || !Array.isArray(x.detectors) || x.detectors.length > 10) err(errs, '$.exit', 'op any|all, confirm 1~10, detectors ≤ 10');
  else {
    x.detectors.forEach((d, di) => { const spec = EXIT_TYPES[d?.type]; if (!spec) return err(errs, `$.exit.detectors[${di}].type`, Object.keys(EXIT_TYPES).join('|')); checkFields(spec, d, `$.exit.detectors[${di}]`, errs);
      if (d.type === 'voljump' && d.short >= d.long) err(errs, `$.exit.detectors[${di}]`, 'short < long');
      if (d.type === 'spike' && d.level === undefined && d.pct === undefined) err(errs, `$.exit.detectors[${di}]`, 'level 또는 pct'); });
    const sf = x.safety ?? {}; checkFields({ stopLoss: opt(n(0.1, 90)), takeProfit: opt(n(0.1, 1000)), trailing: opt(n(0.1, 90)), maxHold: opt(n(1, 5000, true)) }, sf, '$.exit.safety', errs);
    if (!x.detectors.length && !Object.keys(sf).length) err(errs, '$.exit', '매도 조건이 하나 이상 필요');
  }
  if (!errs.length && symbolsOf(s).length > 21) err(errs, '$', '사용 종목은 21개 이하');
  return { ok: !errs.length, errors: errs.slice(0, 20) };
}
export function symbolsOf(s) {
  const out = new Set([s.target]);
  for (const g of s.entry?.groups ?? []) for (const c of g.conds ?? []) { if (c.sym) out.add(c.sym); if (c.vs) out.add(c.vs); }
  for (const d of s.exit?.detectors ?? []) if (d.sym) out.add(d.sym);
  return [...out];
}
export function lookback(s) {  // 필요한 과거 봉 수 (지표 워밍업)
  let m = 30;
  for (const g of s.entry.groups) for (const c of g.conds) m = Math.max(m, (c.n ?? 0) + (Number.isInteger(c.k) ? c.k : 0) + (c.long ?? 0) + (c.lag ?? 0) + 2, c.type === 'rsi' ? c.n * 3 + 2 : 0);
  for (const d of s.exit.detectors) m = Math.max(m, (d.win ?? 0) + (d.long ?? 0) + (d.n ?? 0) + 3, d.type === 'rsi' ? d.n * 3 + 2 : 0);
  return m;
}

// ── 정렬 ─────────────────────────────────────────────
// bars: { sym: [[ts, close, volume, open?, high?, low?], ...] } 오래된→최신. 대상 축에 맞춰 값(직전 값 유지)과 시가.
// 일봉: 미국 날짜 시리즈는 '그 날짜 이전의 마지막 값'(직전 미국 종가), 나머지는 같은 날짜까지의 마지막 값.
export function alignBars(target, bars, timeframe) {
  const tb = bars[target] ?? [];
  const keyOf = timeframe === '1d' ? b => kst(b[0]) : b => b[0];
  const axis = tb.map(keyOf), ts = tb.map(b => b[0]);
  const close = {}, open = tb.map(b => (b[3] == null ? null : Number(b[3])));
  // 대상 종목 OHLCV (봉차트 조건용). 고가·저가가 없으면 시가·종가로 대신한다.
  const num = v => (v == null ? null : Number(v));
  const vol = tb.map(b => num(b[2]));
  const high = tb.map((b, i) => num(b[4]) ?? (open[i] == null ? num(b[1]) : Math.max(open[i], Number(b[1]))));
  const low = tb.map((b, i) => num(b[5]) ?? (open[i] == null ? num(b[1]) : Math.min(open[i], Number(b[1]))));
  for (const [s, bb] of Object.entries(bars)) {
    const keys = bb.map(keyOf), out = []; let j = -1;
    const prior = timeframe === '1d' && usDated(s) && !usDated(target);
    for (const k of axis) { while (j + 1 < keys.length && (prior ? keys[j + 1] < k : keys[j + 1] <= k)) j++;
      out.push(j >= 0 && (timeframe === '1d' || kst(bb[j][0]) === kst(ts[out.length])) ? Number(bb[j][1]) : null); }
    close[s] = out;
  }
  return { target, axis, ts, close, open, high, low, vol };
}

// ── 지표 (모두 인과적: i 시점 값은 i까지의 데이터만 사용) ──
export const smaArr = (a, p) => { const o = Array(a.length).fill(null); let s = 0, c = 0;
  for (let i = 0; i < a.length; i++) { if (a[i] == null) { s = 0; c = 0; continue; } s += a[i]; c++; if (c > p) s -= a[i - p]; if (c >= p) o[i] = s / p; } return o; };
const retArr = (s, a) => a.map((v, i) => (i && v != null && a[i - 1] != null ? (isLevel(s) ? v - a[i - 1] : a[i - 1] ? v / a[i - 1] - 1 : null) : null));
function stat(a, i0, i1) { let s = 0, q = 0, c = 0; for (let i = Math.max(0, i0); i < i1; i++) if (a[i] != null) { s += a[i]; q += a[i] * a[i]; c++; }
  if (c < 3) return null; const m = s / c; return { m, sd: Math.sqrt(Math.max(0, (q - c * m * m) / (c - 1))), c }; }
function corrWin(a, b, i0, i1) { let n = 0, sa = 0, sb = 0, saa = 0, sbb = 0, sab = 0;
  for (let i = Math.max(0, i0); i < i1; i++) if (a[i] != null && b[i] != null) { n++; sa += a[i]; sb += b[i]; saa += a[i] ** 2; sbb += b[i] ** 2; sab += a[i] * b[i]; }
  if (n < 5) return null; const va = saa - sa * sa / n, vb = sbb - sb * sb / n; return va > 0 && vb > 0 ? (sab - sa * sb / n) / Math.sqrt(va * vb) : null; }

// 차트·조건 공용 지표 (서버·브라우저 동일 코드)
export function emaArr(a, p) { const o = Array(a.length).fill(null), k = 2 / (p + 1); let e = null, c = 0, s = 0;
  for (let i = 0; i < a.length; i++) { if (a[i] == null) continue; if (e == null) { s += a[i]; c++; if (c === p) { e = s / p; o[i] = e; } } else { e = a[i] * k + e * (1 - k); o[i] = e; } } return o; }
export function bbArr(a, p, k) { const mid = smaArr(a, p), up = Array(a.length).fill(null), lo = Array(a.length).fill(null);
  for (let i = p - 1; i < a.length; i++) { if (mid[i] == null) continue; let q = 0; for (let j = i - p + 1; j <= i; j++) q += (a[j] - mid[i]) ** 2; const sd = Math.sqrt(q / p); up[i] = mid[i] + k * sd; lo[i] = mid[i] - k * sd; }
  return { mid, up, lo }; }
// Wilder RSI: 첫 p개 변화의 단순평균으로 시작, 이후 지수 평활. 결측이 나오면 다시 시작.
export function rsiArr(a, p) { const o = Array(a.length).fill(null); let g = 0, l = 0, c = 0, ag = null, al = null;
  for (let i = 1; i < a.length; i++) { if (a[i] == null || a[i - 1] == null) { g = l = c = 0; ag = al = null; continue; }
    const d = a[i] - a[i - 1], up = d > 0 ? d : 0, dn = d < 0 ? -d : 0;
    if (ag == null) { g += up; l += dn; c++; if (c === p) { ag = g / p; al = l / p; } else continue; } else { ag = (ag * (p - 1) + up) / p; al = (al * (p - 1) + dn) / p; }
    o[i] = al === 0 ? (ag === 0 ? 50 : 100) : 100 - 100 / (1 + ag / al); } return o; }
export function macdArr(a, f = 12, sl = 26, sg = 9) { const ef = emaArr(a, f), es = emaArr(a, sl), m = a.map((_, i) => (ef[i] == null || es[i] == null ? null : ef[i] - es[i]));
  const sig = emaArr(m, sg); return { macd: m, signal: sig, hist: m.map((v, i) => (v == null || sig[i] == null ? null : v - sig[i])) }; }

// 봉차트 조건 하나 → boolean|null 배열 (대상 종목 OHLCV)
export function candleSeries(c, A, target) {
  const C = A.close[target] ?? [], O = A.open, H = A.high ?? C, L = A.low ?? C, V = A.vol ?? [], N = A.axis.length, out = Array(N).fill(null);
  const ok = i => i >= 0 && C[i] != null && O[i] != null && H[i] != null && L[i] != null;
  let f;
  if (c.type === 'candle') f = i => { if (!ok(i)) return null; const o = O[i], cl = C[i], h = H[i], l = L[i], body = Math.abs(cl - o), rng = h - l;
    switch (c.pat) {
      case 'bull': return cl > o; case 'bear': return cl < o;
      case 'doji': return rng > 0 && body <= 0.1 * rng;
      case 'hammer': return rng > 0 && Math.min(o, cl) - l >= 2 * body && h - Math.max(o, cl) <= Math.max(body, 0.1 * rng) && Math.min(o, cl) - l >= 0.5 * rng;
      case 'engulf_bull': return ok(i - 1) ? C[i - 1] < O[i - 1] && cl > o && o <= C[i - 1] && cl >= O[i - 1] && body > Math.abs(C[i - 1] - O[i - 1]) : null;
      case 'engulf_bear': return ok(i - 1) ? C[i - 1] > O[i - 1] && cl < o && o >= C[i - 1] && cl <= O[i - 1] && body > Math.abs(C[i - 1] - O[i - 1]) : null;
      case 'gap_up': return ok(i - 1) ? l > H[i - 1] : null;
      case 'gap_down': return ok(i - 1) ? h < L[i - 1] : null;
    } return null; };
  else if (c.type === 'streak') f = i => { if (i - c.n + 1 < 0) return null; for (let j = i - c.n + 1; j <= i; j++) { if (!ok(j)) return null; if (c.dir === 'up' ? !(C[j] > O[j]) : !(C[j] < O[j])) return false; } return true; };
  else if (c.type === 'ma_cross') { const m = smaArr(C, c.n); f = i => (i < 1 || C[i] == null || C[i - 1] == null || m[i] == null || m[i - 1] == null ? null
      : c.dir === 'up' ? C[i - 1] <= m[i - 1] && C[i] > m[i] : C[i - 1] >= m[i - 1] && C[i] < m[i]); }
  else if (c.type === 'bb') { const b = bbArr(C, c.n, c.k); f = i => { if (C[i] == null || b.up[i] == null) return null;
      if (c.pos === 'above_upper') return C[i] > b.up[i]; if (c.pos === 'below_lower') return C[i] < b.lo[i];
      if (i < 1 || C[i - 1] == null || b.up[i - 1] == null) return null;
      return c.pos === 'cross_up_lower' ? C[i - 1] <= b.lo[i - 1] && C[i] > b.lo[i] : C[i - 1] >= b.up[i - 1] && C[i] < b.up[i]; }; }
  else if (c.type === 'breakout') f = i => { if (i < c.n || C[i] == null) return null; let x = c.dir === 'high' ? -Infinity : Infinity;
      for (let j = i - c.n; j < i; j++) { const v = c.dir === 'high' ? H[j] : L[j]; if (v == null) continue; x = c.dir === 'high' ? Math.max(x, v) : Math.min(x, v); }
      return Number.isFinite(x) ? (c.dir === 'high' ? C[i] > x : C[i] < x) : null; };
  else if (c.type === 'vol_spike') f = i => { if (i < c.n || V[i] == null) return null; let s = 0, k = 0; for (let j = i - c.n; j < i; j++) if (V[j] != null) { s += V[j]; k++; }
      return k && s > 0 ? V[i] >= c.x * (s / k) : null; };
  else if (c.type === 'rsi') { const r = rsiArr(C, c.n); f = i => { if (r[i] == null) return null;
      if (c.op === '<') return r[i] < c.x; if (c.op === '>') return r[i] > c.x; if (i < 1 || r[i - 1] == null) return null;
      return c.op === 'cross_up' ? r[i - 1] <= c.x && r[i] > c.x : r[i - 1] >= c.x && r[i] < c.x; }; }
  else return out;
  const lag = c.lag ?? 0;
  for (let i = 0; i < N; i++) out[i] = i - lag >= 0 ? f(i - lag) : null;
  return out;
}

const fmt = v => (v == null ? '—' : Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(2));
export function describe(c, names = x => x) {
  const L = c.lag ? ` (${c.lag}봉 전)` : '', S = names(c.sym);
  const PAT = { bull: '양봉', bear: '음봉', engulf_bull: '상승 장악형', engulf_bear: '하락 장악형', hammer: '망치형', doji: '도지', gap_up: '갭 상승', gap_down: '갭 하락' };
  switch (c.type) {
    case 'candle': return `봉: ${PAT[c.pat] ?? c.pat}${L}`;
    case 'streak': return `${c.dir === 'up' ? '양봉' : '음봉'} ${c.n}개 연속`;
    case 'ma_cross': return `종가가 MA${c.n} ${c.dir === 'up' ? '상향' : '하향'} 돌파`;
    case 'bb': return `볼린저(${c.n}, ${c.k}σ) ${{ above_upper: '상단 위', below_lower: '하단 아래', cross_up_lower: '하단 상향 복귀', cross_down_upper: '상단 하향 이탈' }[c.pos]}`;
    case 'breakout': return `${c.n}봉 ${c.dir === 'high' ? '최고가 돌파' : '최저가 이탈'} (고·저가 기준)`;
    case 'vol_spike': return `거래량 ≥ ${c.n}봉 평균 × ${c.x}`;
    case 'rsi': return `RSI(${c.n}) ${{ '<': '<', '>': '>', cross_up: '상향 돌파', cross_down: '하향 돌파' }[c.op]} ${c.x}`;
    case 'price_ma': return `${S} 가격 ${c.dir === 'above' ? '>' : '<'} MA${c.n}${L}`;
    case 'ma_order': return `${S} MA${c.short} > MA${c.long}${L}`;
    case 'ma_slope': return `${S} MA${c.n} ${c.k}봉 기울기 > ${c.min}%${L}`;
    case 'ret_n': return `${S} ${c.n}봉 수익률 ${c.op} ${c.x}%${L}`;
    case 'rs': return `${S} − ${names(c.vs)} ${c.n}봉 수익률 차 > ${c.x}%p${L}`;
    case 'corr': return `${S}·${names(c.vs)} ${c.n}봉 상관 ≥ ${c.min}${L}`;
    case 'zret': return `${S} 수익률 z ${c.dir === 'down' ? '< −' : c.dir === 'up' ? '> +' : '|z| > '}${c.k}σ (${c.win}봉)`;
    case 'voljump': return `${S} 변동성 급등 (${c.short}/${c.long}봉 비 > ${c.r})`;
    case 'cusum': return `${S} CUSUM ${c.dir === 'down' ? '하락' : '상승'} 변화점 (k=${c.k}, h=${c.h}, ${c.win}봉)`;
    case 'slope_flip': return `${S} MA${c.n} 기울기 ${c.to === 'down' ? '하락' : '상승'} 전환`;
    case 'breakdown': return `${S} ${c.n}봉 최저가 이탈`;
    case 'spike': return `${S} ${c.level != null ? `> ${c.level}` : ''}${c.level != null && c.pct != null ? ' 또는 ' : ''}${c.pct != null ? `1봉 ${c.pct}% 이상 변화` : ''}`;
  }
  return c.type;
}

// 진입 조건 하나 → boolean|null 배열
function entrySeries(c, A) {
  if (c.type in CANDLE_TYPES) return candleSeries(c, A, A.target);
  const a = A.close[c.sym], N = A.axis.length, out = Array(N).fill(null); if (!a) return out;
  const lag = c.lag ?? 0;
  let f;
  if (c.type === 'price_ma') { const m = smaArr(a, c.n); f = i => (a[i] == null || m[i] == null ? null : c.dir === 'above' ? a[i] > m[i] : a[i] < m[i]); }
  else if (c.type === 'ma_order') { const s = smaArr(a, c.short), l = smaArr(a, c.long); f = i => (s[i] == null || l[i] == null ? null : s[i] > l[i]); }
  else if (c.type === 'ma_slope') { const m = smaArr(a, c.n); f = i => (m[i] == null || m[i - c.k] == null || !m[i - c.k] ? null : (m[i] / m[i - c.k] - 1) * 100 > c.min); }
  else if (c.type === 'ret_n') { f = i => { const p = a[i - c.n]; if (a[i] == null || p == null) return null; const r = isLevel(c.sym) ? a[i] - p : (a[i] / p - 1) * 100; return c.op === '>' ? r > c.x : r < c.x; }; }
  else if (c.type === 'rs') { const b = A.close[c.vs]; f = i => { if (!b || a[i] == null || b[i] == null || a[i - c.n] == null || b[i - c.n] == null) return null;
      return ((a[i] / a[i - c.n]) - (b[i] / b[i - c.n])) * 100 > c.x; }; }
  else if (c.type === 'corr') { const ra = retArr(c.sym, a), rb = retArr(c.vs, A.close[c.vs] ?? []); f = i => { const r = corrWin(ra, rb, i - c.n + 1, i + 1); return r == null ? null : r >= c.min; }; }
  for (let i = 0; i < N; i++) out[i] = i - lag >= 0 ? f(i - lag) : null;
  return out;
}
// 매도 감지기 하나 → boolean 배열 (값 없음 = false)
function exitSeries(d, A) {
  if (d.type in CANDLE_TYPES) return candleSeries(d, A, A.target).map(v => v === true);
  const a = A.close[d.sym], N = A.axis.length, out = Array(N).fill(false); if (!a) return out;
  const r = retArr(d.sym, a);
  if (d.type === 'zret') for (let i = 0; i < N; i++) { const st = stat(r, i - d.win, i); if (!st || !st.sd || r[i] == null) continue; const z = (r[i] - st.m) / st.sd;
    out[i] = d.dir === 'down' ? z < -d.k : d.dir === 'up' ? z > d.k : Math.abs(z) > d.k; }
  if (d.type === 'voljump') for (let i = 0; i < N; i++) { const s = stat(r, i - d.short + 1, i + 1), l = stat(r, i - d.long + 1, i + 1); out[i] = !!(s && l && l.sd && s.sd / l.sd > d.r); }
  if (d.type === 'cusum') { let S = 0; for (let i = 0; i < N; i++) { const st = stat(r, i - d.win, i); if (!st || !st.sd || r[i] == null) continue;
      const z = (r[i] - st.m) / st.sd; S = Math.max(0, S + (d.dir === 'down' ? -z : z) - d.k); if (S > d.h) { out[i] = true; S = 0; } } }
  if (d.type === 'slope_flip') { const m = smaArr(a, d.n); for (let i = 2; i < N; i++) { if (m[i] == null || m[i - 1] == null || m[i - 2] == null) continue;
      const s1 = m[i] - m[i - 1], s0 = m[i - 1] - m[i - 2]; out[i] = d.to === 'down' ? s1 < 0 && s0 >= 0 : s1 > 0 && s0 <= 0; } }
  if (d.type === 'breakdown') for (let i = d.n; i < N; i++) { if (a[i] == null) continue; let lo = Infinity; for (let j = i - d.n; j < i; j++) if (a[j] != null) lo = Math.min(lo, a[j]); out[i] = a[i] < lo; }
  if (d.type === 'spike') for (let i = 1; i < N; i++) { if (a[i] == null) continue; const lv = d.level != null && a[i] > d.level, pc = d.pct != null && a[i - 1] ? Math.abs(a[i] / a[i - 1] - 1) * 100 >= d.pct : false; out[i] = lv || pc; }
  return out;
}

// 전체 신호 계산
export function computeSignals(s, A) {
  const N = A.axis.length;
  const conds = s.entry.groups.map(g => g.conds.map(c => entrySeries(c, A)));
  const entry = Array(N).fill(false);
  for (let i = 0; i < N; i++) {
    const gs = s.entry.groups.map((g, gi) => { const v = conds[gi].map(a => a[i] === true); return g.op === 'all' ? v.every(Boolean) : v.some(Boolean); });
    entry[i] = s.entry.op === 'all' ? gs.every(Boolean) : gs.some(Boolean);
  }
  const det = s.exit.detectors.map(d => exitSeries(d, A)), M = s.exit.confirm;
  const conf = det.map(a => a.map((_, i) => { if (i < M - 1) return false; for (let k = 0; k < M; k++) if (!a[i - k]) return false; return true; }));
  const exit = Array(N).fill(false), exitWhy = Array(N).fill(null);
  if (det.length) for (let i = 0; i < N; i++) { const v = conf.map(a => a[i]); const hit = s.exit.op === 'all' ? v.every(Boolean) : v.some(Boolean);
    if (hit) { exit[i] = true; exitWhy[i] = v.map((b, k) => (b ? k : -1)).filter(k => k >= 0); } }
  return { entry, exit, exitWhy, conds, det: conf };
}

// 백테스트: i 봉 종가에 신호 → i+1 봉 체결(종가 또는 시가). 비용: 매수 수수료, 매도 수수료+매도세.
export function backtest(s, A, { fill = 'next_close', comm = 0.00015, tax = 0.0018, startIndex = 0 } = {}) {
  const sig = computeSignals(s, A), px = A.close[s.target], N = A.axis.length, sf = s.exit.safety ?? {};
  const fillPx = i => (fill === 'next_open' && A.open[i] != null ? A.open[i] : px[i]);
  const trades = [], equity = Array(N).fill(null), pos = Array(N).fill(0);
  let eq = 1, inPos = false, entryPx = 0, peak = 0, held = 0, pending = null, units = 0, cash = 1, cur = null;
  for (let i = Math.max(1, startIndex); i < N; i++) {
    // 1) 전 봉에서 낸 주문을 이번 봉에 체결
    if (pending && px[i] != null) {
      const p = fillPx(i);
      if (pending.side === 'BUY') { units = (cash * (1 - comm)) / p; cash = 0; inPos = true; entryPx = p; peak = p; held = 0; cur = { entryAt: A.axis[i], entryIdx: i, entryPx: p, entrySignal: A.axis[i - 1] }; }
      else { cash = units * p * (1 - comm - tax); units = 0; inPos = false;
        trades.push({ ...cur, exitAt: A.axis[i], exitIdx: i, exitPx: p, reason: pending.reason, ret: p / cur.entryPx * (1 - comm - tax) * (1 - comm) - 1, bars: i - cur.entryIdx }); cur = null; }
      pending = null;
    }
    eq = cash + units * (px[i] ?? 0); equity[i] = px[i] == null ? equity[i - 1] : eq; pos[i] = inPos ? 1 : 0;
    if (px[i] == null) continue;
    // 2) 이번 봉 종가로 신호 판단
    if (!inPos) { if (sig.entry[i]) pending = { side: 'BUY' }; }
    else {
      held++; peak = Math.max(peak, px[i]);
      const r = px[i] / entryPx - 1, why = [];
      if (sf.stopLoss != null && r <= -sf.stopLoss / 100) why.push(`손절 ${sf.stopLoss}%`);
      if (sf.takeProfit != null && r >= sf.takeProfit / 100) why.push(`익절 ${sf.takeProfit}%`);
      if (sf.trailing != null && px[i] <= peak * (1 - sf.trailing / 100)) why.push(`추적손절 ${sf.trailing}%`);
      if (sf.maxHold != null && held >= sf.maxHold) why.push(`최대보유 ${sf.maxHold}봉`);
      if (sig.exit[i]) why.push(...sig.exitWhy[i].map(k => `감지:${k}`));
      if (why.length) pending = { side: 'SELL', reason: why };
    }
  }
  return { sig, trades, equity, pos, open: cur, pending };
}
// 성과 지표 (구간 [i0, i1) 기준)
export function metrics(bt, A, target, i0, i1, perYear) {
  const px = A.close[target]; let first = i0; while (first < i1 && (bt.equity[first] == null || px[first] == null)) first++;
  let last = i1 - 1; while (last > first && (bt.equity[last] == null || px[last] == null)) last--;
  if (last <= first) return null;
  const e0 = bt.equity[first], e1 = bt.equity[last], years = (last - first) / perYear;
  let pk = -Infinity, mdd = 0, bpk = -Infinity, bmdd = 0, expo = 0;
  for (let i = first; i <= last; i++) { const e = bt.equity[i]; if (e == null) continue; pk = Math.max(pk, e); mdd = Math.min(mdd, e / pk - 1);
    const b = px[i]; if (b != null) { bpk = Math.max(bpk, b); bmdd = Math.min(bmdd, b / bpk - 1); } expo += bt.pos[i]; }
  const tr = bt.trades.filter(t => t.exitIdx >= first && t.exitIdx <= last), wins = tr.filter(t => t.ret > 0).length;
  const ret = e1 / e0 - 1, bh = px[last] / px[first] - 1;
  return { from: A.axis[first], to: A.axis[last], ret, bh, cagr: years >= 0.25 ? (e1 / e0) ** (1 / years) - 1 : null, bhCagr: years >= 0.25 ? (1 + bh) ** (1 / years) - 1 : null,
    mdd, bhMdd: bmdd, trades: tr.length, winRate: tr.length ? wins / tr.length : null, exposure: expo / (last - first + 1),
    avgBars: tr.length ? tr.reduce((s, t) => s + t.bars, 0) / tr.length : null };
}
// 마지막 봉 판단 (엔진 PAPER 평가용): 백테스트를 재생해 현재 모의 포지션과 이번 봉 신호를 구한다.
export function decideLast(s, A, opts = {}) {
  const bt = backtest(s, A, opts), N = A.axis.length, i = N - 1;
  const conditions = [];
  s.entry.groups.forEach((g, gi) => g.conds.forEach((c, ci) => conditions.push({ name: `매수: ${describe(c)}`, met: bt.sig.conds[gi][ci][i] === true })));
  s.exit.detectors.forEach((d, di) => conditions.push({ name: `매도: ${describe(d)}${s.exit.confirm > 1 ? ` (${s.exit.confirm}봉 확인)` : ''}`, met: bt.sig.det[di][i] }));
  const side = bt.pending?.side ?? null;
  return { side, reason: bt.pending?.reason ?? null, inPosition: !!bt.open, date: A.axis[i], close: A.close[s.target][i], conditions,
    entryNow: bt.sig.entry[i], exitNow: bt.sig.exit[i], trades: bt.trades.length };
}
