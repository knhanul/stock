// 종목 분석 탭: 대상 종목 vs 비교 대상 (국내 종목·지수, 미국 지수). 데이터는 /api/ (NAS MySQL 읽기 전용).
const A = { symbols: null, target: null, comps: [], period: "1Y", win: 20, charts: {} };
const PERIODS = { "1D": { iv: "1m", days: 1 }, "5D": { iv: "1m", days: 5 }, "1M": { iv: "1d", days: 31 }, "3M": { iv: "1d", days: 92 },
  "6M": { iv: "1d", days: 183 }, "1Y": { iv: "1d", days: 366 }, "3Y": { iv: "1d", days: 1096 }, "5Y": { iv: "1d", days: 1827 } };
const COLORS = ["#f8fafc", "#3b82f6", "#22c55e", "#f59e0b", "#a855f7", "#ef4444", "#14b8a6", "#ec4899"];
const isUS = s => /^(IDX:|MAC:)/.test(s) || s === "RATE:US10Y";  // 미국 날짜 기준 시리즈
const kst = ts => new Date(ts * 1000 + 9 * 3600e3).toISOString().slice(0, 10);

function showTab(name) {
  document.getElementById("tabDash").classList.toggle("hidden", name !== "dash");
  document.getElementById("tabAnalysis").classList.toggle("hidden", name !== "analysis");
  document.getElementById("tabLeadlag").classList.toggle("hidden", name !== "leadlag");
  document.getElementById("tabMacro").classList.toggle("hidden", name !== "macro");
  document.getElementById("tabScanner").classList.toggle("hidden", name !== "scanner");
  document.getElementById("tabOpt").classList.toggle("hidden", name !== "opt");
  document.getElementById("tabStrategy").classList.toggle("hidden", name !== "strategy");
  document.getElementById("tabApprovals").classList.toggle("hidden", name !== "approvals");
  document.getElementById("tabCollect").classList.toggle("hidden", name !== "collect");
  for (const b of document.querySelectorAll("[data-tab]")) b.classList.toggle("bg-blue-700", b.dataset.tab === name);
  if (name === "analysis" && !A.target) initAnalysis();
  if (name === "leadlag" && !L.ready) initLeadLag();
  if (name === "macro" && !M.ready) initMacro();
  if (name === "scanner" && !SC.ready) initScanner();
  if (name === "opt" && !OP.ready) initOpt();
  if (name === "strategy" && !STR.ready) initStrategy();
  if (name === "approvals") apLoad(AP.page);
  if (name === "collect") coInit();
}

async function api(path) {
  const r = await fetch(`api/${path}`, { cache: "no-store" });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error ?? r.status);
  return r.json();
}

const nameOf = sym => A.all.find(x => x.symbol === sym)?.name ?? sym;

async function initAnalysis() {
  try {
    await ensureSymbols();
  } catch (e) { document.getElementById("anStatus").textContent = `목록을 불러오지 못했습니다 (${e.message})`; return; }
  const dl = document.getElementById("anList");
  dl.innerHTML = A.all.map(x => `<option value="${x.name} (${x.symbol})"></option>`).join("");
  document.getElementById("anPeriods").innerHTML = Object.keys(PERIODS).map(p =>
    `<button data-p="${p}" class="px-2 py-1 rounded bg-gray-800">${p === "1D" ? "1일(분봉)" : p === "5D" ? "5일(분봉)" : p}</button>`).join("");
  document.getElementById("anPeriods").onclick = e => { if (e.target.dataset.p) { A.period = e.target.dataset.p; run(); } };
  document.getElementById("anWin").onchange = e => { A.win = Number(e.target.value); run(); };
  document.getElementById("anTarget").onchange = e => { const s = pick(e.target.value); if (s) setTarget(s, true); };
  document.getElementById("anAdd").onchange = e => { const s = pick(e.target.value); if (s && s !== A.target && !A.comps.includes(s) && A.comps.length < 7) { A.comps.push(s); run(); } e.target.value = ""; };
  setTarget("005930", true);
}

function pick(v) {
  const m = /\(([^)]+)\)\s*$/.exec(v);
  const sym = m ? m[1] : v.trim();
  return A.all.some(x => x.symbol === sym) ? sym : null;
}

function setTarget(sym, defaults) {
  A.target = sym;
  document.getElementById("anTarget").value = `${nameOf(sym)} (${sym})`;
  if (defaults) {
    const me = A.symbols.stocks.find(s => s.symbol === sym);
    const sub = me?.subs?.[0];
    const peers = sub ? A.symbols.stocks.filter(s => s.symbol !== sym && s.subs.includes(sub)).slice(0, 3).map(s => s.symbol) : [];
    A.comps = [...peers, "KOSPI", "IDX:SOX"].filter(s => s !== sym);
  }
  run();
}

function removeComp(sym) { A.comps = A.comps.filter(s => s !== sym); run(); }

// ── 계산 ─────────────────────────────────────────
function align(target, comps, iv) {
  // 대상의 시점(일자/분)을 기준축으로. 국내는 같은 시점(없으면 직전 값), 미국 지수는 "그 날짜보다 이전의 마지막 종가"(전일 종가).
  const keyOf = iv === "1d" ? b => kst(b[0]) : b => b[0];
  const axis = target.map(keyOf);
  const tVals = target.map(b => b[1]);
  const series = {};
  for (const [sym, bars] of Object.entries(comps)) {
    const keys = bars.map(keyOf), vals = bars.map(b => b[1]);
    const out = []; let j = -1;
    for (const k of axis) {
      while (j + 1 < keys.length && (isUS(sym) && iv === "1d" ? keys[j + 1] < k : keys[j + 1] <= k)) j++;
      out.push(j >= 0 ? vals[j] : null);
    }
    series[sym] = out;
  }
  return { axis, tVals, series };
}

const rets = a => a.map((v, i) => (i && a[i - 1] && v ? v / a[i - 1] - 1 : null));
function stats(a) { const x = a.filter(v => v != null); const m = x.reduce((s, v) => s + v, 0) / (x.length || 1);
  return { m, sd: Math.sqrt(x.reduce((s, v) => s + (v - m) ** 2, 0) / Math.max(1, x.length - 1)), n: x.length }; }
function corrBeta(y, x) {
  const p = y.map((v, i) => [v, x[i]]).filter(([a, b]) => a != null && b != null);
  if (p.length < 5) return { corr: null, beta: null, n: p.length };
  const my = p.reduce((s, q) => s + q[0], 0) / p.length, mx = p.reduce((s, q) => s + q[1], 0) / p.length;
  let cov = 0, vx = 0, vy = 0;
  for (const [a, b] of p) { cov += (a - my) * (b - mx); vx += (b - mx) ** 2; vy += (a - my) ** 2; }
  return { corr: vx && vy ? cov / Math.sqrt(vx * vy) : null, beta: vx ? cov / vx : null, n: p.length };
}
function mdd(a) { let peak = -Infinity, dd = 0; for (const v of a) { if (v == null) continue; peak = Math.max(peak, v); dd = Math.min(dd, v / peak - 1); } return dd; }
function leadLag(y, x) {
  let best = { k: 0, c: -2 };
  for (let k = -3; k <= 3; k++) {
    const xs = y.map((_, i) => x[i - k] ?? null);
    const c = corrBeta(y, xs).corr;
    if (c != null && c > best.c) best = { k, c };
  }
  return best;
}

// ── 실행 ─────────────────────────────────────────
async function run() {
  const st = document.getElementById("anStatus");
  document.getElementById("anComps").innerHTML = A.comps.map((s, i) =>
    `<span class="px-2 py-0.5 rounded bg-gray-800 text-xs" style="border-left:3px solid ${COLORS[i + 1]}">${nameOf(s)} <button onclick="removeComp('${s}')" class="text-gray-400">×</button></span>`).join(" ");
  for (const b of document.querySelectorAll("[data-p]")) b.classList.toggle("bg-blue-700", b.dataset.p === A.period);
  if (!A.target) return;
  const P = PERIODS[A.period];
  const from = Math.floor(Date.now() / 1000) - P.days * 86400 - (P.iv === "1m" ? 4 * 86400 : 0);  // 분봉: 주말 여유
  st.textContent = "불러오는 중…";
  let res;
  try { res = await api(`bars?iv=${P.iv}&symbols=${encodeURIComponent([A.target, ...A.comps].join(","))}&from=${from}`); }
  catch (e) { st.textContent = `데이터를 불러오지 못했습니다 (${e.message})`; return; }
  let tBars = res.data[A.target]?.bars ?? [];
  if (P.iv === "1m") {  // 최근 N 거래일만
    const days = [...new Set(tBars.map(b => kst(b[0])))].slice(-P.days);
    tBars = tBars.filter(b => days.includes(kst(b[0])));
  } else {
    const cut = Math.floor(Date.now() / 1000) - P.days * 86400;
    tBars = tBars.filter(b => b[0] >= cut);
  }
  if (tBars.length < 3) { st.textContent = P.iv === "1m" ? "이 종목은 분봉 데이터가 아직 없습니다 (백필 대기 중)." : "데이터가 부족합니다."; clearCharts(); return; }
  const comps = Object.fromEntries(A.comps.map(s => [s, res.data[s]?.bars ?? []]));
  const { axis, tVals, series } = align(tBars, comps, P.iv);
  const rebase = a => { const b = a.find(v => v != null); return a.map(v => (v == null || !b ? null : (v / b) * 100)); };
  const labels = P.iv === "1d" ? axis : axis.map(t => new Date(t * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }));
  const all = [[A.target, tVals], ...A.comps.map(s => [s, series[s]])];

  draw("anChart", labels, all.map(([s, v], i) => ({ label: nameOf(s), data: rebase(v), color: COLORS[i], width: i ? 1.5 : 2.5 })), "100 = 시작");
  const tR = rebase(tVals);
  draw("anRS", labels, A.comps.map((s, i) => { const c = rebase(series[s]); return { label: `vs ${nameOf(s)}`, data: tR.map((v, k) => (v != null && c[k] ? (v / c[k]) * 100 : null)), color: COLORS[i + 1] }; }), "상대강도 (100 위=대상 우위)");
  const yR = rets(tVals);
  draw("anCorr", labels, A.comps.map((s, i) => { const xR = rets(series[s]);
    return { label: nameOf(s), data: yR.map((_, k) => (k >= A.win ? corrBeta(yR.slice(k - A.win + 1, k + 1), xR.slice(k - A.win + 1, k + 1)).corr : null)), color: COLORS[i + 1] }; }), `롤링 상관계수 (${A.win}${P.iv === "1d" ? "일" : "분"})`, [-1, 1]);

  const ann = P.iv === "1d" ? Math.sqrt(252) : 1;
  const row = (s, v, i) => {
    const r = rets(v), sd = stats(r).sd * ann;
    const first = v.find(x => x != null), last = [...v].reverse().find(x => x != null);
    const cb = i ? corrBeta(yR, r) : {}, ll = i ? leadLag(yR, r) : null;
    return `<tr class="border-t border-gray-800"><td class="py-1"><span style="color:${COLORS[i]}">■</span> ${nameOf(s)}</td>
      <td class="text-right ${chgClass((last / first - 1) * 100)}">${first && last ? formatChg((last / first - 1) * 100) : "—"}</td>
      <td class="text-right">${(sd * 100).toFixed(1)}%</td><td class="text-right negative">${(mdd(v) * 100).toFixed(1)}%</td>
      <td class="text-right">${cb.corr == null ? "—" : cb.corr.toFixed(2)}</td><td class="text-right">${cb.beta == null ? "—" : cb.beta.toFixed(2)}</td>
      <td class="text-right text-xs text-gray-400">${ll == null || ll.c < -1 ? "—" : ll.k === 0 ? "동시" : ll.k > 0 ? `비교가 ${ll.k}${P.iv === "1d" ? "일" : "분"} 선행` : `대상이 ${-ll.k}${P.iv === "1d" ? "일" : "분"} 선행`}${i ? ` <a href="#" class="text-blue-400" onclick="openLeadLag('${s}','${A.target}','${P.iv}');return false">검정→</a>` : ""}</td></tr>`;
  };
  document.getElementById("anTable").innerHTML = `<thead class="text-gray-400 text-left"><tr><th>종목</th><th class="text-right">기간수익</th>
    <th class="text-right">변동성${P.iv === "1d" ? "(연율)" : "(분)"}</th><th class="text-right">최대낙폭</th><th class="text-right">상관</th><th class="text-right">베타</th><th class="text-right">선후행(±3)</th></tr></thead>
    <tbody>${all.map(([s, v], i) => row(s, v, i)).join("")}</tbody>`;
  const hasUS = A.comps.some(isUS);
  st.textContent = `${labels[0]} ~ ${labels.at(-1)} · ${tVals.length}개 ${P.iv === "1d" ? "일봉" : "분봉"} · 출처: 토스증권(국내), 한국투자증권(미국 지수·환율·금리), FRED(달러지수·WTI) · NAS DB` +
    (hasUS ? (P.iv === "1d" ? " · 미국 지수는 국내 각 날짜에 '직전 미국 종가'로 맞춤(시차 반영)" : " · 분봉 구간에서 미국 지수는 일봉뿐이라 같은 값으로 이어짐") : "") +
    (P.iv === "1m" ? " · 거래 없는 분은 직전 값으로 채움" : "");
}

function clearCharts() { for (const k of Object.keys(A.charts)) { A.charts[k].destroy(); delete A.charts[k]; } document.getElementById("anTable").innerHTML = ""; }
function draw(id, labels, sets, title, yRange) {
  if (A.charts[id]) A.charts[id].destroy();
  A.charts[id] = new Chart(document.getElementById(id).getContext("2d"), {
    type: "line",
    data: { labels, datasets: sets.map(s => ({ label: s.label, data: s.data, borderColor: s.color, borderWidth: s.width ?? 1.5, pointRadius: 0, spanGaps: true })) },
    options: { animation: false, interaction: { mode: "index", intersect: false },
      plugins: { title: { display: true, text: title, color: "#cbd5e1" }, legend: { labels: { color: "#cbd5e1", boxWidth: 10 } } },
      scales: { x: { ticks: { color: "#94a3b8", maxTicksLimit: 8 }, grid: { color: "#2a2e3a" } },
        y: { ...(yRange ? { min: yRange[0], max: yRange[1] } : {}), ticks: { color: "#94a3b8" }, grid: { color: "#2a2e3a" } } } } });
}
