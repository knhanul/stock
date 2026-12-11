// ─────────────────────────────────────────────
// 공통 도구: 숫자 표시, 색, 작은 선그래프(스파크라인), 조건을 쉬운 말로 바꾸기, 간단 마크다운
// ─────────────────────────────────────────────

// 비율(0.123) → "+12.3%"
function pct(x, d = 1) {
  if (x === null || x === undefined || isNaN(x)) return "—";
  const v = (x * 100).toFixed(d);
  return (x > 0 ? "+" : "") + v + "%";
}
// 낙폭처럼 부호 없는 % 표시
function pctAbs(x, d = 1) { return (x === null || x === undefined) ? "—" : (x * 100).toFixed(d) + "%"; }
// 상승=빨강, 하락=파랑 (한국식)
function cls(x) { return x > 0 ? "up" : (x < 0 ? "down" : ""); }
function cpct(x, d = 1) { return `<span class="${cls(x)}">${pct(x, d)}</span>`; }
// 억원 → "12.3조" / "4,567억"
function eok(x) {
  if (x === null || x === undefined) return "—";
  return Math.abs(x) >= 10000 ? (x / 10000).toFixed(1) + "조" : Math.round(x).toLocaleString() + "억";
}
function esc(s) { return String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

// 스파크라인: 숫자 배열 → 작은 SVG (시작보다 높으면 빨강, 낮으면 파랑)
function spark(arr, w = 92, h = 34) {
  if (!arr || arr.length < 2) return "";
  const mn = Math.min(...arr), mx = Math.max(...arr), rg = (mx - mn) || 1;
  const pts = arr.map((v, i) => `${(i / (arr.length - 1) * (w - 2) + 1).toFixed(1)},${(h - 2 - (v - mn) / rg * (h - 4)).toFixed(1)}`).join(" ");
  const base = (h - 2 - (arr[0] - mn) / rg * (h - 4)).toFixed(1);
  const col = arr[arr.length - 1] >= arr[0] ? "#f04452" : "#3182f6";
  return `<svg class="spark" viewBox="0 0 ${w} ${h}"><line x1="0" x2="${w}" y1="${base}" y2="${base}" stroke="#3a3f4f" stroke-dasharray="2 2"/><polyline fill="none" stroke="${col}" stroke-width="1.6" points="${pts}"/></svg>`;
}

// ── 조건 이름 → 쉬운 말 ──
const PLAIN_A = {
  "ret>0": "3개월 수익률이 마이너스",
  "MDD≤15%": "고점에서 15% 넘게 빠진 적 있음",
  "종가>20일선": "20일 평균선 아래",
  "종가>60일선": "60일 평균선 아래",
  "60일선상승": "60일 평균선이 내려가는 중",
  "하루몰림≤1/3": "상승의 1/3 넘게가 하루에 몰림",
};
const PLAIN_B = {
  "초과수익>0": "시장(지수)보다 못함",
  "추세품질>0": "시장 대비 흐름이 꺾임",
  "R²≥0.5": "시장 대비 흐름이 들쭉날쭉",
  "초과낙폭≤10%": "시장 대비 고점에서 10% 넘게 밀림",
  "하루몰림≤1/3": "초과 상승의 1/3 넘게가 하루에 몰림",
};
// (A) 사후 완화판(낙폭 20%, 하루몰림 1/2)에서 탈락한 이유
function looseFails(r) {
  const f = [];
  if (!(r.r3 > 0)) f.push("3개월 수익률이 마이너스");
  if (r.mdd3 > 0.20) f.push("고점에서 20% 넘게 빠짐");
  if (!r.conds["종가>20일선"]) f.push("20일 평균선 아래");
  if (!r.conds["종가>60일선"]) f.push("60일 평균선 아래");
  if (!r.conds["60일선상승"]) f.push("60일 평균선이 내려가는 중");
  if (r.r3 > 0 && r.share3 > 0.5) f.push("상승의 절반 넘게가 하루에 몰림");
  return f;
}
function strictFails(r) { return Object.entries(r.conds).filter(([k, v]) => !v).map(([k]) => PLAIN_A[k] || k); }
function bFails(r) { return Object.entries(r.condsB).filter(([k, v]) => !v).map(([k]) => PLAIN_B[k] || k); }
// 1개월/보름 절대 기준 탈락 이유 (수익률>0, 낙폭 10%/7%, 하루몰림)
function shortFail(r, per) {
  const ret = per === "1M" ? r.r1 : r.r15, mdd = per === "1M" ? r.mdd1 : r.mdd15, lim = per === "1M" ? 0.10 : 0.07;
  const ok = per === "1M" ? r.pass1 : r.pass15;
  if (ok) return "";
  if (!(ret > 0)) return "기간 수익률 마이너스";
  if (mdd > lim) return `고점에서 ${pctAbs(lim, 0)} 넘게 빠짐`;
  return "상승이 하루에 몰림";
}

// 아주 간단한 마크다운(### 제목, - 목록, **굵게**, [글](링크)) → HTML
function mdLite(md) {
  const lines = (md || "").split("\n"); let html = "", depth = 0;
  const inl = s => esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\[(.+?)\]\((https?:[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/(^|\s)(https?:\/\/\S+)/g, '$1<a href="$2" target="_blank" rel="noopener">링크</a>');
  for (const ln of lines) {
    const m = ln.match(/^(\s*)- (.*)$/);
    if (m) {
      const d = Math.floor(m[1].length / 2) + 1;
      while (depth < d) { html += "<ul>"; depth++; } while (depth > d) { html += "</ul>"; depth--; }
      html += `<li>${inl(m[2])}</li>`; continue;
    }
    while (depth > 0) { html += "</ul>"; depth--; }
    if (ln.startsWith("### ")) html += `<h3>${inl(ln.slice(4))}</h3>`;
    else if (ln.trim()) html += `<p>${inl(ln)}</p>`;
  }
  while (depth > 0) { html += "</ul>"; depth--; }
  return html;
}
async function getJSON(u) { const r = await fetch(u, { cache: "no-cache" }); if (!r.ok) throw new Error(u + " " + r.status); return r.json(); }
const FOOT = `데이터: 시총 순위 네이버 증권 · 가격 야후 파이낸스(수정주가, 정규장 종가) · 공시·재무·회사정보 DART OpenAPI · 뉴스 네이버 뉴스(제목·링크만).<br>
지나간 차트와 공시·뉴스 사실을 정리한 화면이며 <b>투자 권유나 매수·매도 의견이 아닙니다</b>. 판단과 책임은 이용자에게 있습니다.`;
