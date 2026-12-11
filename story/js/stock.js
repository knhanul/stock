// ─────────────────────────────────────────────
// 종목 상세: stock.html?code=028050
//   data/universe.json (표 수치) + data/stocks/<코드>.json (가격·공시·뉴스·재무·이야기)
//   차트: TradingView lightweight-charts v4 (js/vendor 에 파일로 포함)
// ─────────────────────────────────────────────
const CODE = new URLSearchParams(location.search).get("code");
const DART = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=";
let D = null, ROW = null, N = 63, ch1, ch2, sCandle, sVol, sMa20, sMa60, sEx, sStk, sIdx;

// 이동평균 (전체 데이터로 계산한 뒤 기간만큼 잘라 보여줌 → 짧은 기간에도 60일선이 정확)
function ma(rows, n) { const out = []; let sum = 0; rows.forEach((r, i) => { sum += r[4]; if (i >= n) sum -= rows[i - n][4]; if (i >= n - 1) out.push({ time: r[0], value: +(sum / n).toFixed(2) }); }); return out; }
// 공시일이 휴일이면 다음 거래일에 표시
function toTrading(d, days) { const s = `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}`; return days.find(x => x >= s) || null; }
const chartOpt = el => ({
  width: el.clientWidth, height: el.clientHeight, layout: { background: { color: "#1a1d27" }, textColor: "#cbd5e1", fontSize: 11 },
  grid: { vertLines: { color: "#232838" }, horzLines: { color: "#232838" } }, rightPriceScale: { borderColor: "#2a2e3a" },
  timeScale: { borderColor: "#2a2e3a" }, localization: { locale: "ko-KR", dateFormat: "yyyy-MM-dd" }, crosshair: { mode: 0 },
});

function drawCharts() {
  const rows = D.ohlc, days = rows.map(r => r[0]);
  const start = Math.max(0, rows.length - (N + 1)), view = rows.slice(start), from = view[0][0];
  // ① 봉차트
  sCandle.setData(view.map(r => ({ time: r[0], open: r[1], high: r[2], low: r[3], close: r[4] })));
  sVol.setData(view.map((r, i) => ({ time: r[0], value: r[5], color: (i && r[4] < view[i - 1][4]) ? "#3182f655" : "#f0445255" })));
  sMa20.setData(ma(rows, 20).filter(p => p.time >= from)); sMa60.setData(ma(rows, 60).filter(p => p.time >= from));
  // 중요 공시 표시 (같은 날 여러 건이면 하나로)
  const byDay = {};
  D.discs.filter(x => x.important).forEach(x => { const t = toTrading(x.date, days); if (t && t >= from) (byDay[t] = byDay[t] || []).push(x); });
  sCandle.setMarkers(Object.keys(byDay).sort().map(t => ({ time: t, position: "belowBar", color: byDay[t].some(x => x.summary) ? "#FC6719" : "#7fb2ff", shape: "arrowUp", text: byDay[t].length > 1 ? String(byDay[t].length) : "" })));
  ch1._byDay = byDay; ch1.timeScale().fitContent();
  // ② 초과선: 기간 시작 = 100
  const idx = Object.fromEntries(D.index), p0 = view[0][4]; let i0 = null; for (const r of view) { if (idx[r[0]]) { i0 = idx[r[0]]; break; } }
  const ex = [], st = [], ix = [];
  view.forEach(r => { const iv = idx[r[0]]; if (!iv || !i0) return; const a = r[4] / p0 * 100, b = iv / i0 * 100; st.push({ time: r[0], value: +a.toFixed(2) }); ix.push({ time: r[0], value: +b.toFixed(2) }); ex.push({ time: r[0], value: +(a / b * 100).toFixed(2) }); });
  sEx.setData(ex); sStk.setData(st); sIdx.setData(ix); ch2.timeScale().fitContent();
  const last = ex[ex.length - 1];
  document.getElementById("exNote").textContent = last ? `이 기간 초과수익 ${pct(last.value / 100 - 1)} (지수: ${D.market === "KOSDAQ" ? "코스닥" : "코스피"})` : "";
}

function setupCharts() {
  const el = document.getElementById("chart"), el2 = document.getElementById("chart2");
  ch1 = LightweightCharts.createChart(el, chartOpt(el));
  sCandle = ch1.addCandlestickSeries({ upColor: "#f04452", downColor: "#3182f6", borderVisible: false, wickUpColor: "#f04452", wickDownColor: "#3182f6" });
  sVol = ch1.addHistogramSeries({ priceScaleId: "vol", priceFormat: { type: "volume" } });
  ch1.priceScale("vol").applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
  sCandle.priceScale().applyOptions({ scaleMargins: { top: 0.05, bottom: 0.25 } });
  sMa20 = ch1.addLineSeries({ color: "#f5c542", lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
  sMa60 = ch1.addLineSeries({ color: "#a78bfa", lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
  // 봉을 누르면 그날 공시 보여주기
  ch1.subscribeClick(p => {
    if (!p.time) return; const t = typeof p.time === "string" ? p.time : `${p.time.year}-${String(p.time.month).padStart(2, "0")}-${String(p.time.day).padStart(2, "0")}`;
    const list = (ch1._byDay || {})[t]; if (!list) return; showPop(t, list);
  });
  ch2 = LightweightCharts.createChart(el2, chartOpt(el2));
  sIdx = ch2.addLineSeries({ color: "#8b93a7", lineWidth: 1, priceLineVisible: false });
  sStk = ch2.addLineSeries({ color: "#7fb2ff", lineWidth: 1, priceLineVisible: false });
  sEx = ch2.addLineSeries({ color: "#FC6719", lineWidth: 2 });
  sEx.createPriceLine({ price: 100, color: "#55607a", lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
  new ResizeObserver(() => { ch1.applyOptions({ width: el.clientWidth, height: el.clientHeight }); ch2.applyOptions({ width: el2.clientWidth, height: el2.clientHeight }); }).observe(document.body);
}
function discHTML(x) {
  const d = `${x.date.slice(0, 4)}-${x.date.slice(4, 6)}-${x.date.slice(6, 8)}`;
  return `<div class="disc"><span class="d">${d}</span><a href="${DART + x.rcept_no}" target="_blank" rel="noopener">${esc(x.title)}</a>${x.filer && x.filer.trim() !== D.name ? ` <span class="muted small">(${esc(x.filer.trim())})</span>` : ""}${x.summary ? `<div class="s">${esc(x.summary)}</div>` : ""}</div>`;
}
function showPop(t, list) {
  document.getElementById("popBody").innerHTML = `<b>${t} 공시</b>` + list.map(discHTML).join("");
  document.getElementById("pop").style.display = "block";
}
function finBars() {
  const F = D.fin.filter(f => f.rev !== null || f.op !== null); if (!F.length) return '<p class="muted">재무 데이터 없음</p>';
  const mx = Math.max(...F.map(f => Math.abs(f.rev || 0)), ...F.map(f => Math.abs(f.op || 0))) || 1;
  const bar = (v, col) => `<div class="bar" title="${eok(v)}" style="height:${Math.max(2, Math.abs(v || 0) / mx * 100)}%;background:${(v || 0) < 0 ? "#3182f6" : col}"></div>`;
  return `<div class="legend"><i style="background:#64748b"></i>${D.revlabel}<i style="background:#FC6719"></i>영업이익 (음수는 파랑)</div>
    <div class="bars">${F.map(f => `<div class="q"><div class="pair">${bar(f.rev, "#64748b")}${bar(f.op, "#FC6719")}</div><div class="lab">${f.q.slice(2, 4)}.${f.q.slice(4)}</div></div>`).join("")}</div>
    <div class="tablewrap"><table class="t" style="min-width:0;margin-top:6px"><tr><th class="l">분기</th>${F.map(f => `<th>${f.q.slice(2, 4)}.${f.q.slice(4)}</th>`).join("")}</tr>
    <tr><td class="l">${D.revlabel}</td>${F.map(f => `<td>${eok(f.rev)}</td>`).join("")}</tr><tr><td class="l">영업이익</td>${F.map(f => `<td class="${cls(f.op)}">${eok(f.op)}</td>`).join("")}</tr>
    <tr><td class="l">순이익</td>${F.map(f => `<td class="${cls(f.ni)}">${eok(f.ni)}</td>`).join("")}</tr></table></div>
    <p class="muted small">4분기는 연간 − 3분기 누적으로 계산. 출처 DART 재무제표(연결 우선).</p>`;
}

(async function init() {
  document.getElementById("foot").innerHTML = FOOT;
  if (!CODE) { document.getElementById("title").textContent = "종목 코드가 없습니다"; return; }
  const U = await getJSON("data/universe.json"); ROW = U.rows.find(r => r.sym === CODE);
  try { D = await getJSON(`data/stocks/${CODE}.json`); }
  catch (e) { document.getElementById("title").innerHTML = `${esc(ROW ? ROW.name : CODE)} — 상세 페이지 미제공 (표에서 수치만 볼 수 있습니다) <a href="./">메인으로</a>`; return; }
  document.title = `${D.name} — 이야기가 있는 주식`;
  const r = ROW;
  document.getElementById("title").innerHTML = `${esc(D.name)} <span class="muted small">${CODE} · ${D.market === "KOSDAQ" ? "코스닥" : "코스피"} · 시총 ${eok(r.mcap)} · 기준일 ${D.asof}</span>`;
  const aB = r.pass3 ? '<span class="b pass">A 원래 기준 통과</span>' : r.passA ? '<span class="b loose">A 완화 기준 통과(사후)</span>' : '<span class="b fail">A 탈락</span>';
  const bB = r.passB ? '<span class="b pass">B 상대강도 통과</span>' : '<span class="b fail">B 탈락</span>';
  const why = [r.pass3 ? "" : "A 원래 기준: " + strictFails(r).join(" · "), r.passB ? "" : "B: " + bFails(r).join(" · ")].filter(Boolean).join(" / ");
  document.getElementById("badges").innerHTML = aB + bB + (r.risk.length ? r.risk.map(k => `<span class="b flag">🚩 ${esc(k)}</span>`).join("") : '<span class="b pass">🚩 없음</span>') + `<div class="muted small" style="margin-top:4px">${esc(why)}</div>`;
  const k = (lab, a, b) => `<div><b class="${cls(a)}">${pct(a)}</b><span>${lab}${b !== undefined ? ` · 초과 ${pct(b)}` : ""}</span></div>`;
  document.getElementById("kpi").innerHTML = k("3개월", r.r3, r.ex3) + k("1개월", r.r1, r.ex1) + k("보름", r.r15, r.ex15);
  // AI 패널은 차트·공시 그리기보다 먼저 (차트 오류가 나도 저장된 의견을 볼 수 있게)
  try { mountAiPanel(document.getElementById("aipanel"), { ticker: D.sym, name: D.name }); }
  catch (e) { const el = document.getElementById("aipanel"); if (el) el.innerHTML = `<p class="down">AI 의견 칸을 열지 못했습니다: ${esc(e.message)}</p>`; }
  try {
    setupCharts(); drawCharts();
    document.querySelectorAll("#perSeg button").forEach(b => b.onclick = () => { document.querySelectorAll("#perSeg button").forEach(x => x.classList.remove("on")); b.classList.add("on"); N = +b.dataset.n; drawCharts(); });
  } catch (e) { document.getElementById("chart").innerHTML = `<p class="muted">차트를 그리지 못했습니다: ${esc(e.message)}</p>`; }
  // 이야기
  document.getElementById("story").innerHTML = D.story ? mdLite(D.story.split("\n").slice(1).join("\n"))
    : `<p class="muted">이 종목은 아직 직접 쓴 이야기가 없습니다. 아래 자동 정리(실적·공시·뉴스)를 참고하세요.</p>` +
      `<ul><li>3개월 ${pct(r.r3)} (초과 ${pct(r.ex3)}), 최대낙폭 ${pctAbs(r.mdd3)}</li><li>최근 중요 공시 ${D.discs.filter(x => x.important).length}건 (12개월)</li><li>뉴스 ${D.news.length}건 (최근 3개월, 제목 필터)</li></ul>`;
  // 회사 개요
  const c = D.company || {};
  document.getElementById("company").innerHTML = `<p>${esc(c.overview || "—")}</p><p class="muted">대표 ${esc(c.ceo_nm || "—")} · 설립 ${esc(c.est_dt || "—")} · ${c.hm_url ? `<a href="${/^https?:/.test(c.hm_url) ? c.hm_url : "http://" + c.hm_url}" target="_blank" rel="noopener">홈페이지</a>` : ""}${c.report ? ` · <a href="${DART + c.report.rcept_no}" target="_blank" rel="noopener">사업보고서</a>` : ""}</p>`;
  document.getElementById("fin").innerHTML = finBars();
  // 오너리스크
  const fl = D.risk.filter(f => f.kind !== "조회공시/풍문해명"), hm = D.risk.filter(f => f.kind === "조회공시/풍문해명");
  document.getElementById("risk").innerHTML = (fl.length ? fl.map(f => `<div class="disc"><span class="b flag">🚩 ${esc(f.kind)}</span> <span class="d">${f.date}</span><a href="${DART + f.rcept_no}" target="_blank" rel="noopener">${esc(f.title.trim())}</a><div class="s">${esc(f.desc || "")}${f.ratio ? ` · 시총 대비 ${pctAbs(f.ratio)}` : ""}</div></div>`).join("") : "<p>점검 항목(최대주주 변경·횡령배임·불성실공시·관리종목·감사의견·거래정지·소송·증자/CB/BW)에 해당하는 공시가 없습니다.</p>")
    + (hm.length ? `<p class="muted">참고: 조회공시/풍문해명 ${hm.length}건</p>` : "") + `<p class="muted">공시 제목 기준 자동 점검이라 뉴스로만 나온 이슈는 놓칠 수 있습니다. '종속회사' 표시가 있는 공시는 자회사 건입니다.</p>`;
  // 공시 목록
  const imp = D.discs.filter(x => x.important), rest = D.discs.filter(x => !x.important);
  document.getElementById("discCnt").textContent = `(최근 12개월 ${imp.length}건 · 주황 ▲ = 요약 있음)`;
  document.getElementById("discs").innerHTML = imp.slice(0, 60).map(discHTML).join("") || '<p class="muted">없음</p>';
  document.getElementById("discsAll").innerHTML = rest.slice(0, 200).map(discHTML).join("") + (rest.length > 200 ? `<p class="muted">… 외 ${rest.length - 200}건</p>` : "");
  document.getElementById("news").innerHTML = D.news.map(n => `<div class="disc"><span class="d">${esc(n.pub.slice(0, 10))}</span><a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a></div>`).join("") || '<p class="muted">없음</p>';
})();
