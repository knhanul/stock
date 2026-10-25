// 선행·후행 탭: 두 시계열의 교차상관, 그랜저 인과, VAR/IRF, 롤링 안정성. 계산은 모두 브라우저에서.
const L = { charts: {}, x: "IDX:SOX", y: "000660", period: "3Y", iv: "1d" };
const LL_PERIODS = { "5D": 5, "1M": 31, "1Y": 366, "3Y": 1096, "5Y": 1827, "10Y": 3653 };
const usDated = s => /^(IDX:|MAC:)/.test(s) || s === "RATE:US10Y";
const isLevel = s => s.startsWith("RATE:");  // 금리는 차분(%p), 나머지는 로그수익률
const isKRStock = s => /^[0-9A-Z]{6}$/.test(s) && /\d/.test(s);

async function ensureSymbols() { if (!A.symbols) { A.symbols = await api("symbols"); A.all = [...A.symbols.stocks.map(s => ({ ...s, group: s.sectors.join("·") })), ...A.symbols.indices]; } }
function fillList(id) { document.getElementById(id).innerHTML = A.all.map(x => `<option value="${x.name} (${x.symbol})"></option>`).join(""); }

async function initLeadLag() {
  try { await ensureSymbols(); } catch (e) { document.getElementById("llStatus").textContent = `목록 오류 (${e.message})`; return; }
  fillList("llList");
  document.getElementById("llPeriods").innerHTML = Object.keys(LL_PERIODS).map(p => `<button data-lp="${p}" class="px-2 py-1 rounded bg-gray-800">${p === "5D" ? "5일(분봉)" : p}</button>`).join("");
  document.getElementById("llPeriods").onclick = e => { const p = e.target.dataset.lp; if (p) { L.period = p; runLeadLag(); } };
  for (const k of ["x", "y"]) document.getElementById(`ll${k.toUpperCase()}`).onchange = e => { const s = pick(e.target.value); if (s) { L[k] = s; runLeadLag(); } };
  L.ready = true; runLeadLag();
}
function openLeadLag(x, y, iv) { L.x = x; L.y = y; L.period = iv === "1m" ? "5D" : "3Y"; showTab("leadlag"); if (L.ready) runLeadLag(); }

function alignPair(bx, by, iv) {
  // 축: 국내 날짜가 있으면 그쪽(미국 날짜 시리즈는 '그 날짜 이전 마지막 종가'로). 둘 다 미국이면 같은 날짜끼리.
  if (iv === "1m") { const m = new Map(bx.map(b => [b[0], b[1]])); return by.filter(b => m.has(b[0])).map(b => [b[0], m.get(b[0]), b[1]]); }
  const kx = usDated(L.x), ky = usDated(L.y);
  const [base, other, otherUS, swap] = (!ky || kx) ? [by, bx, kx && !ky, false] : [bx, by, true, true];
  const ok = other.map(b => kst(b[0])), out = []; let j = -1;
  for (const b of base) { const k = kst(b[0]); while (j + 1 < ok.length && (otherUS ? ok[j + 1] < k : ok[j + 1] <= k)) j++;
    if (j >= 0 && (otherUS || ok[j] === k)) out.push(swap ? [k, b[1], other[j][1]] : [k, other[j][1], b[1]]); }
  return out;
}
const tr = (sym, a) => a.map((v, i) => (i ? (isLevel(sym) ? v - a[i - 1] : Math.log(v / a[i - 1])) : null)).slice(1);

async function runLeadLag() {
  const st = document.getElementById("llStatus");
  document.getElementById("llX").value = `${nameOf(L.x)} (${L.x})`; document.getElementById("llY").value = `${nameOf(L.y)} (${L.y})`;
  for (const b of document.querySelectorAll("[data-lp]")) b.classList.toggle("bg-blue-700", b.dataset.lp === L.period);
  L.iv = L.period === "5D" ? "1m" : "1d";
  if (L.iv === "1m" && !(isKRStock(L.x) && isKRStock(L.y))) { st.textContent = "분봉은 국내 종목끼리만 가능합니다 (지수·거시 지표는 일봉뿐)."; return; }
  const days = LL_PERIODS[L.period], from = Math.floor(Date.now() / 1000) - days * 86400 - (L.iv === "1m" ? 4 * 86400 : 0);
  st.textContent = "불러오는 중…";
  let res; try { res = await api(`bars?iv=${L.iv}&symbols=${encodeURIComponent(L.x + "," + L.y)}&from=${from}`); } catch (e) { st.textContent = `데이터 오류 (${e.message})`; return; }
  const rows = alignPair(res.data[L.x]?.bars ?? [], res.data[L.y]?.bars ?? [], L.iv).filter(r => r[1] > 0 || isLevel(L.x)).filter(r => r[2] > 0 || isLevel(L.y));
  const x = tr(L.x, rows.map(r => r[1])), y = tr(L.y, rows.map(r => r[2])), dates = rows.slice(1).map(r => r[0]);
  const n = x.length; if (n < 60) { st.textContent = `공통 관측치가 ${n}개로 부족합니다 (최소 60).`; return; }
  const unit = L.iv === "1d" ? "일" : "분", nx = nameOf(L.x), ny = nameOf(L.y);

  // 1) 교차상관 corr(y_t, x_{t-k}); k>0 = X가 k봉 선행
  const lags = [...Array(21).keys()].map(i => i - 10), band = 1.96 / Math.sqrt(n);
  const cc = lags.map(k => S.corr(y, y.map((_, t) => x[t - k] ?? null)).c);
  llBar("llCcf", lags.map(k => (k > 0 ? `X ${k}${unit} 선행` : k < 0 ? `Y ${-k}${unit} 선행` : "동시")), cc, band);
  // 2) 그랜저
  const g = [1, 2, 3, 4, 5].map(p => ({ p, xy: S.granger(y, x, p), yx: S.granger(x, y, p) }));
  const pv = v => (v == null ? "—" : `<span class="${v.p < 0.05 ? "text-green-400 font-semibold" : "text-gray-400"}">${v.p < 0.001 ? "<0.001" : v.p.toFixed(3)}</span> <span class="text-gray-500 text-xs">F=${v.F.toFixed(2)}</span>`);
  document.getElementById("llGranger").innerHTML = `<thead class="text-gray-400"><tr><th class="text-left">시차 p</th><th class="text-right">X→Y p값</th><th class="text-right">Y→X p값</th></tr></thead>` +
    g.map(r => `<tr class="border-t border-gray-800"><td>${r.p}</td><td class="text-right">${pv(r.xy)}</td><td class="text-right">${pv(r.yx)}</td></tr>`).join("");
  // 3) VAR(p) AIC, IRF + 부트스트랩
  const data = x.map((v, i) => [v, y[i]]);
  const fits = [1, 2, 3, 4, 5].map(p => S.varFit(data, p, 5)).filter(Boolean);
  const best = fits.reduce((a, b) => (b.aic < a.aic ? b : a)), v = S.varFit(data, best.p), H = 10;
  const irf = S.irf(v, H); let bands = null;
  if (n <= 3000) { st.textContent = "부트스트랩 계산 중…"; await new Promise(r => setTimeout(r, 0)); bands = S.bootIrf(data, v, H, 200); }
  const hs = [...Array(H + 1).keys()];
  const scale = s => (isLevel(s) ? 1 : 100);
  const mk = (resp, shock, sym, color) => [{ label: "반응", data: hs.map(h => irf[h][resp][shock] * scale(sym)), color, width: 2.5 },
    ...(bands ? [{ label: "90% 하단", data: hs.map(h => bands[h][resp][shock][0] * scale(sym)), color: "#64748b", dash: true }, { label: "90% 상단", data: hs.map(h => bands[h][resp][shock][1] * scale(sym)), color: "#64748b", dash: true }] : [])];
  const u = s => (isLevel(s) ? "%p" : "%");
  llLine("llIrfXY", hs, mk(1, 0, L.y, "#22c55e"), `X 1σ 충격 → Y 반응 (${u(L.y)})`);
  llLine("llIrfYX", hs, mk(0, 1, L.x, "#3b82f6"), `Y 1σ 충격 → X 반응 (${u(L.x)})`);
  // 4) 롤링 안정성
  const W = L.iv === "1d" ? Math.min(250, Math.floor(n / 3)) : Math.min(390, Math.floor(n / 3)), step = Math.max(1, Math.floor(W / 10)), roll = [];
  for (let e = W; e <= n; e += step) { const xs = x.slice(e - W, e), ys = y.slice(e - W, e);
    roll.push({ d: L.iv === "1d" ? dates[e - 1] : new Date(dates[e - 1] * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }),
      c1: S.corr(ys, ys.map((_, t) => xs[t - 1] ?? null)).c, c0: S.corr(ys, xs).c, gp: S.granger(ys, xs, best.p)?.p }); }
  llLine("llRoll", roll.map(r => r.d), [{ label: "동시 상관", data: roll.map(r => r.c0), color: "#94a3b8" }, { label: `X(t-1)→Y 상관`, data: roll.map(r => r.c1), color: "#22c55e", width: 2 },
    { label: "그랜저 X→Y p값", data: roll.map(r => r.gp), color: "#f59e0b", axis: "y1" }], `롤링 ${W}${unit} 창`, true);
  const sig = roll.filter(r => r.gp < 0.05).length;
  const kBest = lags.reduce((a, k, i) => (Math.abs(cc[i] ?? 0) > Math.abs(cc[lags.indexOf(a)] ?? 0) && k !== 0 ? k : a), 1);
  const g1 = g[best.p - 1];
  document.getElementById("llSummary").innerHTML = `<ul class="list-disc ml-5 space-y-1">
    <li>공통 관측치 <b>${n}</b>개 (${dates[0]} ~ ${dates.at(-1)}), 변환: X=${isLevel(L.x) ? "차분(%p)" : "로그수익률"}, Y=${isLevel(L.y) ? "차분(%p)" : "로그수익률"}. 유의 띠 ±${band.toFixed(3)}.</li>
    <li>동시 상관 ${cc[10]?.toFixed(2)}, X 1${unit} 선행 상관 ${cc[11]?.toFixed(2)}, Y 1${unit} 선행 상관 ${cc[9]?.toFixed(2)}. 0 제외 최대 |상관| 시차: ${kBest > 0 ? `X ${kBest}${unit} 선행` : `Y ${-kBest}${unit} 선행`} (${cc[lags.indexOf(kBest)]?.toFixed(2)}).</li>
    <li>VAR 시차 p=<b>${best.p}</b> (AIC, 최대 5). 그랜저 X→Y p=${g1.xy?.p.toFixed(3)}, Y→X p=${g1.yx?.p.toFixed(3)}.</li>
    <li>롤링 창 ${roll.length}개 중 X→Y 그랜저 p&lt;0.05 비율 ${roll.length ? Math.round((sig / roll.length) * 100) : 0}% — 낮으면 관계가 기간에 따라 불안정.</li>
    <li>IRF: 촐레스키 분해(순서 X→Y, X가 동시 충격을 먼저 받음)${bands ? ", 잔차 부트스트랩 200회 90% 구간" : " — 관측치가 많아 부트스트랩 생략 (구간 없음)"}.</li></ul>`;
  st.textContent = `출처: 토스증권(국내), 한국투자증권(미국 지수·환율·금리), FRED(달러지수 대용·WTI) · NAS DB` + (L.iv === "1d" && (usDated(L.x) !== usDated(L.y)) ? " · 미국 날짜 시리즈는 국내 각 날짜에 '직전 미국 종가'로 맞춤" : "");
}

function llBar(id, labels, vals, band) {
  if (L.charts[id]) L.charts[id].destroy();
  L.charts[id] = new Chart(document.getElementById(id).getContext("2d"), { type: "bar",
    data: { labels, datasets: [{ label: "상관", data: vals, backgroundColor: vals.map(v => (Math.abs(v ?? 0) > band ? "#22c55e" : "#475569")) },
      { type: "line", label: `+1.96/√n`, data: labels.map(() => band), borderColor: "#ef4444", borderDash: [4, 4], pointRadius: 0, borderWidth: 1 },
      { type: "line", label: `−1.96/√n`, data: labels.map(() => -band), borderColor: "#ef4444", borderDash: [4, 4], pointRadius: 0, borderWidth: 1 }] },
    options: { animation: false, plugins: { title: { display: true, text: "교차상관 corr(Y_t, X_{t−k})", color: "#cbd5e1" }, legend: { display: false } },
      scales: { x: { ticks: { color: "#94a3b8", maxRotation: 60, font: { size: 9 } }, grid: { display: false } }, y: { ticks: { color: "#94a3b8" }, grid: { color: "#2a2e3a" } } } } });
}
function llLine(id, labels, sets, title, twoAxes) {
  if (L.charts[id]) L.charts[id].destroy();
  L.charts[id] = new Chart(document.getElementById(id).getContext("2d"), { type: "line",
    data: { labels, datasets: sets.map(s => ({ label: s.label, data: s.data, borderColor: s.color, borderWidth: s.width ?? 1.5, pointRadius: 0, borderDash: s.dash ? [4, 4] : [], yAxisID: s.axis ?? "y", spanGaps: true })) },
    options: { animation: false, interaction: { mode: "index", intersect: false }, plugins: { title: { display: true, text: title, color: "#cbd5e1" }, legend: { labels: { color: "#cbd5e1", boxWidth: 10 } } },
      scales: { x: { ticks: { color: "#94a3b8", maxTicksLimit: 8 }, grid: { color: "#2a2e3a" } }, y: { ticks: { color: "#94a3b8" }, grid: { color: "#2a2e3a" } },
        ...(twoAxes ? { y1: { position: "right", min: 0, max: 1, ticks: { color: "#f59e0b" }, grid: { display: false } } } : {}) } } });
}
