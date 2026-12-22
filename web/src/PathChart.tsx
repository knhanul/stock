// 0일 기준 경로 그래프(SVG). 세로축 하나, 0일 세로선, 마우스·손가락·좌우 키로 값 읽기.
import { useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

export interface Line { name: string; color: string; width: number; pts: [number, number][]; /** 값 읽기에 이름과 함께 보일 선 */ key?: boolean }

const W = 720, H = 260, L = 48, R = 12, T = 12, B = 28;

export function PathChart({ lines, label, unit, legend, emptyAfter }: { lines: Line[]; label: string; unit: string; legend: [string, string][]; emptyAfter?: string }) {
  const [x, setX] = useState<number | null>(null);
  const ref = useRef<SVGSVGElement>(null);
  const g = useMemo(() => {
    const all = lines.flatMap((l) => l.pts);
    if (!all.length) return null;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (const [a, b] of all) { x0 = Math.min(x0, a); x1 = Math.max(x1, a); y0 = Math.min(y0, b); y1 = Math.max(y1, b); }
    const pad = (y1 - y0) * 0.06 || 1;
    y0 -= pad; y1 += pad;
    const raw = (y1 - y0) / 4, p = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((k) => k * p).find((k) => k >= raw) || raw;
    const ticks: number[] = [];
    for (let v = Math.ceil(y0 / step) * step; v <= y1; v += step) ticks.push(Number(v.toFixed(6)));
    return { x0, x1, ticks, sx: (v: number) => L + ((v - x0) / Math.max(1, x1 - x0)) * (W - L - R), sy: (v: number) => T + (1 - (v - y0) / (y1 - y0)) * (H - T - B) };
  }, [lines]);
  if (!g) return <div className="empty">그릴 자료가 없습니다.</div>;
  const { x0, x1, sx, sy, ticks } = g;
  const move = (e: PointerEvent) => {
    const r = ref.current!.getBoundingClientRect();
    setX(Math.max(x0, Math.min(x1, Math.round(x0 + (((e.clientX - r.left) / r.width) * W - L) / (W - L - R) * (x1 - x0)))));
  };
  const key = (e: KeyboardEvent) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (d) { e.preventDefault(); setX(Math.max(x0, Math.min(x1, (x ?? 0) + d))); }
  };
  const read = x === null ? [] : lines.filter((l) => l.key).map((l) => ({ l, v: l.pts.find(([a]) => a === x)?.[1] }));
  const xt = [-20, -10, 0, 5, 10, 20].filter((v) => v >= x0 && v <= x1);
  return (
    <figure className="pathchart">
      <div className="pathchart-h small">{legend.map(([n, c]) => <span key={n}><i style={{ background: c }} />{n}</span>)}
        <span className="pathchart-v" aria-live="polite">{x === null ? "" : `${x > 0 ? "+" : ""}${x}일  ${read.map(({ l, v }) => `${l.name} ${v === undefined ? "없음" : v.toFixed(1) + unit}`).join(" · ")}`}</span></div>
      <svg ref={ref} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} tabIndex={0} onPointerMove={move} onPointerDown={move} onPointerLeave={() => setX(null)} onKeyDown={key}>
        {ticks.map((v) => <g key={v}><line x1={L} x2={W - R} y1={sy(v)} y2={sy(v)} className="pc-grid" /><text x={L - 6} y={sy(v) + 4} textAnchor="end">{Number(v.toFixed(2))}{unit}</text></g>)}
        {xt.map((v) => <text key={v} x={sx(v)} y={H - 8} textAnchor={v === x1 ? "end" : "middle"}>{v === 0 ? "0일" : `${v > 0 ? "+" : ""}${v}`}</text>)}
        <line x1={sx(0)} x2={sx(0)} y1={T} y2={H - B} className="pc-zero" />
        {emptyAfter && x1 > 0 && <text x={sx(0) + 8} y={T + 10} className="pc-note">{emptyAfter}</text>}
        {lines.map((l, i) => <polyline key={i} points={l.pts.map(([a, b]) => `${sx(a).toFixed(1)},${sy(b).toFixed(1)}`).join(" ")} fill="none" stroke={l.color} strokeWidth={l.width} strokeLinejoin="round" strokeLinecap="round" />)}
        {x !== null && <line x1={sx(x)} x2={sx(x)} y1={T} y2={H - B} className="pc-cross" />}
        {read.map(({ l, v }) => v !== undefined && <circle key={l.name} cx={sx(x!)} cy={sy(v)} r={4.5} fill={l.color} stroke="#fff" strokeWidth={2} />)}
      </svg>
    </figure>
  );
}
