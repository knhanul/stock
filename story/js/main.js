// ─────────────────────────────────────────────
// 메인 페이지: 시장 배경 + (A)/(B) 두 목록 + 전체 100 표
//   data/universe.json 하나만 읽습니다 (step7_build.py 가 만듦)
// ─────────────────────────────────────────────
let U = null, PER = "3M", SORT = { key: "q3", asc: false };

// 종목 이름 칸 (상세 페이지가 있으면 링크)
function nameCell(r) {
  return r.detail ? `<a href="stock.html?code=${r.sym}">${esc(r.name)}</a>` : `${esc(r.name)} <span class="muted small">(표만)</span>`;
}
function riskBadges(r) {
  if (!r.risk_checked) return `<span class="b fail">🚩 미점검</span>`;
  return r.risk.length ? r.risk.map(k => `<span class="b flag">🚩 ${esc(k)}</span>`).join("") : `<span class="b pass">🚩 없음</span>`;
}
function sparkFor(r, per) { const n = per === "3M" ? 64 : per === "1M" ? 22 : 11; return spark(r.spark.slice(-n)); }

// ── (A) 목록 만들기 ──
function listA(per) {
  const R = U.rows.slice(); let items;
  if (per === "3M") {
    // 원래 기준 통과 → 사후 완화 통과 → 나머지(수익률>0) 순, 각 묶음 안에서는 추세품질 순
    const grp = r => r.pass3 ? 0 : r.passA ? 1 : (r.r3 > 0 ? 2 : 3);
    items = R.filter(r => grp(r) < 3).sort((a, b) => grp(a) - grp(b) || b.q3 - a.q3).slice(0, 10);
    return items.map((r, i) => {
      const badge = r.pass3 ? `<span class="b pass">원래 기준 통과</span>` : r.passA ? `<span class="b loose">완화 기준 통과(사후)</span>` : `<span class="b fail">탈락</span>`;
      const why = r.pass3 ? "" : (r.passA ? "원래 기준 탈락: " + strictFails(r).join(" · ") : looseFails(r).join(" · "));
      return li(i, r, badge, why, `3개월 ${cpct(r.r3)}<br><span class="muted">낙폭 ${pctAbs(r.mdd3)}</span>`, per);
    }).join("");
  }
  const key = per === "1M" ? "r1" : "r15", ok = per === "1M" ? "pass1" : "pass15", mk = per === "1M" ? "mdd1" : "mdd15";
  items = R.sort((a, b) => (b[ok] - a[ok]) || b[key] - a[key]).slice(0, 10);
  return items.map((r, i) => li(i, r, r[ok] ? `<span class="b pass">통과</span>` : `<span class="b fail">탈락</span>`, shortFail(r, per),
    `${per === "1M" ? "1개월" : "보름"} ${cpct(r[key])}<br><span class="muted">낙폭 ${pctAbs(r[mk])}</span>`, per)).join("");
}
// ── (B) 목록 만들기 ──
function listB(per) {
  const R = U.rows.slice(); let items;
  if (per === "3M") {
    items = R.filter(r => r.ex3 > 0).sort((a, b) => (b.passB - a.passB) || b.exq - a.exq).slice(0, 10);
    return items.map((r, i) => li(i, r, r.passB ? `<span class="b pass">B 통과</span>` : `<span class="b fail">탈락</span>`,
      r.passB ? (r.r3 < 0 ? "절대수익은 마이너스(시장보다 덜 빠짐)" : "") : bFails(r).join(" · "),
      `초과 ${cpct(r.ex3)}<br><span class="muted">종목 ${pct(r.r3)}</span>`, per)).join("");
  }
  const key = per === "1M" ? "ex1" : "ex15", rk = per === "1M" ? "r1" : "r15";
  items = R.sort((a, b) => b[key] - a[key]).slice(0, 10);
  return items.map((r, i) => li(i, r, `<span class="b info">참고 순위</span>`, "", `초과 ${cpct(r[key])}<br><span class="muted">종목 ${pct(r[rk])}</span>`, per)).join("");
}
function li(i, r, badge, why, nums, per) {
  return `<li><div class="rk">${i + 1}</div>
    <div><div class="nm">${nameCell(r)} ${badge}</div>
      <div class="why">${esc(why)}</div><div>${riskBadges(r)}</div>
      <div class="nums small">${nums.replace("<br>", " · ")}</div></div>
    <div>${sparkFor(r, per)}</div></li>`;
}

// ── 전체 표 ──
const COLS = [
  ["name", "종목", "l"], ["mcap", "시총"], ["r3", "3개월"], ["r1", "1개월"], ["r15", "보름"],
  ["ex3", "초과3M"], ["ex1", "초과1M"], ["ex15", "초과보름"], ["mdd3", "낙폭3M"], ["q3", "추세품질"], ["exq", "초과품질"],
  ["pass3", "A원래"], ["passA", "A완화"], ["passB", "B"], ["risk", "🚩", "l"], ["spark", "3개월 흐름"],
];
function drawTable() {
  const q = document.getElementById("q").value.trim();
  let R = U.rows.filter(r => !q || r.name.includes(q) || r.sym.includes(q));
  const k = SORT.key;
  R.sort((a, b) => {
    let x = a[k], y = b[k];
    if (k === "risk") { x = a.risk_checked ? a.risk.length : -1; y = b.risk_checked ? b.risk.length : -1; }
    if (typeof x === "string") return SORT.asc ? x.localeCompare(y) : y.localeCompare(x);
    return SORT.asc ? (x - y) : (y - x);
  });
  const yn = v => v ? `<span class="b pass">통과</span>` : `<span class="muted">—</span>`;
  const head = "<tr>" + COLS.map(([key, lab, al]) => `<th data-k="${key}" class="${al || ""} ${SORT.key === key ? "sorted" + (SORT.asc ? " asc" : "") : ""}">${lab}</th>`).join("") + "</tr>";
  const body = R.map(r => `<tr>
    <td class="l">${r.detail ? "🔗 " : ""}${nameCell(r).replace(' <span class="muted small">(표만)</span>', "")} <span class="muted small">${r.market === "KOSDAQ" ? "코스닥" : ""}</span></td>
    <td>${eok(r.mcap)}</td><td>${cpct(r.r3)}</td><td>${cpct(r.r1)}</td><td>${cpct(r.r15)}</td>
    <td>${cpct(r.ex3)}</td><td>${cpct(r.ex1)}</td><td>${cpct(r.ex15)}</td><td>${pctAbs(r.mdd3)}</td>
    <td>${r.q3.toFixed(2)}</td><td>${r.exq.toFixed(2)}</td>
    <td>${yn(r.pass3)}</td><td>${r.passA ? '<span class="b loose">통과</span>' : '<span class="muted">—</span>'}</td><td>${yn(r.passB)}</td>
    <td class="l">${r.risk_checked ? (r.risk.length ? "🚩 " + r.risk.join(", ") : "없음") : '<span class="muted">미점검</span>'}</td>
    <td>${spark(r.spark)}</td></tr>`).join("");
  const t = document.getElementById("all"); t.innerHTML = head + body;
  t.querySelectorAll("th").forEach(th => th.onclick = () => {
    const kk = th.dataset.k; if (kk === "spark") return;
    SORT = { key: kk, asc: SORT.key === kk ? !SORT.asc : (kk === "name") }; drawTable();
  });
}

function draw() {
  document.getElementById("listA").innerHTML = listA(PER);
  document.getElementById("listB").innerHTML = listB(PER);
  const notes = {
    "3M": ["원래 기준(사전): 수익률>0 · 낙폭≤15% · 20·60일선 위 · 60일선 상승 · 하루몰림≤1/3. 노란 배지는 첫 결과를 본 뒤 낙폭 20%·하루몰림 1/2로 푼 '사후 완화' 기준입니다.",
           "자기 시장 지수 대비 초과선이 꾸준히 올랐는지(사전 등록): 초과수익>0 · R²≥0.5 · 초과낙폭≤10% · 하루몰림≤1/3."],
    "1M": ["1개월(21거래일): 수익률>0 · 낙폭≤10% · 하루몰림≤1/3. 짧은 기간이라 평균선·회귀는 쓰지 않습니다.", "1개월 초과수익 순위(참고용, 통과 판정 없음)."],
    "15D": ["보름(10거래일): 수익률>0 · 낙폭≤7% · 하루몰림≤1/3.", "보름 초과수익 순위(참고용, 통과 판정 없음)."],
  };
  document.getElementById("aNote").textContent = notes[PER][0];
  document.getElementById("bNote").textContent = notes[PER][1];
  document.getElementById("perNote").textContent = PER === "3M" ? "메인 기준은 3개월입니다." : "짧은 기간은 흔들림이 커서 참고용입니다.";
}

(async function init() {
  U = await getJSON("data/universe.json");
  const m = U.market;
  document.getElementById("asof").textContent = `기준일 ${m.asof} 종가 · 생성 ${m.built}`;
  const kpi = o => `<div><b class="${cls(o["3M"])}">${pct(o["3M"])}</b><span>3개월</span></div><div><b class="${cls(o["1M"])}">${pct(o["1M"])}</b><span>1개월</span></div><div><b class="${cls(o["15D"])}">${pct(o["15D"])}</b><span>보름</span></div>`;
  document.getElementById("kospi").innerHTML = kpi(m.KOSPI);
  document.getElementById("kosdaq").innerHTML = kpi(m.KOSDAQ);
  document.getElementById("summary").innerHTML =
    `3개월 기준 통과 수 — (A) 원래 기준 <b>${m.nA_strict}개</b> · (A) 사후 완화 <b>${m.nA_loose}개</b> · (B) 상대강도 <b>${m.nB}개</b>. ` +
    `코스피가 3개월 ${pct(m.KOSPI["3M"])} 움직인 구간이라 절대 기준을 통과하기 어렵습니다.`;
  document.querySelectorAll("#perSeg button").forEach(b => b.onclick = () => {
    document.querySelectorAll("#perSeg button").forEach(x => x.classList.remove("on")); b.classList.add("on"); PER = b.dataset.p; draw();
  });
  document.getElementById("q").oninput = drawTable;
  document.getElementById("foot").innerHTML = FOOT;
  draw(); drawTable();
})();
