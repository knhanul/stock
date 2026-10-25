// 공통 정렬 (Web Worker용): 대상 축에 후보를 맞추고 수익률(결측 null) 반환
const kst = ts => new Date(ts * 1000 + 9 * 3600e3).toISOString().slice(0, 10);
const usDated = s => /^(IDX:|MAC:)/.test(s) || s === "RATE:US10Y";
const isLevel = s => s.startsWith("RATE:");
const ret = (s, a, b) => (a == null || b == null ? null : isLevel(s) ? b - a : a > 0 && b > 0 ? Math.log(b / a) : null);
function buildSeries(target, cands, bars, mode, K) {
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
  return { axis, series };
}
