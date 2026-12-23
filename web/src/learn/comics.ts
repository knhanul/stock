/// <reference types="vite/client" />
// 콘텐츠별 완성 만화 등록표. 그림은 고치지 않고 받은 파일 그대로 comics/ 에 둔다.
// 추가하는 법: ① comics/ 에 '<원고 id>-<번호>.png' 를 넣고 ② 아래에서 가져와 ③ 그 원고의 목록에 한 줄 더한다(화면 코드는 고치지 않는다).
import indexAndMyStock1 from "./comics/index-and-my-stock-1.png";

/** 넣을 자리. intro: 도입부(글 대화를 대신한다), why:2: 원리 설명의 두 번째 소제목 뒤, 나머지: 그 부분의 끝 */
export type Spot = "intro" | `why:${number}` | "try" | "limits" | "one";
/** 한 컷의 위치(원본 픽셀) */
export interface Cut { x: number; y: number; w: number; h: number }

export interface Comic {
  src: string;
  /** 원본 크기(픽셀). 불러오기 전에 자리를 잡아 둔다 */
  w: number;
  h: number;
  at: Spot;
  /** 화면 읽기용 설명. 컷이 있으면 읽는 순서대로 컷마다 하나 */
  alt: string[];
  /** 좁은 화면에서 한 컷씩 크게 보여 줄 나눔: [가로 칸, 세로 칸] 또는 컷마다의 위치. 없으면 늘 한 장으로 보인다 */
  cuts?: [cols: number, rows: number] | Cut[];
}

/** 원고 ID → 만화 목록. 같은 자리에 여러 장이면 적은 순서대로 나온다 */
const COMICS: Record<string, Comic[]> = {
  "index-and-my-stock": [
    { src: indexAndMyStock1, w: 1536, h: 1024, at: "intro", cuts: [2, 2], alt: [
      "지우가 모니터를 가리키며: 코스피는 올랐는데 왜 내 종목은 내리지?",
      "도현이 지우에게: 지수는 종목마다 비중이 달라.",
      "서연이 태블릿을 보여 주며: 상승 종목 수는 하나씩 세는 거야.",
      "지우가 모니터를 가리키며: 두 숫자를 같이 보면 되겠네!",
    ] },
  ],
};

/** 그 자리의 만화. why 번호가 소제목 수를 넘으면 마지막 소제목 뒤에 둔다 */
export function comicsAt(id: string, spot: Spot, last = false): Comic[] {
  return (COMICS[id] || []).filter((c) => c.at === spot || (last && c.at.startsWith("why:") && Number(c.at.slice(4)) > Number(spot.slice(4))));
}

export function cutsOf(c: Comic): Cut[] {
  if (!c.cuts) return [];
  if (typeof c.cuts[0] !== "number") return c.cuts as Cut[];
  const [cols, rows] = c.cuts as [number, number], w = c.w / cols, h = c.h / rows;
  return Array.from({ length: cols * rows }, (_, i) => ({ x: (i % cols) * w, y: Math.floor(i / cols) * h, w, h }));
}
