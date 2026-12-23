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

/** 해설에 함께 저장된 환율·금리·유가(있는 것만, 보조 표시) */
const MACRO = [["FX.USDKRW", "FX.USDKRW.BOK_BASE"], ["RATE.US.UST10Y"], ["CMD.WTI"]];
export function macroRows(story: Json | null): Json[] {
  if (!storyUsable(story)) return [];
  const rows: Json[] = (story!.scenes.world || []).flatMap((w: Json) => w.rows || []);
  return MACRO.map((ids) => ids.map((id) => rows.find((r) => r.series_id === id && r.value != null)).find(Boolean)).filter((r): r is Json => !!r);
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
      { label: "누적 거래대금", value: fmt.big(tv.cum), sub: `${d}${tv.asof_kst ? `${tv.asof_kst.slice(11, 16)}까지` : until ? `${until}까지` : "종목당 1회 합산"} · ${tv.status === "비교 가능" ? `전일 같은 시각의 ${fmt.x(tv.ratio)}` : `전일 비교: ${tv.status}`}` },
    ];
  }
  // 장 시작 전처럼 분봉이 없을 때: 해설에 저장된 최근 확정 지수(기준일을 함께 표시)
  if (!storyUsable(story)) return [];
  return (story!.scenes.korea?.rows || []).filter((r: Json) => r.value != null).slice(0, 4)
    .map((r: Json) => ({ label: r.name, value: idx(r.value), pct: r.d1, sub: `전일 대비 · ${day(r.obs_date)}${r.method === "minute" ? " 분봉 집계" : " 종가"}` }));
}
