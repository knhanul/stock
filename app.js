// 실제 데이터: 서버의 nuni-trade 수집기가 토스증권 Open API 로 받아 data/market.json 에 내보낸다 (1분마다 갱신).
// 토스가 제공하지 않는 항목(VIX, SOX·나스닥 지수 원본)은 "제공 안 됨" 으로 표시하고 숫자를 만들어내지 않는다.
const DATA_URL = "data/market.json";
let data = null;
let stocks = [];
let market = null;

const sma = (arr, n) => arr.length >= n ? arr.slice(-n).reduce((a, b) => a + b, 0) / n : null;
const ret = (arr, n) => arr.length > n ? (arr.at(-1) / arr.at(-1 - n) - 1) * 100 : null;
function dir(a, b, band = 0.01) {
  if (a === null || b === null) return "neutral";
  if (a > b * (1 + band)) return "up";
  if (a < b * (1 - band)) return "down";
  return "neutral";
}

function closesWithLast(s) {
  const closes = s.daily.map(r => r[4]);
  // 장중이면 마지막 일봉 종가 대신 최신 분봉 가격
  if (s.daily.length && s.daily.at(-1)[0] === s.lastDate) closes[closes.length - 1] = s.last;
  else if (s.last !== null) closes.push(s.last);
  return closes;
}

function build() {
  const kospi = data.indices.find(i => i.symbol === "KOSPI");
  const kospiCloses = closesWithLast(kospi);
  const kospiR20 = ret(kospiCloses, 20);
  stocks = data.stocks.map(s => {
    const c = closesWithLast(s);
    const ma5 = sma(c, 5), ma20 = sma(c, 20), ma60 = sma(c, 60), ma120 = sma(c, 120);
    const r20 = ret(c, 20);
    const excess = r20 !== null && kospiR20 !== null ? r20 - kospiR20 : null;
    return {
      symbol: s.symbol, name: s.name, price: s.last, change: s.changePct ?? 0, volume: s.volume,
      long: dir(c.at(-1), ma120), mid: dir(ma20, ma60), short: dir(c.at(-1), ma5, 0.005),
      excess, rs: excess === null ? 0.5 : Math.max(0, Math.min(1, 0.5 + excess / 20)),
      lastTs: s.lastTs, lastDate: s.lastDate, intraday: s.intraday,
    };
  });
  const p = sym => data.proxies.find(x => x.symbol === sym);
  const u = sym => (data.usIndices ?? []).find(x => x.symbol === sym && x.last != null);
  market = { kospi, kosdaq: data.indices.find(i => i.symbol === "KOSDAQ"), qqq: p("QQQ"), soxx: p("SOXX"),
    comp: u("IDX:COMP"), sox: u("IDX:SOX"), vix: u("IDX:VIX"), spx: u("IDX:SPX") };
}

async function load() {
  try {
    const res = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error(res.status);
    data = await res.json();
    build();
    render();
  } catch (e) {
    document.getElementById("dataStatus").textContent = `데이터를 불러오지 못했습니다 (${e.message}).`;
  }
}

function setCard(id, s, digits = 2) {
  const v = document.getElementById(id), c = document.getElementById(id + "Chg");
  if (!s || s.last === null) { v.textContent = "제공 안 됨"; c.textContent = ""; return; }
  v.textContent = s.last.toLocaleString(undefined, { maximumFractionDigits: digits });
  c.textContent = s.changePct === null ? "—" : formatChg(s.changePct);
  c.className = "text-sm " + (s.changePct === null ? "neutral" : chgClass(s.changePct));
}

function render() {
  setCard("kospi", market.kospi);
  // 실제 지수(KIS) 우선, 없으면 ETF 대용(토스)
  const nas = market.comp ?? market.qqq, sox = market.sox ?? market.soxx;
  setCard("nasdaq", nas);
  setCard("sox", sox);
  document.getElementById("nasdaqLabel").textContent = market.comp ? "(나스닥 종합 · KIS)" : "(QQQ ETF 대용)";
  document.getElementById("soxLabel").textContent = market.sox ? "(필라델피아 반도체 · KIS)" : "(SOXX ETF 대용)";
  document.getElementById("nasdaqDate").textContent = nas ? `미국 ${nas.lastDate} 종가` + (market.spx ? ` · S&P500 ${market.spx.last.toLocaleString()} ${formatChg(market.spx.changePct ?? 0)}` : "") : "";
  document.getElementById("soxDate").textContent = sox ? `미국 ${sox.lastDate} 종가` : "";
  if (market.vix) {
    setCard("vix", market.vix);
    document.getElementById("vixNote").textContent = `미국 ${market.vix.lastDate} 종가 · KIS`;
  } else {
    document.getElementById("vix").textContent = "제공 안 됨";
    document.getElementById("vixNote").textContent = "데이터 없음 · 국면 판단에서 제외";
  }

  const regime = getRegime();
  const badge = document.getElementById("regimeBadge");
  badge.textContent = regime.label;
  badge.className = `px-3 py-1 rounded-full text-sm font-medium ${regime.class}`;

  document.getElementById("stocksGrid").innerHTML = stocks.map(s => `
    <div class="card p-4">
      <div class="flex justify-between items-start">
        <div>
          <div class="font-semibold">${s.name}</div>
          <div class="text-xs text-gray-400">${s.symbol}</div>
        </div>
        <span class="text-xs px-2 py-0.5 rounded ${s.change >= 0 ? 'signal-buy' : 'signal-sell'}">
          ${formatChg(s.change)}
        </span>
      </div>
      <div class="text-2xl font-bold mt-2">${s.price === null ? "—" : s.price.toLocaleString()}</div>
      <div class="text-xs text-gray-400 mt-1">거래량 ${fmtVol(s.volume)} · ${s.lastTs ? fmtTime(s.lastTs) : s.lastDate}</div>
      <div class="mt-3 flex gap-1 text-xs">
        <span class="px-2 py-0.5 rounded bg-gray-800" title="종가 vs 120일선">장 ${labelTF(s.long)}</span>
        <span class="px-2 py-0.5 rounded bg-gray-800" title="20일선 vs 60일선">중 ${labelTF(s.mid)}</span>
        <span class="px-2 py-0.5 rounded bg-gray-800" title="현재가 vs 5일선">단 ${labelTF(s.short)}</span>
      </div>
      <div class="mt-2 text-xs text-gray-400">코스피 대비 20일 초과수익 ${s.excess === null ? "—" : (s.excess >= 0 ? "+" : "") + s.excess.toFixed(1) + "%p"}</div>
    </div>
  `).join("");

  document.getElementById("timeframeTable").innerHTML = `
    <table class="w-full">
      <thead class="text-gray-400 text-left">
        <tr><th class="pb-2">종목</th><th>장기</th><th>중기</th><th>단기</th><th>정렬</th></tr>
      </thead>
      <tbody>
        ${stocks.map(s => {
          const aligned = s.long === "up" && s.mid !== "down" && s.short !== "down";
          return `<tr class="border-t border-gray-800">
            <td class="py-2">${s.name}</td>
            <td>${icon(s.long)}</td><td>${icon(s.mid)}</td><td>${icon(s.short)}</td>
            <td class="${aligned ? 'text-green-400' : 'text-gray-500'}">${aligned ? '정렬' : '관망'}</td>
          </tr>`;
        }).join("")}
      </tbody>
    </table>
    <p class="text-xs text-gray-500 mt-2">장기: 현재가 vs 120일선 · 중기: 20일선 vs 60일선 · 단기: 현재가 vs 5일선 (±1%/0.5% 이내는 →)</p>`;

  document.getElementById("signalOutput").textContent = JSON.stringify(generateSignals(), null, 2);
  document.getElementById("lastUpdate").textContent = `데이터 ${new Date(data.generatedAt).toLocaleString("ko-KR")}`;
  const r = data.ranges["005930"];
  document.getElementById("dataStatus").textContent =
    `출처: ${data.source} · 일봉 ${r["1d"].from?.slice(0, 10)}~, 분봉 ${r["1m"].from?.slice(0, 10)}~ 적재 · ` +
    (market.comp && market.sox && market.vix ? `VIX·SOX·나스닥·S&P500: ${data.usIndicesSource}` : `일부 미국 지수 미수신 → ETF(SOXX·QQQ) 대용 표시`);
  drawChart();
  drawIntraday();
}

function getRegime() {
  const soxChg = (market.sox ?? market.soxx)?.changePct, qqqChg = (market.comp ?? market.qqq)?.changePct, kospiChg = market.kospi?.changePct;
  if (market.vix && market.vix.last > 25) return { label: "위험 회피", class: "bg-red-900 text-red-200" };
  if (soxChg == null || qqqChg == null) return { label: "국면 판단 불가", class: "bg-gray-800 text-gray-300" };
  if (soxChg > 0.5 && qqqChg > 0) return { label: "매수 허용", class: "bg-green-900 text-green-200" };
  if (soxChg < -1 || (kospiChg != null && kospiChg < -1.5)) return { label: "매수 제한", class: "bg-orange-900 text-orange-200" };
  return { label: "관망", class: "bg-yellow-900 text-yellow-200" };
}

function generateSignals() {
  const allowBuy = getRegime().label === "매수 허용";
  return stocks.map(s => {
    const aligned = s.long === "up" && s.mid !== "down";
    let action = "hold", reason = "국면 또는 정렬 부족", confidence = 0.3;
    if (allowBuy && aligned && s.rs > 0.7) {
      action = "buy"; reason = "국면 통과 + 타임프레임 정렬 + 코스피 대비 강세";
      confidence = Math.min(0.85, 0.5 + s.rs * 0.3);
    } else if (s.short === "down" && s.mid === "down") {
      action = "sell"; reason = "단기·중기 하락 정렬"; confidence = 0.65;
    }
    return { symbol: s.symbol, name: s.name, action, confidence: Number(confidence.toFixed(2)), size: action === "buy" ? 0.3 : 0, reason };
  });
}

function drawChart() {
  const ctx = document.getElementById("relativeChart").getContext("2d");
  if (window._chart) window._chart.destroy();
  window._chart = new Chart(ctx, {
    type: "bar",
    data: { labels: stocks.map(s => s.name), datasets: [{ label: "코스피 대비 20일 초과수익(%p)",
      data: stocks.map(s => s.excess === null ? null : Number(s.excess.toFixed(2))),
      backgroundColor: stocks.map(s => (s.excess ?? 0) >= 0 ? "#22c55e" : "#ef4444") }] },
    options: { plugins: { legend: { display: false } },
      scales: { y: { ticks: { color: "#94a3b8" }, grid: { color: "#2a2e3a" } }, x: { ticks: { color: "#94a3b8" }, grid: { display: false } } } }
  });
}

function drawIntraday() {
  const el = document.getElementById("intradayChart");
  if (!el) return;
  const series = [...stocks.map(s => ({ name: s.name, rows: s.intraday })),
    { name: "코스피", rows: market.kospi.intraday }];
  const colors = ["#3b82f6", "#a855f7", "#22c55e", "#94a3b8"];
  if (window._ichart) window._ichart.destroy();
  window._ichart = new Chart(el.getContext("2d"), {
    type: "line",
    data: { datasets: series.map((s, i) => {
      const base = s.rows[0]?.[1];
      return { label: s.name, borderColor: colors[i], pointRadius: 0, borderWidth: 1.5,
        data: s.rows.map(r => ({ x: r[0] * 1000, y: base ? (r[1] / base - 1) * 100 : null })) };
    }) },
    options: { parsing: false, animation: false,
      plugins: { legend: { labels: { color: "#cbd5e1" } } },
      scales: { x: { type: "linear", ticks: { color: "#94a3b8", callback: v => fmtTime(v / 1000) }, grid: { color: "#2a2e3a" } },
        y: { ticks: { color: "#94a3b8", callback: v => v.toFixed(1) + "%" }, grid: { color: "#2a2e3a" } } } }
  });
  const d = stocks[0]?.lastDate;
  document.getElementById("intradayDate").textContent = d ? `${d} · 첫 분봉 대비 등락 (1분봉)` : "";
}

function fmtTime(ts) { return new Date(ts * 1000).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Seoul" }); }
function fmtVol(v) { if (v == null) return "—"; return v >= 1e6 ? (v / 1e6).toFixed(1) + "M" : v >= 1e3 ? (v / 1e3).toFixed(0) + "K" : String(v); }
function formatChg(v) { return (v >= 0 ? "+" : "") + v.toFixed(2) + "%"; }
function chgClass(v) { return v >= 0 ? "positive" : "negative"; }
function labelTF(t) { return t === "up" ? "↑" : t === "down" ? "↓" : "→"; }
function icon(t) { return t === "up" ? '<span class="text-green-400">↑</span>' : t === "down" ? '<span class="text-red-400">↓</span>' : '<span class="text-gray-400">→</span>'; }
function copySignals() { navigator.clipboard.writeText(document.getElementById("signalOutput").textContent); }

load();
setInterval(load, 60_000);

// ── 관심 섹터 (반도체 · 석유화학) ─────────────────────────────
let uni = null;
const uniState = { sector: "전체", sub: "전체", sort: "marketCap", q: "" };

async function loadUniverse() {
  try {
    const res = await fetch(`data/universe.json?t=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error(res.status);
    uni = await res.json();
    fillUniControls();
    renderUniverse();
  } catch (e) {
    document.getElementById("uniNote").textContent = `종목 목록을 불러오지 못했습니다 (${e.message}).`;
  }
}

function fillUniControls() {
  const sec = document.getElementById("uniSector"), sub = document.getElementById("uniSub");
  if (sec.options.length) return;
  sec.innerHTML = ["전체", ...uni.sectors].map(x => `<option>${x}</option>`).join("");
  sub.innerHTML = ["전체", ...uni.subSectors].map(x => `<option>${x}</option>`).join("");
  sec.onchange = e => { uniState.sector = e.target.value; renderUniverse(); };
  sub.onchange = e => { uniState.sub = e.target.value; renderUniverse(); };
  document.getElementById("uniSort").onchange = e => { uniState.sort = e.target.value; renderUniverse(); };
  document.getElementById("uniSearch").oninput = e => { uniState.q = e.target.value.trim(); renderUniverse(); };
}

const fmtCap = v => v == null ? "—" : v >= 1e12 ? (v / 1e12).toFixed(1) + "조" : (v / 1e8).toFixed(0) + "억";
const pct = v => v == null ? '<span class="neutral">—</span>' : `<span class="${chgClass(v)}">${formatChg(v)}</span>`;

function renderUniverse() {
  let rows = uni.stocks.filter(s =>
    (uniState.sector === "전체" || s.sectors.includes(uniState.sector)) &&
    (uniState.sub === "전체" || s.subs.includes(uniState.sub)) &&
    (!uniState.q || s.name.includes(uniState.q) || s.symbol.includes(uniState.q)));
  const k = uniState.sort;
  rows = [...rows].sort((a, b) => (b[k] ?? -Infinity) - (a[k] ?? -Infinity));
  const minuteDone = uni.stocks.filter(s => s.minute.done).length;
  document.getElementById("uniCount").textContent = `${rows.length} / ${uni.stocks.length}종목`;
  document.getElementById("uniTable").innerHTML = `
    <thead class="text-gray-400 text-left sticky top-0 bg-[#1a1d27]"><tr>
      <th class="py-1">종목</th><th>섹터</th><th class="text-right">현재가</th><th class="text-right">등락</th>
      <th class="text-right">20일</th><th class="text-right">60일</th><th class="text-right">시총</th><th class="text-right">분봉 보유</th></tr></thead>
    <tbody>${rows.map(s => `
      <tr class="border-t border-gray-800 hover:bg-gray-800 cursor-pointer" onclick="openDetail('${s.symbol}')">
        <td class="py-1">${s.name} <span class="text-xs text-gray-500">${s.symbol}</span></td>
        <td class="text-xs text-gray-400">${[...s.sectors, ...s.subs].join(" · ")}</td>
        <td class="text-right">${s.last == null ? "—" : s.last.toLocaleString()}</td>
        <td class="text-right">${pct(s.changePct)}</td><td class="text-right">${pct(s.r20)}</td><td class="text-right">${pct(s.r60)}</td>
        <td class="text-right">${fmtCap(s.marketCap)}</td>
        <td class="text-right text-xs ${s.minute.done ? "text-green-400" : "text-gray-500"}">${s.minute.from ? s.minute.from.slice(0, 10) + "~" : "대기"}${s.minute.done ? "" : s.minute.from ? " (적재중)" : ""}</td>
      </tr>`).join("")}</tbody>`;
  document.getElementById("uniNote").textContent =
    `출처: 토스증권 섹터 분류·캔들 · 갱신 ${new Date(uni.generatedAt).toLocaleString("ko-KR")} · 분봉 전체 적재 완료 ${minuteDone}/${uni.stocks.length}종목 (시총 큰 순서로 적재 중, 거래 없는 분은 저장 안 함) · 서버 디스크 ${uni.diskPct ?? "—"}%`;
}

async function openDetail(symbol) {
  const res = await fetch(`data/sym/${symbol}.json?t=${Date.now()}`, { cache: "no-store" });
  const box = document.getElementById("uniDetail");
  box.classList.remove("hidden");
  if (!res.ok) { document.getElementById("uniDetailTitle").textContent = `${symbol}: 아직 데이터 파일이 없습니다`; return; }
  const s = await res.json();
  document.getElementById("uniDetailTitle").textContent =
    `${s.name} (${s.symbol}) ${s.last == null ? "" : s.last.toLocaleString()} ${s.changePct == null ? "" : formatChg(s.changePct)}`;
  if (window._ud) window._ud.destroy();
  window._ud = new Chart(document.getElementById("uniDaily").getContext("2d"), {
    type: "line", data: { labels: s.daily.map(r => r[0]), datasets: [{ data: s.daily.map(r => r[4]), borderColor: "#3b82f6", pointRadius: 0, borderWidth: 1.5 }] },
    options: { animation: false, plugins: { legend: { display: false } }, scales: { x: { ticks: { color: "#94a3b8", maxTicksLimit: 6 } }, y: { ticks: { color: "#94a3b8" } } } } });
  if (window._ui) window._ui.destroy();
  document.getElementById("uniIntraTitle").textContent = s.intraday.length ? `분봉 ${s.lastDate}` : "분봉 아직 없음";
  window._ui = new Chart(document.getElementById("uniIntra").getContext("2d"), {
    type: "line", data: { datasets: [{ data: s.intraday.map(r => ({ x: r[0] * 1000, y: r[1] })), borderColor: "#22c55e", pointRadius: 0, borderWidth: 1.5 }] },
    options: { parsing: false, animation: false, plugins: { legend: { display: false } },
      scales: { x: { type: "linear", ticks: { color: "#94a3b8", callback: v => fmtTime(v / 1000) } }, y: { ticks: { color: "#94a3b8" } } } } });
  box.scrollIntoView({ behavior: "smooth", block: "nearest" });
}
function closeDetail() { document.getElementById("uniDetail").classList.add("hidden"); }

loadUniverse();
setInterval(loadUniverse, 300_000);
