// ─────────────────────────────────────────────
// 'AI 의견' 모아 보기: 종목 × AI 최신 의견 표 + 시장 전체 패널 + 전체 JSON 내려받기
// ─────────────────────────────────────────────
document.getElementById("foot").innerHTML = FOOT;
let ROWS = [], RECS = [];
function renderTable() { try {
  const only = document.getElementById("onlyOp").checked;
  const ais = [...new Set([...AI_NAMES, ...RECS.map(r => r.ai_name)])];
  const byT = {}; RECS.forEach(r => (byT[r.ticker] = byT[r.ticker] || []).push(r));
  const list = [{ sym: "MARKET", name: "시장 전체" }, ...ROWS.filter(r => r.detail).map(r => ({ sym: r.sym, name: r.name }))]
    .concat(Object.keys(byT).filter(t => t !== "MARKET" && !ROWS.some(r => r.sym === t && r.detail)).map(t => ({ sym: t, name: byT[t][0].name || t })))
    .filter(x => !only || byT[x.sym]);
  let h = `<tr><th class="l">종목</th>${ais.map(a => `<th>${esc(a)}</th>`).join("")}<th>일치</th></tr>`;
  for (const x of list) {
    const rs = byT[x.sym] || [], lat = latestByAi(rs), m = Object.fromEntries(lat.map(r => [r.ai_name.trim().toLowerCase(), r]));
    const isM = x.sym === "MARKET", link = isM ? "#mk" : `stock.html?code=${x.sym}#ai`;
    const cell = a => { const r = m[a.trim().toLowerCase()]; if (!r) return `<td class="muted">—</td>`;
      const st = isM ? (asStr(r.parsed?.market_view?.regime) || "(후보 " + asList(r.parsed?.candidates).length + ")") : (r.stance || r.parsed?.stance);
      const c = asNum(r.confidence) ?? asNum(r.parsed?.confidence);
      return `<td><a href="${link}">${isM ? esc(st) : stanceBadge(st)}</a><div class="muted small">${c !== null ? c + " · " : ""}${(r.saved_at || "").slice(5, 10)}</div></td>`; };
    let agree = "—";
    if (!isM && lat.length >= 2) { const c = {}; lat.forEach(r => { const st = asStr(r.stance || r.parsed?.stance) || "(없음)"; c[st] = (c[st] || 0) + 1; }); const top = Object.values(c).sort((a, b) => b - a); agree = top.length === 1 ? "✅ 일치" : (top[0] > lat.length / 2 ? "◐ 다수" : "⚠ 엇갈림"); }
    h += `<tr><td class="l"><a href="${link}">${esc(x.name)}</a> <span class="muted small">${x.sym === "MARKET" ? "" : x.sym}</span></td>${ais.map(cell).join("")}<td>${agree}</td></tr>`;
  }
  document.getElementById("tbl").innerHTML = h;
  document.getElementById("tmsg").textContent = `기록 ${RECS.length}건`;
} catch (e) { document.getElementById("tmsg").textContent = "표를 그리지 못했습니다: " + e.message; document.getElementById("tbl").innerHTML = "<tr><td class='l'>오류 — 원본 데이터는 내려받기로 확인할 수 있습니다</td></tr>"; }
}
async function refresh() {
  try { RECS = (await aiApi("GET", "/opinions?summary=1")).records; document.getElementById("tmsg").textContent = ""; } catch (e) { RECS = []; document.getElementById("tmsg").textContent = e.message; }
  renderTable();
}
(async () => {
  ROWS = (await getJSON("data/universe.json")).rows;
  document.getElementById("onlyOp").onchange = renderTable;
  await refresh();
  mountAiPanel(document.getElementById("mkpanel"), { ticker: "MARKET", name: "시총 상위 100", onChange: refresh });
})();
