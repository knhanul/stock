// 선행 스캐너 탭: 대상 1개 vs 후보 최대 20개. 데이터는 /api/bars (8개씩 나눠 요청), 계산은 Web Worker.
const SC = { target: "000660", cands: [], mode: "1d", period: "3Y", worker: null, ready: false, last: null };
const SC_P = { "1d": { "1Y": 366, "3Y": 1096, "5Y": 1827, "10Y": 3653 }, "1m": { "3일": 3, "5일": 5 } };
const minuteOK = s => isKRStock(s) || s === "KOSPI" || s === "KOSDAQ";

async function initScanner() {
  const st = document.getElementById("scStatus");
  try { await ensureSymbols(); } catch (e) { st.textContent = `목록 오류 (${e.message})`; return; }
  fillList("scList");
  const peers = A.symbols.stocks.filter(s => s.symbol !== "000660" && s.subs.some(x => /장비/.test(x))).slice(0, 4).map(s => s.symbol);
  SC.cands = ["IDX:SOX", "FX:USDKRW", "005930", "KOSPI", ...peers];
  document.getElementById("scTarget").onchange = e => { const s = pick(e.target.value); if (s) { SC.target = s; scRender(); } };
  document.getElementById("scAdd").onchange = e => { const s = pick(e.target.value); if (s && s !== SC.target && !SC.cands.includes(s) && SC.cands.length < 20) SC.cands.push(s); e.target.value = ""; scRender(); };
  document.getElementById("scMode").onchange = e => { SC.mode = e.target.value; SC.period = Object.keys(SC_P[SC.mode])[SC.mode === "1d" ? 1 : 1]; scRender(); };
  document.getElementById("scRun").onclick = runScanner;
  SC.ready = true; scRender();
}
function scRemove(s) { SC.cands = SC.cands.filter(x => x !== s); scRender(); }
function scPeers() { const me = A.symbols.stocks.find(s => s.symbol === SC.target), sub = me?.subs?.[0]; if (!sub) return;
  for (const s of A.symbols.stocks) if (s.symbol !== SC.target && s.subs.includes(sub) && !SC.cands.includes(s.symbol) && SC.cands.length < 20) SC.cands.push(s.symbol); scRender(); }
function scRender() {
  document.getElementById("scTarget").value = `${nameOf(SC.target)} (${SC.target})`;
  document.getElementById("scChips").innerHTML = SC.cands.map(s => `<span class="px-2 py-0.5 rounded text-xs ${SC.mode === "1m" && !minuteOK(s) ? "bg-gray-900 text-gray-600 line-through" : "bg-gray-800"}">${nameOf(s)} <button onclick="scRemove('${s}')" class="text-gray-400">×</button></span>`).join(" ") +
    ` <button onclick="scPeers()" class="px-2 py-0.5 rounded text-xs bg-gray-700">+ 같은 업종</button> <span class="text-xs text-gray-500">${SC.cands.length}/20</span>`;
  document.getElementById("scPeriods").innerHTML = Object.keys(SC_P[SC.mode]).map(p => `<button onclick="SC.period='${p}';scRender()" class="px-2 py-1 rounded ${p === SC.period ? "bg-blue-700" : "bg-gray-800"}">${p}</button>`).join("");
}

async function runScanner() {
  const st = document.getElementById("scStatus"), btn = document.getElementById("scRun");
  if (SC.mode === "1m" && !minuteOK(SC.target)) { st.textContent = "분봉 모드는 국내 종목 대상만 가능합니다."; return; }
  const cands = SC.cands.filter(s => s !== SC.target && (SC.mode === "1d" || minuteOK(s)));
  if (!cands.length) { st.textContent = "후보를 추가하세요."; return; }
  const days = SC_P[SC.mode][SC.period], from = Math.floor(Date.now() / 1000) - days * 86400 - (SC.mode === "1m" ? 4 * 86400 : 0);
  const syms = [SC.target, ...cands], bars = {}; let truncated = [];
  btn.disabled = true; st.textContent = `데이터 불러오는 중… (${syms.length}개)`;
  try { for (let i = 0; i < syms.length; i += 8) { const part = syms.slice(i, i + 8);
      const r = await api(`bars?iv=${SC.mode}&symbols=${encodeURIComponent(part.join(","))}&from=${from}`);
      for (const s of part) { bars[s] = r.data[s]?.bars ?? []; if (r.data[s]?.truncated) truncated.push(s); } } }
  catch (e) { st.textContent = `데이터 오류 (${e.message})`; btn.disabled = false; return; }
  if (SC.mode === "1m") {  // 대상 기준 최근 N 거래일, 정규장만
    const keep = new Set([...new Set(bars[SC.target].map(b => kst(b[0])))].sort().slice(-days));
    for (const s of syms) bars[s] = bars[s].filter(b => { const d = kst(b[0]), hm = (b[0] + 9 * 3600) % 86400; return keep.has(d) && hm >= 9 * 3600 && hm <= 15.5 * 3600; });
  } else { const cut = Math.floor(Date.now() / 1000) - days * 86400; bars[SC.target] = bars[SC.target].filter(b => b[0] >= cut); }
  if ((bars[SC.target]?.length ?? 0) < 60) { st.textContent = "대상 데이터가 부족합니다."; btn.disabled = false; return; }
  st.textContent = "계산 중… (백그라운드)";
  SC.worker?.terminate(); SC.worker = new Worker("scan-worker.js");
  const t0 = performance.now();
  SC.worker.onmessage = ({ data }) => { btn.disabled = false; SC.last = data; scTable(data, cands.length, truncated, Math.round(performance.now() - t0)); };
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
      `<tr class="border-t border-gray-800 hover:bg-gray-800 cursor-pointer" onclick="openLeadLag('${r.sym}','${SC.target}','${SC.mode}')">
      <td>${i + 1}</td><td>${nameOf(r.sym)}${usDated(r.sym) ? ' <span class="text-yellow-500 text-xs">US</span>' : ""}</td><td class="text-right">${r.n}</td><td class="text-right">${f2(r.r0)}</td>
      <td class="text-right text-xs">${lagTxt(r.best.k)} <b>${f2(r.best.r)}</b></td>
      <td class="text-right text-xs">${r.lead.k}${u} <b>${f2(r.lead.r)}</b> <span class="${sig(r.lead.p)}">${Math.abs(r.lead.r) > 1.96 / Math.sqrt(r.lead.n) ? "±밴드 밖" : "밴드 안"}</span></td>
      <td class="text-right ${sig(r.lead.q)}">${fp(r.lead.q)}</td>
      <td class="text-right"><span class="${sig(r.gxy?.pAdj ?? 1)}">${fp(r.gxy?.pAdj)}</span> <span class="text-xs text-gray-500">p=${r.gxy?.lag ?? "—"}</span></td>
      <td class="text-right"><span class="${sig(r.gyx?.pAdj ?? 1)}">${fp(r.gyx?.pAdj)}</span> <span class="text-xs text-gray-500">p=${r.gyx?.lag ?? "—"}</span></td>
      <td class="text-right text-xs ${r.stable ? "text-green-400" : "text-gray-400"}">${r.h1 ? `${r.h1.k}${u} ${f2(r.h1.r)} / ${r.h2.k}${u} ${f2(r.h2.r)}` : "—"}</td>
      <td class="text-right text-xs ${r.oos ? "text-green-400" : "text-gray-400"}">${r.disc ? `${r.disc.k}${u}: ${f2(r.disc.r)} → ${f2(r.test?.r)} (p ${fp(r.test?.p)})` : "—"}</td>
      <td class="text-right"><b>${r.score}</b></td></tr>`).join("") + "</tbody>";
  const range = SC.mode === "1d" ? `${d.from} ~ ${d.to}` : `최근 ${Math.round(d.days)}거래일 정규장`;
  document.getElementById("scStatus").textContent = `${nameOf(SC.target)} vs 후보 ${nc}개 · ${range} · 검정 ${d.nTests}개(후보×시차) BH 보정 · 계산 ${ms}ms` +
    (truncated.length ? ` · 행 수 제한으로 앞부분이 잘림: ${truncated.map(nameOf).join(", ")}` : "") + " · 행을 누르면 선행·후행 탭으로";
}
