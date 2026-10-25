// 선행 스캐너 탭: 대상 1개 vs 후보 최대 20개. 데이터는 /api/bars (8개씩 나눠 요청), 계산은 Web Worker.
const SC = { target: "000660", cands: [], mode: "1d", period: "3년", sel: null, worker: null, ready: false, last: null };
// 기간 → [기본 모드, 일수(분봉=거래일, 일봉=달력일), 분봉 가능 여부]
const SC_PER = { "1일": ["1m", 1], "1주일": ["1m", 5], "1개월": ["1d", 31], "3개월": ["1d", 92], "6개월": ["1d", 183], "1년": ["1d", 366], "3년": ["1d", 1096], "5년": ["1d", 1827], "10년": ["1d", 3653] };
const minuteOK = s => isKRStock(s) || s === "KOSPI" || s === "KOSDAQ";

async function initScanner() {
  const st = document.getElementById("scStatus");
  try { await ensureSymbols(); } catch (e) { st.textContent = `목록 오류 (${e.message})`; return; }
  fillList("scList");
  const peers = A.symbols.stocks.filter(s => s.symbol !== "000660" && s.subs.some(x => /장비/.test(x))).slice(0, 4).map(s => s.symbol);
  SC.cands = ["IDX:SOX", "FX:USDKRW", "005930", "KOSPI", ...peers];
  document.getElementById("scTarget").onchange = e => { const s = pick(e.target.value); if (s) { SC.target = s; scRender(); } };
  document.getElementById("scAdd").onchange = e => { const s = pick(e.target.value); if (s && s !== SC.target && !SC.cands.includes(s) && SC.cands.length < 20) SC.cands.push(s); e.target.value = ""; scRender(); };
  document.getElementById("scRun").onclick = runScanner;
  SC.ready = true; scRender();
}
function scRemove(s) { SC.cands = SC.cands.filter(x => x !== s); scRender(); }
function scPeers() { const me = A.symbols.stocks.find(s => s.symbol === SC.target), sub = me?.subs?.[0]; if (!sub) return;
  for (const s of A.symbols.stocks) if (s.symbol !== SC.target && s.subs.includes(sub) && !SC.cands.includes(s.symbol) && SC.cands.length < 20) SC.cands.push(s.symbol); scRender(); }
function scRender() {
  SC.mode = SC_PER[SC.period][0];
  document.getElementById("scTarget").value = `${nameOf(SC.target)} (${SC.target})`;
  document.getElementById("scChips").innerHTML = SC.cands.map(s => `<span class="px-2 py-0.5 rounded text-xs ${SC.mode === "1m" && !minuteOK(s) ? "bg-gray-900 text-gray-600 line-through" : "bg-gray-800"}">${nameOf(s)} <button onclick="scRemove('${s}')" class="text-gray-400">×</button></span>`).join(" ") +
    ` <button onclick="scPeers()" class="px-2 py-0.5 rounded text-xs bg-gray-700">+ 같은 업종</button> <span class="text-xs text-gray-500">${SC.cands.length}/20</span> <button onclick="sendToOpt()" class="px-2 py-0.5 rounded text-xs bg-purple-700">조합 최적화로 보내기 →</button>`;
  document.getElementById("scPeriods").innerHTML = Object.keys(SC_PER).map(p => `<button onclick="SC.period='${p}';scRender()" class="px-2 py-1 rounded ${p === SC.period ? "bg-blue-700" : "bg-gray-800"}">${p}</button>`).join("");
  document.getElementById("scModeNote").textContent = SC.mode === "1m"
    ? `분봉 · 시차 ±30분 · 국내 종목·KOSPI·KOSDAQ만 (정규장 ${SC_PER[SC.period][1]}거래일)`
    : `일봉 · 시차 ±10일` + (SC.period === "1개월" ? " · 1개월 분봉은 불가: API가 종목당 최근 분봉 4,000행(시간외 포함 약 5~6거래일)만 주고, 서버 메모리 128MB 한도로 늘리지 않음" : "") +
      (["1개월", "3개월"].includes(SC.period) ? " · 관측치가 적어 결과 신뢰도가 낮음" : "");
}

async function runScanner() {
  const st = document.getElementById("scStatus"), btn = document.getElementById("scRun");
  if (SC.mode === "1m" && !minuteOK(SC.target)) { st.textContent = "분봉 모드는 국내 종목 대상만 가능합니다."; return; }
  const cands = SC.cands.filter(s => s !== SC.target && (SC.mode === "1d" || minuteOK(s)));
  if (!cands.length) { st.textContent = "후보를 추가하세요."; return; }
  btn.disabled = true; st.textContent = `데이터 불러오는 중… (${cands.length + 1}개)`;
  let bars, truncated; try { ({ bars, truncated } = await fetchBars(SC.target, cands, SC.period)); } catch (e) { st.textContent = e.message; btn.disabled = false; return; }
  st.textContent = "계산 중… (백그라운드)";
  SC.worker?.terminate(); SC.worker = new Worker("scan-worker.js");
  const t0 = performance.now();
  SC.worker.onmessage = ({ data }) => { btn.disabled = false; SC.last = data; SC.sel = data.rows.find(r => !r.err)?.sym ?? null; scTable(data, cands.length, truncated, Math.round(performance.now() - t0)); };
  SC.worker.onerror = e => { btn.disabled = false; st.textContent = `계산 오류 (${e.message})`; };
  SC.worker.postMessage({ target: SC.target, cands, bars, mode: SC.mode });
}

function scTable(d, nc, truncated, ms) {
  const u = SC.mode === "1d" ? "일" : "분", f2 = v => (v == null ? "—" : v.toFixed(2)), fp = p => (p == null ? "—" : p < 0.001 ? "<0.001" : p.toFixed(3));
  const lagTxt = k => (k > 0 ? `후보 ${k}${u} 선행` : `대상 ${-k}${u} 선행`), sig = p => (p < 0.05 ? "text-green-400 font-semibold" : "text-gray-400");
  document.getElementById("scTable").innerHTML = `<thead class="text-gray-400 text-xs"><tr><th class="text-left">#</th><th class="text-left">후보</th><th class="text-right">N</th><th class="text-right">동시 상관</th>
    <th class="text-right">최대 |상관| 시차</th><th class="text-right">후보 선행 최선</th><th class="text-right">BH 보정 p</th><th class="text-right">그랜저 후보→대상</th><th class="text-right">그랜저 대상→후보</th>
    <th class="text-right">전반/후반</th><th class="text-right">표본외(70/30)</th><th class="text-right">선행 점수</th></tr></thead><tbody>` +
    d.rows.map((r, i) => r.err ? `<tr class="border-t border-gray-800"><td>${i + 1}</td><td>${nameOf(r.sym)}</td><td colspan="10" class="text-gray-500">${r.err}</td></tr>` :
      `<tr class="border-t border-gray-800 hover:bg-gray-800 cursor-pointer" onclick="scSelect('${r.sym}')" data-sym="${r.sym}">
      <td>${i + 1}</td><td>${nameOf(r.sym)}${usDated(r.sym) ? ' <span class="text-yellow-500 text-xs">US</span>' : ""}</td><td class="text-right">${r.n}</td><td class="text-right">${f2(r.r0)}</td>
      <td class="text-right text-xs">${lagTxt(r.best.k)} <b>${f2(r.best.r)}</b></td>
      <td class="text-right text-xs">${r.lead.k}${u} <b>${f2(r.lead.r)}</b> <span class="${sig(r.lead.p)}">${Math.abs(r.lead.r) > 1.96 / Math.sqrt(r.lead.n) ? "±밴드 밖" : "밴드 안"}</span></td>
      <td class="text-right ${sig(r.lead.q)}">${fp(r.lead.q)}</td>
      <td class="text-right"><span class="${sig(r.gxy?.pAdj ?? 1)}">${fp(r.gxy?.pAdj)}</span> <span class="text-xs text-gray-500">p=${r.gxy?.lag ?? "—"}</span></td>
      <td class="text-right"><span class="${sig(r.gyx?.pAdj ?? 1)}">${fp(r.gyx?.pAdj)}</span> <span class="text-xs text-gray-500">p=${r.gyx?.lag ?? "—"}</span></td>
      <td class="text-right text-xs ${r.stable ? "text-green-400" : "text-gray-400"}">${r.h1 ? `${r.h1.k}${u} ${f2(r.h1.r)} / ${r.h2.k}${u} ${f2(r.h2.r)}` : "—"}</td>
      <td class="text-right text-xs ${r.oos ? "text-green-400" : "text-gray-400"}">${r.disc ? `${r.disc.k}${u}: ${f2(r.disc.r)} → ${f2(r.test?.r)} (p ${fp(r.test?.p)})` : "—"}</td>
      <td class="text-right"><b>${r.score}</b> <a href="#" title="선행·후행 탭에서 자세히" class="text-blue-400 text-xs" onclick="event.stopPropagation();openLeadLag('${r.sym}','${SC.target}','${SC.mode}');return false">검정→</a></td></tr>`).join("") + "</tbody>";
  const range = SC.mode === "1d" ? `${d.from} ~ ${d.to}` : `최근 ${Math.round(d.days)}거래일 정규장`;
  document.getElementById("scStatus").textContent = `${nameOf(SC.target)} vs 후보 ${nc}개 · ${range} · 검정 ${d.nTests}개(후보×시차) BH 보정 · 계산 ${ms}ms` +
    (truncated.length ? ` · 행 수 제한으로 앞부분이 잘림: ${truncated.map(nameOf).join(", ")}` : "") + " · 행을 누르면 아래 그래프, '검정→'은 선행·후행 탭" +
    (d.n < (SC.mode === "1m" ? 300 : 120) ? ` · ⚠ 관측치 ${d.n}개로 적음 — 우연한 상관이 나오기 쉬움` : "");
  scCharts(d);
}
const SCC = {};
function scChart(id, cfg) { SCC[id]?.destroy(); SCC[id] = new Chart(document.getElementById(id).getContext("2d"), cfg); }
const heat = r => { if (r == null) return "#111827"; const a = Math.min(1, Math.abs(r) / 0.4); return r > 0 ? `rgba(34,197,94,${a})` : `rgba(239,68,68,${a})`; };
function scCharts(d) {
  const ok = d.rows.filter(r => !r.err), u = SC.mode === "1d" ? "일" : "분", K = SC.mode === "1d" ? 10 : 30;
  // (1) 히트맵: 후보 × 시차
  const ks = [...Array(2 * K + 1).keys()].map(i => i - K);
  document.getElementById("scHeat").innerHTML = `<thead><tr><th class="text-left text-gray-400 pr-2">후보 \\ 시차(${u})</th>${ks.map(k => `<th class="text-gray-500 font-normal" style="min-width:${SC.mode === "1d" ? 26 : 13}px">${SC.mode === "1m" && k % 5 ? "" : k}</th>`).join("")}</tr></thead><tbody>` +
    ok.map(r => { const m = new Map(r.ccf.map(c => [c.k, c])), band = 1.96 / Math.sqrt(r.n || 1);
      return `<tr class="cursor-pointer" onclick="scSelect('${r.sym}')"><td class="pr-2 whitespace-nowrap ${r.sym === SC.sel ? "text-blue-400" : ""}">${nameOf(r.sym)}</td>` + ks.map(k => { const c = k === 0 ? { r: r.r0 } : m.get(k) ?? {};
        const mark = k === 0 ? "" : c.q < 0.05 ? "★" : Math.abs(c.r ?? 0) > band ? "·" : "";
        return `<td title="${nameOf(r.sym)} 시차 ${k}${u}: r=${c.r == null ? "—" : c.r.toFixed(3)}${c.q != null ? `, BH p=${c.q.toFixed(3)}` : ""}" style="background:${heat(c.r)};${k === 0 ? "outline:1px solid #64748b" : ""}" class="text-center text-[10px] leading-5">${mark}</td>`; }).join("") + "</tr>"; }).join("") + "</tbody>";
  // (2) 순위 막대: 선행 점수 + 최선 선행 상관
  scChart("scRank", { type: "bar", data: { labels: ok.map(r => nameOf(r.sym)), datasets: [
      { label: "선행 점수 (0~100)", data: ok.map(r => r.score), backgroundColor: "#3b82f6", xAxisID: "x" },
      { label: `최선 선행 상관 (후보가 앞섬)`, data: ok.map(r => r.lead.r), backgroundColor: ok.map(r => (r.lead.q < 0.05 ? "#22c55e" : "#64748b")), xAxisID: "x2" }] },
    options: { indexAxis: "y", animation: false, onClick: (e, el) => el[0] && scSelect(ok[el[0].index].sym),
      plugins: { title: { display: true, text: "후보 순위 (초록 = BH 보정 p<0.05)", color: "#cbd5e1" }, legend: { labels: { color: "#cbd5e1" } } },
      scales: { x: { min: 0, max: 100, position: "bottom", ticks: { color: "#3b82f6" }, grid: { color: "#2a2e3a" } }, x2: { min: -0.5, max: 0.5, position: "top", ticks: { color: "#94a3b8" }, grid: { display: false } }, y: { ticks: { color: "#cbd5e1" } } } } });
  scDetail();
}
function scSelect(sym) { SC.sel = sym; for (const tr of document.querySelectorAll("#scTable tr[data-sym]")) tr.classList.toggle("bg-gray-800", tr.dataset.sym === sym); scCharts(SC.last); }
function scDetail() {
  const d = SC.last, r = d?.rows.find(x => x.sym === SC.sel); if (!r || r.err) return;
  const u = SC.mode === "1d" ? "일" : "분", band = 1.96 / Math.sqrt(r.n), m = new Map(r.ccf.map(c => [c.k, c.r])), K = SC.mode === "1d" ? 10 : 30;
  const ks = [...Array(2 * K + 1).keys()].map(i => i - K), vals = ks.map(k => (k === 0 ? r.r0 : m.get(k) ?? null));
  document.getElementById("scSelName").textContent = `${nameOf(r.sym)} → ${nameOf(SC.target)}`;
  scChart("scCcf", { type: "bar", data: { labels: ks.map(k => (k > 0 ? `+${k}` : `${k}`)), datasets: [
      { label: "상관", data: vals, backgroundColor: vals.map((v, i) => (ks[i] === r.lead.k ? "#f59e0b" : Math.abs(v ?? 0) > band ? "#22c55e" : "#475569")) },
      { type: "line", label: "+1.96/√n", data: ks.map(() => band), borderColor: "#ef4444", borderDash: [4, 4], pointRadius: 0, borderWidth: 1 },
      { type: "line", label: "−1.96/√n", data: ks.map(() => -band), borderColor: "#ef4444", borderDash: [4, 4], pointRadius: 0, borderWidth: 1 }] },
    options: { animation: false, plugins: { title: { display: true, text: `교차상관 corr(대상_t, 후보_{t−k}) · k>0 = 후보가 ${u} 앞섬 · 주황 = 최선 선행 시차`, color: "#cbd5e1" }, legend: { display: false } },
      scales: { x: { ticks: { color: "#94a3b8", font: { size: 9 } }, grid: { display: false } }, y: { ticks: { color: "#94a3b8" }, grid: { color: "#2a2e3a" } } } } });
  // 겹쳐보기: 누적 수익률을 표준화, 후보는 최선 선행 시차 k만큼 뒤로 밀어(후보_{t−k}를 t에) 표시
  const k = r.lead.k, y = d.series[SC.target], x = d.series[r.sym], idx = [];
  for (let t = 0; t < y.length; t++) if (d.labels[t] != null) idx.push(t);
  const cum = (a, sh) => { let c = 0; return idx.map(t => { const v = a[t - sh]; if (v != null) c += v; return c; }); };
  const z = a => { const mu = a.reduce((s, v) => s + v, 0) / a.length, sd = Math.sqrt(a.reduce((s, v) => s + (v - mu) ** 2, 0) / a.length) || 1; return a.map(v => (v - mu) / sd); };
  const lab = idx.map(t => (SC.mode === "1d" ? d.labels[t] : new Date(d.labels[t] * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })));
  scChart("scOverlay", { type: "line", data: { labels: lab, datasets: [
      { label: `${nameOf(SC.target)} (대상)`, data: z(cum(y, 0)), borderColor: "#f8fafc", borderWidth: 2, pointRadius: 0 },
      { label: `${nameOf(r.sym)} ${k}${u} 뒤로 이동`, data: z(cum(x, k)), borderColor: "#f59e0b", borderWidth: 1.5, pointRadius: 0 },
      { label: `${nameOf(r.sym)} 원래 시점`, data: z(cum(x, 0)), borderColor: "#64748b", borderWidth: 1, borderDash: [3, 3], pointRadius: 0 }] },
    options: { animation: false, interaction: { mode: "index", intersect: false }, plugins: { title: { display: true, text: `누적 수익률 표준화 겹쳐보기 (후보를 ${k}${u} 늦춰 그림, 같은 축이면 선행 관계)`, color: "#cbd5e1" }, legend: { labels: { color: "#cbd5e1", boxWidth: 10 } } },
      scales: { x: { ticks: { color: "#94a3b8", maxTicksLimit: 8 }, grid: { color: "#2a2e3a" } }, y: { ticks: { color: "#94a3b8" }, grid: { color: "#2a2e3a" } } } } });
}

// 공통: 기간에 맞는 봉을 8개씩 나눠 받고, 분봉은 대상 기준 최근 N 거래일·정규장만 남김. (조합 최적화 탭도 사용)
async function fetchBars(target, cands, period) {
  const [mode, days] = SC_PER[period], from = Math.floor(Date.now() / 1000) - days * 86400 - (mode === "1m" ? 4 * 86400 : 0);
  const syms = [target, ...cands], bars = {}, truncated = [];
  try { for (let i = 0; i < syms.length; i += 8) { const part = syms.slice(i, i + 8);
      const r = await api(`bars?iv=${mode}&symbols=${encodeURIComponent(part.join(","))}&from=${from}`);
      for (const s of part) { bars[s] = r.data[s]?.bars ?? []; if (r.data[s]?.truncated) truncated.push(s); } } }
  catch (e) { throw new Error(`데이터 오류 (${e.message})`); }
  if (mode === "1m") { const keep = new Set([...new Set(bars[target].map(b => kst(b[0])))].sort().slice(-days));
    for (const s of syms) bars[s] = bars[s].filter(b => { const d = kst(b[0]), hm = (b[0] + 9 * 3600) % 86400; return keep.has(d) && hm >= 9 * 3600 && hm <= 15.5 * 3600; });
  } else { const cut = Math.floor(Date.now() / 1000) - days * 86400; bars[target] = bars[target].filter(b => b[0] >= cut); }
  if ((bars[target]?.length ?? 0) < 15) throw new Error("대상 데이터가 부족합니다 (분봉 백필 전이거나 휴장).");
  return { bars, truncated, mode };
}
