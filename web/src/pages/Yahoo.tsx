// 운영·설정 > 야후 파이낸스 원자재. 이 화면은 '야후에서 가져와 저장' 버튼을 누를 때만 야후를 부른다(매일 자동 수집은 수집 워커).
// 조회 결과는 sessionStorage 에 남겨 다른 화면(탭)에 갔다가 돌아와도 그대로 보인다.
import { useEffect, useState } from "react";
import { api } from "../api";
import { useApi } from "../hooks";
import { Card, Empty, ErrorBox, Loading, Pill, Table, Tabs } from "../ui";

type Period = "1mo" | "3mo" | "1y" | "5y" | "max";
const PERIOD_OPTS: [Period, string][] = [["1mo", "1개월"], ["3mo", "3개월"], ["1y", "1년"], ["5y", "5년"], ["max", "전체"]];
const KEEP = "stockapp.yahoo.view";

const num = (x: number | null | undefined, d = 4) => (x == null ? "—" : x.toLocaleString("ko-KR", { maximumFractionDigits: d }));
const chg = (x: number | null | undefined, suffix = "") =>
  x == null ? "—" : <span className={x > 0 ? "up" : x < 0 ? "down" : ""}>{x > 0 ? "+" : ""}{num(x, suffix ? 2 : 4)}{suffix}</span>;

function Spark({ rows }: { rows: any[] }) {
  const v = rows.map((r) => r.close).filter((x) => x != null);
  if (v.length < 2) return <span className="muted small">—</span>;
  const lo = Math.min(...v), hi = Math.max(...v), w = 96, h = 26;
  const pts = v.map((x, i) => `${(i / (v.length - 1)) * w},${hi === lo ? h / 2 : h - ((x - lo) / (hi - lo)) * (h - 2) - 1}`).join(" ");
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`추세 ${v.length}건`}>
      <polyline points={pts} fill="none" stroke={v[v.length - 1] >= v[0] ? "var(--up, #d33)" : "var(--down, #26c)"} strokeWidth="1.5" />
    </svg>
  );
}

function loadKept(): any {
  try { return JSON.parse(sessionStorage.getItem(KEEP) || "null"); } catch { return null; }
}

export function YahooPanel() {
  const kept = loadKept();
  const cat = useApi<any>("/api/ops/yahoo/catalog");
  const [sel, setSel] = useState<Record<string, boolean> | null>(kept?.sel ?? null);
  const [period, setPeriod] = useState<Period>(kept?.period ?? "1y");
  const [res, setRes] = useState<any>(kept?.res ?? null);
  const [open, setOpen] = useState<string | null>(kept?.open ?? null);
  const [busy, setBusy] = useState<"" | "sync" | "read">("");
  const [err, setErr] = useState<Error | null>(null);

  useEffect(() => {
    try { sessionStorage.setItem(KEEP, JSON.stringify({ sel, period, res, open })); } catch { /* 저장 못 해도 화면은 동작 */ }
  }, [sel, period, res, open]);

  const C = cat.data;
  if (cat.loading && !C) return <Loading />;
  if (cat.error) return <ErrorBox error={cat.error} what="야후 파이낸스 원자재 목록" onRetry={cat.reload} />;
  if (!C) return null;
  const items: any[] = C.commodities || [];
  const chosen = sel ?? Object.fromEntries(items.map((i) => [i.symbol, true]));
  const syms = items.filter((i) => chosen[i.symbol]).map((i) => i.symbol);
  const storedTotal = items.reduce((a, i) => a + (i.stored_rows || 0), 0);

  async function sync() {
    setBusy("sync"); setErr(null);
    try {
      setRes((await api<any>("/api/ops/yahoo/sync", { method: "POST", body: { symbols: syms, period } })).data);
      cat.reload();
    } catch (e: any) { setErr(e); } finally { setBusy(""); }
  }
  async function read() {
    setBusy("read"); setErr(null);
    try {
      const q = new URLSearchParams({ symbols: syms.join(","), period }).toString();
      setRes((await api<any>(`/api/ops/yahoo/stored?${q}`)).data);
    } catch (e: any) { setErr(e); } finally { setBusy(""); }
  }
  const syncBy: Record<string, any> = Object.fromEntries((res?.sync?.results || []).map((r: any) => [r.symbol, r]));
  const detail = res?.items?.find((r: any) => r.symbol === open);
  const storage: any[] = res?.storage || items;

  return (
    <div className="macro yahoo">
      <Card title="원자재와 기간 선택" sub={<>야후 파이낸스 공개 자료(API 키 필요 없음)입니다. <b>야후에서 가져와 저장</b>을 누르면 바로 받아 오고, 자동 수집이 켜져 있으면 매일 미국 선물 장 마감 뒤에도 받습니다. 받은 일별 시세는 서버 DB(<code>{C.db_file}</code>)에 저장합니다. <b>저장된 자료 보기</b>는 야후에 접속하지 않고 저장된 자료만 읽습니다.</>}>
        <div className="macro-inds">
          {items.map((i) => (
            <label key={i.symbol} className="macro-ind" title={`${i.group} · ${i.unit}`}>
              <input type="checkbox" checked={!!chosen[i.symbol]} onChange={() => setSel({ ...chosen, [i.symbol]: !chosen[i.symbol] })} />
              <span>{i.name}</span> <code className="xs">{i.symbol}</code>
            </label>
          ))}
          <button className="ghost xs" onClick={() => setSel(Object.fromEntries(items.map((i) => [i.symbol, true])))}>전체</button>
          <button className="ghost xs" onClick={() => setSel(Object.fromEntries(items.map((i) => [i.symbol, false])))}>해제</button>
        </div>
        <div className="filters macro-run">
          <Tabs value={period} options={PERIOD_OPTS} onChange={setPeriod} />
          <button onClick={sync} disabled={!!busy || !syms.length}>{busy === "sync" ? "가져오는 중…" : `야후에서 가져와 저장 (${syms.length}개)`}</button>
          <button className="ghost" onClick={read} disabled={!!busy || !syms.length}>{busy === "read" ? "읽는 중…" : "저장된 자료 보기"}</button>
          <span className="muted small">전체는 야후가 주는 첫 일봉(대부분 2000년, 브렌트유는 2007년)부터입니다.</span>
        </div>
        <ErrorBox error={err} what="야후 파이낸스 원자재" />
      </Card>

      <Card title="DB 저장 현황" sub={`서버 DB ${C.db_file} · 저장된 일봉 모두 ${storedTotal.toLocaleString("ko-KR")}건`}>
        <Table caption="야후 파이낸스 원자재 DB 저장 현황" rows={storage} rowKey={(r) => r.symbol} cols={[
          { k: "name", h: "원자재", r: (r) => <>{r.name} <code className="xs">{r.symbol}</code></> },
          { k: "group", h: "분류" },
          { k: "unit", h: "단위", r: (r) => <span className="small">{r.unit}{r.currency ? ` (${r.currency})` : ""}</span> },
          { k: "stored_rows", h: "저장 건수", num: true, r: (r) => (r.stored_rows || 0).toLocaleString("ko-KR") },
          { k: "range", h: "저장 기간", r: (r) => (r.first_date ? `${r.first_date} ~ ${r.last_date}` : "—") },
          { k: "last_synced_kst", h: "마지막 저장", r: (r) => r.last_synced_kst || "—" },
          { k: "last_status", h: "최근 결과", r: (r) => (r.last_status ? <Pill s={r.last_status === "저장" ? "정상" : "실패"} title={r.last_message || ""} /> : <span className="muted">아직 없음</span>) },
        ]} />
      </Card>

      {res && (
        <Card title="원자재별 결과" sub={`${res.sync ? `야후에서 가져와 저장 ${res.sync.requested_kst} · 성공 ${res.sync.ok} · 실패 ${res.sync.failed}` : `저장된 자료 읽기 ${res.read_kst}`} · 기간 ${res.period_label}${res.from ? ` (${res.from}부터)` : ""} · 행을 누르면 일별 자료를 봅니다`}>
          <Table caption="야후 파이낸스 원자재 결과" rows={res.items} rowKey={(r) => r.symbol} selected={open ?? undefined}
            onRow={(r) => setOpen(open === r.symbol ? null : r.symbol)} rowLabel={(r) => `${r.name} 일별 자료 보기`}
            cols={[
              { k: "name", h: "원자재", r: (r) => <>{r.name} <code className="xs">{r.symbol}</code></> },
              { k: "latest_close", h: "최근 종가(거래일)", num: true, r: (r) => r.latest_close != null ? <>{num(r.latest_close)} <span className="muted xs">{r.latest_date}</span></> : "—" },
              { k: "previous_close", h: "전일 종가", num: true, r: (r) => num(r.previous_close) },
              { k: "change", h: "등락", num: true, r: (r) => chg(r.change) },
              { k: "change_pct", h: "등락률", num: true, r: (r) => chg(r.change_pct, "%") },
              { k: "unit", h: "단위", r: (r) => <span className="small">{r.unit}</span> },
              { k: "count", h: "기간 내 건수", num: true },
              { k: "spark", h: "추세", r: (r) => <Spark rows={r.rows || []} /> },
              { k: "sync", h: "이번 저장", r: (r) => { const s: any = syncBy[r.symbol]; return !s ? <span className="muted">—</span> : s.status === "저장" ? <span className="small">새로 {s.new} · 갱신 {s.updated}</span> : <span className="small warn-text" title={s.reason}>실패: {s.reason}</span>; } },
            ]} />
        </Card>
      )}

      {detail && (
        <Card title={`${detail.name} 일별 자료`} sub={`${detail.symbol} · ${detail.unit}${detail.currency ? ` (${detail.currency})` : ""} · ${detail.count}건 · DB 저장 ${detail.stored_rows}건`}
          right={<button className="ghost" onClick={() => setOpen(null)}>닫기</button>}>
          {detail.rows?.length
            ? <div style={{ maxHeight: 480, overflow: "auto" }}><Table caption={`${detail.name} 일별 자료`} rows={[...detail.rows].reverse()} cols={[
                { k: "date", h: "거래일" }, { k: "close", h: "종가", num: true, r: (r) => num(r.close) },
                { k: "open", h: "시가", num: true, r: (r) => num(r.open) }, { k: "high", h: "고가", num: true, r: (r) => num(r.high) },
                { k: "low", h: "저가", num: true, r: (r) => num(r.low) }, { k: "volume", h: "거래량", num: true, r: (r) => num(r.volume, 0) }]} /></div>
            : <Empty>이 기간에 저장된 일별 자료가 없습니다. '야후에서 가져와 저장'을 눌러 주세요.</Empty>}
        </Card>
      )}
    </div>
  );
}
