// 데이터 수집 탭: 종목 검색 → 수집 대상 추가(간격·과거 데이터·우선순위), 진행률·저장 공간·API 속도 표시. 시세 조회·적재 설정만 (주문 없음).
const CO = { bound: false, timer: null, data: null, qt: null };
const coEsc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const coT = iso => (iso ? new Date(Date.parse(iso) + 9 * 3600e3).toISOString().slice(0, 16).replace("T", " ") : "—");
const coD = iso => (iso ? coT(iso).slice(0, 10) : "—");
async function coWrite(method, path, body) {
  const r = await fetch(`api/collect/targets${path}`, { method, headers: { "Content-Type": "application/json", "X-Nuni-Request": "1" }, body: body ? JSON.stringify(body) : undefined, cache: "no-store" });
  const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(`${j.error ?? r.status}${j.details ? ": " + j.details.join(" / ") : ""}`); return j;
}
function coInit() {
  if (!CO.bound) { CO.bound = true;
    document.getElementById("coQ").addEventListener("input", e => { clearTimeout(CO.qt); CO.qt = setTimeout(() => coSearch(e.target.value.trim()), 300); }); }
  coLoad(); clearInterval(CO.timer); CO.timer = setInterval(() => { if (!document.getElementById("tabCollect").classList.contains("hidden")) coLoad(); }, 30000);
}
async function coSearch(q) {
  const box = document.getElementById("coResults"); if (!q) { box.innerHTML = ""; return; }
  try { const r = await api(`collect/search?q=${encodeURIComponent(q)}`);
    box.innerHTML = r.results.length ? r.results.map(x => `<div class="flex items-center gap-2 py-1 border-t border-gray-800"><b>${coEsc(x.name)}</b> <span class="text-gray-400">${x.symbol}</span>
      ${x.universe ? '<span class="px-1 rounded bg-gray-700 text-xs">유니버스</span>' : ""}${x.target ? '<span class="px-1 rounded bg-blue-900 text-xs">수집 중</span>' : ""}
      <button class="ml-auto px-2 rounded bg-blue-700" onclick="coAdd('${x.symbol}')">${x.target ? "설정 덮어쓰기" : "추가"}</button></div>`).join("") : '<div class="text-gray-500">결과 없음 (6자리 코드로 입력하면 토스에서 직접 확인합니다)</div>';
  } catch (e) { box.textContent = `검색 오류 (${e.message})`; }
}
async function coAdd(symbol) {
  const msg = document.getElementById("coMsg");
  try { const r = await coWrite("POST", "", { symbol, intervalMin: Number(document.getElementById("coIv").value), minuteHist: document.getElementById("coMin").checked,
      dailyHist: document.getElementById("coDay").checked, priority: Number(document.getElementById("coPri").value) });
    msg.textContent = `${r.name} (${r.symbol}) 추가됨 — 일봉 전체 → 분봉 전체 순으로 백필이 시작됩니다.`; document.getElementById("coResults").innerHTML = ""; document.getElementById("coQ").value = ""; coLoad(); }
  catch (e) { msg.textContent = `추가 실패: ${e.message}`; }
}
async function coPut(sym, patch) { try { await coWrite("PUT", `/${sym}`, patch); coLoad(); } catch (e) { alert(e.message); } }
async function coDel(sym) { const name = CO.data?.targets.find(t => t.symbol === sym)?.name ?? sym; if (!confirm(`${name} (${sym}) 수집을 멈추고 목록에서 뺄까요?\n받아 둔 데이터는 그대로 보존됩니다.`)) return; try { await coWrite("DELETE", `/${sym}`); coLoad(); } catch (e) { alert(e.message); } }
function coBar(pct, done) { const p = done ? 100 : pct ?? 0; return `<div class="w-24 bg-gray-800 rounded h-2"><div class="h-2 rounded ${done ? "bg-green-500" : "bg-blue-500"}" style="width:${p}%"></div></div><span class="text-gray-400">${done ? "완료" : pct == null ? "진행 중" : p + "%"}</span>`; }
async function coLoad() {
  let d; try { d = await api("collect"); } catch (e) { document.getElementById("coTop").innerHTML = `<div class="card p-3">불러오지 못했습니다 (${e.message})</div>`; return; }
  CO.data = d; const st = d.storage, card = (t, v, sub = "") => `<div class="card p-3"><div class="text-xs text-gray-400">${t}</div><div class="text-lg font-bold">${v}</div><div class="text-xs text-gray-500">${sub}</div></div>`;
  const m1 = st.nasTables.find(x => x.table === "bars_1m"), d1 = st.nasTables.find(x => x.table === "bars_1d"), bf = d.backfill;
  document.getElementById("coTop").innerHTML = card("수집 대상", `${d.targets.filter(t => t.enabled).length} / ${d.targets.length}`, `+ 유니버스 ${d.universe.length}종목`)
    + card("NAS 시세 DB", `${(st.nasTotalMb / 1024).toFixed(2)} GB`, `분봉 ${(m1?.rows ?? 0).toLocaleString()}행 · 일봉 ${(d1?.rows ?? 0).toLocaleString()}행`)
    + card("알리바바 디스크", st.alibabaDiskPct == null ? "—" : `${st.alibabaDiskPct}%`, `${st.diskGuardPct}% 이상이면 분봉 백필 일시정지`)
    + card("지금 백필 중", bf ? `${coEsc(bf.symbol)} ${bf.interval === "1m" ? "분봉" : "일봉"}` : "대기", bf ? `${bf.target ? "수집 대상" : "유니버스"} · ${coT(bf.since)}부터` : "")
    + card("종목 검색 목록", `${d.master.count.toLocaleString()}종목`, `갱신 ${coT(d.master.updatedAt)}`);
  const ivs = [1, 2, 3, 5, 10, 15, 30, 60];
  document.getElementById("coTable").innerHTML = `<thead class="text-gray-400 text-left"><tr><th>종목</th><th>상태</th><th>실시간 간격</th><th>과거 데이터</th><th>우선순위</th><th>일봉 범위</th><th>분봉 범위</th><th>분봉 백필</th><th>마지막 갱신</th><th>오류</th><th></th></tr></thead><tbody>` +
    (d.targets.map(t => `<tr class="border-t border-gray-800 align-middle">
      <td class="py-1"><b>${coEsc(t.name)}</b><div class="text-gray-500">${t.symbol}</div></td>
      <td>${t.enabled ? '<span class="px-2 rounded bg-green-800">수집 중</span>' : '<span class="px-2 rounded bg-gray-700">일시정지</span>'}</td>
      <td><select onchange="coPut('${t.symbol}',{intervalMin:Number(this.value)})" class="bg-gray-800 rounded px-1">${ivs.map(v => `<option value="${v}" ${v === t.intervalMin ? "selected" : ""}>${v}분</option>`).join("")}</select></td>
      <td><label><input type="checkbox" ${t.dailyHist ? "checked" : ""} onchange="coPut('${t.symbol}',{dailyHist:this.checked})"> 일봉</label> <label><input type="checkbox" ${t.minuteHist ? "checked" : ""} onchange="coPut('${t.symbol}',{minuteHist:this.checked})"> 분봉</label></td>
      <td><input type="number" min="0" max="100" value="${t.priority}" onchange="coPut('${t.symbol}',{priority:Number(this.value)})" class="w-14 bg-gray-800 rounded px-1"></td>
      <td>${coD(t.daily.from)} ~ ${coD(t.daily.to)}${t.daily.done ? ' <span class="text-green-400">✓</span>' : ""}</td>
      <td>${coT(t.minute.from)} ~ ${coT(t.minute.to)}</td>
      <td class="whitespace-nowrap"><div class="flex items-center gap-1">${coBar(t.minute.pct, t.minute.done)}</div><div class="text-gray-500">${t.minute.pages}페이지</div></td>
      <td>${coT(t.lastUpdate)}</td><td class="text-red-400">${t.lastError ? `${coEsc(t.lastError)} <span class="text-gray-500">${coT(t.lastErrorAt)}</span>` : ""}</td>
      <td class="whitespace-nowrap"><button class="px-2 rounded bg-gray-700" onclick="coPut('${t.symbol}',{enabled:${!t.enabled}})">${t.enabled ? "일시정지" : "재개"}</button>
        <button class="px-2 rounded bg-red-900" onclick="coDel('${t.symbol}')">삭제</button></td></tr>`).join("") || '<tr><td colspan="11" class="py-3 text-center text-gray-500">아직 없습니다. 위에서 종목을 검색해 추가하세요.</td></tr>') + "</tbody>";
  const U = d.universe, dDone = U.filter(u => u.daily.done).length, mDone = U.filter(u => u.minute.done).length;
  document.getElementById("coUniSum").textContent = `· ${U.length}종목 · 일봉 완료 ${dDone} · 분봉 완료 ${mDone} · 장중 분봉 10분·일봉 30분 간격`;
  document.getElementById("coUni").innerHTML = `<thead class="text-gray-400 text-left"><tr><th>종목</th><th>섹터</th><th>일봉 범위</th><th>분봉 범위</th><th>분봉 백필</th></tr></thead><tbody>` + U.map(u => `<tr class="border-t border-gray-800">
    <td>${coEsc(u.name)} <span class="text-gray-500">${u.symbol}</span>${u.alsoTarget ? ' <span class="px-1 rounded bg-blue-900">수집 대상 설정 적용</span>' : ""}</td><td>${coEsc(u.sectors.join("·"))}</td>
    <td>${coD(u.daily.from)} ~ ${coD(u.daily.to)}</td><td>${coT(u.minute.from)} ~ ${coT(u.minute.to)}</td><td><div class="flex items-center gap-1">${coBar(u.minute.pct, u.minute.done)}</div></td></tr>`).join("") + "</tbody>";
  const R = d.rate, name = { MARKET_DATA_CHART: "캔들(시세 차트)", MARKET_INDICATOR_CHART: "지수 캔들", SECTOR: "섹터", STOCK: "종목 조회", MARKET_INFO: "장 일정", MARKET_DATA: "현재가" };
  document.getElementById("coRate").innerHTML = `<h3 class="font-semibold text-sm mb-2">토스 API 호출 (토큰 1개를 이 서버만 사용 · 그룹별 한도 자동 준수)</h3><table class="w-full"><thead class="text-gray-400 text-left"><tr><th>그룹</th><th>최근 1분 호출</th><th>관측 한도(초당)</th><th>남은 횟수</th><th>최소 간격</th><th>대기</th></tr></thead><tbody>` +
    Object.entries(R).map(([k, v]) => `<tr class="border-t border-gray-800"><td>${name[k] ?? k} <span class="text-gray-500">${k}</span></td><td>${v.callsLastMin}</td><td>${v.limitPerSec ?? "—"}</td><td>${v.remaining ?? "—"}</td><td>${v.minIntervalMs}ms</td><td>${v.blockedForMs ? v.blockedForMs + "ms" : "—"}</td></tr>`).join("") +
    `</tbody></table><p class="text-gray-500 mt-2">분봉 전체 백필은 종목당 약 3,400페이지(200봉/페이지), 실측 약 25~30분입니다. 장중에는 실시간 갱신과 같은 한도를 나눠 쓰므로 더 느려질 수 있습니다. 갱신 ${coT(d.generatedAt)}</p>`;
}
if (location.hash === "#collect") window.addEventListener("load", () => showTab("collect"));
