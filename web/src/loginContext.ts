// 로그인 뒤에는 기준 시각을 최신으로 연다. 종목 등 시간과 관계없는 선택은 유지한다.
export function loginNext(path: string): string {
  const hashAt = path.indexOf("#");
  const hash = hashAt < 0 ? "" : path.slice(hashAt);
  const before = hashAt < 0 ? path : path.slice(0, hashAt);
  const qAt = before.indexOf("?");
  let page = qAt < 0 ? before : before.slice(0, qAt);
  const q = new URLSearchParams(qAt < 0 ? "" : before.slice(qAt + 1));
  for (const k of ["mode", "date", "t"]) q.delete(k);
  if (page === "/stories" || page === "/m/story") for (const k of ["sd", "sp", "id"]) q.delete(k);
  if (page === "/stories/calendar" || page === "/m/calendar" || ((page === "/stories/events" || page === "/m/events") && q.get("tab") === "calendar")) {
    q.delete("cd");
    q.delete("sid");
  }
  if (page === "/replay") page = "/market";
  if (page === "/m/replay") page = "/m/market";
  const s = q.toString();
  return page + (s ? "?" + s : "") + hash;
}

export function clearSavedTime(): void {
  try {
    const raw = localStorage.getItem("stockapp.sel");
    if (raw === null) return;
    const v = JSON.parse(raw);
    if (!v || typeof v !== "object" || Array.isArray(v)) {
      localStorage.removeItem("stockapp.sel");
      return;
    }
    if ("mode" in v || "date" in v || "t" in v) {
      delete v.mode;
      delete v.date;
      delete v.t;
      localStorage.setItem("stockapp.sel", JSON.stringify(v));
    }
  } catch {
    try { localStorage.removeItem("stockapp.sel"); } catch { /* 저장소를 쓸 수 없음 */ }
  }
}
