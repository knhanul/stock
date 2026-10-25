// 전략 탭 봉차트: 대상 종목 캔들·거래량·지표(MA·볼린저·RSI·MACD), 백테스트 매수/매도 화살표, 봉 클릭 시 값·조건 평가.
// 지표·조건은 서버와 같은 rules.js 함수로 계산한다. 차트 라이브러리: TradingView Lightweight Charts v4 (vendor/ 로컬).
const CD = { bars: null, tf: null, A: null, charts: [], series: {}, sel: null, sigKey: null, sig: null, ov: { ma5: true, ma20: true, ma60: false, bb: true, rsi: true, macd: false } };
const CD_COL = { ma5: "#f59e0b", ma20: "#3b82f6", ma60: "#a855f7", bb: "#64748b" };
const cdTime = (A, i) => (CD.tf === "1d" ? A.axis[i] : A.ts[i] + 9 * 3600);   // 분봉: KST 로 보이게 이동
const cdNum = v => (v == null ? "—" : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("ko-KR") : Number(v).toFixed(2));

function cdOpts(h) {
  return { height: h, layout: { background: { color: "#111827" }, textColor: "#cbd5e1", fontSize: 11 }, grid: { vertLines: { color: "#1f2937" }, horzLines: { color: "#1f2937" } },
    rightPriceScale: { borderColor: "#374151", minimumWidth: 70 }, timeScale: { borderColor: "#374151", timeVisible: CD.tf === "1m", secondsVisible: false },
    crosshair: { mode: 0 }, localization: { locale: "ko-KR" } };
}
function cdDestroy() { for (const c of CD.charts) c.remove(); CD.charts = []; CD.series = {}; }

// 대상 종목 봉만 불러오기 (백테스트 전 차트용)
async function cdLoad() {
  const s = STR.s, st = document.getElementById("cdStatus");
  const days = ST_PER[s.timeframe][STR.period] ?? Object.values(ST_PER[s.timeframe])[0], now = Math.floor(Date.now() / 1000);
  st.textContent = "봉 데이터 불러오는 중…";
  try { const r = await api(`bars?iv=${s.timeframe}&symbols=${s.target}&from=${now - (days + (s.timeframe === "1d" ? 120 : 4)) * 86400}`);
    let b = r.data[s.target]?.bars ?? [];
    if (s.timeframe === "1m") { const ks = new Set([...new Set(b.map(x => kst(x[0])))].sort().slice(-days)); b = b.filter(x => ks.has(kst(x[0]))); }
    cdSet({ [s.target]: b }, s.timeframe, null); st.textContent = `${nameOf(s.target)} · ${s.timeframe === "1d" ? "일봉" : "분봉"} ${b.length}개 · 봉을 클릭하면 값과 조건 평가가 보입니다.`;
  } catch (e) { st.textContent = `데이터 오류 (${e.message})`; }
}
// bars: 백테스트에서 쓴 전체 시리즈(비교 종목 포함) 또는 대상만. bt: 백테스트 결과(STR.last) 또는 null
function cdSet(bars, tf, bt) { CD.bars = bars; CD.tf = tf; CD.bt = bt; CD.sigKey = null; cdDraw(); }

function cdSignals() {   // 현재 규칙의 조건별 평가 (클릭 표시용, 메인 스레드: 가볍다)
  const s = stClean(STR.s), key = JSON.stringify(s);
  if (CD.sigKey === key) return CD.sig;
  CD.sigKey = key; CD.sig = STR.R.validateStrategy(s).ok && CD.s0 === s.target ? STR.R.computeSignals(s, CD.A) : null; return CD.sig;
}

function cdDraw() {
  if (!CD.bars || !window.LightweightCharts) return;
  const R = STR.R, target = Object.keys(CD.bars).includes(STR.s.target) ? STR.s.target : Object.keys(CD.bars)[0];
  CD.s0 = target;
  CD.A = R.alignBars(target, CD.bars, CD.tf);
  const A = CD.A, C = A.close[target], N = A.axis.length;
  let i0 = 0; if (CD.bt) { const t0 = CD.bt.ts[0]; i0 = Math.max(0, A.ts.findIndex(t => t >= t0)); } else if (CD.tf === "1d") i0 = Math.max(0, N - (ST_PER["1d"][STR.period] ?? 1096) * 252 / 365 | 0);
  CD.i0 = i0;
  cdDestroy();
  const LC = window.LightweightCharts, box = document.getElementById("cdMain");
  const main = LC.createChart(box, { ...cdOpts(380), width: box.clientWidth }); CD.charts.push(main);
  const cs = main.addCandlestickSeries({ upColor: "#ef4444", downColor: "#3b82f6", borderVisible: false, wickUpColor: "#ef4444", wickDownColor: "#3b82f6", priceFormat: { type: "price", precision: 0, minMove: 1 } });  // 국내 관례: 상승 빨강
  const rows = []; for (let i = i0; i < N; i++) if (C[i] != null && A.open[i] != null) rows.push({ time: cdTime(A, i), open: A.open[i], high: A.high[i], low: A.low[i], close: C[i] });
  cs.setData(rows); CD.series.candle = cs;
  const vs = main.addHistogramSeries({ priceScaleId: "vol", priceFormat: { type: "volume" } });
  main.priceScale("vol").applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
  vs.setData(rows.map((r, k) => { const i = i0 + k; return { time: r.time, value: A.vol[i] ?? 0, color: C[i] >= A.open[i] ? "rgba(239,68,68,.45)" : "rgba(59,130,246,.45)" }; }));
  const line = (arr, color, w = 1, style = 0) => { const s = main.addLineSeries({ color, lineWidth: w, lineStyle: style, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
    s.setData(arr.map((v, i) => [i, v]).filter(([i, v]) => i >= i0 && v != null).map(([i, v]) => ({ time: cdTime(A, i), value: v }))); return s; };
  CD.ind = { ma5: R.smaArr(C, 5), ma20: R.smaArr(C, 20), ma60: R.smaArr(C, 60), bb: R.bbArr(C, 20, 2), rsi: R.rsiArr(C, 14), macd: R.macdArr(C) };
  for (const k of ["ma5", "ma20", "ma60"]) if (CD.ov[k]) line(CD.ind[k], CD_COL[k], 1.5);
  if (CD.ov.bb) { line(CD.ind.bb.up, CD_COL.bb, 1, 2); line(CD.ind.bb.mid, CD_COL.bb, 1, 1); line(CD.ind.bb.lo, CD_COL.bb, 1, 2); }
  // 백테스트 체결 화살표 (신호 다음 봉 체결 지점)
  if (CD.bt) {
    const d = CD.bt, mk = [], t = j => (CD.tf === "1d" ? d.axis[j] : d.ts[j] + 9 * 3600);
    for (const x of d.trades) { mk.push({ time: t(x.entryIdx), position: "belowBar", color: "#22c55e", shape: "arrowUp", text: "매수" });
      mk.push({ time: t(x.exitIdx), position: "aboveBar", color: "#f97316", shape: "arrowDown", text: `${x.ret >= 0 ? "+" : ""}${(x.ret * 100).toFixed(1)}%` }); }
    if (d.open) mk.push({ time: t(d.open.entryIdx), position: "belowBar", color: "#facc15", shape: "arrowUp", text: "매수(보유중)" });
    mk.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0)); cs.setMarkers(mk);
  }
  const sub = (id, on, h, fill) => { const el = document.getElementById(id); el.classList.toggle("hidden", !on); if (!on) return null;
    el.innerHTML = ""; const c = LC.createChart(el, { ...cdOpts(h), width: el.clientWidth }); CD.charts.push(c); fill(c); return c; };
  const pts = arr => arr.map((v, i) => [i, v]).filter(([i, v]) => i >= i0 && v != null).map(([i, v]) => ({ time: cdTime(A, i), value: v }));
  sub("cdRsi", CD.ov.rsi, 110, c => { const s = c.addLineSeries({ color: "#eab308", lineWidth: 1.5, priceLineVisible: false }); s.setData(pts(CD.ind.rsi));
    for (const lv of [30, 70]) s.createPriceLine({ price: lv, color: "#6b7280", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "" }); });
  sub("cdMacd", CD.ov.macd, 120, c => { c.addHistogramSeries({ priceLineVisible: false }).setData(pts(CD.ind.macd.hist).map(p => ({ ...p, color: p.value >= 0 ? "rgba(239,68,68,.6)" : "rgba(59,130,246,.6)" })));
    c.addLineSeries({ color: "#f8fafc", lineWidth: 1, priceLineVisible: false }).setData(pts(CD.ind.macd.macd)); c.addLineSeries({ color: "#f59e0b", lineWidth: 1, priceLineVisible: false }).setData(pts(CD.ind.macd.signal)); });
  // 시간축 동기화
  let lock = false;
  for (const c of CD.charts) c.timeScale().subscribeVisibleLogicalRangeChange(r => { if (lock || !r) return; lock = true; for (const o of CD.charts) if (o !== c) o.timeScale().setVisibleLogicalRange(r); lock = false; });
  main.timeScale().fitContent();
  for (const c of CD.charts) c.subscribeClick(p => { if (p.time != null) cdInspect(p.time); });
  if (CD.sel != null) cdInspect(CD.sel); else cdInspect(cdTime(A, N - 1));
  document.getElementById("cdLegend").innerHTML = ["ma5", "ma20", "ma60"].filter(k => CD.ov[k]).map(k => `<span style="color:${CD_COL[k]}">━ MA${k.slice(2)}</span>`).join(" ") + (CD.ov.bb ? ` <span style="color:${CD_COL.bb}">┅ 볼린저(20, 2σ)</span>` : "")
    + (CD.bt ? ` <span class="text-green-400">▲ 매수 체결</span> <span class="text-orange-400">▼ 매도 체결(수익률)</span>` : "");
}

function cdInspect(time) {
  const A = CD.A; if (!A) return; CD.sel = time;
  const i = CD.tf === "1d" ? A.axis.indexOf(time) : A.ts.indexOf(time - 9 * 3600); if (i < 0) return;
  const t = CD.s0, C = A.close[t], I = CD.ind, chg = i && C[i - 1] ? (C[i] / C[i - 1] - 1) * 100 : null;
  const when = CD.tf === "1d" ? A.axis[i] : new Date(A.ts[i] * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" });
  const sig = cdSignals(), s = STR.s, mark = v => (v === true ? '<b class="text-green-400">✓ 충족</b>' : v === false ? '<span class="text-gray-500">✗</span>' : '<span class="text-gray-600">데이터 없음</span>');
  let condHtml = '<div class="text-gray-500">규칙이 유효하지 않거나 다른 종목 기준입니다.</div>';
  if (sig) {
    const nm = x => nameOf(x);
    condHtml = s.entry.groups.map((g, gi) => `<div class="mt-1"><b class="text-green-400">매수 그룹 ${gi + 1}</b> (${g.op === "all" ? "AND" : "OR"})</div>` + g.conds.map((c, ci) => `<div class="pl-2">${mark(sig.conds[gi][ci][i])} ${STR.R.describe(c, nm)}</div>`).join("")).join("")
      + `<div class="mt-1">→ 매수 신호: ${mark(sig.entry[i])}</div>`
      + `<div class="mt-2"><b class="text-red-400">매도 감지</b> (${s.exit.op === "any" ? "OR" : "AND"}${s.exit.confirm > 1 ? `, ${s.exit.confirm}봉 확인` : ""})</div>`
      + s.exit.detectors.map((d, di) => `<div class="pl-2">${mark(sig.det[di][i])} ${STR.R.describe(d, nm)}</div>`).join("") + `<div class="mt-1">→ 매도 신호: ${mark(sig.exit[i])}</div>`
      + `<div class="text-gray-500 mt-1">안전장치(손절·익절·추적·최대보유)는 보유 중일 때 백테스트에서 적용</div>`;
  }
  document.getElementById("cdInfo").innerHTML = `<div class="font-semibold mb-1">${nameOf(t)} · ${when}</div>
    <div class="grid grid-cols-2 gap-x-3">${[["시가", A.open[i]], ["고가", A.high[i]], ["저가", A.low[i]], ["종가", C[i]], ["등락", chg == null ? null : chg.toFixed(2) + "%"], ["거래량", A.vol[i]],
      ["MA5", I.ma5[i]], ["MA20", I.ma20[i]], ["MA60", I.ma60[i]], ["BB 상단", I.bb.up[i]], ["BB 하단", I.bb.lo[i]], ["RSI(14)", I.rsi[i]], ["MACD", I.macd.macd[i]], ["시그널", I.macd.signal[i]]]
      .map(([k, v]) => `<div class="text-gray-400">${k}</div><div class="text-right">${typeof v === "string" ? v : cdNum(v)}</div>`).join("")}</div>
    <div class="mt-2 border-t border-gray-700 pt-1">${condHtml}</div>`;
}
function cdBind() {
  document.getElementById("cdLoad").onclick = cdLoad;
  for (const k of Object.keys(CD.ov)) { const el = document.getElementById(`cdOv_${k}`); el.checked = CD.ov[k]; el.onchange = () => { CD.ov[k] = el.checked; cdDraw(); }; }
  window.addEventListener("resize", () => { for (const c of CD.charts) { const el = c.chartElement().parentElement; c.applyOptions({ width: el.clientWidth }); } });
}
