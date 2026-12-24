// 스마트폰 화면이 함께 쓰는 조각: 카드, 누르는 줄, 아래에서 올라오는 판, 조건 카드, 가격 그래프.
import { useEffect, useId, useRef, useState, type PointerEvent as RPE, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { fmt, signClass, type Json } from "../api";
import { ConceptsFor } from "../learn/Concept";
import { Pill } from "../ui";

export function MCard({ id, title, sub, more, children, className = "" }: { id?: string; title?: ReactNode; sub?: ReactNode; more?: [string, () => void]; children: ReactNode; className?: string }) {
  return (
    <section id={id} className={`m-card ${className}`}>
      {title && <header className="m-card-h"><h2>{title}</h2>{more && <button type="button" className="link" onClick={more[1]}>{more[0]} ›</button>}</header>}
      {sub && <p className="m-sub">{sub}</p>}
      {children}
    </section>
  );
}

/** 누르는 줄: 왼쪽 이름·설명, 오른쪽 값 */
export function Row({ name, tag, value, note, sub, onClick, label }: { name: ReactNode; tag?: ReactNode; value?: ReactNode; note?: ReactNode; sub?: ReactNode; onClick: () => void; label?: string }) {
  return (
    <li><button type="button" className="m-row" onClick={onClick} aria-label={label}>
      <span className="m-row-l"><span className="m-row-n">{name}{tag && <> {tag}</>}</span>{sub && <span className="m-row-s">{sub}</span>}</span>
      {(value || note) && <span className="m-row-r">{value && <b>{value}</b>}{note && <span>{note}</span>}</span>}
    </button></li>
  );
}

export const Pct = ({ v }: { v: number | null | undefined }) => <span className={signClass(v)}>{fmt.pct(v)}</span>;

export function Chips<T extends string>({ value, options, onChange, label }: { value: T; options: [T, ReactNode, boolean?][]; onChange: (v: T) => void; label: string }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { const b = box.current, on = b?.querySelector<HTMLElement>(".on"); if (b && on) b.scrollTo({ left: on.offsetLeft - b.clientWidth / 2 + on.offsetWidth / 2 }); }, [value]);
  return <div ref={box} className="m-chips" role="group" aria-label={label}>{options.map(([k, l, off]) => <button key={k} type="button" className={`chip ${k === value ? "on" : ""}`} aria-pressed={k === value} disabled={off} onClick={() => onChange(k)}>{l}</button>)}</div>;
}

/** 아래에서 올라오는 판. 바깥을 누르거나 Esc 로 닫고, 닫으면 누른 자리로 포커스를 돌려준다 */
export function Sheet({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const shut = useRef(close);
  shut.current = close;
  useEffect(() => {
    const from = document.activeElement as HTMLElement | null;
    box.current?.querySelector<HTMLElement>(".m-x")?.focus({ preventScroll: true });
    const on = (e: KeyboardEvent) => {
      if (e.key === "Escape") { shut.current(); return; }
      if (e.key !== "Tab" || !box.current) return;
      const f = [...box.current.querySelectorAll<HTMLElement>("button:not(:disabled), a[href], input, select")], a = f[0], z = f[f.length - 1];
      if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus(); } else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus(); }
    };
    window.addEventListener("keydown", on);
    return () => { window.removeEventListener("keydown", on); from?.focus({ preventScroll: true }); };
  }, []);
  // 머리줄 안에서 열어도 화면 전체를 덮게 문서 끝에 그린다
  return createPortal(<div className="m-over"><div className="m-scrim" aria-hidden onClick={close} />
    <div ref={box} className="m-sheet" role="dialog" aria-modal="true" aria-labelledby={id}><div className="m-sheet-h"><h2 id={id}>{title}</h2><button type="button" className="ghost m-x" onClick={close}>닫기</button></div>{children}</div></div>, document.body);
}

/** 기법 조건: 표 대신 조건마다 한 칸 */
export function Conds({ ev, name = "" }: { ev: Json | null | undefined; name?: string }) {
  if (!ev) return null;
  const list: Json[] = ev.conditions || [];
  return (
    <div>
      <div className="m-ev"><Pill s={ev.status} /> <b>{ev.progress}</b> <span className="muted small">{ev.progress_note}</span></div>
      {ev.reason && <p className="small">{ev.reason}</p>}
      {ev.invalid_reason && <p className="small bad-text">무효 이유: {ev.invalid_reason}</p>}
      <ol className="m-conds">{list.map((c, i) => {
        const bad = c.role === "invalidate";
        const [cls, text] = c.missing ? ["na", "판단 불가"] : bad ? (c.satisfied_now ? ["bad", "무효 발생"] : ["na", "해당 없음"]) : c.satisfied_now ? ["ok", "지금 충족"] : ["no", "지금 미충족"];
        return (
          <li key={c.id || i} className={cls}>
            <div className="m-cond-h"><span>{bad ? "무효 조건" : c.role === "step" ? `${c.step}단계` : "조건"}</span><b>{text}</b></div>
            <p>{c.text}</p>
            <div className="m-cond-v">현재 <b>{c.missing ? "—" : c.current_text ?? "—"}</b>{c.reference_text && <> · 기준 <b>{c.reference_text}</b></>}{c.first_satisfied_kst && <> · 처음 충족 {c.first_satisfied_kst.slice(11, 16)}</>}</div>
            {c.gap_text && ev.remaining?.some((x: string) => x.endsWith(c.text)) && <div className="m-cond-v">{c.gap_text}</div>}
          </li>);
      })}</ol>
      {ev.remaining?.length > 0 && <p className="small">남은 조건: {ev.remaining.join(" · ")}</p>}
      <ConceptsFor text={[name, ...list.map((c) => c.text)].join(" ")} />
    </div>
  );
}

/** 가격 선 그래프. 손가락을 대고 옆으로 움직이면 그 시각의 가격을 보여 준다 */
export function PriceChart({ bars }: { bars: Json[] }) {
  const [at, setAt] = useState<number | null>(null);
  const W = 360, H = 170, T = 22, B = 22, n = bars.length;
  const cs = bars.map((b) => b.c as number), lo = Math.min(...cs), hi = Math.max(...cs);
  const x = (i: number) => 4 + (i / Math.max(1, n - 1)) * (W - 8), y = (v: number) => T + (1 - (v - lo) / (hi - lo || 1)) * (H - T - B);
  const iLo = cs.indexOf(lo), iHi = cs.indexOf(hi);
  const anchor = (i: number) => (x(i) < 60 ? "start" : x(i) > W - 60 ? "end" : "middle");
  const d = cs.map((c, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(c).toFixed(1)}`).join("");
  const now = Math.min(at ?? n - 1, n - 1);
  const move = (e: RPE<SVGSVGElement>) => { const r = e.currentTarget.getBoundingClientRect(); setAt(Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left) / r.width) * (n - 1))))); };
  return (
    <div className="m-chart">
      <div className="small"><b>{bars[now].t}</b> {fmt.won(cs[now])}{at === null && <span className="muted"> · 마지막 분봉</span>}</div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${bars[0].t}부터 ${bars[n - 1].t}까지 가격. 최저 ${fmt.won(lo)}, 최고 ${fmt.won(hi)}, 마지막 ${fmt.won(cs[n - 1])}`}
        onPointerDown={move} onPointerMove={move} onPointerLeave={() => setAt(null)} onPointerUp={() => setAt(null)} onPointerCancel={() => setAt(null)}>
        <path d={`${d}L${x(n - 1)},${H - B}L${x(0)},${H - B}Z`} className="m-area" /><path d={d} className="m-line" />
        <text x={x(iHi)} y={y(hi) - 7} textAnchor={anchor(iHi)}>최고 {hi.toLocaleString()}</text>
        {hi !== lo && <text x={x(iLo)} y={y(lo) + 15} textAnchor={anchor(iLo)}>최저 {lo.toLocaleString()}</text>}
        {at !== null && <line x1={x(now)} x2={x(now)} y1={T - 6} y2={H - B} className="m-cur" />}
        <circle cx={x(now)} cy={y(cs[now])} r={4} />
      </svg>
      <div className="m-axis small muted"><span>{bars[0].t}</span><span>{bars[n - 1].t}</span></div>
    </div>
  );
}
