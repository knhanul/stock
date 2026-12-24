// 기준 시각 표시 한 곳: 대표 시각 문구(… 기준 / … 마감 기준), 장의 어느 때인지, 09:00~15:30 작은 시간 막대. PC 상단과 스마트폰 상단이 함께 쓴다.
import type { Context } from "./api";
import { useSel } from "./ctx";
import { day } from "./storyparts";

const OPEN = 540, CLOSE = 930;
const mins = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
const hhmm = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
export const kstToday = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
const kstNow = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(11, 16);

/** 장중 구간 이름(보기용 구분이며 판정에는 쓰지 않는다) */
const PARTS: [number, string][] = [[540, "장 초반"], [570, "오전"], [690, "점심"], [780, "오후"], [870, "마감 임박"]];

export interface AsOf {
  date: string;
  /** 대표 시각. 마감 뒤에는 15:30 */
  time: string;
  suffix: "기준" | "마감 기준";
  /** 장의 어느 때인지 */
  phase: string;
  open: boolean;
  /** 화면을 조회한 시각(실시간일 때만) */
  asked?: string;
  minute: number;
}

/** 서버가 준 기준 시각을 화면마다 같은 말로 바꾼다. 마감 뒤에는 '실시간'이라고 하지 않는다. */
export function asOf(c: Context | undefined, live: boolean, synthetic = false): AsOf | null {
  if (!c) return null;
  const t = c.as_of_kst.slice(11, 16), m = mins(t);
  const past = live && !synthetic && c.date !== kstToday();     // 오늘 자료가 없어 지난 거래일을 보여 주는 중
  const closed = past || m >= CLOSE, pre = !past && m <= OPEN;
  return {
    date: c.date, time: closed ? "15:30" : t, suffix: closed ? "마감 기준" : "기준", minute: closed ? CLOSE : m, open: !closed && !pre,
    phase: closed ? "장 마감" : pre ? "장 시작 전" : [...PARTS].reverse().find(([a]) => m >= a)![1],
    asked: live && closed ? (synthetic ? t : kstNow()) : undefined,
  };
}

/** 장중 시각이면 그대로, 아니면 기본값. 마감 뒤에 재생을 켜도 빈 화면이 나오지 않게 한다 */
export const intradayOr = (t: string | undefined, d = "09:30") => (t && mins(t) > OPEN && mins(t) < CLOSE ? t : d);

const MARKS = Array.from({ length: 14 }, (_, i) => 540 + i * 30);

/** 09:00~15:30 시간 막대. 누르면 그 시각으로 고정한다. 실시간에서는 아직 오지 않은 시각을 고를 수 없다. */
export function MarketClock({ a, onPick }: { a: AsOf; onPick?: () => void }) {
  const { sel, set } = useSel();
  const end = sel.mode === "live" ? a.minute : CLOSE;
  return (
    <span className="mclock" role="group" aria-label="장 시간 막대. 누르면 그 시각으로 고정합니다">
      <span className="small muted" aria-hidden>09:00</span>
      <span className="mclock-bar">
        <i style={{ width: `${(Math.max(0, Math.min(1, (a.minute - OPEN) / (CLOSE - OPEN))) * 100).toFixed(1)}%` }} aria-hidden />
        {MARKS.map((m) => {
          const t = m === OPEN ? "09:01" : hhmm(m);
          return <button key={m} type="button" disabled={mins(t) > end} title={`${t} 시점으로 보기`} aria-label={`${t} 시점으로 보기`} aria-pressed={sel.mode !== "live" && sel.t?.slice(0, 5) === t}
            onClick={() => { set({ mode: sel.mode === "replay" ? "replay" : "fixed", date: sel.date || a.date, t }); onPick?.(); }} />;
        })}
      </span>
      <span className="small muted" aria-hidden>15:30</span>
    </span>
  );
}

export const asOfText = (a: AsOf) => `${day(a.date)} ${a.time} ${a.suffix}`;
