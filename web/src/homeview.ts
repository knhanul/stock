// 홈이 쓰는 선택 규칙(순수 함수). 화면 배치는 pages/Home.tsx, 계산은 모두 서버가 하고 여기서는 이미 받은 응답에서 고르기만 한다.
import { fmt, type Context, type Json } from "./api";
import { day } from "./storyparts";

export type Phase = "pre" | "intraday" | "post" | "closed";

/** 자료가 늦거나 끊긴 상태: 마지막 유효 값은 보여 주되 새 판단과 자동 연결은 미룬다 */
export const isHeld = (c?: Context) => c?.feed?.state === "지연" || c?.feed?.state === "끊김";

/** 저장된 이야기 중 화면에 쓸 수 있는 것인가 */
export const storyUsable = (o: Json | null): boolean => !!o && !o.empty && !!o.scenes?.summary?.title && o.readiness?.level !== "NO_DATA";

export interface Pick { kind: "market" | "story" | "none"; label?: string }

/** 첫 문장을 어느 자료에서 가져올지. 장중에는 지금 집계, 장전·장후·휴장에는 그 거래일·구분에 맞는 저장 해설이 먼저다. 두 자료를 한 문장으로 섞지 않는다. */
export function pickSummary(s: Json | null, market: Json | null, story: Json | null): Pick {
  const m = market?.status === "ok" && !!market.story?.headline;
  const o = storyUsable(story);
  const label = o ? `${day(story!.date)} ${story!.phase_ko} 해설` : undefined;
  if (!s || s.phase === "intraday") return m ? { kind: "market" } : o ? { kind: "story", label } : { kind: "none" };
  const fits = o && (s.phase === "pre" ? story!.date === s.today && story!.phase === "pre" : story!.date === s.date && story!.phase === "post");
  if (fits) return { kind: "story", label };
  if (m) return { kind: "market" };
  return o ? { kind: "story", label } : { kind: "none" };
}

/** 최근 변화부터 최대 n건. 같은 시각이면 서버가 준 순서를 지킨다 */
export function recentChanges(market: Json | null, n = 3): Json[] {
  if (market?.status !== "ok") return [];
  const at = (x: Json) => x.avail_kst || x.t || "";
  return [...(market.timeline || [])].sort((a, b) => (at(a) < at(b) ? 1 : at(a) > at(b) ? -1 : 0)).slice(0, n);
}

/** 거래대금 점유가 큰 순 */
export function topThemes(market: Json | null, n = 5): Json[] {
  return market?.status === "ok" ? [...(market.themes || [])].filter((t) => t.share != null).sort((a, b) => b.share - a.share).slice(0, n) : [];
}

export const pp = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v}%p`);

export interface NumCell { label: string; value: string; pct?: number | null; sub: string }

/** 대표 숫자 4개. 숫자마다 기준(시각·범위)을 따로 적는다. 없는 값은 0으로 채우지 않는다. */
export function headNumbers(market: Json | null, ctx: Context | undefined, story: Json | null, today?: string): NumCell[] {
  const idx = (v: number | null | undefined) => (v == null ? "—" : v.toLocaleString("ko-KR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
  if (market?.status === "ok") {
    const m = market, k = m.indices?.KOSDAQ;
    const d = today && ctx && ctx.date !== today ? `${day(ctx.date)} ` : "";
    const until = m.evidence?.["E-idx"]?.data_until;
    const hm = (t: number) => `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
    const tv = m.trade_value;
    return [
      { label: "코스피", value: idx(m.index.value ?? m.indices?.KOSPI?.value), pct: m.index.change_pct, sub: m.index.gap ? m.index.gap.text : `전일 대비 · ${d}${until ? `${until}까지` : "완성 분봉 기준"}` },
      k ? { label: "코스닥", value: idx(k.value), pct: k.change_pct, sub: `전일 대비 · ${d}${k.t != null ? `${hm(k.t)}까지` : ""}` } : { label: "코스닥", value: "—", sub: "이 시점에 받은 코스닥 자료가 없습니다" },
      { label: "상승 종목 비율", value: fmt.ratio(m.breadth.ratio), sub: `오른 ${m.breadth.up.toLocaleString()} · 내린 ${m.breadth.down.toLocaleString()} · ${m.breadth.basis || `관측 ${m.breadth.observed}종목`}` },
      { label: "누적 거래대금", value: fmt.big(tv.cum), sub: `${tv.basis ? "전 종목 합" : `관측 ${m.breadth.observed ?? ""}종목 합`} · ${d}${tv.asof_kst ? `${tv.asof_kst.slice(11, 16)}까지` : until ? `${until}까지` : ""} · ${tv.status === "비교 가능" ? `전일 같은 시각의 ${fmt.x(tv.ratio)}` : `전일 비교: ${tv.status}`}` },
    ];
  }
  // 장 시작 전처럼 분봉이 없을 때: 해설에 저장된 최근 확정 지수(기준일을 함께 표시)
  if (!storyUsable(story)) return [];
  return (story!.scenes.korea?.rows || []).filter((r: Json) => r.value != null).slice(0, 4)
    .map((r: Json) => ({ label: r.name, value: idx(r.value), pct: r.d1, sub: `전일 대비 · ${day(r.obs_date)}${r.method === "minute" ? " 분봉 집계" : " 종가"}` }));
}

// ---------------- 오늘의 결론(UX 검토 2026-12-27): 시장 온도 · 가장 강한 신호 1개 · 오늘 확인할 것 2개
export type Tone = "우호" | "중립" | "주의";
export interface AfterSig { dir: "up" | "down"; valid: number; k: number; median: number | null; base: number | null; name: string; text: string; strong: boolean }
export interface Check { text: string; path: string; hash?: string; label: string; theme?: string }

/** 받침이 있으면 '이', 없으면 '가'(한글이 아니면 '가') */
const ga = (w: string) => { const c = w.charCodeAt(w.length - 1) - 0xac00; return c >= 0 && c < 11172 && c % 28 ? "이" : "가"; };
export interface Verdict { tone: Tone; why: string; signal: string | null; signalFrom: string | null; aux: string | null; checks: Check[]; basis: string }

/** 시장 이야기 장면 7의 5거래일 뒤 결과가 한쪽으로 기울었는가. 규칙(최소 표본·한쪽 비율·충분한 표본)은 서버가 이야기 응답의 after_rule 로 준다.
 *  예전 이야기는 signal 이 없거나 strong 이 없으므로 그 규칙으로 다시 센다. 규칙이 없으면 판단하지 않는다 */
export function afterSignal(story: Json | null): AfterSig | null {
  const a = story?.scenes?.after, rule = story?.after_rule;
  if (!a?.markets?.length || !rule) return null;
  const strong = (n: number) => n >= rule.strong_valid;
  if (a.signal) return { dir: a.signal.dir, valid: a.signal.valid, k: a.signal.k, median: a.signal.median, base: a.signal.base_median, name: a.signal.name, text: a.signal.text, strong: strong(a.signal.valid) };
  const m = a.markets[0], r = (m.rows || []).find((x: Json) => x.key === "d5");
  if (!r?.valid || r.valid < rule.min_valid) return null;
  const down = r.down || 0, up = r.up || 0, dir = down >= up ? "down" : "up", k = Math.max(down, up);
  if (k / r.valid < rule.lean) return null;
  const med = r.median ?? null, base = r.base?.median ?? null;
  const nums = [med != null && `가운데 값 ${med > 0 ? "+" : ""}${med.toFixed(1)}%`, base != null && `보통 날 ${base > 0 ? "+" : ""}${base.toFixed(1)}%`].filter(Boolean).join(", ");
  return { dir, valid: r.valid, k, median: med, base, name: m.name, strong: strong(r.valid),
    text: `닮았던 과거 ${r.valid}번 중 ${k}번은 5거래일 뒤 ${m.name}${ga(m.name)} ${dir === "down" ? "내렸" : "올랐"}습니다${nums ? `(${nums})` : ""}.` };
}

/** 점수는 설명용 규칙이다(검증된 예측이 아님). 근거를 그대로 why 에 적는다 */
export function verdict(market: Json | null, story: Json | null): Verdict | null {
  const ok = market?.status === "ok";
  if (!ok && !story) return null;
  let plus = 0, minus = 0;
  const pros: string[] = [], cons: string[] = [];
  const all = afterSignal(story), sig = all?.strong ? all : null;   // 표본이 충분할 때만 대표 문장·시장 온도 가점으로 쓴다
  const aux = all && !all.strong ? `${all.text.replace(/\.$/, "")} — 표본 ${all.valid}번이라 참고용입니다.` : null;
  if (sig) (sig.dir === "down" ? (minus += 2, cons) : (plus += 2, pros)).push(`닮은 과거 ${sig.valid}번 중 ${sig.k}번이 5거래일 뒤 ${sig.dir === "down" ? "하락" : "상승"}`);
  const bad: Json[] = story?.scenes?.korea?.bad || [], good: Json[] = story?.scenes?.korea?.good || [];
  if (bad.length) { minus += bad.length >= 2 ? 2 : 1; cons.push(`부담 조건 ${bad.slice(0, 2).map((f) => f.title).join("·")}`); }
  if (good.length) { plus += good.length >= 2 ? 2 : 1; pros.push(`도움 조건 ${good.slice(0, 2).map((f) => f.title).join("·")}`); }
  if (ok) {
    const r = market.breadth?.ratio;
    if (market.divergence?.flag === "index_up_breadth_weak") { minus += 1; cons.push("지수만 오르고 오른 종목은 절반이 안 됨"); }
    else if (r != null && r < 0.4) { minus += 1; cons.push(`오른 종목 ${Math.round(r * 100)}%`); }
    else if (r != null && r >= 0.6) { plus += 1; pros.push(`오른 종목 ${Math.round(r * 100)}%`); }
  }
  const tone: Tone = minus - plus >= 2 ? "주의" : plus - minus >= 2 ? "우호" : "중립";
  const why = (tone === "주의" ? cons : tone === "우호" ? pros : [...cons, ...pros]).slice(0, 2).join(", ") || "도움과 부담이 뚜렷하게 한쪽으로 기울지 않음";
  const signal = sig ? sig.text : ok && market.story?.headline ? market.story.headline : story ? (story.ai ? story.ai.title : story.scenes?.summary?.title) : null;
  const signalFrom = sig ? "시장 이야기 · 그 뒤 시장은" : ok && market.story?.headline ? "시장 현황" : story ? "시장 이야기" : null;
  const checks: Check[] = [];
  for (const w of (story?.scenes?.watch?.items || []) as Json[]) if (checks.length < 2) checks.push({ text: `${w.title}: ${w.fact}`, path: "/stories", hash: "st-watch", label: "이야기에서 보기" });
  if (ok) for (const t of (market.story?.related_themes || []) as Json[]) if (checks.length < 2) checks.push({ text: `${t.name} 테마: ${t.kind}`, path: "/theme", label: "테마 보기", theme: t.theme_id });
  if (checks.length < 2) checks.push({ text: "지금 달라진 것과 테마 순위", path: "/market", label: "시장 현황" });
  const basis = [story && `${story.date.slice(5).replace("-", "/")} ${story.phase_ko} 이야기`, ok && "시장 집계"].filter(Boolean).join(" + ");
  return { tone, why, signal, signalFrom, aux, checks, basis };
}
