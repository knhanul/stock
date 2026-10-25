// 승인 내역 탭: 텔레그램으로 보낸 주문안(PAPER)과 처리 결과. 읽기 전용 (/api/proposals).
const AP = { page: 1, size: 50, names: null };
const AP_ST = { pending: ["대기", "bg-yellow-600"], filled_paper: ["PAPER 체결", "bg-green-700"], approved: ["승인", "bg-green-600"],
  rejected: ["거절", "bg-red-700"], expired: ["만료", "bg-gray-600"] };
const apEsc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const apT = iso => iso ? new Date(Date.parse(iso) + 9 * 3600e3).toISOString().slice(0, 19).replace("T", " ") : "—";
const apWon = n => n == null || n === "" ? "—" : Number(n).toLocaleString("ko-KR");
const apBy = b => !b ? "—" : b.startsWith("telegram:") ? "텔레그램" : b;

async function apLoad(page = 1) {
  AP.page = page;
  if (!AP.names) { try { const s = await api("symbols"); AP.names = Object.fromEntries((s.stocks ?? []).map(x => [x.symbol, x.name])); } catch { AP.names = {}; } }
  const q = new URLSearchParams({ page, size: AP.size });
  for (const [k, id] of [["status", "apStatus"], ["strategy", "apStrategy"], ["from", "apFrom"], ["to", "apTo"]]) { const v = document.getElementById(id).value; if (v) q.set(k, v); }
  let d;
  try { d = await api(`proposals?${q}`); } catch (e) { document.getElementById("apHead").textContent = `불러오지 못했습니다 (${e.message}).`; return; }
  const L = d.limits ?? {};
  document.getElementById("apHead").innerHTML = `
    <span>모드 <b class="text-green-400">${apEsc(d.mode)}</b> (실주문 없음)</span>
    <span>긴급 정지 ${d.emergencyStop ? '<b class="px-2 py-0.5 rounded bg-red-700">🛑 켜짐</b>' : '<b class="px-2 py-0.5 rounded bg-gray-700">꺼짐</b>'}</span>
    <span>1건 한도 <b>${apWon(L.maxOrderKrw)}원</b></span><span>하루 한도 <b>${L.maxDaily ?? "—"}건</b></span>
    <span>텔레그램 ${d.telegram === "on" ? "연결됨" : "꺼짐"}</span>
    <span class="text-xs text-gray-400">긴급 정지/해제는 텔레그램 /stop · /resume</span>`;
  const c = d.counts ?? {}, card = (t, v, cls = "") => `<div class="card p-3"><div class="text-xs text-gray-400">${t}</div><div class="text-xl font-bold ${cls}">${v}</div></div>`;
  document.getElementById("apCounts").innerHTML = card("보낸 주문안", d.total) + card("PAPER 체결·승인", (c.filled_paper ?? 0) + (c.approved ?? 0), "text-green-400")
    + card("거절", c.rejected ?? 0, "text-red-400") + card("만료", c.expired ?? 0, "text-gray-300") + card("대기", c.pending ?? 0, "text-yellow-400")
    + card("오늘 승인 / 한도", `${d.approvedToday} / ${L.maxDaily ?? "—"}`);
  const sel = document.getElementById("apStrategy"), cur = sel.value;
  sel.innerHTML = '<option value="">전체</option>' + (d.strategies ?? []).map(s => `<option value="${apEsc(s.id)}">${apEsc(s.name ?? s.id)}</option>`).join("");
  sel.value = cur;
  const rows = d.proposals.map(p => {
    const [lab, cls] = AP_ST[p.status] ?? [p.status, "bg-gray-700"];
    const amt = Number(p.ref_price) * p.quantity;
    const fill = p.fill_price ? `${apWon(p.fill_price)} × ${p.fill_qty} <span class="text-gray-400">(${apT(p.filled_at)})</span>` : (p.result_note ? apEsc(p.result_note) : "—");
    return `<tr class="border-t border-gray-800 align-top">
      <td class="py-1 pr-2 whitespace-nowrap">${apT(p.created_at)}<div class="text-gray-500">만료 ${apT(p.expires_at).slice(11)}</div></td>
      <td class="pr-2">${apEsc(p.strategy_name ?? p.strategy_id)}</td>
      <td class="pr-2 whitespace-nowrap">${apEsc(AP.names[p.symbol] ?? "")}<div class="text-gray-500">${apEsc(p.symbol)}</div></td>
      <td class="pr-2 ${p.side === "BUY" ? "text-red-400" : "text-blue-400"}">${p.side === "BUY" ? "매수" : "매도"}</td>
      <td class="pr-2 text-right">${p.quantity}</td>
      <td class="pr-2 text-right whitespace-nowrap">${apWon(p.ref_price)}<div class="text-gray-500">≈${Number.isFinite(amt) ? apWon(Math.round(amt)) : "—"}</div></td>
      <td class="pr-2 max-w-xs">${apEsc(p.reason)}</td>
      <td class="pr-2"><span class="px-2 py-0.5 rounded ${cls} whitespace-nowrap">${lab}</span></td>
      <td class="pr-2 whitespace-nowrap">${apT(p.decided_at)}<div class="text-gray-500">${apEsc(apBy(p.decided_by))}</div></td>
      <td class="pr-2 text-right">${p.tg_message_id ?? "—"}</td>
      <td class="pr-2 whitespace-nowrap">${fill}</td>
      <td class="text-gray-500">${apEsc(p.id.slice(0, 8))}</td></tr>`;
  }).join("");
  document.getElementById("apTable").innerHTML = `<thead class="text-gray-400 text-left"><tr><th>보낸 시각 (KST)</th><th>전략</th><th>종목</th><th>방향</th><th class="text-right">수량</th>
    <th class="text-right">기준가</th><th>사유</th><th>상태</th><th>처리 (시각·주체)</th><th class="text-right">메시지 ID</th><th>PAPER 체결</th><th>id</th></tr></thead>
    <tbody>${rows || '<tr><td colspan="12" class="py-4 text-center text-gray-500">내역이 없습니다.</td></tr>'}</tbody>`;
  const pages = Math.max(1, Math.ceil(d.total / AP.size));
  document.getElementById("apPager").innerHTML = `<button class="px-2 rounded bg-gray-700" ${page <= 1 ? "disabled" : ""} onclick="apLoad(${page - 1})">이전</button>
    <span>${page} / ${pages} (총 ${d.total}건)</span><button class="px-2 rounded bg-gray-700" ${page >= pages ? "disabled" : ""} onclick="apLoad(${page + 1})">다음</button>`;
}
function apReset() { for (const id of ["apStatus", "apStrategy", "apFrom", "apTo"]) document.getElementById(id).value = ""; apLoad(1); }
if (location.hash === "#approvals") window.addEventListener("load", () => showTab("approvals"));
