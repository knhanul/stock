// 운영·설정 > DB 보기. 읽기 전용: 서버가 실제 테이블·컬럼 목록과 대조한 이름으로만 조회하고, 임의 SQL 은 받지 않는다.
// 비밀값 컬럼은 서버가 가려서 보낸다(🔒). 큰 표는 시간 제한(기본 3초)을 넘으면 중단되니 ⚡(인덱스) 컬럼으로 거르거나 정렬한다.
import { useState } from "react";
import { api } from "../api";
import { useApi } from "../hooks";
import { Card, ErrorBox, Loading } from "../ui";

type Src = { id: string; label: string; file: string; size: number | null; big: boolean; kind?: string; configured?: boolean };
type Col = { name: string; type: string; pk: number; notnull: boolean };
type Tbl = { name: string; kind: string; columns: Col[]; without_rowid: boolean; rowid: boolean; indexed: string[]; indexes: { name: string; unique: boolean; columns: string[] }[];
  rows: number | null; rows_how: string; masked: string[]; big?: boolean; partitioned?: boolean; size?: number };
type Flt = { col: string; op: string; value: string };
type Rows = { columns: Col[]; indexed: string[]; masked: string[]; rows: any[][]; offset: number; limit: number; more: boolean; order: string | null; desc: boolean; elapsed_ms: number; big: boolean; max_offset?: number; sortable?: string[] };

const OPS: [string, string][] = [["=", "="], ["!=", "≠"], [">", ">"], [">=", "≥"], ["<", "<"], ["<=", "≤"], ["contains", "포함"], ["prefix", "시작"], ["is_null", "비어 있음"], ["not_null", "값 있음"]];
const NOVAL = new Set(["is_null", "not_null"]);
const size = (b: number | null | undefined) => b == null ? "원격" : (b >= 1 << 30 ? `${(b / (1 << 30)).toFixed(2)} GB` : b >= 1 << 20 ? `${(b / (1 << 20)).toFixed(1)} MB` : `${Math.ceil(b / 1024)} KB`);
const nf = (n: number) => n.toLocaleString("ko-KR");

export function DbPanel() {
  const src = useApi<any>("/api/ops/db");
  const [sid, setSid] = useState<string | null>(null);
  const [tables, setTables] = useState<Tbl[] | null>(null);
  const [tq, setTq] = useState("");
  const [tname, setTname] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);
  const [res, setRes] = useState<Rows | null>(null);
  const [limit, setLimit] = useState(50);
  const [order, setOrder] = useState<{ col: string | null; desc: boolean }>({ col: null, desc: true });
  const [flts, setFlts] = useState<Flt[]>([]);

  if (src.loading && !src.data) return <Loading />;
  if (src.error) return <ErrorBox error={src.error} what="DB 목록" onRetry={src.reload} />;
  const D = src.data;
  if (!D) return null;
  const sources: Src[] = D.sources;
  const lim = D.limits;
  const t = tables?.find((x) => x.name === tname) || null;
  const isNas = sid === "nas";
  const strict = isNas && !!t?.big;   // NAS 큰 표: ⚡ 인덱스 컬럼으로만 정렬·거르기
  const maxOff = res?.max_offset ?? lim.max_offset;

  async function pickDb(id: string) {
    setSid(id); setTables(null); setTname(null); setRes(null); setErr(null); setBusy(true);
    try { setTables((await api<any>(`/api/ops/db/${id}/tables`)).data.tables); } catch (e: any) { setErr(e); } finally { setBusy(false); }
  }
  async function load(name: string, o = order, off = 0, f = flts, l = limit) {
    if (!sid) return;
    setBusy(true); setErr(null);
    try {
      const body = { table: name, limit: l, offset: off, order: o.col, desc: o.desc, filters: f.filter((x) => x.col).map((x) => (NOVAL.has(x.op) ? { col: x.col, op: x.op } : x)) };
      setRes((await api<any>(`/api/ops/db/${sid}/rows`, { method: "POST", body })).data);
    } catch (e: any) { setErr(e); } finally { setBusy(false); }
  }
  function pickTable(name: string) {
    const o = { col: null, desc: true };
    setTname(name); setOrder(o); setFlts([]); setRes(null);
    load(name, o, 0, []);
  }
  function sortBy(col: string) {
    if (!tname) return;
    const o = { col, desc: order.col === col ? !order.desc : false };
    setOrder(o); load(tname, o, 0);
  }
  const shownTables = (tables || []).filter((x) => !tq || x.name.toLowerCase().includes(tq.toLowerCase()));

  return (
    <div className="dbv">
      <div className="note small">
        읽기 전용입니다(저장·수정·삭제 없음, 직접 SQL 입력 없음). 🔒 표시 컬럼은 비밀값이라 값을 가립니다. ⚡ 표시는 인덱스가 있는 컬럼으로,
        큰 표는 ⚡ 컬럼으로 거르거나 정렬해야 빠릅니다. 한 번에 한 조회, {lim.time_limit_s}초를 넘으면 중단(수집기·백필을 막지 않게), 한 쪽 최대 {lim.max_limit}행,
        앞에서 {nf(lim.max_offset)}행까지만 넘길 수 있습니다(더 뒤는 필터로).
      </div>

      <div className="dbv-srcs" role="group" aria-label="DB 파일">
        {sources.map((s) => (
          <button key={s.id} className={`ghost ${sid === s.id ? "on" : ""}`} aria-pressed={sid === s.id} onClick={() => pickDb(s.id)} disabled={busy || s.configured === false}>
            <b>{s.file}</b> <span className="muted small">{s.label} · {size(s.size)}{s.big && s.kind !== "mysql" ? " · 큰 파일" : ""}</span>
          </button>
        ))}
      </div>

      {isNas && (
        <div className="note small">
          NAS MySQL: 기존 이관용 접속 설정으로 <b>SELECT 만</b>(읽기 전용 트랜잭션) 합니다. 행 수는 information_schema 어림값입니다.
          조회마다 {lim.nas_time_limit_s}초를 넘으면 서버에서 중단합니다. 약 {nf(lim.nas_big_rows)}행 이상 큰 표는 인덱스 순서대로 읽을 수 있는 컬럼으로만 정렬하고
          (예: date·symbol 을 = 로 고정하면 t 정렬 가능), 필터에는 ⚡ 컬럼 조건(=·비교·시작)이 하나 이상, 파티션 표(토스 1분봉)는 date 조건이 함께 있어야 하며,
          앞에서 {nf(lim.nas_big_max_offset)}행까지만 넘길 수 있습니다.
        </div>
      )}
      {sid && (
        <div className="dbv-main">
          <Card className="dbv-tables" title="테이블" sub={tables ? `${tables.length}개` : undefined}>
            {!tables && busy && <Loading />}
            {tables && (
              <>
                <input className="dbv-q" placeholder="테이블 이름 찾기" value={tq} onChange={(e) => setTq(e.target.value)} aria-label="테이블 이름 찾기" />
                <ul className="dbv-tlist">
                  {shownTables.map((x) => (
                    <li key={x.name}>
                      <button className={tname === x.name ? "on" : ""} aria-current={tname === x.name} onClick={() => pickTable(x.name)} disabled={busy}>
                        <span className="dbv-tn">{x.name}{x.kind === "view" ? " (뷰)" : ""}</span>
                        <span className="muted small" title={x.rows_how}>{x.rows == null ? "—" : `${x.rows_how.startsWith("어림") ? "약 " : ""}${nf(x.rows)}행`}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Card>

          <div className="dbv-right">
            <ErrorBox error={err} what="DB 조회" />
            {t && (
              <Card title={<>{t.name} <span className="muted small">{t.without_rowid ? "WITHOUT ROWID" : ""}{t.partitioned ? "파티션 " : ""}{t.size ? `${size(t.size)} ` : ""}{t.rows == null ? "" : `· ${t.rows_how} ${nf(t.rows)}행`}{strict ? " · 큰 표: ⚡ 컬럼으로만 정렬·거르기" : ""}</span></>}>
                <details className="dbv-struct small">
                  <summary>컬럼 구조 {t.columns.length}개 · 인덱스 {t.indexes.length}개</summary>
                  <div className="tablewrap">
                    <table className="tbl"><thead><tr><th>컬럼</th><th>형식</th><th>기본키</th><th>NOT NULL</th><th>비고</th></tr></thead>
                      <tbody>{t.columns.map((c) => (
                        <tr key={c.name}><td><code>{c.name}</code></td><td>{c.type || "—"}</td><td>{c.pk ? `#${c.pk}` : ""}</td><td>{c.notnull ? "예" : ""}</td>
                          <td>{t.indexed.includes(c.name) ? "⚡ 인덱스 " : ""}{t.masked.includes(c.name) ? "🔒 값 가림" : ""}</td></tr>
                      ))}</tbody></table>
                  </div>
                  {t.indexes.length > 0 && <div className="muted">인덱스: {t.indexes.map((ix) => `${ix.name}(${ix.columns.join(", ")})${ix.unique ? " 고유" : ""}`).join(" · ")}</div>}
                </details>

                <form className="dbv-filters" onSubmit={(e) => { e.preventDefault(); load(t.name, order, 0); }}>
                  {flts.map((f, i) => (
                    <div key={i} className="dbv-f">
                      <select aria-label="거를 컬럼" value={f.col} onChange={(e) => setFlts(flts.map((x, j) => (j === i ? { ...x, col: e.target.value } : x)))}>
                        {t.columns.map((c) => <option key={c.name} value={c.name}>{t.indexed.includes(c.name) ? "⚡ " : ""}{t.masked.includes(c.name) ? "🔒 " : ""}{c.name}</option>)}
                      </select>
                      <select aria-label="비교" value={f.op} onChange={(e) => setFlts(flts.map((x, j) => (j === i ? { ...x, op: e.target.value } : x)))}>
                        {OPS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                      </select>
                      {!NOVAL.has(f.op) && <input aria-label="값" value={f.value} onChange={(e) => setFlts(flts.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))} placeholder="값" />}
                      <button type="button" className="ghost xs" aria-label="이 필터 빼기" onClick={() => setFlts(flts.filter((_, j) => j !== i))}>×</button>
                    </div>
                  ))}
                  <div className="dbv-actions">
                    {flts.length < 3 && <button type="button" className="ghost" onClick={() => setFlts([...flts, { col: t.indexed[0] || t.columns[0]?.name || "", op: "=", value: "" }])}>+ 필터</button>}
                    <label className="small">한 쪽 <select value={limit} onChange={(e) => { const l = Number(e.target.value); setLimit(l); load(t.name, order, 0, flts, l); }}>
                      {[50, 100, 200].map((n) => <option key={n} value={n}>{n}행</option>)}</select></label>
                    <button type="submit" disabled={busy}>{busy ? "조회 중…" : "조회"}</button>
                  </div>
                </form>

                {res && (
                  <>
                    <div className="dbv-meta small muted">
                      {res.rows.length === 0 ? "행 없음" : `${nf(res.offset + 1)}~${nf(res.offset + res.rows.length)}행`}
                      {res.order && ` · 정렬 ${res.order} ${res.desc ? "내림차순" : "오름차순"}`} · {res.elapsed_ms}ms
                      <span className="dbv-pager">
                        <button className="ghost xs" disabled={busy || res.offset === 0} onClick={() => load(t.name, order, Math.max(0, res.offset - res.limit))}>← 이전</button>
                        <button className="ghost xs" disabled={busy || !res.more || res.offset + res.limit > maxOff} onClick={() => load(t.name, order, res.offset + res.limit)}>다음 →</button>
                      </span>
                    </div>
                    <div className="tablewrap dbv-grid">
                      <table className="tbl">
                        <thead><tr>{res.columns.map((c) => (
                          <th key={c.name} aria-sort={res.order === c.name ? (res.desc ? "descending" : "ascending") : undefined}>
                            <button className="dbv-th" onClick={() => sortBy(c.name)} disabled={busy || (strict && !(res.sortable || res.indexed).includes(c.name))} title={`${c.type || ""}${res.indexed.includes(c.name) ? " · 인덱스(빠름)" : res.big ? " · 인덱스 없음: 큰 표는 시간 제한에 걸릴 수 있음" : ""}`}>
                              {res.indexed.includes(c.name) ? "⚡" : ""}{res.masked.includes(c.name) ? "🔒" : ""}{c.name}{res.order === c.name ? (res.desc ? " ▼" : " ▲") : ""}
                            </button>
                          </th>
                        ))}</tr></thead>
                        <tbody>{res.rows.map((r, i) => (
                          <tr key={res.offset + i}>{r.map((v, j) => (
                            <td key={j} className={typeof v === "number" ? "num" : ""} title={typeof v === "string" && v.length > 60 ? v : undefined}>
                              {v === null ? <span className="muted">NULL</span> : String(v)}
                            </td>
                          ))}</tr>
                        ))}</tbody>
                      </table>
                    </div>
                  </>
                )}
              </Card>
            )}
            {!t && tables && <div className="muted small">왼쪽에서 테이블을 고르세요.</div>}
          </div>
        </div>
      )}
    </div>
  );
}
