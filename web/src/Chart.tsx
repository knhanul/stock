// 종목 장면 차트: 1분봉 가격(캔들), 거래량 패널, 지표 패널(축 하나씩 분리, 이중 축 없음).
// 커서 이후 봉은 서버가 보내지 않는다. 층(가격·거래량·범위·기준선·사건·신호·위험·VWAP·테마)은 켜고 끌 수 있다.
import { useMemo, useState } from "react";
import { fmt } from "./api";

export interface Bar { i: number; t: string; o: number; h: number; l: number; c: number; v: number; val?: number }
export interface Pt { i: number; v: number | null }

interface Props {
  bars: Bar[];
  total?: number; // 하루 전체 분 수(가로 축 고정)
  layers: Record<string, boolean>;
  vwap?: Pt[];
  relvol?: Pt[];
  /** 지표 패널(기법이 쓰는 비가격 지표). 없으면 상대 거래량(relvol). */
  ind?: { label: string; unit: string; threshold?: number | null; pts: Pt[] } | null;
  theme?: Pt[];
  range?: { high: number; low: number; until_i: number } | null;
  baseline?: number | null;
  events?: { i: number; t: string; kind: string; label: string }[];
  risk?: { from: number; to: number; below: number; label: string }[];
  focus?: [number, number] | null;
  height?: number;
  /** 휴대폰 폭에 맞춘 그림(글자가 작아지지 않게 가로를 줄여 그린다) */
  compact?: boolean;
  /** 이 분(09:00=0)부터만 그린다 */
  from?: number;
}

const UP = "#ec4647";
const DOWN = "#257de0";
const VWAP = "#f47230";
const GRID = "#e6e8ec";
const TEXT2 = "#666666";

export function StoryChart(all: Props) {
  const [hover, setHover] = useState<number | null>(null);
  const f = all.from || 0;
  const p = useMemo<Props>(() => {
    if (!f) return all;
    const cut = <T extends { i: number }>(xs?: T[]) => xs?.filter((x) => x.i >= f);
    return { ...all, bars: cut(all.bars)!, vwap: cut(all.vwap), relvol: cut(all.relvol), ind: all.ind && { ...all.ind, pts: cut(all.ind.pts)! }, theme: cut(all.theme), events: cut(all.events),
      range: all.range && all.range.until_i > f ? all.range : null, risk: all.risk?.filter((r) => r.to >= f).map((r) => ({ ...r, from: Math.max(r.from, f) })) };
  }, [all, f]);
  const [W, PADL, PADR] = p.compact ? [400, 52, 8] : [880, 64, 16];
  const n = Math.max(p.total || 0, (p.bars.at(-1)?.i ?? 0) + 1, 30);
  const showVol = p.layers.volume;
  const indPts = p.ind ? p.ind.pts : p.relvol;
  const showInd = p.layers.indicator && (indPts?.length || 0) > 0;
  const showTheme = p.layers.theme && (p.theme?.length || 0) > 0;
  const priceH = 260;
  const subH = 80;
  const gap = 18;
  const H = priceH + (showVol ? subH + gap : 0) + (showInd ? subH + gap : 0) + (showTheme ? subH + gap : 0) + 28;

  const x = (i: number) => PADL + ((i - f + 0.5) / (n - f)) * (W - PADL - PADR);
  const bw = Math.max(p.compact ? 0.8 : 1.5, ((W - PADL - PADR) / (n - f)) * 0.7);

  const [lo, hi] = useMemo(() => {
    let a = Infinity, b = -Infinity;
    for (const r of p.bars) { a = Math.min(a, r.l); b = Math.max(b, r.h); }
    if (p.layers.baseline && p.baseline) { a = Math.min(a, p.baseline); b = Math.max(b, p.baseline); }
    if (p.layers.vwap) for (const q of p.vwap || []) if (q.v) { a = Math.min(a, q.v); b = Math.max(b, q.v); }
    if (!isFinite(a)) return [0, 1];
    const pad = (b - a) * 0.08 || b * 0.01 || 1;
    return [a - pad, b + pad];
  }, [p.bars, p.baseline, p.vwap, p.layers.baseline, p.layers.vwap]);
  const y = (v: number) => 8 + (1 - (v - lo) / (hi - lo)) * (priceH - 16);

  const vmax = Math.max(1, ...p.bars.map((b) => b.v));
  let top = priceH + gap;
  const volTop = showVol ? top : 0;
  if (showVol) top += subH + gap;
  const indTop = showInd ? top : 0;
  if (showInd) top += subH + gap;
  const thTop = showTheme ? top : 0;

  const ticks = niceTicks(lo, hi, 5);
  const timeTicks = p.compact ? Array.from({ length: 27 }, (_, k) => k * 15).filter((i) => i >= f && i < n && i % (n - f > 240 ? 120 : n - f > 120 ? 60 : n - f > 60 ? 30 : 15) === 0)
    : [0, 30, 60, 90, 120, 180, 240, 300, 360].filter((i) => i < n);
  const hb = hover !== null ? p.bars.find((b) => b.i === hover) : null;

  function line(pts: Pt[] | undefined, top0: number, h: number, vmin: number, vmax2: number): string {
    if (!pts) return "";
    let d = "";
    let pen = false;
    for (const q of pts) {
      if (q.v === null || q.v === undefined) { pen = false; continue; }
      const yy = top0 + (1 - (q.v - vmin) / (vmax2 - vmin || 1)) * h;
      d += `${pen ? "L" : "M"}${x(q.i).toFixed(1)},${yy.toFixed(1)}`;
      pen = true;
    }
    return d;
  }
  const indVals = (indPts || []).map((q) => q.v).filter((v): v is number => v !== null && v !== undefined);
  const thr = p.ind ? p.ind.threshold ?? null : 2;
  const rvMin = p.ind ? Math.min(0, ...indVals, thr ?? 0) : 0;
  const rvMax = p.ind ? Math.max(...indVals, thr ?? -Infinity, rvMin + 1e-9) * 1.05 || 1 : Math.max(3, ...(p.relvol || []).map((q) => q.v || 0));

  return (
    <div className={p.compact ? "chart compact" : "chart"} onMouseLeave={() => setHover(null)}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="1분봉 종목 장면 차트"
        onPointerMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          const px = ((e.clientX - r.left) / r.width) * W;
          const i = Math.round(((px - PADL) / (W - PADL - PADR)) * (n - f) - 0.5) + f;
          setHover(p.bars.some((b) => b.i === i) ? i : null);
        }}>
        {/* 격자·축 */}
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PADL} x2={W - PADR} y1={y(t)} y2={y(t)} stroke={GRID} />
            <text x={PADL - 6} y={y(t) + 4} textAnchor="end" fontSize={11} fill={TEXT2}>{fmt.num(t)}</text>
          </g>
        ))}
        {timeTicks.map((i) => (
          <text key={i} x={x(i)} y={H - 8} textAnchor="middle" fontSize={11} fill={TEXT2}>{`${9 + Math.floor(i / 60)}:${String(i % 60).padStart(2, "0")}`}</text>
        ))}
        {p.focus && (
          <rect x={x(p.focus[0]) - bw} y={0} width={x(p.focus[1]) - x(p.focus[0]) + 2 * bw} height={H - 24} fill="#257de0" opacity={0.06} />
        )}
        {/* 위험 구간 */}
        {p.layers.risk && (p.risk || []).map((r, k) => (
          <g key={k}>
            <rect x={x(r.from) - bw / 2} width={x(r.to) - x(r.from) + bw} y={y(r.below)} height={Math.max(0, priceH - 8 - y(r.below))} fill="url(#hatch)" opacity={0.9} />
            <text x={x(r.from)} y={Math.min(priceH - 12, y(r.below) + 14)} fontSize={11} fill="#b42318">{r.label}</text>
          </g>
        ))}
        <defs>
          <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <line x1="0" y1="0" x2="0" y2="6" stroke="#ec4647" strokeWidth="1.5" opacity="0.25" />
          </pattern>
        </defs>
        {/* 장 초반 범위 */}
        {p.layers.range && p.range && (
          <g>
            <rect x={x(f) - bw / 2} width={x(p.range.until_i) - x(f) + bw} y={y(p.range.high)} height={Math.max(1, y(p.range.low) - y(p.range.high))} fill="#257de0" opacity={0.1} />
            <text x={x(f)} y={y(p.range.low) + 14} fontSize={11} fill={TEXT2}>첫 범위 {fmt.num(p.range.low)}~{fmt.num(p.range.high)}</text>
          </g>
        )}
        {p.layers.baseline && p.baseline && (
          <g>
            <line x1={PADL} x2={W - PADR} y1={y(p.baseline)} y2={y(p.baseline)} stroke="#191919" strokeDasharray="5 4" strokeWidth={1.5} />
            <text x={W - PADR} y={y(p.baseline) - 5} textAnchor="end" fontSize={11} fill="#191919">기준선 {fmt.won(p.baseline)}</text>
          </g>
        )}
        {/* 캔들 */}
        {p.layers.price && p.bars.map((b) => {
          const col = b.c >= b.o ? UP : DOWN;
          return (
            <g key={b.i}>
              <line x1={x(b.i)} x2={x(b.i)} y1={y(b.h)} y2={y(b.l)} stroke={col} strokeWidth={1} />
              <rect x={x(b.i) - bw / 2} width={bw} y={y(Math.max(b.o, b.c))} height={Math.max(1, Math.abs(y(b.o) - y(b.c)))} fill={col} rx={1} />
            </g>
          );
        })}
        {p.layers.vwap && <path d={(p.vwap || []).filter((q) => q.v).map((q, k) => `${k ? "L" : "M"}${x(q.i).toFixed(1)},${y(q.v as number).toFixed(1)}`).join("")} fill="none" stroke={VWAP} strokeWidth={2} />}
        {/* 사건·신호 */}
        {p.layers.events && (p.events || []).filter((e) => e.kind !== "signal").map((e, k) => (
          <g key={k}>
            <line x1={x(e.i)} x2={x(e.i)} y1={8} y2={priceH - 8} stroke="#6a4ce2" strokeDasharray="2 3" />
            <text x={x(e.i) + 3} y={18 + (k % 3) * 13} fontSize={11} fill="#4b2fc0">{e.t} {e.label}</text>
          </g>
        ))}
        {p.layers.signals && (p.events || []).filter((e) => e.kind === "signal").map((e, k) => {
          const b = p.bars.find((q) => q.i === e.i);
          const yy = b ? y(b.h) - 12 : 20;
          return (
            <g key={k}>
              <path d={`M${x(e.i)},${yy + 8} l-6,-10 h12 z`} fill="#008a17" stroke="#fff" strokeWidth={2} />
              <text x={x(e.i)} y={yy - 6} textAnchor={!p.compact ? "middle" : x(e.i) < 150 ? "start" : x(e.i) > W - 80 ? "end" : "middle"} fontSize={11} fill="#0b5c18" fontWeight={600}>{e.t} {e.label}</text>
            </g>
          );
        })}
        {/* 거래량 패널 */}
        {showVol && (
          <g>
            <text x={PADL} y={volTop - 4} fontSize={11} fill={TEXT2}>거래량(주)</text>
            {p.bars.map((b) => (
              <rect key={b.i} x={x(b.i) - bw / 2} width={bw} y={volTop + subH - (b.v / vmax) * subH} height={Math.max(1, (b.v / vmax) * subH)}
                fill={b.c >= b.o ? UP : DOWN} opacity={0.55} rx={1} />
            ))}
            <line x1={PADL} x2={W - PADR} y1={volTop + subH} y2={volTop + subH} stroke={GRID} />
          </g>
        )}
        {showInd && (
          <g>
            <text x={PADL} y={indTop - 4} fontSize={11} fill={TEXT2}>{p.ind ? `${p.ind.label}(${p.ind.unit})${thr !== null ? ` · 점선 기준 ${fmt.num(thr, 2)}` : ""}` : "평소 같은 시각 대비 거래(배) · 점선 2배"}</text>
            {thr !== null && <line x1={PADL} x2={W - PADR} y1={indTop + (1 - (thr - rvMin) / (rvMax - rvMin || 1)) * subH} y2={indTop + (1 - (thr - rvMin) / (rvMax - rvMin || 1)) * subH} stroke="#999" strokeDasharray="4 4" />}
            <path d={line(indPts, indTop, subH, rvMin, rvMax)} fill="none" stroke="#257de0" strokeWidth={2} />
            <line x1={PADL} x2={W - PADR} y1={indTop + subH} y2={indTop + subH} stroke={GRID} />
          </g>
        )}
        {showTheme && (
          <g>
            <text x={PADL} y={thTop - 4} fontSize={11} fill={TEXT2}>같은 테마 상승 종목 비율(0~100%)</text>
            <path d={line(p.theme, thTop, subH, 0, 1)} fill="none" stroke="#00b894" strokeWidth={2} />
            <line x1={PADL} x2={W - PADR} y1={thTop + subH} y2={thTop + subH} stroke={GRID} />
          </g>
        )}
        {hb && <line x1={x(hb.i)} x2={x(hb.i)} y1={0} y2={H - 24} stroke="#191919" opacity={0.35} />}
      </svg>
      {hb && (
        <div className="tooltip" style={{ left: `${(x(hb.i) / W) * 100}%` }}>
          <b>{hb.t}</b> 시 {fmt.num(hb.o)} 고 {fmt.num(hb.h)} 저 {fmt.num(hb.l)} 종 {fmt.num(hb.c)}<br />거래량 {fmt.num(hb.v)}주
          {p.vwap && <> · VWAP {fmt.num(p.vwap.find((q) => q.i === hb.i)?.v ?? null)}</>}
          {p.relvol && <> · 거래 {fmt.x(p.relvol.find((q) => q.i === hb.i)?.v ?? null)}</>}
        </div>
      )}
    </div>
  );
}

/** 간단한 선 그래프(하나의 축). 여러 계열이면 범례+끝 라벨. */
export function LineChart({ series, height = 160, yFmt = (v: number) => String(v), xLabels, ymin, ymax }: {
  series: { name: string; color: string; pts: (number | null)[] }[];
  height?: number;
  yFmt?: (v: number) => string;
  xLabels: string[];
  ymin?: number;
  ymax?: number;
}) {
  const [hv, setHv] = useState<number | null>(null);
  const n = xLabels.length;
  const all = series.flatMap((s) => s.pts.filter((v): v is number => v !== null));
  const lo = ymin ?? Math.min(...all, 0);
  const hi = ymax ?? Math.max(...all, 1);
  const w = 560;
  const right = series.length > 1 ? 120 : 64;
  const x = (i: number) => 48 + (i / Math.max(1, n - 1)) * (w - right);
  const y = (v: number) => 8 + (1 - (v - lo) / (hi - lo || 1)) * (height - 32);
  const ticks = niceTicks(lo, hi, 4);
  return (
    <div className="chart" onMouseLeave={() => setHv(null)}>
      {series.length > 1 && (
        <div className="legend">{series.map((s) => <span key={s.name}><i style={{ background: s.color }} />{s.name}</span>)}</div>
      )}
      <svg viewBox={`0 0 ${w} ${height}`} role="img" aria-label={series.map((s) => s.name).join(", ")}
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          const px = ((e.clientX - r.left) / r.width) * w;
          const i = Math.round(((px - 48) / (w - right)) * (n - 1));
          setHv(i >= 0 && i < n ? i : null);
        }}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={48} x2={w - right + 48} y1={y(t)} y2={y(t)} stroke={GRID} />
            <text x={44} y={y(t) + 4} textAnchor="end" fontSize={10} fill={TEXT2}>{yFmt(t)}</text>
          </g>
        ))}
        {xLabels.map((l, i) => (i % Math.ceil(n / 6) === 0 ? <text key={i} x={x(i)} y={height - 6} fontSize={10} textAnchor="middle" fill={TEXT2}>{l}</text> : null))}
        {series.map((s) => {
          let d = "";
          let pen = false;
          s.pts.forEach((v, i) => {
            if (v === null) { pen = false; return; }
            d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
            pen = true;
          });
          const lastI = s.pts.map((v, i) => (v === null ? -1 : i)).filter((i) => i >= 0).at(-1);
          return (
            <g key={s.name}>
              <path d={d} fill="none" stroke={s.color} strokeWidth={2} />
              {series.length > 1 && lastI !== undefined && <text x={x(lastI) + 6} y={y(s.pts[lastI] as number) + 4} fontSize={10} fill="#191919">{s.name}</text>}
            </g>
          );
        })}
        {hv !== null && <line x1={x(hv)} x2={x(hv)} y1={4} y2={height - 20} stroke="#191919" opacity={0.3} />}
      </svg>
      {hv !== null && (
        <div className="tooltip" style={{ left: `${(x(hv) / w) * 100}%` }}>
          <b>{xLabels[hv]}</b> {series.map((s) => <span key={s.name}> · {s.name} {s.pts[hv] === null ? "—" : yFmt(s.pts[hv] as number)}</span>)}
        </div>
      )}
      {/* 차트 대체 표(키보드·화면 낭독기·색 구분 없이 읽기) */}
      <details className="chart-table">
        <summary>표로 보기</summary>
        <div className="tablewrap">
          <table className="tbl">
            <caption className="sr-only">{series.map((s) => s.name).join(", ")} 값</caption>
            <thead><tr><th>구분</th>{series.map((s) => <th key={s.name} className="num">{s.name}</th>)}</tr></thead>
            <tbody>
              {xLabels.map((l, i) => (
                <tr key={i}><td>{l}</td>{series.map((s) => <td key={s.name} className="num">{s.pts[i] === null || s.pts[i] === undefined ? "—" : yFmt(s.pts[i] as number)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}

export function niceTicks(lo: number, hi: number, n: number): number[] {
  if (!isFinite(lo) || !isFinite(hi) || hi <= lo) return [];
  const raw = (hi - lo) / n;
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * p).find((s) => s >= raw) || raw;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Number(v.toFixed(6)));
  return out;
}
