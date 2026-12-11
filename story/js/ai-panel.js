// ─────────────────────────────────────────────
// 'AI 의견' 패널: 프롬프트 복사 → (AI에서 답 받기) → 붙여 넣기 → 검증 → 저장 → 카드/기록
//   mountAiPanel(root, {ticker, name, onChange})   ticker 가 "MARKET" 이면 '시장 전체' 용
//   종목 화면(stock.js)과 'AI 의견' 모아 보기 화면(opinions.js)이 같이 씁니다.
// ─────────────────────────────────────────────
async function mountAiPanel(root, cfg) {
  const T = cfg.ticker, isM = T === "MARKET";
  let PI = null, promptText = "", recs = [], editing = null, extracted = null;
  try { PI = await getJSON("data/prompts/index.json"); const r = await fetch(`data/prompts/${T}.txt`, { cache: "no-cache" }); if (r.ok) promptText = await r.text(); } catch (e) { }
  const base = PI?.stocks?.[T]?.close ?? null;

  root.innerHTML = `
  <div class="aibox">
    <div class="toolbar">
      <button class="btn pri" data-r="copy">📋 ${isM ? "시장 전체 " : ""}프롬프트 복사</button>
      <span class="muted small">${PI ? `기준일 ${esc(PI.as_of)} · 프롬프트 ${esc(PI.version)} · ${promptText.length.toLocaleString()}자` : "프롬프트 없음"}</span>
      <span class="small" data-r="copymsg"></span>
    </div>
    <details data-r="pdet"><summary class="muted small">프롬프트 보기 (복사가 안 되면 여기서 직접 선택해 복사)</summary>
      <textarea data-r="ptxt" readonly rows="8" class="ta"></textarea></details>

    <h3>② AI 답변 붙여 넣기 <span class="muted small" data-r="mode"></span></h3>
    <div class="row">
      <label class="small">AI 이름 <select data-r="ai" class="in"></select></label>
      <input data-r="aic" class="in" placeholder="AI 이름 직접 입력" style="display:none">
    </div>
    <label class="small">답변 원문 (그대로 붙여 넣기 — 저장할 때 한 글자도 바꾸지 않습니다)</label>
    <textarea data-r="raw" rows="6" class="ta" placeholder="AI가 쓴 답변 전체를 붙여 넣으세요"></textarea>
    <label class="small">JSON (&#96;&#96;&#96;json 펜스나 앞뒤 글이 있어도 됩니다. 비워 두면 원문에서 찾습니다)</label>
    <textarea data-r="json" rows="6" class="ta" placeholder="AI가 준 JSON 을 붙여 넣으세요"></textarea>
    <div class="vbox" data-r="vbox"></div>
    <div class="toolbar"><button class="btn pri" data-r="save">저장</button><button class="btn" data-r="reset">입력 비우기</button><span class="small" data-r="smsg"></span></div>
    <p class="muted small">${AI_NOTICE} 이 칸은 서버에 저장만 하며, 주문과는 연결되어 있지 않습니다.</p>

    <h3>AI별 최신 의견</h3>
    <div class="cons small" data-r="cons"></div>
    <div class="aigrid" data-r="cards"></div>
    <h3>날짜별 기록 <span class="muted small" data-r="cnt"></span></h3>
    <div data-r="hist"></div>
  </div>`;
  const $ = k => root.querySelector(`[data-r="${k}"]`);
  const ptxt = $("ptxt"); ptxt.value = promptText;
  $("ai").innerHTML = [...AI_NAMES, "직접 입력"].map(n => `<option>${n}</option>`).join("");
  $("ai").onchange = () => { $("aic").style.display = $("ai").value === "직접 입력" ? "" : "none"; };

  // ① 복사
  $("copy").onclick = async () => {
    if (!promptText) { $("copymsg").textContent = "프롬프트를 불러오지 못했습니다"; return; }
    const r = await copyText(promptText, ptxt);
    if (r === "ok") { $("copymsg").innerHTML = '<span style="color:#22c55e">복사했습니다 ✓ AI 앱에 붙여 넣으세요</span>'; }
    else { $("pdet").open = true; $("copymsg").innerHTML = '<span style="color:#f59e0b">자동 복사가 안 됩니다. 아래 글이 선택되어 있으니 길게 눌러 \'복사\'를 누르세요</span>'; ptxt.focus(); ptxt.select(); }
  };

  // ② 붙여 넣은 글 검증 (입력할 때마다)
  const currentAi = () => $("ai").value === "직접 입력" ? $("aic").value.trim() : $("ai").value;
  function check() {
    const jt = $("json").value, rawv = $("raw").value;
    extracted = jt.trim() ? extractJson(jt) : (rawv.trim() ? extractJson(rawv) : { obj: null, error: "" });
    if (jt.trim() && !extracted.obj && rawv.trim()) { const e2 = extractJson(rawv); if (e2.obj) extracted = e2; }   // JSON 칸이 안 읽히면 원문에서 한 번 더
    const vb = $("vbox"); let html = "", warns = [];
    if (!jt.trim() && !rawv.trim()) { vb.innerHTML = ""; extracted.warns = []; return; }
    if (extracted.obj) {
      warns = validateOpinion(extracted.obj, T, PI?.as_of);
      html += `<div class="ok">✓ JSON 을 찾았습니다 (${esc(extracted.how)}${extracted.repaired ? ", 따옴표·쉼표 자동 보정" : ""})${extracted.obj.ai_model ? " · ai_model: " + esc(extracted.obj.ai_model) : ""}</div>`;
    } else { warns = [extracted.error || "JSON 을 찾지 못했습니다 — 원문만 저장됩니다"]; }
    html += warns.map(w => `<div class="warn">⚠ ${esc(w)}</div>`).join("");
    if (warns.length) html += `<div class="muted small">경고가 있어도 저장할 수 있습니다.</div>`;
    vb.innerHTML = html; extracted.warns = warns;
  }
  let tm; const later = () => { clearTimeout(tm); tm = setTimeout(check, 250); };
  $("raw").oninput = later; $("json").oninput = later; $("aic").oninput = () => { };

  function clearForm() { editing = null; $("raw").value = ""; $("json").value = ""; $("ai").value = AI_NAMES[0]; $("aic").value = ""; $("aic").style.display = "none"; $("mode").textContent = ""; $("save").textContent = "저장"; $("vbox").innerHTML = ""; extracted = null; }
  $("reset").onclick = () => { clearForm(); $("smsg").textContent = ""; };

  // 저장 (새 레코드 POST / 수정 PUT)
  $("save").onclick = async () => {
    const ai = currentAi(), msg = $("smsg"); msg.textContent = "";
    if (!ai) { msg.innerHTML = '<span class="down">AI 이름을 고르거나 입력하세요</span>'; return; }
    const rawv = $("raw").value, jt = $("json").value;
    if (!rawv.trim() && !jt.trim()) { msg.innerHTML = '<span class="down">답변 원문이나 JSON 을 붙여 넣으세요</span>'; return; }
    check();
    const ex = extracted;
    const body = { ticker: T, name: cfg.name, ai_name: ai, raw_text: rawv, json_text: jt.trim() ? jt : (ex.obj ? ex.text : ""), parsed: ex.obj || null, parse_ok: !!ex.obj, warnings: ex.warns || [] };
    if (!editing) {
      Object.assign(body, { prompt_version: PI?.version || "", as_of: PI?.as_of || "", base_close: base,
        eval: { status: "pending", base_date: PI?.as_of || "", base_close: base, horizon_days: ex.obj?.horizon_days ?? null, checkpoints: [] } });
    } else if (editing.eval) { body.eval = { ...editing.eval, horizon_days: ex.obj?.horizon_days ?? editing.eval.horizon_days }; }
    try {
      msg.textContent = "저장 중…";
      if (editing) await aiApi("PUT", `/opinions/${T}/${editing.id}`, body); else await aiApi("POST", "/opinions", body);
      msg.innerHTML = '<span style="color:#22c55e">저장했습니다 ✓</span> <span class="muted">다음: 같은 프롬프트를 다른 AI에게도 물어 의견을 비교하거나, <a href="opinions.html">AI 의견 모아보기</a>에서 표를 확인하세요. 저장한 조건(매수·정리 검토)이 맞는지 시세를 지켜보면 됩니다. 주문 기능은 없습니다.</span>';
      clearForm(); await load(); cfg.onChange && cfg.onChange();
      const cards = $("cards"); if (cards) cards.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (e) { msg.innerHTML = `<span class="down">저장 실패: ${esc(e.message)}</span>`; }
  };

  // ③ 카드·기록 그리기 (타입이 조금 달라도, 한 카드가 실패해도 나머지는 보이게)
  const li = (a, c) => { a = asList(a); return a.length ? `<div class="cl"><b>${c}</b><ul>${a.map(x => `<li>${esc(itemText(x))}</li>`).join("")}</ul></div>` : ""; };
  const confHTML = (p, r) => { const c = asNum(p && p.confidence) ?? asNum(r && r.confidence); return c === null ? "" : `<span class="confbar"><i style="width:${Math.max(0, Math.min(1, c)) * 100}%"></i></span> ${c}`; };
  const extraHTML = (p) => { const ex = extraFields(p, isM); const keys = Object.keys(ex); return keys.length ? `<div class="cl"><b>기타 (스키마에 없는 항목)</b><pre class="raw">${esc(JSON.stringify(ex, null, 2))}</pre></div>` : ""; };
  const fallbackCard = (r, err) => `<div class="aicard"><div class="ah"><b>${esc(r.ai_name || "?")}</b> <span class="muted small">${KST_TXT(r.saved_at)}</span></div>
      <p class="warn">이 의견을 그리는 중 오류가 났습니다${err ? " (" + esc(err.message || String(err)) + ")" : ""}. 원문과 JSON을 그대로 보여 드립니다.</p>
      <div class="muted small">답변 원문</div><pre class="raw">${esc(r.raw_text || "")}</pre>
      <div class="muted small">JSON</div><pre class="raw">${esc(r.json_text || (r.parsed ? JSON.stringify(r.parsed, null, 2) : ""))}</pre></div>`;
  function card(r) {
    try {
      const p = (r.parsed && typeof r.parsed === "object" && !Array.isArray(r.parsed)) ? r.parsed : null;
      if (!p) return `<div class="aicard"><div class="ah"><b>${esc(r.ai_name)}</b> <span class="muted small">${KST_TXT(r.saved_at)}</span></div><p class="small">JSON 없이 원문만 저장됨 — 아래 기록에서 원문을 볼 수 있습니다.</p><pre class="raw">${esc(r.raw_text || "")}</pre></div>`;
      const hz = asNum(p.horizon_days) ?? asNum(r.horizon_days);
      const head = `<div class="ah"><b>${esc(r.ai_name)}</b> ${p.ai_model ? `<span class="muted small">${esc(asStr(p.ai_model))}</span>` : ""}<div class="muted small">${KST_TXT(r.saved_at)} KST · 기준일 ${esc(r.as_of || asStr(p.as_of))}${hz ? " · " + hz + "일 관점" : ""}</div></div>`;
      if (isM) {
        const mv = (p.market_view && typeof p.market_view === "object") ? p.market_view : {};
        const cands = asList(p.candidates).map(c => {
          if (typeof c === "string") return `<li>${esc(c)}</li>`;
          const t = asStr(c && c.ticker);
          return `<li>${TICKER_OK.test(t) ? `<a href="stock.html?code=${t}">${esc(asStr(c.name) || t)}</a>` : esc(asStr(c && (c.name || c.ticker)))} ${c && c.stance ? `<span class="b info">${esc(asStr(c.stance))}</span>` : ""} <span class="muted">${esc(asStr(c && c.reason))}</span>${c && c.watch_condition ? `<br><span class="small">조건: ${esc(asStr(c.watch_condition))}</span>` : ""}</li>`;
        }).join("");
        return `<div class="aicard">${head}<div>${mv.regime ? `<span class="b info">${esc(asStr(mv.regime))}</span>` : ""} ${confHTML(p, r)}</div><p class="small">${esc(asStr(mv.summary))}</p>
          ${cands ? `<div class="cl"><b>관심 후보</b><ul>${cands}</ul></div>` : ""}${li(p.avoid, "피할 종목")}${li(mv.key_risks, "시장 위험")}${li(p.sector_notes, "업종·테마")}${li(p.data_gaps, "부족한 정보")}${extraHTML(p)}</div>`;
      }
      return `<div class="aicard">${head}<div>${stanceBadge(p.stance || r.stance)} ${confHTML(p, r)}</div><p class="small">${esc(asStr(p.thesis))}</p>
        ${li(p.entry_conditions, "매수 검토 조건")}${li(p.exit_conditions, "정리·축소 검토 조건")}${p.invalidation ? `<div class="cl"><b>틀렸다고 볼 조건</b><div class="small">${esc(asStr(p.invalidation))}</div></div>` : ""}
        <details><summary class="muted small">근거·위험·일정 더 보기</summary>${li(p.bull_points, "긍정 근거")}${li(p.bear_points, "부정 근거")}${li(p.key_risks, "주요 위험")}
        ${li(p.catalysts, "일정·촉매")}${li(p.watch_next, "앞으로 확인")}${li(p.data_gaps, "부족한 정보")}${extraHTML(p)}</details></div>`;
    } catch (e) { return fallbackCard(r, e); }
  }
  function paintSummary() {
    const el = document.getElementById("aiSummary"); if (!el) return;
    if (!recs.length) { el.innerHTML = ""; return; }
    try {
      const latest = latestByAi(recs);
      const chips = latest.map(r => {
        const st = asStr(r.stance || r.parsed?.stance) || "—";
        const c = asNum(r.confidence) ?? asNum(r.parsed?.confidence);
        return `<a class="aisum" href="#ai"><b>${esc(r.ai_name)}</b> ${isM ? esc(st) : stanceBadge(st)}${c !== null ? " " + c : ""}</a>`;
      }).join("");
      el.innerHTML = `<div class="aisum-wrap">저장된 AI 의견 ${latest.length}개 ${chips} <a class="muted small" href="#ai">자세히 ↓</a></div>`;
    } catch (e) { el.innerHTML = `<div class="aisum-wrap"><a href="#ai">저장된 AI 의견이 있습니다 (자세히)</a></div>`; }
  }
  function render() {
    const latest = latestByAi(recs);
    try { $("cons").innerHTML = recs.length ? consensus(latest, isM) : '<span class="muted">아직 저장된 AI 의견이 없습니다.</span>'; }
    catch (e) { $("cons").innerHTML = `<span class="down">일치 요약을 그리지 못했습니다: ${esc(e.message)}</span>`; }
    try { $("cards").innerHTML = latest.map(r => { try { return card(r); } catch (e) { return fallbackCard(r, e); } }).join(""); }
    catch (e) { $("cards").innerHTML = latest.map(r => fallbackCard(r, e)).join(""); }
    paintSummary();
    $("cnt").textContent = `(${recs.length}건)`;
    let day = "", h = "";
    for (const r of recs) {
      const d = (r.saved_at || "").slice(0, 10); if (d !== day) { day = d; h += `<div class="dayh">${esc(d)}</div>`; }
      const st = isM ? asStr(r.parsed && r.parsed.market_view && r.parsed.market_view.regime) : (r.stance || r.parsed && r.parsed.stance);
      const c = asNum(r.confidence) ?? asNum(r.parsed && r.parsed.confidence);
      h += `<details class="hrec"><summary>${KST_TXT(r.saved_at).slice(11)} · <b>${esc(r.ai_name)}</b> ${isM ? esc(st) : stanceBadge(st)} ${c !== null ? c : ""} ${r.warnings && r.warnings.length ? `<span class="b loose">경고 ${r.warnings.length}</span>` : ""}${r.parse_ok ? "" : ' <span class="b flag">JSON 없음</span>'} <span class="muted small">기준일 ${esc(r.as_of)} · ${esc(r.prompt_version)}${r.updated_at ? " · 수정 " + KST_TXT(r.updated_at) : ""}</span></summary>
        <div class="toolbar"><button class="btn" data-ed="${r.id}">수정</button><button class="btn dng" data-del="${r.id}">삭제</button></div>
        ${r.warnings?.length ? r.warnings.map(w => `<div class="warn">⚠ ${esc(w)}</div>`).join("") : ""}
        <div class="muted small">답변 원문</div><pre class="raw">${esc(r.raw_text)}</pre>
        <details><summary class="muted small">파싱된 JSON</summary><pre class="raw">${esc(JSON.stringify(r.parsed, null, 2))}</pre></details></details>`;
    }
    $("hist").innerHTML = h || '<p class="muted small">기록이 없습니다.</p>';
    $("hist").querySelectorAll("[data-del]").forEach(b => b.onclick = async () => {
      if (!confirm("이 AI 의견 기록을 삭제할까요? (서버 휴지통에 보관됩니다)")) return;
      try { await aiApi("DELETE", `/opinions/${T}/${b.dataset.del}`); await load(); cfg.onChange && cfg.onChange(); } catch (e) { alert("삭제 실패: " + e.message); }
    });
    $("hist").querySelectorAll("[data-ed]").forEach(b => b.onclick = () => {
      const r = recs.find(x => x.id === b.dataset.ed); editing = r;
      const std = AI_NAMES.includes(r.ai_name); $("ai").value = std ? r.ai_name : "직접 입력"; $("aic").style.display = std ? "none" : ""; $("aic").value = std ? "" : r.ai_name;
      $("raw").value = r.raw_text; $("json").value = r.json_text; $("mode").textContent = `— 수정 중 (${KST_TXT(r.saved_at)} 기록)`; $("save").textContent = "수정 저장"; check();
      root.querySelector(".aibox").scrollIntoView({ behavior: "smooth" }); $("raw").focus();
    });
  }
  async function load() {
    try { recs = (await aiApi("GET", `/opinions?ticker=${T}`)).records || []; render(); }
    catch (e) {
      const box = $("cons") || $("cards") || root;
      if (box) box.innerHTML = `<p class="down">의견을 불러오지 못했습니다: ${esc(e.message)}</p>`;
    }
  }
  await load();
}
