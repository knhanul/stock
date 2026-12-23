// 완성 만화 보기. 넓은 화면은 받은 그림 한 장, 좁은 화면은 같은 그림을 컷마다 화면 너비로 키워 차례로 보여 준다(파일은 그대로).
import { useState } from "react";
import { useNarrow } from "../hooks";
import { comicsAt, cutsOf, type Comic, type Spot } from "./comics";

function ComicView({ c }: { c: Comic }) {
  const narrow = useNarrow(600);
  const [whole, setWhole] = useState(false);
  const cuts = cutsOf(c), split = narrow && cuts.length > 1;
  const load = c.at === "intro" ? "eager" : "lazy";
  return (
    <figure className="comic">
      {split && !whole ? cuts.map((k, i) => (
        <div key={i} className="comic-cut" style={{ aspectRatio: `${k.w} / ${k.h}` }}>
          <img src={c.src} alt={c.lines?.[i] || (i ? "" : c.alt)} loading={load} style={{ width: `${(c.w / k.w) * 100}%`, left: `${(-k.x / k.w) * 100}%`, top: `${(-k.y / k.h) * 100}%` }} />
        </div>
      )) : <img className="comic-all" src={c.src} width={c.w} height={c.h} alt={c.alt} loading={load} />}
      {split && <button type="button" className="ghost small-btn" onClick={() => setWhole(!whole)}>{whole ? "한 컷씩 크게 보기" : "한 장으로 보기"}</button>}
    </figure>
  );
}

export function Comics({ id, at, last }: { id: string; at: Spot; last?: boolean }) {
  return <>{comicsAt(id, at, last).map((c, i) => <ComicView key={i} c={c} />)}</>;
}
