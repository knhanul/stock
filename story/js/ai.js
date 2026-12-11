// ─────────────────────────────────────────────
// AI 의견 — 공통 도구 (서버 호출, JSON 찾기, 검증, 복사, 일치 요약)
//   · 이 사이트는 AI에게 직접 묻지 않습니다. 프롬프트를 복사해 AI에 물어보고, 답을 붙여 넣어 '저장'만 합니다.
//   · 저장 서버: /story-api/ (nginx → 127.0.0.1:3211, server/story_api.py)
// ─────────────────────────────────────────────
const AI_API = "/story-api";                         // 사이트 루트 기준(상대경로 ../ 가 깨지는 경우 방지)
const AI_NAMES = ["ChatGPT", "Gemini", "Claude", "Grok"];   // 선택지 + '직접 입력'
const STANCES = ["관망", "매수검토", "비중축소검토", "회피"];
const AI_NOTICE = "AI 의견은 참고용이며 투자 판단은 본인 책임입니다.";
const KST_TXT = iso => (iso || "").slice(0, 16).replace("T", " ");          // 저장 시각은 KST(+09:00)로 저장됨
const TICKER_OK = /^[0-9A-Z]{6}$/;

// 타입에 관대하게: AI가 숫자 대신 "0.45" 를 주거나, 목록 대신 한 문장을 줘도 화면이 깨지지 않게
function asNum(v) {
  if (typeof v === "number" && Number.isFinite(v)) return v;
  if (typeof v === "string" && v.trim() && isFinite(Number(v.trim()))) return Number(v.trim());
  return null;
}
function asStr(v) {
  if (v == null) return "";
  if (typeof v === "string") return v;
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  try { return JSON.stringify(v); } catch (e) { return String(v); }
}
function asList(v) {
  if (v == null || v === "") return [];
  if (Array.isArray(v)) return v;
  if (typeof v === "string") { const ls = v.split(/\n/).map(x => x.trim()).filter(Boolean); return ls.length ? ls : [v]; }
  return [v];
}
function itemText(x) {
  if (x == null) return "";
  if (typeof x === "string" || typeof x === "number" || typeof x === "boolean") return String(x);
  if (typeof x === "object") {
    if ("date_or_window" in x || "event" in x) return `${asStr(x.date_or_window)} — ${asStr(x.event)}`;
    if ("ticker" in x || "name" in x) return `${asStr(x.name || x.ticker)}${x.reason ? ": " + asStr(x.reason) : ""}`;
    try { return JSON.stringify(x); } catch (e) { return String(x); }
  }
  return String(x);
}
function extraFields(o, isM) {
  if (!o || typeof o !== "object" || Array.isArray(o)) return {};
  const known = new Set(isM
    ? ["schema_version","ticker","name","as_of","ai_model","horizon_days","market_view","candidates","avoid","sector_notes","data_gaps","stance","confidence","thesis"]
    : REQ_STOCK);
  const out = {};
  for (const k of Object.keys(o)) if (!known.has(k)) out[k] = o[k];
  return out;
}


// ── 서버 호출 (쓰기에는 X-Story-Request 헤더가 필요: 다른 사이트의 몰래 쓰기 방지) ──
async function aiApi(method, path, body) {
  const opt = { method, headers: { "X-Story-Request": "1" }, cache: "no-store" };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  let r;
  try { r = await fetch(AI_API + path, opt); } catch (e) { throw new Error("서버에 연결하지 못했습니다"); }
  let j = {}; try { j = await r.json(); } catch (e) { }
  if (!r.ok) throw new Error(j.error || ("오류 " + r.status));
  return j;
}

// ── 붙여 넣은 글에서 JSON 찾기 ──
// 순서: ① 글 전체가 JSON ② ```json 블록 ③ 본문 속 { … } (문자열 안의 괄호는 무시). 가장 그럴듯한(스키마 키가 있고 긴) 것을 고름.
const isObj = v => v && typeof v === "object" && !Array.isArray(v);
function parseTry(s) { try { const v = JSON.parse(s); return isObj(v) ? { v } : { err: "JSON 객체가 아닙니다" }; } catch (e) { return { err: e.message }; } }
// 따옴표 모양·마지막 쉼표 같은 흔한 오타만 고쳐서 한 번 더 시도 (원문 저장에는 영향 없음)
function repairJson(s) { return s.replace(/^\uFEFF/, "").replace(/[\u201C\u201D]/g, '"').replace(/[\u2018\u2019]/g, "'").replace(/,\s*([}\]])/g, "$1"); }
function braceSpans(t) {
  const out = []; let i = 0;
  while (i < t.length) {
    if (t[i] !== "{") { i++; continue; }
    let depth = 0, inStr = false, esc = false, j = i;
    for (; j < t.length; j++) {
      const c = t[j];
      if (inStr) { if (esc) esc = false; else if (c === "\\") esc = true; else if (c === '"') inStr = false; continue; }
      if (c === '"') inStr = true; else if (c === "{") depth++; else if (c === "}") { depth--; if (depth === 0) break; }
    }
    if (depth === 0 && j < t.length) { out.push(t.slice(i, j + 1)); i = j + 1; } else i++;
  }
  return out;
}
function extractJson(text) {
  const t = (text || "").trim(); if (!t) return { obj: null, error: "비어 있음" };
  const cands = [{ s: t, how: "글 전체" }];
  for (const m of t.matchAll(/```[a-zA-Z]*\s*\n?([\s\S]*?)```/g)) cands.push({ s: m[1].trim(), how: "```json 블록" });
  for (const s of braceSpans(t)) cands.push({ s, how: "본문 속 { … }" });
  let best = null, errBest = null;
  for (const c of cands) {
    if (!c.s.startsWith("{")) continue;
    let p = parseTry(c.s), rep = false;
    if (!p.v) { const q = parseTry(repairJson(c.s)); if (q.v) { p = q; rep = true; } else if (!errBest || c.s.length > errBest.len) errBest = { msg: p.err, len: c.s.length }; }
    if (!p.v) continue;
    const score = (("stance" in p.v || "candidates" in p.v || "schema_version" in p.v) ? 1e6 : 0) + c.s.length;
    if (!best || score > best.score) best = { obj: p.v, text: c.s, how: c.how, repaired: rep, score };
  }
  if (best) return best;
  return { obj: null, error: errBest ? "JSON 같은 글은 찾았지만 문법 오류: " + errBest.msg : "JSON 을 찾지 못했습니다" };
}

// ── 검증: 경고만 낸다 (저장은 막지 않음) ──
const REQ_STOCK = ["schema_version", "ticker", "name", "as_of", "ai_model", "stance", "confidence", "horizon_days", "thesis", "bull_points", "bear_points", "key_risks", "catalysts", "entry_conditions", "exit_conditions", "invalidation", "watch_next", "data_gaps"];
const REQ_MARKET = ["schema_version", "ticker", "as_of", "ai_model", "horizon_days", "market_view", "candidates", "avoid", "data_gaps"];
const ARR_STOCK = ["bull_points", "bear_points", "key_risks", "catalysts", "entry_conditions", "exit_conditions", "watch_next", "data_gaps"];
function validateOpinion(o, ticker, asOf) {
  const w = [], isM = ticker === "MARKET";
  if (!o) return ["JSON 을 읽지 못했습니다 — 원문만 저장됩니다"];
  const miss = (isM ? REQ_MARKET : REQ_STOCK).filter(k => !(k in o));
  if (miss.length) w.push("빠진 항목: " + miss.join(", "));
  if (!isM && "stance" in o && !STANCES.includes(o.stance)) w.push(`stance 가 정해진 값이 아님: "${o.stance}" (관망|매수검토|비중축소검토|회피)`);
  if ("confidence" in o && !(typeof o.confidence === "number" && o.confidence >= 0 && o.confidence <= 1)) w.push("confidence 는 0~1 사이 숫자여야 합니다");
  if ("horizon_days" in o && !(Number.isFinite(o.horizon_days) && o.horizon_days > 0)) w.push("horizon_days 는 양의 숫자여야 합니다");
  for (const k of (isM ? ["candidates", "avoid", "data_gaps"] : ARR_STOCK)) if (k in o && !Array.isArray(o[k])) w.push(`${k} 는 목록이어야 합니다`);
  if ("ticker" in o && o.ticker !== ticker) w.push(`ticker 가 ${ticker} 와 다름: "${o.ticker}"`);
  if (asOf && "as_of" in o && o.as_of !== asOf) w.push(`as_of(${o.as_of}) 가 프롬프트 기준일(${asOf})과 다름`);
  return w;
}

// ── 복사: clipboard API → 안 되면 textarea 선택(execCommand) → 그래도 안 되면 선택만 해 두고 안내 ──
async function copyText(text, ta) {
  try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return "ok"; } } catch (e) { }
  ta.value = text; ta.readOnly = false; ta.focus(); ta.select(); ta.setSelectionRange(0, text.length);
  let ok = false; try { ok = document.execCommand("copy"); } catch (e) { }
  ta.readOnly = true; return ok ? "ok" : "manual";
}

// ── AI별 최신 의견 + 일치 요약 ──
function latestByAi(recs) {
  const m = {};
  for (const r of recs) { const k = r.ai_name.trim().toLowerCase(); if (!m[k] || r.saved_at > m[k].saved_at) m[k] = r; }
  return Object.values(m).sort((a, b) => a.ai_name.localeCompare(b.ai_name));
}
function consensus(latest, isM) {
  if (latest.length < 1) return "";
  const asofs = [...new Set(latest.map(r => r.as_of))];
  let t = "";
  if (isM) {
    const cnt = {}; latest.forEach(r => (r.parsed?.candidates || []).forEach(c => { if (c && c.ticker) (cnt[c.ticker] = cnt[c.ticker] || { n: 0, name: c.name }).n++; }));
    const both = Object.entries(cnt).filter(([, v]) => v.n >= 2).sort((a, b) => b[1].n - a[1].n);
    t = `<b>${latest.length}개 AI 의견.</b> ` + (latest.length < 2 ? "비교하려면 AI 의견이 2개 이상 필요합니다." : (both.length ? "2곳 이상이 함께 후보로 꼽은 종목: " + both.map(([k, v]) => TICKER_OK.test(k) ? `<a href="stock.html?code=${k}">${esc(v.name || k)}</a>(${v.n})` : esc(k)).join(", ") : "함께 꼽은 후보 종목이 없습니다."));
  } else {
    const cnt = {}; latest.forEach(r => { const s = asStr(r.stance || r.parsed?.stance) || "(없음)"; cnt[s] = (cnt[s] || 0) + 1; });
    const top = Object.entries(cnt).sort((a, b) => b[1] - a[1]); const n = latest.length;
    const verdict = n < 2 ? "비교하려면 AI 의견이 2개 이상 필요합니다" : top.length === 1 ? "✅ 모두 일치" : (top[0][1] > n / 2 ? "◐ 다수 일치" : "⚠ 엇갈림");
    const confs = latest.map(r => asNum(r.confidence) ?? asNum(r.parsed?.confidence)).filter(x => x !== null);
    t = `<b>${n}개 AI 최신 의견: ${verdict}.</b> ` + top.map(([s, c]) => `${esc(s)} ${c}`).join(" · ") + (confs.length ? ` · 평균 확신도 ${(confs.reduce((a, b) => a + b, 0) / confs.length).toFixed(2)}` : "");
  }
  if (asofs.length > 1) t += ` <span class="b loose">기준일이 서로 다른 의견이 섞여 있음</span>`;
  return t;
}
const stanceBadge = s => { s = asStr(s); return `<span class="b st-${STANCES.indexOf(s) >= 0 ? STANCES.indexOf(s) : "x"}">${esc(s || "—")}</span>`; };
