// 기법 연구소에서 고른 기법을 그 자리에서 이해하게 하는 설명. 팝업이나 다른 화면으로 보내지 않는다:
// 쉬운 말 → 보는 순서와 그림 → (누르면 같은 자리에) 만화·숫자 바꿔 보기·더 알아보기. 조건·초안·주소는 건드리지 않는다.
import { useState } from "react";
import { Link } from "react-router-dom";
import { useSel } from "../ctx";
import { useViewState } from "../hooks";
import { Comics } from "./ComicView";
import { Lab } from "./Labs";
import { CONCEPTS, conceptArticle, conceptsIn } from "./registry";
import { techGuide, type BarPic, type LinePic } from "./techguide";

type Part = "" | "comic" | "try" | "more";
const PARTS: [Exclude<Part, "">, string][] = [["comic", "만화로 보기"], ["try", "숫자 바꿔 보기"], ["more", "왜 보나요 · 주의할 점"]];

/** text: 이름과 조건 문구(내 전략에서 개념을 찾는 데 쓴다), summary: 저장된 조건을 풀어 쓴 문장 */
export function TechIntro({ sid, version, text, summary }: { sid: string; version: number; text: string; summary: string[] }) {
  const { link } = useSel();
  const g = techGuide(sid, version);
  const ks = g ? [g.concept] : conceptsIn(text);
  const [pick, setPick] = useState(0);
  const [v, setV] = useViewState<{ part: Part }>("lab-intro", { part: "" });
  const k = ks[pick] || ks[0], c = k && CONCEPTS[k], a = k ? conceptArticle(k) : null;
  const words: [string, string][] = g ? g.words : ks.map((x) => [CONCEPTS[x].term, CONCEPTS[x].easy]);
  return (
    <section className="ti" aria-label="쉬운 설명">
      {g && <p className="ti-easy"><b>쉽게 말하면</b> {g.easy}</p>}
      <div className={g ? "ti-two" : ""}>
        <div>
          <h4>이렇게 확인합니다</h4>
          <ol className="ti-steps">{(g ? g.steps : summary).map((s) => <li key={s}>{s}</li>)}</ol>
        </div>
        {g && <figure className="ti-pic">{g.pic.kind === "line" ? <LineChart p={g.pic} /> : <BarChart p={g.pic} />}<figcaption className="small muted">이해를 돕는 가상 그림입니다</figcaption></figure>}
      </div>
      {words.length > 0 && <dl className="ti-words">{words.map(([t, d]) => <div key={t}><dt>{t}</dt><dd>{d}</dd></div>)}</dl>}
      {c && a && (
        <>
          <div className="ti-tabs" role="group" aria-label="더 쉽게 보기">
            {PARTS.map(([p, l]) => <button key={p} type="button" className={`ghost ${v.part === p ? "on" : ""}`} aria-expanded={v.part === p} onClick={() => setV({ part: v.part === p ? "" : p })}>{l} {v.part === p ? "▴" : "▾"}</button>)}
          </div>
          {v.part && (
            <div className="ti-body">
              {ks.length > 1 && <div className="chips" role="group" aria-label="설명할 용어">{ks.map((x, i) => <button key={x} type="button" className={`chip ${x === k ? "on" : ""}`} aria-pressed={x === k} onClick={() => setPick(i)}>{CONCEPTS[x].term.split("(")[0]}</button>)}</div>}
              {v.part === "comic" && <><Comics id={a.id} at="intro" /><p className="small muted">'{c.term}'의 원리를 그린 만화입니다. 만화 속 시간과 숫자는 이 기법의 조건과 다를 수 있습니다.</p></>}
              {v.part === "try" && <><p className="small muted">연습용이라 여기서 바꾼 숫자는 아래 조건에 들어가지 않습니다.</p><Lab key={a.id} t={a.lab} /></>}
              {v.part === "more" && <><h4>왜 보나요</h4><p>{c.why}</p><h4>주의할 점</h4><p>{c.hard}</p></>}
              <p className="small"><Link to={link(`/learn/${a.slug}`)}>투자 이야기에서 전체 글 읽기</Link></p>
            </div>
          )}
        </>
      )}
    </section>
  );
}

const W = 400, L = 8, TOP = 26;
function LineChart({ p }: { p: LinePic }) {
  const H = p.vol ? 236 : 196, x = (v: number) => L + (v / 100) * (W - 2 * L), y = (v: number) => TOP + (1 - v / 100) * 150;
  const line = (q: [number, number][]) => q.map(([a, b]) => `${x(a)},${y(b)}`).join(" ");
  const base = H - 8, low = Math.min(...p.ref.pts.filter(([a]) => a > 60).map(([, b]) => b));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="ti-svg" role="img" aria-label={p.alt}>
      {p.band && <><rect x={x(p.band.from)} y={TOP - 6} width={x(p.band.to) - x(p.band.from)} height={162} rx={4} fill="#eaf2fd" /><text x={(x(p.band.from) + x(p.band.to)) / 2} y={14} textAnchor="middle" className="ti-t">{p.band.label}</text></>}
      <polyline points={line(p.ref.pts)} fill="none" stroke="#c2570c" strokeWidth={2} strokeDasharray="6 4" />
      <text x={W - L} y={y(low) + 17} textAnchor="end" className="ti-t ref">{p.ref.label}</text>
      <polyline points={line(p.pts)} fill="none" stroke="#1c64d1" strokeWidth={2.5} strokeLinejoin="round" />
      {p.vol && <>{p.vol.v.map((v, i) => <rect key={i} x={x(p.pts[i][0]) - 7} y={base - v * 0.36} width={14} height={v * 0.36} rx={2} fill={p.vol!.hot.includes(i) ? "#1c64d1" : "#c3c9d3"} />)}
        <text x={W - L} y={base - 38} textAnchor="end" className="ti-t">{p.vol.label}</text></>}
      {p.marks.map((m) => { const [a, b] = p.pts[m.at]; return <g key={m.label}><circle cx={x(a)} cy={y(b)} r={7} fill="#1c64d1" stroke="#fff" strokeWidth={2} /><text x={x(a)} y={m.below ? y(b) + 24 : y(b) - 13} textAnchor="middle" className="ti-t strong">{m.label}</text></g>; })}
    </svg>
  );
}

function BarChart({ p }: { p: BarPic }) {
  const H = 34 + p.rows.length * 52, w = (v: number) => (v / p.max) * (W - 2 * L);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="ti-svg" role="img" aria-label={p.alt}>
      {p.rows.map((r, i) => <g key={r.l}><text x={L} y={38 + i * 52} className="ti-t">{r.l} <tspan className="strong">{r.text}</tspan></text><rect x={L} y={45 + i * 52} width={w(r.v)} height={18} rx={4} fill={r.hot ? "#1c64d1" : "#c3c9d3"} /></g>)}
      {p.line && <><line x1={L + w(p.line.v)} x2={L + w(p.line.v)} y1={20} y2={H - 6} stroke="#c2570c" strokeWidth={2} strokeDasharray="6 4" /><text x={Math.min(L + w(p.line.v), W - L)} y={14} textAnchor={w(p.line.v) > W * 0.55 ? "end" : "middle"} className="ti-t ref">{p.line.label}</text></>}
    </svg>
  );
}
