// 경제지표 탭: FOMC 이벤트 스터디 + 월간 지표(수준). 이벤트·지표는 수집기가 FRED/연준에서 받아 NAS DB에 저장한 것.
const M = { charts: {}, target: "005930", mode: "abn", ev: null, series: "CPIAUCSL" };
async function initMacro() {
  const st = document.getElementById("mcStatus");
  try { await ensureSymbols(); M.ev = await api("events?type=FOMC"); } catch (e) { st.textContent = `불러오기 오류 (${e.message})`; return; }
  fillList("mcList");
  document.getElementById("mcTarget").onchange = e => { const s = pick(e.target.value); if (s) { M.target = s; runEvent(); } };
  document.getElementById("mcMode").onchange = e => { M.mode = e.target.value; runEvent(); };
  document.getElementById("mcSeries").onchange = e => { M.series = e.target.value; runMonthly(); };
  M.ready = true; runEvent(); runMonthly();
}
async function runEvent() {
  const st = document.getElementById("mcStatus");
  document.getElementById("mcTarget").value = `${nameOf(M.target)} (${M.target})`;
  st.textContent = "불러오는 중…";
  let res; try { res = await api(`bars?iv=1d&symbols=${encodeURIComponent(M.target + ",KOSPI")}&from=${Math.floor(Date.parse("2014-10-01") / 1000)}`); } catch (e) { st.textContent = `데이터 오류 (${e.message})`; return; }
  const tb = res.data[M.target]?.bars ?? [], kb = new Map((res.data.KOSPI?.bars ?? []).map(b => [kst(b[0]), b[1]]));
  const d = tb.map(b => kst(b[0])), px = tb.map(b => b[1]);
  const kp = d.map(x => kb.get(x) ?? null);
  const r = px.map((v, i) => (i && px[i - 1] ? v / px[i - 1] - 1 : null)), rk = kp.map((v, i) => (i && v && kp[i - 1] ? v / kp[i - 1] - 1 : null));
  const ar = r.map((v, i) => (v == null ? null : M.mode === "abn" ? (rk[i] == null ? null : v - rk[i]) : v));
  const W0 = -5, W1 = 10, taus = [...Array(W1 - W0 + 1).keys()].map(i => i + W0);
  const groups = { up: [], down: [], hold: [] }, rows = [];
  for (const e of M.ev.events) {
    const i0 = d.findIndex(x => x > e.date);  // 발표는 미국 오후 2시 = 한국 다음날 새벽 → 첫 국내 거래일이 0일
    if (i0 < 0 || i0 + W0 < 1 || i0 + W1 >= d.length) continue;
    let c = 0; const car = []; let bad = false;
    for (const t of taus) { const v = ar[i0 + t]; if (v == null) { bad = true; break; } c += v; car.push(c * 100); }
    if (bad) continue;
    const g = e.surprise > 0 ? "up" : e.surprise < 0 ? "down" : "hold"; groups[g].push(car);
    rows.push({ ...e, d0: d[i0], car0: car[5], car10: car.at(-1) });
  }
  const mean = a => a.reduce((s, v) => s + v, 0) / a.length, sd = a => Math.sqrt(a.reduce((s, v) => s + (v - mean(a)) ** 2, 0) / Math.max(1, a.length - 1));
  const G = [["up", "인상", "#ef4444"], ["down", "인하", "#3b82f6"], ["hold", "동결", "#94a3b8"]].filter(([k]) => groups[k].length);
  if (M.charts.car) M.charts.car.destroy();
  M.charts.car = new Chart(document.getElementById("mcCar").getContext("2d"), { type: "line",
    data: { labels: taus.map(t => (t === 0 ? "0일" : t > 0 ? `+${t}` : `${t}`)), datasets: G.map(([k, nm, c]) => ({ label: `${nm} (N=${groups[k].length})`, data: taus.map((_, j) => mean(groups[k].map(a => a[j]))), borderColor: c, borderWidth: 2, pointRadius: 2 })) },
    options: { animation: false, interaction: { mode: "index", intersect: false }, plugins: { title: { display: true, text: `평균 누적${M.mode === "abn" ? "초과" : ""}수익률 CAR (%) · ${nameOf(M.target)}`, color: "#cbd5e1" }, legend: { labels: { color: "#cbd5e1" } } },
      scales: { x: { ticks: { color: "#94a3b8" }, grid: { color: "#2a2e3a" } }, y: { ticks: { color: "#94a3b8" }, grid: { color: "#2a2e3a" } } } } });
  const f = v => `<span class="${v > 0 ? "positive" : v < 0 ? "negative" : ""}">${v >= 0 ? "+" : ""}${v.toFixed(2)}</span>`;
  document.getElementById("mcStats").innerHTML = `<thead class="text-gray-400"><tr><th class="text-left">결정</th><th class="text-right">N</th><th class="text-right">CAR(0일) 평균</th><th class="text-right">CAR(+10) 평균</th><th class="text-right">표준편차</th><th class="text-right">t값</th><th class="text-right">양(+) 비율</th></tr></thead>` +
    G.map(([k, nm]) => { const x = groups[k].map(a => a.at(-1)), x0 = groups[k].map(a => a[5]), m = mean(x), s = sd(x);
      return `<tr class="border-t border-gray-800"><td>${nm}</td><td class="text-right">${x.length}</td><td class="text-right">${f(mean(x0))}</td><td class="text-right">${f(m)}</td><td class="text-right">${s.toFixed(2)}</td><td class="text-right">${x.length > 1 ? (m / (s / Math.sqrt(x.length))).toFixed(2) : "—"}</td><td class="text-right">${Math.round((x.filter(v => v > 0).length / x.length) * 100)}%</td></tr>`; }).join("");
  document.getElementById("mcEvents").innerHTML = `<thead class="text-gray-400"><tr><th class="text-left">FOMC(미국)</th><th class="text-left">국내 0일</th><th class="text-left">결정</th><th class="text-right">상단</th><th class="text-right">CAR(0)</th><th class="text-right">CAR(+10)</th></tr></thead>` +
    [...rows].reverse().map(e => `<tr class="border-t border-gray-800"><td>${e.date}</td><td>${e.d0}</td><td>${e.label}</td><td class="text-right">${Number(e.value).toFixed(2)}%</td><td class="text-right">${f(e.car0)}</td><td class="text-right">${f(e.car10)}</td></tr>`).join("");
  st.textContent = `FOMC ${M.ev.events.length}회 (${M.ev.events[0]?.date} ~ ${M.ev.events.at(-1)?.date}) 중 창(−5~+10일)이 모두 있는 ${rows.length}회 사용 · 출처: 연준 일정 + FRED 기준금리 상단(DFEDTARU), 주가 토스증권`;
}
async function runMonthly() {
  let m; try { m = await api(`macro?series=${M.series}`); } catch (e) { return; }
  const sel = document.getElementById("mcSeries"); if (!sel.options.length) sel.innerHTML = m.all.map(s => `<option value="${s.id}">${s.name}</option>`).join("");
  const v = m.values.slice(-180), isIdx = /CPI/.test(M.series);
  const data = isIdx ? v.map((x, i) => { const p = m.values[m.values.length - v.length + i - 12]; return p ? (x.value / p.value - 1) * 100 : null; })
    : M.series === "PAYEMS" ? v.map((x, i) => { const p = m.values[m.values.length - v.length + i - 1]; return p ? x.value - p.value : null; }) : v.map(x => x.value);
  if (M.charts.mon) M.charts.mon.destroy();
  M.charts.mon = new Chart(document.getElementById("mcMonthly").getContext("2d"), { type: M.series === "PAYEMS" ? "bar" : "line",
    data: { labels: v.map(x => x.d.slice(0, 7)), datasets: [{ label: m.name, data, borderColor: "#f59e0b", backgroundColor: "#f59e0b", borderWidth: 2, pointRadius: 0 }] },
    options: { animation: false, plugins: { title: { display: true, text: `${m.name} — ${isIdx ? "전년 대비 %" : M.series === "PAYEMS" ? "전월 대비 증감(천 명)" : "%"} (기준월, 발표일 아님)`, color: "#cbd5e1" }, legend: { display: false } },
      scales: { x: { ticks: { color: "#94a3b8", maxTicksLimit: 10 }, grid: { color: "#2a2e3a" } }, y: { ticks: { color: "#94a3b8" }, grid: { color: "#2a2e3a" } } } } });
}
