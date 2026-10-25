// 조합 최적화 탭: 후보 수익률(학습 구간에서 고른 시차)로 대상의 다음 h봉 수익률을 Ridge/Lasso로 예측, 워크포워드 표본외 평가. PAPER 전용, 주문 없음.
const OP = { target: "000660", cands: [], period: "3년", h: 1, model: "ridge", scheme: "expanding", folds: 5, ls: false, worker: null, ready: false, last: null, charts: {}, manual: false };
const OP_H = { "1d": [1, 3, 5], "1m": [1, 5, 10, 30] };
function sendToOpt() { OP.target = SC.target; OP.cands = [...SC.cands]; OP.period = SC.period; OP.h = OP_H[SC_PER[SC.period][0]][0]; showTab("opt"); if (OP.ready) opRender(); }
async function initOpt() {
  const st = document.getElementById("opStatus");
  try { await ensureSymbols(); } catch (e) { st.textContent = `목록 오류 (${e.message})`; return; }
  fillList("opList");
  if (!OP.cands.length) { const peers = A.symbols.stocks.filter(s => s.symbol !== "000660" && s.subs.some(x => /장비/.test(x))).slice(0, 4).map(s => s.symbol); OP.cands = ["IDX:SOX", "FX:USDKRW", "005930", "KOSPI", ...peers]; }
  document.getElementById("opTarget").onchange = e => { const s = pick(e.target.value); if (s) { OP.target = s; opRender(); } };
  document.getElementById("opAdd").onchange = e => { const s = pick(e.target.value); if (s && s !== OP.target && !OP.cands.includes(s) && OP.cands.length < 20) OP.cands.push(s); e.target.value = ""; opRender(); };
  for (const [id, k, num] of [["opModel", "model"], ["opScheme", "scheme"], ["opFolds", "folds", 1], ["opH", "h", 1]]) document.getElementById(id).onchange = e => { OP[k] = num ? Number(e.target.value) : e.target.value; };
  document.getElementById("opLS").onchange = e => { OP.ls = e.target.checked; if (OP.last) opCharts(); };
  document.getElementById("opRun").onclick = runOpt;
  document.getElementById("opManual").onchange = e => { OP.manual = e.target.checked; opManualUI(); };
  OP.ready = true; opRender();
}
function opRender() {
  const mode = SC_PER[OP.period][0];
  if (!OP_H[mode].includes(OP.h)) OP.h = OP_H[mode][0];
  document.getElementById("opTarget").value = `${nameOf(OP.target)} (${OP.target})`;
  document.getElementById("opChips").innerHTML = OP.cands.map(s => `<span class="px-2 py-0.5 rounded text-xs ${mode === "1m" && !minuteOK(s) ? "bg-gray-900 text-gray-600 line-through" : "bg-gray-800"}">${nameOf(s)} <button onclick="OP.cands=OP.cands.filter(x=>x!=='${s}');opRender()" class="text-gray-400">×</button></span>`).join(" ") + ` <span class="text-xs text-gray-500">${OP.cands.length}/20</span>`;
  document.getElementById("opPeriods").innerHTML = Object.keys(SC_PER).map(p => `<button onclick="OP.period='${p}';opRender()" class="px-2 py-1 rounded ${p === OP.period ? "bg-blue-700" : "bg-gray-800"}">${p}</button>`).join("");
  document.getElementById("opH").innerHTML = OP_H[mode].map(h => `<option value="${h}" ${h === OP.h ? "selected" : ""}>다음 ${h}${mode === "1d" ? "일" : "분"}</option>`).join("");
  document.getElementById("opModeNote").textContent = mode === "1m" ? "분봉 (국내 종목·KOSPI·KOSDAQ만, 정규장)" : "일봉" + (OP.period === "1개월" ? " · 1개월 분봉은 API 한도로 불가" : "");
}
const opCost = () => ({ comm: Number(document.getElementById("opComm").value) / 100, tax: isKRStock(OP.target) ? Number(document.getElementById("opTax").value) / 100 : 0 });
async function runOpt() {
  const st = document.getElementById("opStatus"), btn = document.getElementById("opRun"), mode = SC_PER[OP.period][0];
  if (mode === "1m" && !minuteOK(OP.target)) { st.textContent = "분봉은 국내 종목 대상만 가능합니다."; return; }
  const cands = OP.cands.filter(s => s !== OP.target && (mode === "1d" || minuteOK(s)));
  if (!cands.length) { st.textContent = "후보를 추가하세요."; return; }
  btn.disabled = true; st.textContent = "데이터 불러오는 중…";
  let bars, truncated; try { ({ bars, truncated } = await fetchBars(OP.target, cands, OP.period)); } catch (e) { st.textContent = e.message; btn.disabled = false; return; }
  st.textContent = "학습·검증 중… (백그라운드)"; const t0 = performance.now();
  OP.worker?.terminate(); OP.worker = new Worker("opt-worker.js");
  OP.worker.onerror = e => { btn.disabled = false; st.textContent = `계산 오류 (${e.message})`; };
  OP.worker.onmessage = ({ data }) => {
    if (data.type === "manual") { opManualShow(data); return; }
    btn.disabled = false;
    if (data.err) { st.textContent = data.err; return; }
    OP.last = { ...data, cands, mode, truncated, ms: Math.round(performance.now() - t0) }; opCharts(); opManualUI();
  };
  OP.worker.postMessage({ target: OP.target, cands, bars, mode, h: OP.h, model: OP.model, scheme: OP.scheme, folds: OP.folds, cost: opCost() });
}
const opPct = v => (v == null ? "—" : `${v >= 0 ? "+" : ""}${(v * 100).toFixed(1)}%`), f3 = v => (v == null ? "—" : v.toFixed(3));
const fmtT = (t, mode) => (mode === "1d" ? t : new Date(t * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }));
function opChart(id, cfg) { OP.charts[id]?.destroy(); OP.charts[id] = new Chart(document.getElementById(id).getContext("2d"), cfg); }
const axes = (extra = {}) => ({ x: { ticks: { color: "#94a3b8", maxTicksLimit: 8 }, grid: { color: "#2a2e3a" } }, y: { ticks: { color: "#94a3b8" }, grid: { color: "#2a2e3a" } }, ...extra });
function opCharts() {
  const d = OP.last, ev = d.ev, u = d.mode === "1d" ? "일" : "분", lowN = ev.n < (d.mode === "1d" ? 250 : 500);
  document.getElementById("opMetrics").innerHTML = [
    ["방향 적중률", ev.hr == null ? "—" : `${(ev.hr * 100).toFixed(1)}%`, `이항 p=${f3(ev.hitP)} (50% 대비${OP.h > 1 ? `, 겹침 보정 n/${OP.h}` : ""})`, ev.hitP < 0.05],
    ["IC (예측·실제 상관)", f3(ev.ic), "표본외", ev.ic > 0.05],
    ["R² (0 예측 대비)", f3(ev.r2), "음수 = 0으로 예측하는 것보다 못함", ev.r2 > 0],
    ["롱/현금 손익", opPct(ev.final.lf), `비용 포함 · 매매 ${ev.trades}회`, ev.final.lf > ev.final.bh],
    ["매수 후 보유", opPct(ev.final.bh), "같은 표본외 구간", null],
    ...(OP.ls ? [["롱/숏 손익", opPct(ev.final.ls), "공매도 제약 무시한 가정", ev.final.ls > 0]] : [])]
    .map(([k, v, s, good]) => `<div class="card p-3"><div class="text-xs text-gray-400">${k}</div><div class="text-xl font-semibold ${good == null ? "" : good ? "positive" : "negative"}">${v}</div><div class="text-xs text-gray-500">${s}</div></div>`).join("");
  document.getElementById("opWarn").innerHTML = `⚠ 아래 숫자는 모두 <b>표본외</b>(학습에 쓰지 않은 구간) 결과입니다. 그래도 후보·기간·시차를 여러 번 바꿔 보면 우연히 좋은 조합이 나옵니다(과최적화). ` +
    (lowN ? `<b>표본외 관측치 ${ev.n}개로 적어 결과가 매우 불안정합니다.</b> ` : `표본외 관측치 ${ev.n}개. `) + (d.mode === "1m" ? "분봉은 비용(수수료·세금)이 수익보다 큰 경우가 대부분입니다. " : "") + "실제 주문 없음 (PAPER).";
  document.getElementById("opStatus").textContent = `${nameOf(OP.target)} · 다음 ${OP.h}${u} 예측 · ${OP.model === "ridge" ? "Ridge" : "Lasso"} · ${OP.scheme === "expanding" ? "확장" : "롤링"} 창 ${d.folds.length}구간 · 전체 ${d.n}개 (${fmtT(d.range[0], d.mode)} ~ ${fmtT(d.range[1], d.mode)}) · 계산 ${d.ms}ms` + (d.truncated.length ? ` · 행 수 제한으로 앞부분 잘림: ${d.truncated.map(nameOf).join(", ")}` : "");
  // 가중치 (구간 평균, 표준화 계수), 부호 일관성
  const W = d.weights;
  opChart("opW", { type: "bar", data: { labels: W.map(w => `${nameOf(w.sym)} (시차 ${[...new Set(w.lags)].join("/")}${u})`), datasets: [
      { label: "평균 가중치 (표준화)", data: W.map(w => w.avg), backgroundColor: W.map(w => (w.sign >= 0.8 ? (w.avg > 0 ? "#22c55e" : "#ef4444") : "#64748b")) },
      { type: "line", label: "최소", data: W.map(w => w.min), borderColor: "transparent", pointStyle: "line", pointRadius: 6, pointBorderColor: "#cbd5e1", showLine: false },
      { type: "line", label: "최대", data: W.map(w => w.max), borderColor: "transparent", pointStyle: "line", pointRadius: 6, pointBorderColor: "#cbd5e1", showLine: false }] },
    options: { indexAxis: "y", animation: false, plugins: { title: { display: true, text: "구간별 가중치 평균 · 색 = 부호가 80% 이상 구간에서 같음 (회색 = 불안정) · 선 = 구간 최소/최대", color: "#cbd5e1" }, legend: { display: false },
      tooltip: { callbacks: { afterLabel: c => `부호 일관성 ${Math.round(W[c.dataIndex].sign * 100)}%` } } }, scales: axes({ y: { ticks: { color: "#cbd5e1", font: { size: 10 } } } }) } });
  // 예측 vs 실제
  const lab = d.oos.t.map(t => fmtT(t, d.mode));
  opChart("opPA", { type: "line", data: { labels: lab, datasets: [
      { label: "실제 (다음 h봉 로그수익률)", data: d.oos.act, borderColor: "#64748b", borderWidth: 1, pointRadius: 0, yAxisID: "y" },
      { label: "예측", data: d.oos.pred, borderColor: "#f59e0b", borderWidth: 1.5, pointRadius: 0, yAxisID: "y1" }] },
    options: { animation: false, interaction: { mode: "index", intersect: false }, plugins: { title: { display: true, text: "표본외 예측 vs 실제 (예측은 오른쪽 축 — 크기가 작아 따로 표시)", color: "#cbd5e1" }, legend: { labels: { color: "#cbd5e1" } } },
      scales: axes({ y1: { position: "right", ticks: { color: "#f59e0b" }, grid: { display: false } } }) } });
  // 누적 손익
  const step = lab.filter((_, i) => i % OP.h === 0);
  opChart("opPnl", { type: "line", data: { labels: step, datasets: [
      { label: "롱/현금 (비용 포함)", data: ev.pnl.lf.map(v => v * 100), borderColor: "#22c55e", borderWidth: 2, pointRadius: 0 },
      ...(OP.ls ? [{ label: "롱/숏 (비용 포함)", data: ev.pnl.ls.map(v => v * 100), borderColor: "#a855f7", borderWidth: 1.5, pointRadius: 0 }] : []),
      { label: "매수 후 보유", data: ev.pnl.bh.map(v => v * 100), borderColor: "#94a3b8", borderWidth: 1.5, borderDash: [4, 4], pointRadius: 0 }] },
    options: { animation: false, interaction: { mode: "index", intersect: false }, plugins: { title: { display: true, text: `표본외 누적 손익 (%, 단리 합, ${OP.h}${u}마다 리밸런싱)`, color: "#cbd5e1" }, legend: { labels: { color: "#cbd5e1" } } }, scales: axes() } });
  document.getElementById("opFoldTable").innerHTML = `<thead class="text-gray-400 text-xs"><tr><th class="text-left">구간</th><th class="text-left">학습</th><th class="text-left">검증</th><th class="text-right">alpha</th><th class="text-right">사용 후보</th><th class="text-right">적중률</th><th class="text-right">p</th><th class="text-right">IC</th><th class="text-right">R²</th><th class="text-right">롱/현금</th><th class="text-right">보유</th></tr></thead>` +
    d.folds.map(f => `<tr class="border-t border-gray-800"><td>${f.f}</td><td class="text-xs">${fmtT(f.train[0], d.mode)} ~ ${fmtT(f.train[1], d.mode)} (${f.train[2]})</td><td class="text-xs">${fmtT(f.test[0], d.mode)} ~ ${fmtT(f.test[1], d.mode)} (${f.test[2]})</td><td class="text-right">${f.alpha}</td><td class="text-right">${f.nz}/${d.cands.length}</td>
      <td class="text-right">${f.hr == null ? "—" : (f.hr * 100).toFixed(1) + "%"}</td><td class="text-right">${f3(f.hitP)}</td><td class="text-right">${f3(f.ic)}</td><td class="text-right">${f3(f.r2)}</td><td class="text-right ${f.lf > f.bh ? "positive" : "negative"}">${opPct(f.lf)}</td><td class="text-right">${opPct(f.bh)}</td></tr>`).join("");
}
// 수동 모드: 전체 표본(인샘플)에서 가중치를 직접 조정
function opManualUI() {
  const box = document.getElementById("opManualBox"); box.classList.toggle("hidden", !OP.manual);
  if (!OP.manual || !OP.last) return;
  const m = OP.last.manual, u = OP.last.mode === "1d" ? "일" : "분";
  document.getElementById("opSliders").innerHTML = OP.last.cands.map((s, j) => `<label class="flex items-center gap-2 text-xs"><span class="w-40 truncate">${nameOf(s)} (t−${m.lags[j]}${u})</span>
    <input type="range" min="-1" max="1" step="0.01" value="${Math.max(-1, Math.min(1, m.w[j])).toFixed(2)}" data-j="${j}" class="flex-1 opSl"><span class="w-12 text-right" id="opSv${j}">${m.w[j].toFixed(2)}</span></label>`).join("");
  for (const el of document.querySelectorAll(".opSl")) el.oninput = opManualRun;
  opManualRun();
}
function opManualRun() { const w = [...document.querySelectorAll(".opSl")].map(e => Number(e.value)); w.forEach((v, j) => (document.getElementById(`opSv${j}`).textContent = v.toFixed(2)));
  OP.worker.postMessage({ type: "manual", w, cost: opCost() }); }
function opManualShow({ ev }) {
  document.getElementById("opManualMetrics").innerHTML = `<span class="text-yellow-400 font-semibold">인샘플(같은 데이터로 맞춘 결과 — 성과가 아님)</span> · 적중률 ${ev.hr == null ? "—" : (ev.hr * 100).toFixed(1) + "%"} (p=${f3(ev.hitP)}) · IC ${f3(ev.ic)} · R² ${f3(ev.r2)} · 롱/현금 ${opPct(ev.final.lf)} vs 보유 ${opPct(ev.final.bh)} · N=${ev.n}`;
}
