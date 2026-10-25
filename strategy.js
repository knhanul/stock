// 전략 탭: 코드 없이 규칙을 조립 → 백테스트(Web Worker, rules.js) → 저장(PAPER 평가 전용). 실제 주문 기능 없음.
const STR = { R: null, s: null, id: null, ready: false, worker: null, charts: {}, period: "3년", fill: "next_close", split: 0.3, last: null, saved: [] };
const ST_PER = { "1d": { "1년": 366, "3년": 1096, "5년": 1827, "10년": 3653 }, "1m": { "1일": 1, "1주일": 5 } };
// 봉차트 조건 (대상 종목의 시가·고가·저가·종가·거래량). 매수·매도 양쪽에 쓸 수 있다.
const T_CANDLE = { candle: "🕯 봉 패턴", streak: "🕯 연속 양봉/음봉", ma_cross: "🕯 종가의 MA 돌파", bb: "🕯 볼린저 밴드", breakout: "🕯 N봉 신고가/신저가", vol_spike: "🕯 거래량 급증", rsi: "🕯 RSI" };
const DEF_CANDLE = { candle: { pat: "engulf_bull" }, streak: { dir: "up", n: 3 }, ma_cross: { n: 20, dir: "up" }, bb: { n: 20, k: 2, pos: "cross_up_lower" }, breakout: { n: 20, dir: "high" }, vol_spike: { n: 20, x: 2 }, rsi: { n: 14, op: "<", x: 30 } };
const T_ENTRY = { price_ma: "가격 vs 이동평균", ma_order: "단기 MA > 장기 MA", ma_slope: "MA 기울기", ret_n: "N봉 수익률", rs: "상대강도 (vs 다른 시리즈)", corr: "상관 필터", ...T_CANDLE };
const T_EXIT = { zret: "수익률 급변 (z-score)", voljump: "변동성 급등", cusum: "CUSUM 변화점", slope_flip: "MA 기울기 전환", breakdown: "N봉 최저가 이탈", spike: "급등/수준 돌파 (VIX·환율·금리 등)", ...T_CANDLE };
const P_LABEL = { n: "N", dir: "방향", short: "단기", long: "장기", k: "k", min: "최소", op: "비교", x: "기준값", vs: "비교 대상", lag: "시차(봉)", win: "창", r: "배율", h: "임계 h", to: "전환", level: "수준 >", pct: "1봉 변화 % ≥", pat: "패턴", pos: "위치" };
const E_LABEL = { above: "위", below: "아래", down: "하락", up: "상승", abs: "양방향", ">": ">", "<": "<", bull: "양봉", bear: "음봉", engulf_bull: "상승 장악형", engulf_bear: "하락 장악형", hammer: "망치형", doji: "도지", gap_up: "갭 상승", gap_down: "갭 하락",
  high: "최고가 돌파", low: "최저가 이탈", above_upper: "상단 위", below_lower: "하단 아래", cross_up_lower: "하단 상향 복귀", cross_down_upper: "상단 하향 이탈", cross_up: "상향 돌파", cross_down: "하향 돌파" };
const DEF_ENTRY = { ...DEF_CANDLE, price_ma: { n: 20, dir: "above" }, ma_order: { short: 5, long: 20 }, ma_slope: { n: 20, k: 5, min: 0 }, ret_n: { n: 20, op: ">", x: 0 }, rs: { vs: "KOSPI", n: 20, x: 0 }, corr: { vs: "KOSPI", n: 60, min: 0.3 } };
const DEF_EXIT = { ...DEF_CANDLE, zret: { win: 60, k: 2.5, dir: "down" }, voljump: { short: 5, long: 60, r: 2 }, cusum: { win: 60, k: 0.5, h: 4, dir: "down" }, slope_flip: { n: 20, to: "down" }, breakdown: { n: 20 }, spike: { pct: 3 } };

async function initStrategy() {
  const st = document.getElementById("stStatus");
  try { await ensureSymbols(); STR.R = await import("./rules.js"); } catch (e) { st.textContent = `초기화 오류 (${e.message})`; return; }
  fillList("stList");
  stBind(); cdBind(); STR.s = presetSOX("000660"); STR.ready = true; stRender(); stLoadSaved(); cdLoad();
}
function peersOf(t, k = 3) { const me = A.symbols.stocks.find(s => s.symbol === t), sub = me?.subs?.[0]; return sub ? A.symbols.stocks.filter(s => s.symbol !== t && s.subs.includes(sub)).slice(0, k).map(s => s.symbol) : []; }
function presetSOX(t) {
  const peers = peersOf(t, 3);
  return { v: 1, name: `${nameOf(t)}: SOX·동종업계 상승추세 매수 / 동종업계 급변 시 매도`, target: t, timeframe: "1d", sizing: { type: "qty", value: 1 },
    entry: { op: "all", groups: [
      { op: "all", conds: [{ type: "price_ma", sym: "IDX:SOX", n: 20, dir: "above" }, { type: "ma_order", sym: t, short: 5, long: 20 }] },
      ...(peers.length ? [{ op: "any", conds: peers.map(p => ({ type: "price_ma", sym: p, n: 20, dir: "above" })) }] : [])] },
    exit: { op: "any", confirm: 1, detectors: [
      ...peers.map(p => ({ type: "zret", sym: p, win: 60, k: 2.5, dir: "down" })),
      ...(peers[0] ? [{ type: "voljump", sym: peers[0], short: 5, long: 60, r: 2 }] : []),
      { type: "cusum", sym: "IDX:SOX", win: 60, k: 0.5, h: 4, dir: "down" }],
      safety: { stopLoss: 8, trailing: 12, maxHold: 60 } } };
}
function presetCandle(t) {
  return { v: 1, name: `${nameOf(t)}: 봉차트 — 상승 장악형/망치형 + 거래량 급증 매수, 볼린저 상단 이탈·하락 장악형 매도`, target: t, timeframe: "1d", sizing: { type: "qty", value: 1 },
    entry: { op: "all", groups: [{ op: "any", conds: [{ type: "candle", pat: "engulf_bull" }, { type: "candle", pat: "hammer" }, { type: "breakout", n: 20, dir: "high" }] },
      { op: "all", conds: [{ type: "vol_spike", n: 20, x: 1.5 }, { type: "rsi", n: 14, op: "<", x: 75 }, { type: "price_ma", sym: t, n: 60, dir: "above" }] }] },
    exit: { op: "any", confirm: 1, detectors: [{ type: "bb", n: 20, k: 2, pos: "cross_down_upper" }, { type: "candle", pat: "engulf_bear" }],
      safety: { stopLoss: 7, takeProfit: 25, trailing: 10, maxHold: 40 } } };
}
const symInput = (path, v) => `<input data-p="${path}" data-k="sym" list="stList" value="${v ? `${nameOf(v)} (${v})` : ""}" class="bg-gray-800 rounded px-1 py-0.5 w-44">`;
function field(path, spec, key, v) {
  if (spec.t === "sym") return `<label class="text-gray-400">${P_LABEL[key] ?? key} ${symInput(path, v)}</label>`;
  if (spec.t === "enum") return `<label class="text-gray-400">${P_LABEL[key] ?? key} <select data-p="${path}" class="bg-gray-800 rounded px-1 py-0.5">${spec.v.map(o => `<option value="${o}" ${o === v ? "selected" : ""}>${E_LABEL[o] ?? o}</option>`).join("")}</select></label>`;
  return `<label class="text-gray-400">${P_LABEL[key] ?? key} <input data-p="${path}" data-k="num" type="number" step="any" value="${v ?? ""}" placeholder="${spec.optional ? "선택" : ""}" class="bg-gray-800 rounded px-1 py-0.5 w-16"></label>`;
}
function condRow(c, path, types, labels) {
  const spec = types[c.type];
  return `<div class="flex flex-wrap items-center gap-2 text-xs py-1 border-t border-gray-800">
    <select data-p="${path}.type" data-k="type" class="bg-gray-700 rounded px-1 py-0.5">${Object.entries(labels).map(([k, l]) => `<option value="${k}" ${k === c.type ? "selected" : ""}>${l}</option>`).join("")}</select>
    ${Object.entries(spec).map(([k, f]) => field(`${path}.${k}`, f, k, c[k])).join("")}
    <button data-del="${path}" class="text-red-400 ml-auto">삭제</button></div>`;
}
function stRender() {
  const s = STR.s, R = STR.R;
  document.getElementById("stName").value = s.name;
  document.getElementById("stTarget").value = `${nameOf(s.target)} (${s.target})`;
  document.getElementById("stTf").value = s.timeframe; document.getElementById("stSzT").value = s.sizing.type; document.getElementById("stSzV").value = s.sizing.value;
  document.getElementById("stEntryOp").value = s.entry.op;
  document.getElementById("stEntry").innerHTML = s.entry.groups.map((g, gi) => `<div class="card p-3 mb-2"><div class="flex items-center gap-2 text-xs mb-1"><b>그룹 ${gi + 1}</b>
      <select data-p="entry.groups.${gi}.op" class="bg-gray-800 rounded px-1 py-0.5"><option value="all" ${g.op === "all" ? "selected" : ""}>모두 충족 (AND)</option><option value="any" ${g.op === "any" ? "selected" : ""}>하나 이상 (OR)</option></select>
      <button data-addc="${gi}" class="px-2 rounded bg-gray-700">+ 조건</button><button data-addk="${gi}" class="px-2 rounded bg-gray-700">+ 봉 조건</button><button data-del="entry.groups.${gi}" class="text-red-400 ml-auto">그룹 삭제</button></div>
      ${g.conds.map((c, ci) => condRow(c, `entry.groups.${gi}.conds.${ci}`, R.ENTRY_TYPES, T_ENTRY)).join("")}</div>`).join("");
  document.getElementById("stExitOp").value = s.exit.op; document.getElementById("stConfirm").value = s.exit.confirm;
  document.getElementById("stExit").innerHTML = s.exit.detectors.map((d, di) => condRow(d, `exit.detectors.${di}`, R.EXIT_TYPES, T_EXIT)).join("");
  for (const k of ["stopLoss", "takeProfit", "trailing", "maxHold"]) document.getElementById(`stSf_${k}`).value = s.exit.safety?.[k] ?? "";
  document.getElementById("stPeriods").innerHTML = Object.keys(ST_PER[s.timeframe]).map(p => `<button data-per="${p}" class="px-2 py-1 rounded ${p === STR.period ? "bg-blue-700" : "bg-gray-800"}">${p}</button>`).join("");
  const v = R.validateStrategy(stClean(s));
  document.getElementById("stValid").innerHTML = v.ok ? `<span class="text-green-400">✓ 규칙 유효</span> · 사용 시리즈 ${R.symbolsOf(s).length}개 · ${s.timeframe === "1m" ? "분봉: 국내 종목·KOSPI·KOSDAQ만 의미 있음" : "일봉"}` : `<span class="text-red-400">${v.errors.slice(0, 4).join(" · ")}</span>`;
  document.getElementById("stSaveInfo").textContent = STR.id ? `편집 중: ${STR.id} (저장하면 새 버전)` : "새 전략";
  stSummary();
}
function stSummary() { const s = STR.s, R = STR.R, nm = x => nameOf(x);
  document.getElementById("stText").innerHTML = `<b>매수</b>: ${s.entry.groups.map(g => "(" + g.conds.map(c => R.describe(c, nm)).join(g.op === "all" ? " 그리고 " : " 또는 ") + ")").join(s.entry.op === "all" ? " <b>그리고</b> " : " <b>또는</b> ")}<br>
    <b>매도</b>: ${s.exit.detectors.length ? s.exit.detectors.map(d => R.describe(d, nm)).join(s.exit.op === "any" ? " 또는 " : " 그리고 ") + (s.exit.confirm > 1 ? ` (${s.exit.confirm}봉 연속 확인)` : "") : "—"}
    ${Object.entries(s.exit.safety ?? {}).length ? " · 안전장치: " + Object.entries(s.exit.safety).map(([k, v]) => ({ stopLoss: `손절 ${v}%`, takeProfit: `익절 ${v}%`, trailing: `추적손절 ${v}%`, maxHold: `최대 ${v}봉 보유` })[k]).join(", ") : ""}`; }
// 경로 "a.b.0.c" 로 모델 수정
const getP = (o, p) => p.split(".").reduce((x, k) => x?.[k], o);
function setP(o, p, v) { const ks = p.split("."), last = ks.pop(), t = ks.reduce((x, k) => x[k], o); if (v === undefined) delete t[last]; else t[last] = v; }
function delP(o, p) { const ks = p.split("."), last = ks.pop(), t = ks.reduce((x, k) => x[k], o); if (Array.isArray(t)) t.splice(Number(last), 1); else delete t[last]; }
function stClean(s) { const c = JSON.parse(JSON.stringify(s)); c.exit.safety = Object.fromEntries(Object.entries(c.exit.safety ?? {}).filter(([, v]) => v != null && v !== ""));
  for (const g of c.entry.groups) for (const x of g.conds) for (const k of Object.keys(x)) if (x[k] == null || x[k] === "") delete x[k];
  for (const d of c.exit.detectors) for (const k of Object.keys(d)) if (d[k] == null || d[k] === "") delete d[k]; return c; }
function stOnInput(e) {
  const el = e.target, p = el.dataset.p; if (!p) return;
  if (el.dataset.k === "type") { const cur = getP(STR.s, p.replace(/\.type$/, "")), isExit = p.startsWith("exit");
    const spec = (isExit ? STR.R.EXIT_TYPES : STR.R.ENTRY_TYPES)[el.value];
    const fresh = { type: el.value, ...(spec.sym ? { sym: cur.sym ?? STR.s.target } : {}), ...(isExit ? DEF_EXIT : DEF_ENTRY)[el.value] }; setP(STR.s, p.replace(/\.type$/, ""), fresh); stRender(); if (CD.sel != null) cdInspect(CD.sel); return; }
  if (el.dataset.k === "sym") { const s = pick(el.value); if (!s) return; setP(STR.s, p, s); }
  else if (el.dataset.k === "num") setP(STR.s, p, el.value === "" ? undefined : Number(el.value));
  else setP(STR.s, p, el.value);
  stRender(); if (CD.sel != null) cdInspect(CD.sel);
}
function stBind() {
  const root = document.getElementById("tabStrategy");
  root.addEventListener("change", stOnInput);
  root.addEventListener("click", e => { const t = e.target;
    if (t.dataset.del) { delP(STR.s, t.dataset.del); if (!STR.s.entry.groups.length) STR.s.entry.groups.push({ op: "all", conds: [{ type: "price_ma", sym: STR.s.target, n: 20, dir: "above" }] }); stRender(); }
    if (t.dataset.addk) { STR.s.entry.groups[Number(t.dataset.addk)].conds.push({ type: "candle", ...DEF_CANDLE.candle }); stRender(); }
    if (t.dataset.addc) { STR.s.entry.groups[Number(t.dataset.addc)].conds.push({ type: "price_ma", sym: STR.s.target, ...DEF_ENTRY.price_ma }); stRender(); }
    if (t.dataset.per) { STR.period = t.dataset.per; stRender(); if (!STR.last || STR.last.s.target !== STR.s.target) cdLoad(); } });
  document.getElementById("stName").oninput = e => { STR.s.name = e.target.value; };
  document.getElementById("stTarget").onchange = e => { const s = pick(e.target.value); if (s && STR.R.isKRStock(s)) { STR.s.target = s; stRender(); cdLoad(); } else e.target.value = `${nameOf(STR.s.target)} (${STR.s.target})`; };
  document.getElementById("stTf").onchange = e => { STR.s.timeframe = e.target.value; STR.period = Object.keys(ST_PER[e.target.value])[e.target.value === "1d" ? 1 : 1]; stRender(); cdLoad(); };
  document.getElementById("stSzT").onchange = e => { STR.s.sizing = { type: e.target.value, value: e.target.value === "qty" ? 1 : 1000000 }; stRender(); };
  document.getElementById("stSzV").onchange = e => { STR.s.sizing.value = Number(e.target.value); stRender(); };
  document.getElementById("stEntryOp").onchange = e => { STR.s.entry.op = e.target.value; stRender(); };
  document.getElementById("stExitOp").onchange = e => { STR.s.exit.op = e.target.value; stRender(); };
  document.getElementById("stConfirm").onchange = e => { STR.s.exit.confirm = Number(e.target.value); stRender(); };
  for (const k of ["stopLoss", "takeProfit", "trailing", "maxHold"]) document.getElementById(`stSf_${k}`).onchange = e => { STR.s.exit.safety ??= {}; STR.s.exit.safety[k] = e.target.value === "" ? undefined : Number(e.target.value); stRender(); };
  document.getElementById("stAddGroup").onclick = () => { if (STR.s.entry.groups.length < 4) STR.s.entry.groups.push({ op: "all", conds: [{ type: "price_ma", sym: STR.s.target, ...DEF_ENTRY.price_ma }] }); stRender(); };
  document.getElementById("stAddDetK").onclick = () => { if (STR.s.exit.detectors.length < 10) STR.s.exit.detectors.push({ type: "candle", pat: "engulf_bear" }); stRender(); };
  document.getElementById("stAddDet").onclick = () => { if (STR.s.exit.detectors.length < 10) STR.s.exit.detectors.push({ type: "zret", sym: STR.s.target, ...DEF_EXIT.zret }); stRender(); };
  document.getElementById("stPreset").onchange = e => { if (e.target.value === "sox" || e.target.value === "candle") { STR.s = (e.target.value === "sox" ? presetSOX : presetCandle)(STR.s.target); STR.id = null; stRender(); if (CD.sel != null) cdInspect(CD.sel); } e.target.value = ""; };
  document.getElementById("stFill").onchange = e => { STR.fill = e.target.value; };
  document.getElementById("stSplit").onchange = e => { STR.split = Number(e.target.value); };
  document.getElementById("stRun").onclick = stBacktest;
  document.getElementById("stSave").onclick = () => stSave(false);
  document.getElementById("stSaveNew").onclick = () => stSave(true);
}

async function stBacktest() {
  const st = document.getElementById("stStatus"), s = stClean(STR.s), v = STR.R.validateStrategy(s);
  if (!v.ok) { st.textContent = `규칙 오류: ${v.errors.join(" / ")}`; return; }
  const syms = STR.R.symbolsOf(s), days = ST_PER[s.timeframe][STR.period] ?? Object.values(ST_PER[s.timeframe])[0];
  const now = Math.floor(Date.now() / 1000), warm = s.timeframe === "1d" ? Math.ceil(STR.R.lookback(s) * 1.6) : 0;
  const from = now - (days + warm) * 86400 - (s.timeframe === "1m" ? 4 * 86400 : 0);
  st.textContent = `데이터 불러오는 중… (${syms.length}개)`; const bars = {}, trunc = [];
  try { for (let i = 0; i < syms.length; i += 8) { const part = syms.slice(i, i + 8); const r = await api(`bars?iv=${s.timeframe}&symbols=${encodeURIComponent(part.join(","))}&from=${from}`);
      for (const x of part) { bars[x] = r.data[x]?.bars ?? []; if (r.data[x]?.truncated) trunc.push(x); } } } catch (e) { st.textContent = `데이터 오류 (${e.message})`; return; }
  let startTs = now - days * 86400;
  if (s.timeframe === "1m") { const keep = [...new Set(bars[s.target].map(b => kst(b[0])))].sort().slice(-days), ks = new Set(keep);
    for (const x of syms) bars[x] = bars[x].filter(b => { const hm = (b[0] + 9 * 3600) % 86400; return ks.has(kst(b[0])) && hm >= 9 * 3600 && hm <= 15.5 * 3600; });
    startTs = 0; }
  if ((bars[s.target]?.length ?? 0) < 30) { st.textContent = "대상 데이터가 부족합니다."; return; }
  st.textContent = "백테스트 중… (백그라운드)";
  STR.worker?.terminate(); STR.worker = new Worker("strat-worker.js", { type: "module" }); const t0 = performance.now();
  STR.worker.onerror = e => { st.textContent = `계산 오류 (${e.message})`; };
  STR.worker.onmessage = ({ data }) => { if (data.err) { st.textContent = data.err; return; } STR.last = { ...data, s, trunc, ms: Math.round(performance.now() - t0) }; STR.lastBars = bars; stResults(); };
  STR.worker.postMessage({ s, bars, startTs, fill: STR.fill, comm: Number(document.getElementById("stComm").value) / 100, tax: Number(document.getElementById("stTax").value) / 100, split: STR.split, perYear: s.timeframe === "1d" ? 252 : 252 * 381 });
}
const stPct = v => (v == null ? "—" : `${v >= 0 ? "+" : ""}${(v * 100).toFixed(1)}%`);
function stChart(id, cfg) { STR.charts[id]?.destroy(); STR.charts[id] = new Chart(document.getElementById(id).getContext("2d"), cfg); }
function stResults() {
  const d = STR.last, s = d.s, mode = s.timeframe, lab = mode === "1d" ? d.axis : d.ts.map(t => new Date(t * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }));
  const why = r => r.map(x => (x.startsWith("감지:") ? STR.R.describe(s.exit.detectors[Number(x.slice(3))], nameOf) : x)).join(", ");
  const seg = (k, title, m) => (m ? `<div class="card p-3"><div class="text-xs text-gray-400 mb-1">${title} <span class="text-gray-500">${m.from} ~ ${m.to}</span></div>
      <div class="grid grid-cols-3 gap-1 text-xs"><div>수익 <b class="${m.ret >= 0 ? "positive" : "negative"}">${stPct(m.ret)}</b></div><div>보유 ${stPct(m.bh)}</div><div>CAGR ${stPct(m.cagr)} <span class="text-gray-500">(보유 ${stPct(m.bhCagr)})</span></div>
      <div>MDD <span class="negative">${stPct(m.mdd)}</span> <span class="text-gray-500">(보유 ${stPct(m.bhMdd)})</span></div><div>승률 ${m.winRate == null ? "—" : Math.round(m.winRate * 100) + "%"} · ${m.trades}회</div><div>노출 ${Math.round(m.exposure * 100)}% · 평균 ${m.avgBars == null ? "—" : m.avgBars.toFixed(1)}봉</div></div></div>` : "");
  document.getElementById("stMetrics").innerHTML = seg("all", "전체", d.m.all) + seg("is", `앞 ${Math.round((1 - STR.split) * 100)}% (설계 구간)`, d.m.is) + seg("oos", `뒤 ${Math.round(STR.split * 100)}% (확인 구간 — 규칙을 이 구간을 보고 고치면 의미 없음)`, d.m.oos);
  const buys = Array(lab.length).fill(null), sells = Array(lab.length).fill(null);
  for (const t of d.trades) { buys[t.entryIdx] = t.entryPx; sells[t.exitIdx] = t.exitPx; } if (d.open) buys[d.open.entryIdx] = d.open.entryPx;
  const cutLine = d.cutAt ? { id: "cut", afterDraw(c) { const x = c.scales.x.getPixelForValue(d.cutIdx), y = c.scales.y; const g = c.ctx; g.save(); g.strokeStyle = "#f59e0b"; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(x, y.top); g.lineTo(x, y.bottom); g.stroke(); g.restore(); } } : { id: "none" };
  stChart("stEq", { type: "line", data: { labels: lab, datasets: [{ label: "전략 (비용 포함)", data: d.equity, borderColor: "#22c55e", borderWidth: 2, pointRadius: 0 }, { label: "매수 후 보유", data: d.bh, borderColor: "#94a3b8", borderDash: [4, 4], borderWidth: 1.5, pointRadius: 0 }] },
    options: { animation: false, interaction: { mode: "index", intersect: false }, plugins: { title: { display: true, text: "누적 수익률 % (주황 점선 = 확인 구간 시작)", color: "#cbd5e1" }, legend: { labels: { color: "#cbd5e1" } } }, scales: axes() }, plugins: [cutLine] });
  cdSet(STR.lastBars, s.timeframe, d);   // 봉차트에 체결 화살표
  document.getElementById("stTrades").innerHTML = `<thead class="text-gray-400 text-xs"><tr><th class="text-left">#</th><th class="text-left">매수</th><th class="text-right">가격</th><th class="text-left">매도</th><th class="text-right">가격</th><th class="text-right">수익(비용 후)</th><th class="text-right">보유</th><th class="text-left">매도 사유</th></tr></thead>` +
    [...d.trades].reverse().map((t, i) => `<tr class="border-t border-gray-800"><td>${d.trades.length - i}</td><td>${mode === "1d" ? t.entryAt : lab[t.entryIdx]}</td><td class="text-right">${t.entryPx.toLocaleString()}</td><td>${mode === "1d" ? t.exitAt : lab[t.exitIdx]}</td><td class="text-right">${t.exitPx.toLocaleString()}</td>
      <td class="text-right ${t.ret >= 0 ? "positive" : "negative"}">${stPct(t.ret)}</td><td class="text-right">${t.bars}봉</td><td class="text-xs">${why(t.reason)}</td></tr>`).join("") +
    (d.open ? `<tr class="border-t border-gray-800 text-yellow-400"><td>보유 중</td><td>${mode === "1d" ? d.open.entryAt : lab[d.open.entryIdx]}</td><td class="text-right">${d.open.entryPx.toLocaleString()}</td><td colspan="5">미청산 (모의)</td></tr>` : "");
  document.getElementById("stStatus").textContent = `${nameOf(s.target)} · ${STR.period} · ${d.axis[0]} ~ ${d.axis.at(-1)} · 매수 신호 ${d.entryBars}봉, 매도 신호 ${d.exitBars}봉 · 계산 ${d.ms}ms` +
    (d.pending ? ` · 마지막 봉 신호: ${d.pending.side === "BUY" ? "매수" : "매도"} (다음 봉 체결 예정, 모의)` : "") + (d.trunc.length ? ` · 행 수 제한으로 앞부분 잘림: ${d.trunc.map(nameOf).join(", ")}` : "");
}
// ── 저장 (서버, PAPER 평가 전용) ──
async function stWrite(method, path, body) {
  const r = await fetch(`api/strategies${path}`, { method, headers: { "Content-Type": "application/json", "X-Nuni-Request": "1" }, body: body ? JSON.stringify(body) : undefined, cache: "no-store" });
  const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(`${j.error ?? r.status}${j.details ? ": " + j.details.join(" / ") : ""}`); return j;
}
async function stSave(asNew) {
  const st = document.getElementById("stSaveStatus"), s = stClean(STR.s), v = STR.R.validateStrategy(s);
  if (!v.ok) { st.textContent = `저장 불가: ${v.errors.join(" / ")}`; return; }
  st.textContent = "저장 중…";
  try { const r = STR.id && !asNew ? await stWrite("PUT", `/${STR.id}`, s) : await stWrite("POST", "", s); STR.id = r.id;
    st.innerHTML = `저장됨 <b>${r.id}</b> v${r.version} · <span class="text-blue-300">PAPER</span> · 저장 직후 평가: ${r.evaluation ? `${r.evaluation.signal}${r.evaluation.error ? ` (${r.evaluation.error})` : ""}` : "—"}`; stRender(); stLoadSaved(); }
  catch (e) { st.textContent = `저장 실패: ${e.message}`; }
}
async function stLoadSaved() {
  try { const j = await api("strategies"); STR.saved = j.strategies; } catch (e) { document.getElementById("stSaved").innerHTML = `<tr><td class="text-gray-500">목록 오류 (${e.message})</td></tr>`; return; }
  const sig = x => ({ BUY: "매수 신호", SELL: "매도 신호", NONE: "신호 없음", ERROR: "오류" })[x] ?? x ?? "—";
  document.getElementById("stSaved").innerHTML = `<thead class="text-gray-400 text-xs"><tr><th class="text-left">이름</th><th class="text-left">ID · 버전</th><th>모드</th><th>상태</th><th class="text-left">마지막 평가</th><th></th></tr></thead>` +
    STR.saved.map(x => `<tr class="border-t border-gray-800"><td>${x.name.replace(/[<>&]/g, "")}</td><td class="text-xs">${x.id} · v${x.version}${x.module !== "rules" ? ` <span class="text-gray-500">(${x.module}, 파일)</span>` : ""}</td>
      <td class="text-center"><span class="px-2 rounded bg-blue-900 text-blue-200 text-xs">${x.mode}</span></td><td class="text-center text-xs">${x.enabled ? "활성" : "중지"}</td>
      <td class="text-xs">${x.last ? `${new Date(x.last.runAt).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" })} · ${x.last.trigger} · ${sig(x.last.signal)}${x.last.inPosition != null ? ` · 모의 포지션 ${x.last.inPosition ? "보유" : "없음"}` : ""}${x.last.lastBar ? ` · 기준 봉 ${x.last.lastBar}` : ""}${x.last.error ? ` · ${x.last.error}` : ""}` : "아직 없음"}</td>
      <td class="text-right whitespace-nowrap">${x.module === "rules" ? `<button onclick="stOpen('${x.id}')" class="text-blue-400 text-xs">불러오기</button> <button onclick="stDelete('${x.id}')" class="text-red-400 text-xs">삭제</button>` : ""}</td></tr>`).join("");
}
function stOpen(id) { const x = STR.saved.find(y => y.id === id); if (!x) return; STR.s = JSON.parse(JSON.stringify(x.config)); STR.s.exit.safety ??= {}; STR.id = id; STR.period = Object.keys(ST_PER[STR.s.timeframe])[1] ?? "1주일"; stRender(); }
async function stDelete(id) { if (!confirm(`${id} 전략을 삭제(보관)할까요?`)) return; try { await stWrite("DELETE", `/${id}`); if (STR.id === id) STR.id = null; stLoadSaved(); } catch (e) { alert(e.message); } }
