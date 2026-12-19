// 운영·설정 > 매크로 데이터 연결·추출. 조회 버튼을 누를 때만 서버가 공급처를 호출한다(이 화면은 자동 조회하지 않음).
import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api";
import { useApi } from "../hooks";
import { Card, Empty, ErrorBox, Loading, Pill, Table, Tabs } from "../ui";

type Ind = { id: string; provider: string; group: string; name: string; code: string | null; kind: string; unit: string | null; ready: boolean; basis: string; note: string };
type Prov = { id: string; name: string; configured: boolean; env: string; key_env: string[]; live_call?: boolean; source?: string; source_label?: string; key_warnings?: string[] };
type Row = { date: string; value: number; open?: number | null; high?: number | null; low?: number | null };

const PERIOD_OPTS: ["7" | "30" | "90", string][] = [["7", "최근 7일"], ["30", "최근 30일"], ["90", "최근 90일"]];

function Spark({ rows }: { rows: Row[] }) {
  const v = rows.map((r) => r.value).filter((x) => x != null);
  if (v.length < 2) return <span className="muted small">—</span>;
  const lo = Math.min(...v), hi = Math.max(...v), w = 96, h = 26;
  const pts = v.map((x, i) => `${(i / (v.length - 1)) * w},${hi === lo ? h / 2 : h - ((x - lo) / (hi - lo)) * (h - 2) - 1}`).join(" ");
  const up = v[v.length - 1] >= v[0];
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`추세 ${v.length}건, 처음 ${v[0]} → 마지막 ${v[v.length - 1]}`}>
      <polyline points={pts} fill="none" stroke={up ? "var(--up, #d33)" : "var(--down, #26c)"} strokeWidth="1.5" />
    </svg>
  );
}

const num = (x: number | null | undefined) => (x == null ? "—" : x.toLocaleString("ko-KR", { maximumFractionDigits: 4 }));
const tkst = (t?: number) => (t ? new Date(t * 1000).toLocaleString("ko-KR", { hour12: false }) : "—");

function download(name: string, blob: Blob) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export function MacroPanel() {
  const cat = useApi<any>("/api/ops/macro/catalog");
  // 데이터 공급처 연결에서 키를 저장·삭제하면 같은 설정으로 목록을 다시 읽는다
  useEffect(() => {
    const h = () => cat.reload();
    window.addEventListener("stockapp:providers", h);
    return () => window.removeEventListener("stockapp:providers", h);
  }, [cat.reload]);
  const [sel, setSel] = useState<Record<string, boolean> | null>(null);
  const [period, setPeriod] = useState<"7" | "30" | "90">("30");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const [res, setRes] = useState<any>(null);
  const [open, setOpen] = useState<string | null>(null);
  const C = cat.data;
  const inds: Ind[] = C?.indicators || [];
  const provs: Prov[] = C?.providers || [];
  // 기본 선택: 키가 있는 공급처의 조회 가능한 지표 전부
  const chosen = useMemo(() => {
    if (sel) return sel;
    const ok = new Set(provs.filter((p) => p.configured).map((p) => p.id));
    return Object.fromEntries(inds.map((i) => [i.id, ok.has(i.provider) && i.ready]));
  }, [sel, inds, provs]);
  if (cat.loading && !C) return <Loading />;
  if (cat.error) return <ErrorBox error={cat.error} what="매크로 지표 목록" onRetry={cat.reload} />;
  if (!C) return null;

  const ids = inds.filter((i) => chosen[i.id]).map((i) => i.id);
  const toggle = (id: string) => setSel({ ...chosen, [id]: !chosen[id] });
  const setMany = (pred: (i: Ind) => boolean, v: boolean) => setSel({ ...chosen, ...Object.fromEntries(inds.filter(pred).map((i) => [i.id, v])) });

  async function run() {
    setBusy(true);
    setErr(null);
    setOpen(null);
    try {
      setRes((await api<any>("/api/ops/macro/run", { method: "POST", body: { ids, days: Number(period) } })).data);
    } catch (e: any) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }
  async function csv() {
    try {
      const r = await fetch("/api/ops/macro/csv", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(res) });
      if (!r.ok) throw new ApiError(r.status, await r.json().catch(() => ({})));
      download(`macro-${period}d.csv`, await r.blob());
    } catch (e: any) {
      setErr(e);
    }
  }
  function json() {
    const body = { requested_at: res.requested_at, requested: res.requested, note: res.note, providers: res.providers, indicators: res.indicators };
    download(`macro-${period}d.json`, new Blob([JSON.stringify(body, null, 2)], { type: "application/json" }));
  }
  const detail = res?.indicators?.find((r: any) => r.id === open);

  return (
    <div className="macro">
      <Card title="공급처와 지표 선택" sub={<>조회 버튼을 누를 때만 공급처를 호출하고, 결과는 저장하지 않습니다(화면·다운로드용). {C.note}</>}>
        {!C.allowed && <div className="note warn-text">◆ {C.blocked_reason}</div>}
        <div className="macro-provs">
          {provs.map((p) => (
            <div key={p.id} className="macro-prov">
              <div className="macro-prov-h">
                <b>{p.name}</b> <Pill s={p.configured ? "설정됨" : "키 미설정"} title={`환경변수: ${p.key_env.join(", ")}`} />
                {p.configured && p.source_label && <span className="muted small"> {p.source_label}</span>}
                {p.configured && p.env !== "-" && <span className="muted small"> {p.env} 서버</span>}
                {p.id === "kiwoom" && p.configured && <span className="muted small"> · 직접 호출 {p.live_call ? "켜짐" : "꺼짐(수집기 저장 자료 사용)"}</span>}
                <span className="macro-all">
                  <button className="ghost xs" onClick={() => setMany((i) => i.provider === p.id && i.ready, true)}>전체</button>
                  <button className="ghost xs" onClick={() => setMany((i) => i.provider === p.id, false)}>해제</button>
                </span>
              </div>
              {!p.configured && <div className="muted small">키 미설정: 위 <a href="#ops-providers">데이터 공급처 연결</a>에서 등록하거나 서버 환경변수 {p.key_env.join(", ")} 를 넣으면 조회할 수 있습니다. 다른 공급처 조회에는 영향이 없습니다.</div>}
              {p.key_warnings?.map((w) => <div key={w} className="warn-text small">◆ {w}</div>)}
              <div className="macro-inds">
                {inds.filter((i) => i.provider === p.id).map((i) => (
                  <label key={i.id} className={`macro-ind ${i.ready ? "" : "todo"}`} title={i.ready ? i.basis : i.note}>
                    <input type="checkbox" checked={!!chosen[i.id]} onChange={() => toggle(i.id)} />
                    <span>{i.name}</span>
                    {i.ready ? <code className="xs">{i.code}</code> : <span className="xs warn-text">구현 확인 필요</span>}
                  </label>
                ))}
              </div>
            </div>
          ))}
        </div>
        <div className="filters macro-run">
          <Tabs value={period} options={PERIOD_OPTS} onChange={setPeriod} />
          <button onClick={run} disabled={busy || !ids.length || !C.allowed}>{busy ? "조회 중…" : `연결 확인·조회 (${ids.length}개)`}</button>
          <span className="muted small">달력일 기준 기간입니다. 거래일·휴장일·공급처 제공 범위에 따라 받는 건수가 다릅니다.</span>
        </div>
        <ErrorBox error={err} what="매크로 조회" />
      </Card>

      {res && (
        <>
          <Card title="공급처 연결 상태" sub={`요청 ${tkst(res.requested_at)} · 기간 ${res.requested.from} ~ ${res.requested.to}(달력일 ${res.requested.days}일) · 인증 성공과 데이터 수신 성공은 따로 봅니다`}
            right={<span className="macro-dl"><button className="ghost" onClick={csv}>CSV</button><button className="ghost" onClick={json}>JSON</button></span>}>
            <Table caption="공급처 연결 상태" rows={res.providers} cols={[
              { k: "name", h: "공급처" },
              { k: "configured", h: "키", r: (r) => <Pill s={r.configured ? "설정됨" : "키 미설정"} /> },
              { k: "env", h: "서버" },
              { k: "auth", h: "인증", r: (r) => <span title={r.auth_reason || ""}>{r.auth}</span> },
              { k: "data", h: "데이터 수신" },
              { k: "latest_date", h: "최근 기준일", r: (r) => r.latest_date || "—" },
              { k: "count", h: "수신 건수", num: true },
              { k: "auth_reason", h: "사유", r: (r) => <span className="small">{r.auth_reason || ""}</span> },
            ]} />
          </Card>

          <Card title="지표별 결과" sub="행을 누르면 일별 자료를 봅니다. 최근 기준일은 공급처가 준 마지막 날짜이며, 휴장·공급처 지연·미확정 당일 값 때문에 실제 최신이라고 단정하지 않습니다">
            <Table caption="지표별 결과" rows={res.indicators} rowKey={(r) => r.id} selected={open ?? undefined} onRow={(r) => setOpen(open === r.id ? null : r.id)}
              rowLabel={(r) => `${r.provider_name} ${r.name} 일별 자료 보기`}
              cols={[
                { k: "name", h: "지표", r: (r) => <>{r.name} <code className="xs">{r.code || "—"}</code></> },
                { k: "provider_name", h: "공급처" },
                { k: "kind", h: "유형·단위", r: (r) => <span className="small">{r.kind}{r.unit ? ` · ${r.unit}` : " · 단위 미확인"}{r.provider_label ? ` · 공급처 표기: ${r.provider_label}` : ""}</span> },
                { k: "status", h: "상태", r: (r) => <Pill s={r.status} title={r.reason || ""} /> },
                { k: "latest", h: "최근 값(기준일)", num: true, r: (r) => r.latest ? <>{num(r.latest.value)} <span className="muted xs">{r.latest.date}</span></> : "—" },
                { k: "count", h: "수신", num: true },
                { k: "spark", h: "추세", r: (r) => <Spark rows={r.rows || []} /> },
                { k: "reason", h: "사유", r: (r) => <span className="small">{r.reason || r.source || ""}</span> },
              ]} />
          </Card>

          {detail && (
            <Card title={`${detail.name} 일별 자료`} sub={`${detail.provider_name} · ${detail.code || "코드 없음"} · ${detail.kind}${detail.unit ? ` · ${detail.unit}` : ""} · ${detail.basis || detail.note}`}
              right={<button className="ghost" onClick={() => setOpen(null)}>닫기</button>}>
              {detail.rows?.length
                ? <Table caption={`${detail.name} 일별 자료`} rows={[...detail.rows].reverse()} cols={[
                    { k: "date", h: "기준일" }, { k: "value", h: "값(종가)", num: true, r: (r) => num(r.value) },
                    { k: "open", h: "시가", num: true, r: (r) => num(r.open) }, { k: "high", h: "고가", num: true, r: (r) => num(r.high) },
                    { k: "low", h: "저가", num: true, r: (r) => num(r.low) }]} />
                : <Empty>받은 일별 자료가 없습니다. 상태: {detail.status}{detail.reason ? ` — ${detail.reason}` : ""}</Empty>}
            </Card>
          )}
        </>
      )}
    </div>
  );
}
